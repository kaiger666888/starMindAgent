"""project 导入 API 测试（Task 4，ING-01/02/05, OPS-03, MH-6）。

直呼端点函数 + mem_db，绕开 TestClient/httpx 依赖（httpx 不在本阶段依赖清单）。
错误路径以 HTTPException 断言（FastAPI 直呼语义：异常即响应）。
"""
from __future__ import annotations

import asyncio
import io
import json

import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from app.api import routes_learning
from app.ingest import jobs
from app.ingest.runner import get_ingest_runner


@pytest.fixture
def runner_clean():
    """单例 runner 的任务表/取消表清零（跨测试隔离；mem_db 每例换库）。"""
    r = get_ingest_runner()
    r._jobs.clear()
    r._cancel.clear()
    yield r
    r._jobs.clear()
    r._cancel.clear()


def _upload(data: bytes, name: str = "mini_repo.zip") -> UploadFile:
    return UploadFile(io.BytesIO(data), filename=name)


async def _await_task(pid: str, timeout: float = 30.0) -> None:
    task = get_ingest_runner()._jobs.get(pid)
    assert task is not None, "runner task missing after submit"
    await asyncio.wait_for(asyncio.shield(task), timeout)


# —— import zip happy path：202 + 落盘 + 全链路 done（MH-6/MH-1 路由侧） ——


async def test_import_zip_happy_path(mem_db, runner_clean, mini_repo_zip_bytes, monkeypatch, tmp_path):
    monkeypatch.setattr(routes_learning, "_upload_dir", lambda: tmp_path)
    resp = await routes_learning.import_project_zip(user_id="default", file=_upload(mini_repo_zip_bytes))
    assert resp.status_code == 202
    body = json.loads(resp.body)
    pid, mid = body["project_id"], body["material_id"]
    assert body["status"] == "pending"
    assert (tmp_path / f"{pid}.zip").exists()  # 落盘（retry 跨重启重读）

    await _await_task(pid)
    row = await jobs.get_project(pid)
    assert row is not None and row.status == "done"
    assert str(row.material_id) == mid


async def test_import_zip_rejects_fake_and_oversize(mem_db, runner_clean, mini_repo_zip_bytes, monkeypatch, tmp_path):
    monkeypatch.setattr(routes_learning, "_upload_dir", lambda: tmp_path)

    # 伪 zip（无 PK 魔数）→ 400（PITFALLS R13）
    with pytest.raises(HTTPException) as ei:
        await routes_learning.import_project_zip(user_id="default", file=_upload(b"this is not a zip at all"))
    assert ei.value.status_code == 400

    # 超限字节 → 413（monkeypatch 小帽验证，不真造 200MB）
    monkeypatch.setattr(routes_learning, "_max_upload_bytes", lambda: 64)
    with pytest.raises(HTTPException) as ei:
        await routes_learning.import_project_zip(user_id="default", file=_upload(mini_repo_zip_bytes))
    assert ei.value.status_code == 413
    assert list(tmp_path.glob("*.zip")) == []  # 拒绝的不落盘


async def test_import_local_and_status_lifecycle(mem_db, runner_clean, tmp_path):
    # local：目录不存在 → 400
    with pytest.raises(HTTPException) as ei:
        await routes_learning.import_project_local(
            routes_learning.LocalImportRequest(user_id="default", path=str(tmp_path / "nope")))
    assert ei.value.status_code == 400

    # local happy：真实小目录（mini_repo 夹具本体）
    fixture_dir = tmp_path  # 用一个稳定目录：直接指向夹具会在 walker 测试里被过滤文件干扰，
    # 这里仅验证 202 语义 + 行落库，不等待任务完成
    resp = await routes_learning.import_project_local(
        routes_learning.LocalImportRequest(user_id="default", path=str(fixture_dir), name="loc"))
    assert resp.status_code == 202
    pid = json.loads(resp.body)["project_id"]
    row = await jobs.get_project(pid)
    assert row is not None and row.source_type == "local_path"
    task = get_ingest_runner()._jobs.get(pid)
    if task is not None and not task.done():
        await asyncio.wait_for(asyncio.shield(task), 30)


