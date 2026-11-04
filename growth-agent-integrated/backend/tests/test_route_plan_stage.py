"""runner S7 planning 接线测试（P5 Task 3）。

- test_plan_stage_full_run：经 runner 全链（P4 的 full-run 约定：jobs.create_project +
  IngestRunner + mini_repo zip + fake_llm/no_audit 夹具）→ planning 落 done(...) + 路线 4 行。
- test_plan_failure_does_not_fail_import：plan_route 抛错 → _stage_planning 吞掉（MH-4）。
- test_plan_route_idempotent：runner 重入语义跑两遍 planning → 无重复行（MH-3）。

不改既有测试文件的断言面；P4 的 test_planning_stage_noop（stub 契约）按 P4 欠 P5 的
接口承诺同步更新为真实 planning 契约（见该文件内注记）。
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.db import session_scope
from app.ingest import jobs
from app.ingest.runner import IngestRunner
from app.ingest.runner import ZipSource
from app.models.tables import CodeProject, ExploreRoute, ExploreRouteLevel


async def _project_row(pid: str) -> CodeProject | None:
    async with session_scope() as s:
        return (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid)
        )).scalar_one_or_none()


async def _progress(pid: str) -> dict:
    row = await _project_row(pid)
    return dict(row.stage_progress or {})


async def _run_to_completion(runner: IngestRunner, project_id: str, source):
    task = runner.submit(project_id, source)
    await task
    return task


# ---------------------------------------------------------------------------
# MH-3：全链路 planning 真实执行
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_plan_stage_full_run(mem_db, mini_repo_zip_bytes, fake_llm, no_audit):
    """经 runner 全链 S1..S7 → status done、planning=done(...)、explore_route 4 行。

    fake_llm 的路由表没有路线规划标记 → complete_text 返回文件批摘要数组 →
    解析出的项无 level_index → validate 钳为空 → 模板兜底，故 planner='template'。
    """
    pid, _mid = await jobs.create_project("default", "mini-repo", "zip", "memory")
    runner = IngestRunner()
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))

    row = await _project_row(pid)
    assert row.status == "done"
    progress = await _progress(pid)
    assert progress["planning"].startswith("done("), f"planning 应真实完成: {progress.get('planning')}"

    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one()
        levels = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == route.route_id)
                .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()
    assert len(levels) == 4
    assert route.planner == "template"


# ---------------------------------------------------------------------------
# MH-4：plan 失败不炸导入
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_plan_failure_does_not_fail_import(mem_db, monkeypatch):
    """plan_route 抛 RuntimeError → _stage_planning 吞掉 → progress `failed:` 开头、
    project 状态不被置 failed。"""
    import app.ingest.route_planner as rp

    async def _boom(project_id, cancel_check=lambda: False):
        raise RuntimeError("llm gateway exploded")

    monkeypatch.setattr(rp, "plan_route", _boom)

    pid, _mid = await jobs.create_project("default", "mini-repo", "zip", "memory")
    runner = IngestRunner()
    await runner._stage_planning(pid)  # 不抛即吞掉成功

    row = await _project_row(pid)
    assert row.status != "failed"
    progress = await _progress(pid)
    assert progress["planning"].startswith("failed:")
    assert "RuntimeError" in progress["planning"]


# ---------------------------------------------------------------------------
# MH-3：runner 重入语义跑两遍 planning（幂等）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_plan_route_idempotent(mem_db, mini_repo_zip_bytes, fake_llm, no_audit):
    """经 runner 全链后手动重入 planning 两遍 → route 仍 1 行、level 仍 4 行。"""
    pid, _mid = await jobs.create_project("default", "mini-repo", "zip", "memory")
    runner = IngestRunner()
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))

    await runner._stage_planning(pid)
    await runner._stage_planning(pid)

    async with session_scope() as s:
        routes = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalars().all()
        assert len(routes) == 1
        levels = (await s.execute(
            select(func.count()).select_from(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == routes[0].route_id)
        )).scalar_one()
    assert int(levels) == 4
