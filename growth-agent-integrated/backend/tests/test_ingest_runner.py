"""runner 测试：阶段机 / 零 LLM 炸弹 / sha1 续传 / 协作取消 / 孤儿回收（ING-02/03/05, OPS-03, MH-1..4/7）。

失败注入说明：计划写「monkeypatch chunker 在第 3 个文件抛异常 → failed」，但计划同时
锁定 ARCHITECTURE 失败表「单文件读/切异常 → skip 不中止」——两者互斥。实现以失败表为准
（文件级异常 skip + 记 skipped），resume 测试改为在 DB 进度层（update_progress）注入
stage 级失败（DB 错误 → failed，同样是失败表认定的 fatal 类别），见 SUMMARY 偏差记录。
"""
from __future__ import annotations

import asyncio
import io
import re
import time
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.db import session_scope
from app.ingest import jobs, runner as runner_mod
from app.ingest.jobs import resume_plan
from app.ingest.runner import IngestRunner, LocalSource, ZipSource
from app.ingest.walker import FileEntry
from app.models.tables import CodeProject, KnowledgeChunk, LearningMaterial, ProjectFile

EXPECTED_FILE_COUNT = 13  # mini_repo 过滤后 entry 数（见 walker 测试模块 docstring）


def _make_zip_from_dir(root: Path, override: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for p in sorted(root.rglob("*")):
            if p.is_file():
                rel = p.relative_to(root).as_posix()
                data = (override or {}).get(rel, p.read_bytes())
                z.writestr(rel, data)
    return buf.getvalue()


async def _project_row(project_id: str) -> CodeProject:
    row = await jobs.get_project(project_id)
    assert row is not None
    return row


async def _progress(project_id: str) -> dict:
    return dict((await _project_row(project_id)).stage_progress or {})


async def _chunk_rows(material_id: str):
    async with session_scope() as s:
        rows = (await s.execute(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.material_id == material_id)
            .order_by(KnowledgeChunk.chunk_index)
        )).scalars().all()
        return [
            {
                "id": r.id, "chunk_index": r.chunk_index, "source_path": r.source_path,
                "chunk_type": r.chunk_type, "symbol_name": r.symbol_name,
                "module_path": r.module_path, "language": r.language, "content": r.content,
            }
            for r in rows
        ]


async def _file_count(project_id: str) -> int:
    async with session_scope() as s:
        return int((await s.execute(
            select(func.count()).select_from(ProjectFile)
            .where(ProjectFile.project_id == project_id)
        )).scalar_one())


async def _run_to_completion(runner: IngestRunner, project_id: str, source):
    task = runner.submit(project_id, source)
    await task
    return task


# —— MH-1 / MH-4：全链路导入，LLM 炸弹计数 0 ——

async def test_full_ingest_zero_llm(mem_db, mini_repo_zip_bytes, monkeypatch):
    import app.inference.backend as infb

    bomb_calls = {"n": 0}

    def _bomb(*args, **kwargs):
        bomb_calls["n"] += 1
        raise AssertionError("LLM must not be called during ingest (zero-LLM contract)")

    monkeypatch.setattr(infb, "default_backend", _bomb)

    pid, mid = await jobs.create_project("default", "mini-repo", "zip", "memory")
    runner = IngestRunner()
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))

    row = await _project_row(pid)
    assert row.status == "done"
    assert await _file_count(pid) == EXPECTED_FILE_COUNT
    chunks = await _chunk_rows(mid)
    assert len(chunks) > 0

    progress = await _progress(pid)
    assert progress["walking"] == "done"
    assert progress["chunking"] == "done"
    # S3..S7 no-op 桩：如实标注 skipped_phase3/4（P2 不做 LLM 阶段，不是静默假装完成）
    assert progress["embedding"] == "skipped_phase3"
    for stage in ("summarizing", "synthesizing", "extracting", "planning"):
        assert progress[stage] == "skipped_phase4"

    # 元数据完整：code/doc 块 + source_path/language/module_path/symbol_name
    assert {c["chunk_type"] for c in chunks} == {"code", "doc"}
    symbols = {c["symbol_name"] for c in chunks}
    assert {"greet", "run_pipeline", "Engine"} <= symbols
    engine = next(c for c in chunks if c["source_path"] == "src/core/engine.py" and c["symbol_name"] == "run_pipeline")
    assert engine["module_path"] == "src/core" and engine["language"] == "python"
    # chunk_index 项目内全局递增无空洞
    idx = [c["chunk_index"] for c in chunks]
    assert idx == list(range(len(idx)))
    # 夹具密钥被 redact 后才入库（MH-5 内容级）
    leaked = [c for c in chunks if c["source_path"] == "src/core/leaked.py"]
    assert leaked and any("[REDACTED]" in c["content"] for c in leaked)
    assert all("sk-fake123456789012345678" not in c["content"] for c in chunks)

    assert bomb_calls["n"] == 0  # 运行时计数炸弹不动（MH-4）


