"""summarizer：S4 文件/模块摘要（SYN-01 + SYN-04 采样降级与 docstring 兜底）。

分层（计划 Task 2）：
- 纯函数层（零 IO，to_thread 友好，单测直测）：FileRow 投影 / importance_score 确定性
  重要性分 / select_top_n 预算采样 / fallback_summary 三级兜底 / group_modules 顶层目录聚合 /
  fallback_module_summary。
- 异步阶段层：summarize_stage —— 预算内 map-reduce 批摘要（8 文件/次），LLM 失败逐文件
  兜底（批内失败不连坐别批），全部写回 project_file.summary + is_summarized=True
  （LLM 与兜底都置位 —— 降级产物即终态，resume 不重烧预算），再聚合 project_module。

确定性铁律：一切列表先 sorted 再消费（rel_path / (-score, rel_path) 稳定序），
同 zip 两次导入被 LLM 摘要的文件集合逐字节一致（SYN-04 采样确定性）。
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

from app.ingest import jobs
from app.ingest import llm_gateway as gw
from app.ingest.llm_gateway import (
    BATCH_FILES_PER_CALL,
    RESERVE_EXTRACT_CALLS,
    RESERVE_SYNTH_CALLS,
    BudgetLedger,
)

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 纯函数层
# ---------------------------------------------------------------------------

@dataclass
class FileRow:
    """从 jobs 装载的文件行投影（project_file 全列的进程内形状）。"""
    rel_path: str
    module_path: str = "."
    language: str | None = None
    size_bytes: int = 0
    sha1: str = ""
    chunk_count: int = 0
    summary: str | None = None
    is_summarized: bool = False


_MANIFESTS = {
    "package.json", "requirements.txt", "pyproject.toml",
    "go.mod", "Cargo.toml", "pom.xml",
}
_TEST_RE = re.compile(r"(^|/)test_|_test\.|/tests?/")
_IMPORT_LINE_RE = re.compile(r"^\s*(?:from|import|require\(|#include|using)\s")
_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DOCSTRING_RE = re.compile(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'')
_DEF_RE = re.compile(
    r"^\s*(?:async\s+def|def|class|function|func|fn|interface|type|const|export|public|private)\b"
)


def _basename(rel_path: str) -> str:
    return rel_path.rsplit("/", 1)[-1]


def _stem(rel_path: str) -> str:
    base = _basename(rel_path)
    return base.rsplit(".", 1)[0] if "." in base else base


def importance_score(rows: list[FileRow], contents: dict[str, str]) -> list[tuple[float, FileRow]]:
    """确定性重要性分（PITFALLS R1.2 轻量实现，无 PageRank 依赖）。

    score = doc_boost + depth_boost + size_boost + centrality_boost - test_penalty，
    排序 key = (-score, rel_path) —— 稳定可复现（同输入两次调用同序）。
    """
    # 预扫描：每文件收集 import 行 → 标识符倒排索引（O(F+I)）
    importers: dict[str, set[str]] = {}
    for r in rows:
        content = contents.get(r.rel_path) or ""
        terms: set[str] = set()
        for line in content.splitlines():
            if _IMPORT_LINE_RE.match(line):
                terms.update(_IDENT_RE.findall(line))
        for t in terms:
            importers.setdefault(t, set()).add(r.rel_path)

    scored: list[tuple[float, FileRow]] = []
    for r in rows:
        score = 0.0
        base = _basename(r.rel_path)
        # doc_boost
        if re.match(r"^README", base, re.IGNORECASE):
            score += 3.0
        if "docs/" in r.rel_path or base.lower().endswith((".md", ".rst")):
            score += 2.0
        if base in _MANIFESTS:
            score += 2.5
        # depth_boost：浅路径优先
        depth = len([seg for seg in r.rel_path.split("/") if seg])
        score += 2.0 / (1 + depth)
        # size_boost：'\n' 计数
        nl = (contents.get(r.rel_path) or "").count("\n")
        if 200 <= nl <= 800:
            score += 1.5
        elif nl < 30:
            score -= 0.5
        # centrality_boost：其他文件 import 行中本文件 stem 出现次数
        centrality = len(importers.get(_stem(r.rel_path), set()) - {r.rel_path})
        score += min(3.0, 0.5 * centrality)
        # test_penalty
        if _TEST_RE.search(r.rel_path):
            score -= 2.0
        scored.append((score, r))

    scored.sort(key=lambda t: (-t[0], t[1].rel_path))
    return scored


def select_top_n(ranked: list[tuple[float, FileRow]], limit: int) -> tuple[list[FileRow], list[FileRow]]:
    """预算采样切分：返回 (进 LLM 的, 走兜底的)。limit=0 → 全兜底。"""
    if limit <= 0:
        return [], [row for _s, row in ranked]
    top = [row for _s, row in ranked[:limit]]
    rest = [row for _s, row in ranked[limit:]]
    return top, rest


def fallback_summary(rel_path: str, content: str, language: str | None) -> str:
    """三级兜底（永不返回空串）：docstring 首行 → 前 3 个非空行 → 文件名行。"""
    if content:
        m = _DOCSTRING_RE.search(content)
        if m:
            doc = (m.group(1) or m.group(2) or "").strip()
            first = next((ln.strip() for ln in doc.splitlines() if ln.strip()), "")
            if first:
                return first[:240]
        lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
        if lines:
            return " ".join(lines[:3])[:240]
    return f"{rel_path} ({language or 'unknown'}) 源文件"


def group_modules(rows: list[FileRow]) -> dict[str, list[FileRow]]:
    """module = module_path 顶层段：'src/core/engine.py'→'src'，根文件→'.'。

    有界：模块数 = 顶层目录数。返回按 module_path sorted 的 dict（行内按 rel_path sorted）。
    """
    out: dict[str, list[FileRow]] = {}
    for r in sorted(rows, key=lambda r: r.rel_path):
        top = (r.module_path or ".").split("/")[0] or "."
        out.setdefault(top, []).append(r)
    return dict(sorted(out.items()))


def fallback_module_summary(module_path: str, rows: list[FileRow]) -> tuple[str, list]:
    """模块 LLM 兜底：非空 summary 保底，mechanisms 允许空数组。"""
    files = sorted(r.rel_path for r in rows)
    head = "、".join(files[:5])
    return f"模块 {module_path}：{len(rows)} 个文件，含 {head}", []


def _skeleton(content: str, *, max_lines: int = 40, max_chars: int = 1200) -> str:
    """文件骨架：docstring 前 3 行 + 首 40 行 + 签名行，≤1200 字（批摘要 user 输入）。"""
    if not content:
        return ""
    lines = content.splitlines()
    keep: list[str] = []
    m = _DOCSTRING_RE.search(content)
    if m:
        doc = (m.group(1) or m.group(2) or "").strip()
        for ln in doc.splitlines()[:3]:
            if ln.strip():
                keep.append(ln.strip())
    keep.extend(lines[:max_lines])
    for ln in lines:
        if _DEF_RE.match(ln) and ln not in keep:
            keep.append(ln)
    return "\n".join(keep)[:max_chars]


# ---------------------------------------------------------------------------
# 异步阶段层（runner Task 5 调用；测试直接调用不经 runner）
# ---------------------------------------------------------------------------

FILE_SUMMARY_SYSTEM = (
    "你是代码仓库分析器。下面给你一批源码文件的骨架（path/language/骨架文本）。"
    "请为每个文件输出一句中文职责摘要（不超过 60 字，说清这个文件做什么）。"
    '输出 JSON 数组，不要代码块包裹：[{"path": "与输入完全一致的文件路径", "summary": "一句中文职责"}]。'
    "只输出 JSON，不要输出其他内容。"
)
MODULE_SYSTEM = (
    "你是代码仓库分析器。下面给你一个模块内全部文件的路径与职责摘要。"
    "请总结该模块的职责，并归纳它实现的关键机制。"
    '输出 JSON 对象，不要代码块包裹：'
    '{"summary": "模块职责一句话", "mechanisms": [{"name": "机制名", "files": ["涉及文件路径"]}]}。'
    "mechanisms 可为空数组。只输出 JSON。"
)


async def _summarize_batch(batch: list[FileRow], contents: dict[str, str],
                           ledger: BudgetLedger, sem) -> dict[str, str]:
    """一批（≤8 文件）LLM 摘要。返回 {rel_path: summary}（解析失败/条目缺失的文件不在内）。"""
    parts: list[str] = []
    for idx, r in enumerate(batch, 1):
        skel = gw.strip_sentinels(_skeleton(contents.get(r.rel_path, "")))
        parts.append(f"文件{idx}：\npath: {r.rel_path}\nlanguage: {r.language or 'unknown'}\n{skel}")
    user = "\n\n".join(parts)
    raw = await gw.call_llm(ledger, FILE_SUMMARY_SYSTEM, user, sem=sem)
    items = gw.parse_json_array(raw) if raw else None
    out: dict[str, str] = {}
    if not items:
        return out
    by_path: dict[str, dict] = {}
    for it in items:
        if isinstance(it, dict) and it.get("path"):
            by_path[str(it["path"]).strip()] = it
    for r in batch:
        s = (by_path.get(r.rel_path) or {}).get("summary")
        if isinstance(s, str) and s.strip():
            out[r.rel_path] = gw.strip_sentinels(s.strip())[:500]
    return out


async def _write_back_summaries(project_id: str, summaries: dict[str, str]) -> None:
    """project_file.summary + is_summarized=True（LLM 与兜底都置位：降级产物即终态）。"""
    if not summaries:
        return
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ProjectFile

    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectFile).where(ProjectFile.project_id == project_id)
        )).scalars().all()
        for r in rows:
            if r.rel_path in summaries:
                r.summary = summaries[r.rel_path]
                r.is_summarized = True


async def _module_llm(module_path: str, mrows: list[FileRow],
                      ledger: BudgetLedger, sem) -> tuple[str, list] | None:
    """单模块 LLM 聚合（1 次调用）。失败/超帽/解析不出 summary → None（调用方兜底）。"""
    lines = [
        f"- {r.rel_path}：{(r.summary or '').strip()}"
        for r in sorted(mrows, key=lambda r: r.rel_path)
    ]
    user = f"模块：{module_path}\n文件清单：\n" + "\n".join(lines)
    raw = await gw.call_llm(ledger, MODULE_SYSTEM, user, sem=sem)
    obj = gw.parse_json_object(raw) if raw else None
    if not obj:
        return None
    summary = str(obj.get("summary") or "").strip()
    if not summary:
        return None
    mechanisms: list[dict] = []
    for m in obj.get("mechanisms") or []:
        if isinstance(m, dict) and m.get("name"):
            mechanisms.append({
                "name": str(m["name"])[:120],
                "files": [str(f) for f in (m.get("files") or [])][:20],
            })
    return gw.strip_sentinels(summary)[:500], mechanisms


async def _upsert_module(project_id: str, module_path: str, file_count: int,
                         summary: str, mechanisms: list) -> None:
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ProjectModule

    async with session_scope() as s:
        row = (await s.execute(
            select(ProjectModule).where(
                ProjectModule.project_id == project_id,
                ProjectModule.module_path == module_path,
            )
        )).scalar_one_or_none()
        if row is None:
            s.add(ProjectModule(
                project_id=project_id, module_path=module_path,
                file_count=file_count, summary=summary, mechanisms=list(mechanisms),
            ))
        else:
            row.file_count = file_count
            row.summary = summary
            row.mechanisms = list(mechanisms)


async def summarize_stage(project_id: str, ctx: dict, *, cancel_check,
                          ledger: BudgetLedger, sem, progress_cb) -> dict:
    """S4 文件/模块摘要。永不抛（LLM 全兜底）；DB 异常仍向上抛（runner 外层 set_failed）。

    resume 语义：is_summarized=True 的行零成本跳过（判定先于预算扣账，不重烧预算）。
    """
    from app.config import settings

    rows = [FileRow(**d) for d in await jobs.load_file_rows_full(project_id)]
    pending = [r for r in rows if not r.is_summarized]
    summarized_files = 0
    fallback_files = 0

    if pending:
        project = await jobs.get_project(project_id)
        material_id = project.material_id if project else ""
        entries = {getattr(e, "rel_path", None): e for e in (ctx.get("entries") or [])}
        contents: dict[str, str] = {}
        for r in pending:
            entry = entries.get(r.rel_path)
            content = getattr(entry, "content", None) if entry is not None else None
            if not content:
                # 防御兜底：entry 缺失（如跨进程 resume）→ 取该文件首条 knowledge_chunk
                chunks = await jobs.load_file_head_chunks(material_id, r.rel_path)
                content = "\n".join(chunks)
            contents[r.rel_path] = content or ""

        ranked = await asyncio.to_thread(importance_score, pending, contents)
        allowance = ledger.allowance(RESERVE_SYNTH_CALLS + RESERVE_EXTRACT_CALLS)
        max_files = min(
            int(getattr(settings, "ingest_llm_max_files", 80)),
            allowance * BATCH_FILES_PER_CALL,   # 批数 ≤ allowance：批大小 8
        )
        top, rest = select_top_n(ranked, max_files)

        top_rows = list(top)
        for i in range(0, len(top_rows), BATCH_FILES_PER_CALL):
            if cancel_check():
                break  # 取消：已写批保留（与 sha1 续传语义一致），剩余行未摘要
            batch = sorted(top_rows[i:i + BATCH_FILES_PER_CALL], key=lambda r: r.rel_path)
            got = await _summarize_batch(batch, contents, ledger, sem)
            summaries: dict[str, str] = {}
            n_llm = 0
            for r in batch:
                s = got.get(r.rel_path)
                if s:
                    summaries[r.rel_path] = s
                    n_llm += 1
                else:
                    # 批内失败/条目缺失：逐文件兜底，不连坐别批
                    summaries[r.rel_path] = fallback_summary(
                        r.rel_path, contents.get(r.rel_path, ""), r.language)
            summarized_files += n_llm
            fallback_files += len(batch) - n_llm
            await _write_back_summaries(project_id, summaries)
            if progress_cb is not None:
                await progress_cb(summarized_files=len(batch), llm_calls_used=ledger.used)

        if not cancel_check():
            rest_summaries = {
                r.rel_path: fallback_summary(r.rel_path, contents.get(r.rel_path, ""), r.language)
                for r in rest
            }
            fallback_files += len(rest_summaries)
            await _write_back_summaries(project_id, rest_summaries)
            if progress_cb is not None and rest_summaries:
                await progress_cb(summarized_files=0, llm_calls_used=ledger.used)

    # —— 模块聚合（全部行重载：含本轮新写 summary）——
    fresh = [FileRow(**d) for d in await jobs.load_file_rows_full(project_id)]
    ctx["summary_files"] = sum(1 for r in fresh if r.is_summarized)
    modules = group_modules(fresh)
    modules_rolled = 0
    module_llm_used = 0
    for module_path, mrows in modules.items():
        if cancel_check():
            break
        existing = await _load_module(project_id, module_path)
        if existing is not None and (existing["summary"] or "").strip():
            # 已有非空 summary：仅校正 file_count（resume 幂等）
            await _upsert_module(project_id, module_path, len(mrows),
                                 existing["summary"], existing["mechanisms"] or [])
            modules_rolled += 1
            continue
        outcome = None
        if ledger.allowance(0) > 0:
            outcome = await _module_llm(module_path, mrows, ledger, sem)
            if outcome is not None:
                module_llm_used += 1
        if outcome is None:
            outcome = fallback_module_summary(module_path, mrows)
        await _upsert_module(project_id, module_path, len(mrows), outcome[0], outcome[1])
        modules_rolled += 1

    return {
        "summarized_files": summarized_files,
        "fallback_files": fallback_files,
        "modules_rolled": modules_rolled,
        "module_llm_used": module_llm_used,
    }


async def _load_module(project_id: str, module_path: str) -> dict | None:
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ProjectModule

    async with session_scope() as s:
        row = (await s.execute(
            select(ProjectModule).where(
                ProjectModule.project_id == project_id,
                ProjectModule.module_path == module_path,
            )
        )).scalar_one_or_none()
        if row is None:
            return None
        return {"summary": row.summary, "mechanisms": list(row.mechanisms or [])}
