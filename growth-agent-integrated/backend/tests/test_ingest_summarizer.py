"""summarizer 测试（Task 2，全 hermetic）：重要性分决策表 / 采样边界 / 三级兜底 /
模块聚合形状 / LLM 批摘要与逐文件兜底 / 预算耗尽 / resume。

直接调 summarize_stage 或其内部纯函数，不经 runner（mem_db + fake_llm 夹具）。
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app.db import session_scope
from app.ingest import jobs, summarizer
from app.ingest.llm_gateway import BudgetLedger
from app.ingest.summarizer import (
    FileRow,
    fallback_module_summary,
    fallback_summary,
    group_modules,
    importance_score,
    select_top_n,
)
from app.ingest.walker import FileEntry
from app.models.tables import KnowledgeChunk, ProjectFile, ProjectModule

FAKE_PREFIX = "fake 摘要"


# —— 夹具辅助 ——

def _entry(rel: str, content: str, module: str = "src",
           lang: str | None = "python") -> FileEntry:
    return FileEntry(rel_path=rel, module_path=module, language=lang,
                     size_bytes=len(content.encode("utf-8")), sha1="a" * 40,
                     content=content, encoding="utf-8")


async def _seed_project(mem_db, files: list[FileEntry], *,
                        summarized: dict[str, str] | None = None):
    """建 project + project_file 行（可选预置 summary/is_summarized）。返回 (pid, mid)。"""
    pid, mid = await jobs.create_project("default", "sum-test", "zip", "memory")
    async with session_scope() as s:
        for e in files:
            pre = (summarized or {}).get(e.rel_path)
            s.add(ProjectFile(
                project_id=pid, rel_path=e.rel_path, module_path=e.module_path,
                language=e.language, size_bytes=e.size_bytes, sha1=e.sha1,
                chunk_count=1,
                summary=pre, is_summarized=pre is not None,
            ))
        await s.flush()
    return pid, mid


class _Progress:
    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, **kv):
        self.calls.append(kv)


async def _run_stage(pid, ctx, *, ledger=None, cancel=None):
    cb = _Progress()
    out = await summarizer.summarize_stage(
        pid, ctx, cancel_check=cancel or (lambda: False),
        ledger=ledger or BudgetLedger(total=50),
        sem=asyncio.Semaphore(2), progress_cb=cb)
    return out, cb


async def _file_summaries(pid) -> dict[str, str | None]:
    async with session_scope() as s:
        rows = (await s.execute(
            __import__("sqlalchemy").select(ProjectFile)
            .where(ProjectFile.project_id == pid).order_by(ProjectFile.rel_path)
        )).scalars().all()
        return {r.rel_path: r.summary for r in rows}


async def _file_flags(pid) -> dict[str, bool]:
    from sqlalchemy import select

    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectFile).where(ProjectFile.project_id == pid)
        )).scalars().all()
        return {r.rel_path: bool(r.is_summarized) for r in rows}


# —— importance_score 决策表 ——

def _rows(*rels: str) -> list[FileRow]:
    return [FileRow(rel_path=r, module_path=r.split("/")[0] or ".") for r in rels]


def test_importance_score_decision_order():
    contents = {
        "README.md": "\n".join(f"readme line {i}" for i in range(12)),
        "package.json": "\n".join(f'{{"dep{i}": "^1.0"}}' for i in range(10)),
        "src/app.ts": "\n".join(f"const x{i} = {i};" for i in range(50)),
        "src/a/b/c/deep.py": "\n".join(f"v{i} = {i}" for i in range(50)),
        "tests/test_small.py": "\n".join(f"def t{i}(): pass" for i in range(10)),
    }
    rows = _rows(*contents.keys())
    ranked = importance_score(rows, contents)
    order = [r.rel_path for _s, r in ranked]
    assert order[0] == "README.md", "README 必须第一（doc_boost 3.0+.md 2.0）"
    assert order[1] == "package.json", "清单文件第二"
    assert order.index("src/app.ts") < order.index("src/a/b/c/deep.py"), "浅层优先于深层"
    assert order[-1] == "tests/test_small.py", "test 文件垫底（penalty -2.0）"
    # 两次调用同序（确定性）
    ranked2 = importance_score(rows, contents)
    assert [r.rel_path for _s, r in ranked2] == order


def test_importance_score_centrality_boost():
    # engine.py 被 app.ts import（from engine import X / import engine）→ centrality 加分
    contents = {
        "src/core/engine.py": "\n".join(f"v{i} = {i}" for i in range(50)),
        "src/other.py": "from engine import X\n" + "\n".join(f"v{i} = {i}" for i in range(50)),
        "src/lonely.py": "\n".join(f"v{i} = {i}" for i in range(50)),
    }
    rows = _rows(*contents.keys())
    ranked = dict((r.rel_path, s) for s, r in importance_score(rows, contents))
    assert ranked["src/core/engine.py"] > ranked["src/lonely.py"], "被 import 的文件 centrality 加分"
    assert ranked["src/core/engine.py"] - ranked["src/lonely.py"] <= 3.0, "centrality 封顶 +3"


# —— select_top_n 边界 ——

def test_select_top_n_bounds():
    # ranked 形如 importance_score 输出：分数降序在前（f0 分最高）
    ranked = [(float(5 - i), FileRow(rel_path=f"f{i}.py")) for i in range(5)]
    top, rest = select_top_n(ranked, 0)
    assert top == [] and len(rest) == 5
    top, rest = select_top_n(ranked, 2)
    assert [r.rel_path for r in top] == ["f0.py", "f1.py"]
    assert [r.rel_path for r in rest] == ["f2.py", "f3.py", "f4.py"]
    top, rest = select_top_n(ranked, 99)
    assert len(top) == 5 and rest == []


# —— fallback_summary 三级 ——

def test_fallback_summary_three_tiers():
    # 1) docstring 首行
    s = fallback_summary("src/core/engine.py",
                         '"""mini_repo 核心引擎（夹具）。\n\n第二段。"""\n\ndef greet(): ...',
                         "python")
    assert s == "mini_repo 核心引擎（夹具）。"
    # 2) 无 docstring → 前 3 个非空行
    s2 = fallback_summary("src/plain.py", "第一行\n\n第二行\n\n第三行\n第四行", "python")
    assert s2 == "第一行 第二行 第三行"
    # 3) 空内容 → 文件名行
    s3 = fallback_summary("data/empty.txt", "", None)
    assert s3 == "data/empty.txt (unknown) 源文件"
    for x in (s, s2, s3):
        assert x.strip(), "三级兜底永不返回空串"


def test_fallback_summary_cap_240():
    long_line = "字" * 500
    s = fallback_summary("a.py", long_line, "python")
    assert 0 < len(s) <= 240


# —— group_modules mini_repo 形状 ——

def test_group_modules_mini_repo_shape():
    rels = [
        "README.md", "package.json", "requirements.txt",
        "src/app.ts", "src/core/engine.py", "src/core/leaked.py",
        "src/core/legacy_gbk.py", "src/core/crlf_style.py", "src/util/helpers.js",
        "docs/guide.md", "data/notes.txt",
    ]
    rows = [FileRow(rel_path=r, module_path=("." if "/" not in r else r.rsplit("/", 1)[0]))
            for r in rels]
    groups = group_modules(rows)
    assert set(groups.keys()) == {".", "src", "docs", "data"}
    assert [r.rel_path for r in groups["."]] == sorted(
        ["README.md", "package.json", "requirements.txt"])
    assert len(groups["src"]) == 6
    assert all("assets/logo.bin" not in r.rel_path for r in rows), "二进制文件不在行内"


def test_fallback_module_summary_shape():
    rows = [FileRow(rel_path="src/b.py"), FileRow(rel_path="src/a.py"),
            FileRow(rel_path="src/c.py")]
    summary, mechanisms = fallback_module_summary("src", rows)
    assert summary == "模块 src：3 个文件，含 src/a.py、src/b.py、src/c.py"
    assert mechanisms == []


# —— LLM 批摘要路径 ——

def _mk_files(n: int = 3, lines: int = 40) -> list[FileEntry]:
    return [
        _entry(f"src/f{i}.py", "\n".join(f"def fn{i}_{j}(): pass" for j in range(lines)))
        for i in range(n)
    ]


async def test_llm_batch_summary_path(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    out, cb = await _run_stage(pid, {"entries": files})

    summaries = await _file_summaries(pid)
    for e in files:
        assert summaries[e.rel_path] == f"{FAKE_PREFIX} {e.rel_path}"
    flags = await _file_flags(pid)
    assert all(flags.values()), "is_summarized 全部置位"
    assert out["summarized_files"] == 3 and out["fallback_files"] == 0
    assert cb.calls, "progress_cb 有回调"
    assert any(c.get("summarized_files") for c in cb.calls)
    assert fake_llm.calls >= 1


async def test_batch_partial_missing_single_file_fallback(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    # 罐头返回丢掉第一条（sorted 后首个 rel_path = src/f0.py）
    orig_complete = fake_llm.complete_text

    async def drop_first(system, user, **kw):
        raw = await orig_complete(system, user, **kw)
        items = json.loads(raw)
        items.pop(0)
        return json.dumps(items, ensure_ascii=False)

    fake_llm.complete_text = drop_first
    out, _cb = await _run_stage(pid, {"entries": files})

    summaries = await _file_summaries(pid)
    assert summaries["src/f0.py"] != f"{FAKE_PREFIX} src/f0.py", "缺失条目走兜底"
    assert summaries["src/f0.py"].strip(), "兜底非空"
    assert summaries["src/f1.py"] == f"{FAKE_PREFIX} src/f1.py", "批内其他文件不连坐"
    assert summaries["src/f2.py"] == f"{FAKE_PREFIX} src/f2.py"
    assert out["fallback_files"] == 1 and out["summarized_files"] == 2


async def test_llm_all_bomb_all_fallback_nonempty(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    fake_llm.fail_next = 99
    out, _cb = await _run_stage(pid, {"entries": files})

    summaries = await _file_summaries(pid)
    assert all((s or "").strip() for s in summaries.values()), "全兜底且非空"
    assert all(s != f"{FAKE_PREFIX} {p}" for p, s in summaries.items())
    assert fake_llm.calls > 0, "炸弹被真实尝试（兜底吞掉）"
    assert out["fallback_files"] == 3
    flags = await _file_flags(pid)
    assert all(flags.values()), "降级产物即终态"


async def test_budget_exhausted_zero_llm_calls(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    out, _cb = await _run_stage(pid, {"entries": files}, ledger=BudgetLedger(total=0))

    assert fake_llm.calls == 0, "预算耗尽：零 LLM 调用"
    summaries = await _file_summaries(pid)
    assert all((s or "").strip() for s in summaries.values()), "全部兜底非空"
    assert out["summarized_files"] == 0 and out["fallback_files"] == 3


async def test_entry_missing_head_chunks_fallback_source(mem_db, fake_llm):
    """ctx entries 缺失 → 从 knowledge_chunk 首条取内容（防御兜底）。"""
    files = _mk_files(2)
    pid, mid = await _seed_project(mem_db, files)
    async with session_scope() as s:
        s.add(KnowledgeChunk(material_id=mid, chunk_index=0,
                             content="chunk 兜底内容：docstring 职责说明",
                             source_path="src/f0.py", chunk_type="doc"))
    out, _cb = await _run_stage(pid, {"entries": []}, ledger=BudgetLedger(total=0))
    summaries = await _file_summaries(pid)
    assert summaries["src/f0.py"] == "chunk 兜底内容：docstring 职责说明"
    assert summaries["src/f1.py"].strip()


# —— 模块聚合 ——

async def test_module_aggregation_llm_path(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    out, _cb = await _run_stage(pid, {"entries": files})

    from sqlalchemy import select

    async with session_scope() as s:
        rows = (await s.execute(select(ProjectModule)
                                .where(ProjectModule.project_id == pid))).scalars().all()
    assert len(rows) == 1
    m = rows[0]
    assert m.module_path == "src"
    assert m.file_count == 3
    assert m.summary == "fake 模块职责一句话"
    assert m.mechanisms == [{"name": "fake 机制", "files": ["src/core/engine.py"]}]
    assert out["modules_rolled"] == 1 and out["module_llm_used"] == 1


async def test_module_aggregation_bomb_fallback_nonempty(mem_db, fake_llm):
    files = _mk_files(3)
    pid, _mid = await _seed_project(mem_db, files)
    fake_llm.fail_next = 99
    out, _cb = await _run_stage(pid, {"entries": files})

    from sqlalchemy import select

    async with session_scope() as s:
        rows = (await s.execute(select(ProjectModule)
                                .where(ProjectModule.project_id == pid))).scalars().all()
    assert len(rows) == 1
    assert rows[0].summary.startswith("模块 src：3 个文件，含 "), "fallback 模块 summary"
    assert rows[0].mechanisms == []
    assert rows[0].summary.strip()
    assert out["module_llm_used"] == 0


async def test_module_resume_skips_nonempty_summary(mem_db, fake_llm):
    files = _mk_files(2)
    pid, _mid = await _seed_project(mem_db, files)
    # 第一轮：正常跑（建立模块行）
    await _run_stage(pid, {"entries": files})
    calls_after_round1 = fake_llm.calls
    # 第二轮：resume（文件全 is_summarized、模块 summary 非空）→ 零 LLM 消耗
    out, _cb = await _run_stage(pid, {"entries": []}, ledger=BudgetLedger(total=0))
    assert fake_llm.calls == calls_after_round1, "resume 不重烧预算"
    assert out["modules_rolled"] == 1


# —— resume：is_summarized 判定先于预算扣账 ——

async def test_resume_summarized_rows_skip_llm(mem_db, fake_llm):
    files = _mk_files(2)
    pid, _mid = await _seed_project(
        mem_db, files, summarized={"src/f0.py": "预置摘要（上轮成果）"})
    out, _cb = await _run_stage(pid, {"entries": files}, ledger=BudgetLedger(total=0))

    assert fake_llm.calls == 0, "已摘要行零成本跳过（判定先于扣账）"
    summaries = await _file_summaries(pid)
    assert summaries["src/f0.py"] == "预置摘要（上轮成果）", "预置 summary 不被覆盖"
    assert summaries["src/f1.py"].strip(), "未摘要行兜底补齐"
    assert out["summarized_files"] == 0