async def test_no_llm_imports():
    """静态扫描（P4 收窄）：零 LLM 阶段 walker/chunker/redact/jobs 无推理模块引用字面量。

    llm_gateway 是 ingest 包唯一合法引用方（P4 Task 1 契约），不在扫描名单。
    """
    ingest_dir = Path(runner_mod.__file__).parent
    offenders = []
    for name in ("walker.py", "chunker.py", "redact.py", "jobs.py"):
        src = (ingest_dir / name).read_text(encoding="utf-8")
        if re.search(r"complete_text|default_backend", src):
            offenders.append(name)
    assert offenders == []


# —— MH-2：sha1 断点续传 ——

async def test_retry_resumes_by_sha1(mem_db, mini_repo_zip_bytes, monkeypatch):
    pid, mid = await jobs.create_project("default", "resume-test", "zip", "memory")
    runner = IngestRunner()

    # chunk_file 调用计数（验证旧文件不重复执行）
    seen_paths: list[str] = []
    orig_chunk = runner_mod.chunk_file

    def counting_chunk(rel_path, content, language, cfg):
        seen_paths.append(rel_path)
        return orig_chunk(rel_path, content, language, cfg)

    monkeypatch.setattr(runner_mod, "chunk_file", counting_chunk)

    # DB 进度层注入 stage 级失败：第 3 个文件的进度回写时炸（首次运行 only）
    state = {"run": 0, "calls": 0}
    orig_update = jobs.update_progress

    async def flaky_update(project_id, **kv):
        if state["run"] == 0:
            state["calls"] += 1
            if state["calls"] == 3:
                raise RuntimeError("db-boom-for-resume-test")
        return await orig_update(project_id, **kv)

    monkeypatch.setattr(runner_mod.jobs, "update_progress", flaky_update)

    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))
    row = await _project_row(pid)
    assert row.status == "failed"
    assert "chunking" in (row.error or "")  # ING-05：失败阶段 + 原因
    assert "db-boom-for-resume-test" in (row.error or "")

    before = await _chunk_rows(mid)
    assert len(before) > 0
    # boom 在第 3 个文件的进度回写时触发 —— 该文件的 chunk 已先行提交（文件级提交点在
    # update_progress 之前），故已处理 = 排序后的前 3 个文件
    assert seen_paths == sorted(seen_paths)[:3]

    # 重试：恢复 DB 层，续传
    state["run"] = 1
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))
    row = await _project_row(pid)
    assert row.status == "done"

    after = await _chunk_rows(mid)
    before_keys = {(c["id"]) for c in before}
    after_keys = {c["id"] for c in after}
    assert before_keys <= after_keys  # 旧 chunk 主键原样存在（不重复执行）
    pairs = [(c["source_path"], c["chunk_index"]) for c in after]
    assert len(pairs) == len(set(pairs))  # 无重复 (source_path, chunk_index)
    # chunk_file 只对未处理文件触发：3（首轮）+ 10（续传轮）= 13，且无路径重复调用
    assert len(seen_paths) == EXPECTED_FILE_COUNT
    assert len(set(seen_paths)) == EXPECTED_FILE_COUNT