# —— status：202 进行中 / 200 终态 / 404 不存在（MH-6，OPS-03 只读 DB） ——


async def test_status_codes(mem_db, runner_clean):
    pid, _mid = await jobs.create_project("default", "st", "zip", "memory")

    resp = await routes_learning.project_status(pid)  # pending（非终态）
    assert resp.status_code == 202
    assert json.loads(resp.body)["status"] == "pending"

    await jobs.finish(pid, stats={"chunks": 3})
    resp = await routes_learning.project_status(pid)
    assert resp.status_code == 200
    body = json.loads(resp.body)
    assert body["status"] == "done" and body["stats"] == {"chunks": 3}

    with pytest.raises(HTTPException) as ei:
        await routes_learning.project_status("00000000-0000-0000-0000-000000000000")
    assert ei.value.status_code == 404


# —— cancel：终态 409；pending（无活任务）→ 直接落 cancelled ——


async def test_cancel_semantics(mem_db, runner_clean):
    pid_t, _ = await jobs.create_project("default", "term", "zip", "memory")
    await jobs.set_failed(pid_t, "boom")
    with pytest.raises(HTTPException) as ei:
        await routes_learning.cancel_project(pid_t)
    assert ei.value.status_code == 409

    pid_p, _ = await jobs.create_project("default", "pend", "zip", "memory")
    out = await routes_learning.cancel_project(pid_p)  # 无活任务：路由直接落 cancelled
    assert out["status"] == "cancelled"
    row = await jobs.get_project(pid_p)
    assert row is not None and row.status == "cancelled"

    with pytest.raises(HTTPException) as ei:
        await routes_learning.cancel_project("ffffffff-ffff-ffff-ffff-ffffffffffff")
    assert ei.value.status_code == 404


# —— retry：pending 409；failed→202（zip 落盘重读）；local 路径丢失 400 ——


async def test_retry_semantics(mem_db, runner_clean, mini_repo_zip_bytes, monkeypatch, tmp_path):
    monkeypatch.setattr(routes_learning, "_upload_dir", lambda: tmp_path)

    pid, _ = await jobs.create_project("default", "r", "zip", "memory")
    with pytest.raises(HTTPException) as ei:  # pending → 409
        await routes_learning.retry_project(pid)
    assert ei.value.status_code == 409

    # failed + zip 落盘 → 202，重试跑完 done（跨重启续传路径，ING-03）
    await jobs.set_failed(pid, "chunking: RuntimeError: boom")
    (tmp_path / f"{pid}.zip").write_bytes(mini_repo_zip_bytes)
    resp = await routes_learning.retry_project(pid)
    assert resp.status_code == 202
    await _await_task(pid)
    assert (await jobs.get_project(pid)).status == "done"

    # failed + zip 文件丢失 → 409（要求重新导入）
    pid2, _ = await jobs.create_project("default", "r2", "zip", "memory")
    await jobs.set_failed(pid2, "x")
    with pytest.raises(HTTPException) as ei:
        await routes_learning.retry_project(pid2)
    assert ei.value.status_code == 409

    # local 源丢失 → 400
    pid3, _ = await jobs.create_project("default", "r3", "local_path", str(tmp_path / "gone"))
    await jobs.set_cancelled(pid3)
    with pytest.raises(HTTPException) as ei:
        await routes_learning.retry_project(pid3)
    assert ei.value.status_code == 400


# —— main.py 钩子可 import（sweep_orphans 行为已被 test_ingest_runner::test_sweep_orphans 覆盖） ——


def test_main_lifespan_hook_importable():
    import app.main  # noqa: F401 — lifespan 内 ingest_jobs.sweep_orphans 引用可加载

    from app.ingest import jobs as ingest_jobs

    assert callable(ingest_jobs.sweep_orphans)


# —— projects 列表（前端刷新找回） ——


async def test_list_projects(mem_db, runner_clean):
    await jobs.create_project("default", "a", "zip", "memory")
    await jobs.create_project("default", "b", "local_path", "/tmp")
    rows = await routes_learning.list_projects(user_id="default")
    assert len(rows) == 2
    assert {r["name"] for r in rows} == {"a", "b"}
    assert all("status" in r and "stage_progress" in r for r in rows)