async def test_file_chunk_error_skipped_not_failed(mem_db, mini_repo_zip_bytes, monkeypatch):
    """失败表语义：单文件切分异常 → skip + 记 skipped，不中止，最终 done。"""
    pid, mid = await jobs.create_project("default", "skip-test", "zip", "memory")

    orig_chunk = runner_mod.chunk_file

    def boom_for_engine(rel_path, content, language, cfg):
        if rel_path.endswith("engine.py"):
            raise ValueError("synthetic chunk failure")
        return orig_chunk(rel_path, content, language, cfg)

    monkeypatch.setattr(runner_mod, "chunk_file", boom_for_engine)
    runner = IngestRunner()
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))

    row = await _project_row(pid)
    assert row.status == "done"
    progress = await _progress(pid)
    skipped = {s["path"]: s["reason"] for s in progress.get("skipped", [])}
    assert "src/core/engine.py" in skipped and skipped["src/core/engine.py"].startswith("chunk_error")
    assert all(c["source_path"] != "src/core/engine.py" for c in await _chunk_rows(mid))


async def test_walking_sha1_change_rechunks_only_changed_file(mem_db, mini_repo_dir):
    """walking upsert：同 rel_path sha1 变 → 删旧 chunk + 重切；未变文件 chunk 原样。"""
    pid, mid = await jobs.create_project("default", "sha-change", "zip", "memory")
    zip_v1 = _make_zip_from_dir(mini_repo_dir)
    runner = IngestRunner()
    await _run_to_completion(runner, pid, ZipSource(data=zip_v1))
    v1 = await _chunk_rows(mid)
    notes_v1 = [c for c in v1 if c["source_path"] == "data/notes.txt"]
    others_v1 = {c["id"] for c in v1 if c["source_path"] != "data/notes.txt"}
    assert notes_v1 and others_v1

    zip_v2 = _make_zip_from_dir(mini_repo_dir, override={
        "data/notes.txt": "全新的笔记内容：版本二。\n第二行。\n".encode("utf-8"),
    })
    await _run_to_completion(runner, pid, ZipSource(data=zip_v2))
    v2 = await _chunk_rows(mid)

    assert {c["id"] for c in v2 if c["source_path"] != "data/notes.txt"} == others_v1  # 未变文件原样
    notes_v2 = [c for c in v2 if c["source_path"] == "data/notes.txt"]
    assert notes_v2 and all("版本二" in c["content"] for c in notes_v2)  # 已重切
    assert not any("普通文本笔记" in c["content"] for c in v2)  # 旧 chunk 已删
    pairs = [(c["source_path"], c["chunk_index"]) for c in v2]
    assert len(pairs) == len(set(pairs))


# —— MH-3：取消 ——

async def test_cancel_mid_chunking(mem_db, mini_repo_zip_bytes, monkeypatch):
    pid, mid = await jobs.create_project("default", "cancel-test", "zip", "memory")
    orig_chunk = runner_mod.chunk_file

    def slow_chunk(rel_path, content, language, cfg):
        time.sleep(0.12)  # 慢速切分（to_thread 线程内，不卡事件循环）
        return orig_chunk(rel_path, content, language, cfg)

    monkeypatch.setattr(runner_mod, "chunk_file", slow_chunk)

    runner = IngestRunner()
    task = runner.submit(pid, ZipSource(data=mini_repo_zip_bytes))
    # 等到至少一个文件处理完
    for _ in range(100):
        p = await _progress(pid)
        if p.get("files_done", 0) >= 1:
            break
        await asyncio.sleep(0.02)
    assert p.get("files_done", 0) >= 1

    assert await runner.cancel(pid) is True
    await task

    row = await _project_row(pid)
    assert row.status == "cancelled"
    p = await _progress(pid)
    assert p["files_done"] < p["files_total"]  # 取消生效（滞后 ≤1 文件量级）
    assert len(await _chunk_rows(mid)) > 0  # 已写行保留


async def test_cancel_then_retry(mem_db, mini_repo_zip_bytes, monkeypatch):
    pid, mid = await jobs.create_project("default", "cancel-retry", "zip", "memory")
    orig_chunk = runner_mod.chunk_file

    def slow_chunk(rel_path, content, language, cfg):
        time.sleep(0.12)
        return orig_chunk(rel_path, content, language, cfg)

    monkeypatch.setattr(runner_mod, "chunk_file", slow_chunk)
    runner = IngestRunner()
    task = runner.submit(pid, ZipSource(data=mini_repo_zip_bytes))
    for _ in range(100):
        p = await _progress(pid)
        if p.get("files_done", 0) >= 1:
            break
        await asyncio.sleep(0.02)
    await runner.cancel(pid)
    await task
    assert (await _project_row(pid)).status == "cancelled"

    # retry：恢复原始 chunker（monkeypatch 仍在——slow_chunk 也会走，但量小可接受）
    monkeypatch.setattr(runner_mod, "chunk_file", orig_chunk)
    await _run_to_completion(runner, pid, ZipSource(data=mini_repo_zip_bytes))
    row = await _project_row(pid)
    assert row.status == "done"

    chunks = await _chunk_rows(mid)
    pairs = [(c["source_path"], c["chunk_index"]) for c in chunks]
    assert len(pairs) == len(set(pairs))  # 续传不重做：无重复组合（MH-2）
    assert len(chunks) > 0


# —— 幂等与隔离 ——

async def test_double_import_idempotent(mem_db, mini_repo_zip_bytes):
    """同 zip 导入两次 → 两个独立 project，各自 chunk 数一致，无交叉污染。"""
    runner = IngestRunner()
    pid1, mid1 = await jobs.create_project("default", "dup-1", "zip", "memory")
    pid2, mid2 = await jobs.create_project("default", "dup-2", "zip", "memory")
    assert pid1 != pid2 and mid1 != mid2

    await _run_to_completion(runner, pid1, ZipSource(data=mini_repo_zip_bytes))
    await _run_to_completion(runner, pid2, ZipSource(data=mini_repo_zip_bytes))

    c1 = await _chunk_rows(mid1)
    c2 = await _chunk_rows(mid2)
    assert len(c1) == len(c2) > 0
    assert {c["id"] for c in c1}.isdisjoint({c["id"] for c in c2})
    assert {c["source_path"] for c in c1} == {c["source_path"] for c in c2}


# —— MH-7：孤儿回收 ——

async def test_sweep_orphans(mem_db):
    """非终态任务 → failed + error 含 interrupted；终态行不动。"""
    pid1, _ = await jobs.create_project("default", "orphan", "zip", "memory")
    pid2, _ = await jobs.create_project("default", "healthy", "zip", "memory")
    # 手工把 pid1 塞进非终态
    async with session_scope() as s:
        row = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid1)
        )).scalar_one()
        row.status = "chunking"
    await jobs.finish(pid2, stats={})

    n = await jobs.sweep_orphans()
    assert n == 1
    r1 = await _project_row(pid1)
    assert r1.status == "failed"
    assert "interrupted" in (r1.error or "")
    assert (await _project_row(pid2)).status == "done"


# —— 纯函数决策表 ——

def test_resume_plan_pure():
    """sha1 同跳 / 变更重处理 / 新文件处理。"""

    def entry(rel: str, sha: str) -> FileEntry:
        return FileEntry(rel_path=rel, module_path=".", language=None,
                         size_bytes=1, sha1=sha, content="", encoding="utf-8")

    entries = [entry("a.py", "A" * 40), entry("b.py", "B" * 40), entry("c.py", "C" * 40)]
    state = {"a.py": "A" * 40, "b.py": "X" * 40}  # a 未变（跳过）、b 变更、c 新文件
    todo, skipped = resume_plan(entries, state)
    assert [e.rel_path for e in todo] == ["b.py", "c.py"]
    assert skipped == 1
    # 空 resume_state → 全部处理
    todo, skipped = resume_plan(entries, {})
    assert len(todo) == 3 and skipped == 0
