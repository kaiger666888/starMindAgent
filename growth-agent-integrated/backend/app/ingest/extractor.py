"""extractor：S6 概念入图（SYN-03 + SYN-04 fallback_top 兜底 + PITFALLS R2/R8）。

流水线（逐形状复刻 learning/service._extract_concepts_from_material 三段式，不调用其本体）：
  报告+模块+文件摘要拼接文本 → jieba 候选（to_thread）→ pre_dedup 预去重 → 配额前置
  （建节点前强制 ingest_max_concepts）→ LLM 精判 ≤1 次逻辑调用（retry-once）→
  失败 fallback_top → normalizer.normalize(domain_tag=域 guard) → 双 origin 边
  （domain_graph=LLM 结构关系 / co_occurrence=同文件摘要共现）→ L0 extracted_concept_ids 回填。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

from app.ingest import jobs
from app.ingest import llm_gateway as gw
from app.ingest.synthesizer import project_domain_tag
from app.learning.keyword_candidates import Candidate, fallback_top, generate_candidates  # REUSED

log = logging.getLogger(__name__)

_CONCEPT_SYSTEM = (
    "你是知识图谱构建专家，当前为代码工程域做【核心概念】精判："
    "下面给你工程全景大纲和候选概念列表（统计算法抽取，带分数/频次证据）。"
    "请精选值得入图的核心概念：专业术语优先、泛词排除；"
    "并为输出的概念之间标注结构关系。"
    '输出 JSON 数组，不要代码块包裹：'
    '[{"name": "概念规范名", "aliases": ["别名"], "confidence": 0.9, '
    '"related": [{"name": "另一概念名", "relation": "uses|part_of|related"}]}]。'
    "related 可为空数组；只输出 JSON。"
)

_SEP_FOLD_RE = re.compile(r"[-_.\s]+")


def _dedup_key(name: str) -> str:
    """name.lower().strip() 去分隔符折叠（-_.空格）：'FastAPI'/'fastapi '/'fast-api' 同键。"""
    return _SEP_FOLD_RE.sub("", (name or "").lower().strip())


def pre_dedup(candidates: list[Candidate]) -> list[Candidate]:
    """候选预去重（PITFALLS R8.2：在 LLM 之前）。

    同键合并：频次相加、sections 并集、score 取 max、from_title 取或；
    输出按 (-score, name) 稳定排序。
    """
    merged: dict[str, Candidate] = {}
    order: list[str] = []
    for c in candidates or []:
        key = _dedup_key(c.name)
        if not key:
            continue
        cur = merged.get(key)
        if cur is None:
            merged[key] = Candidate(name=c.name.strip(), score=c.score,
                                    sections=list(c.sections), freq=c.freq,
                                    from_title=c.from_title)
            order.append(key)
        else:
            cur.freq += c.freq
            cur.score = max(cur.score, c.score)
            cur.from_title = cur.from_title or c.from_title
            for s in c.sections:
                if s not in cur.sections:
                    cur.sections.append(s)
    out = [merged[k] for k in order]
    out.sort(key=lambda c: (-c.score, c.name))
    return out


# ---------------------------------------------------------------------------
# DB 只读 helpers
# ---------------------------------------------------------------------------

async def _load_l0_qa_id(session_id: str) -> str | None:
    """项目 session 的 depth=0 qa_step（缺失 → None，仅记 log，不阻断）。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import QAStep

    async with session_scope() as s:
        row = (await s.execute(
            select(QAStep).where(QAStep.session_id == session_id, QAStep.depth == 0)
        )).scalars().first()
        return str(row.qa_id) if row is not None else None


async def _domain_nodes(tag: str) -> dict[str, dict]:
    """本域已有节点 {concept_id: {canonical_name, aliases}}（配额基数 + 边端点解析）。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ConceptNode

    async with session_scope() as s:
        rows = (await s.execute(
            select(ConceptNode).where(ConceptNode.domain_tag == tag)
        )).scalars().all()
        return {
            str(r.concept_id): {"canonical_name": r.canonical_name,
                                "aliases": list(r.aliases or [])}
            for r in rows
        }


async def _llm_refine(text: str, candidates: list[Candidate],
                      ledger, sem) -> list[dict] | None:
    """LLM 精判 ≤1 次逻辑调用（retry-once，call_llm ×≤2，记账照扣）。

    复刻 _llm_refine_concepts 的 prompt 结构：大纲（报告 ## 标题）+ 候选带证据行。
    失败/空 → None（调用方 fallback_top 兜底）。
    """
    heads = [m.group(0).strip() for m in re.finditer(r"^#{1,4}\s+.+$", text, flags=re.M)]
    outline = "\n".join(heads[:30])
    cand_lines = [f"- {c.name}｜分{c.score:.2f}｜频{c.freq}" for c in candidates[:50]]
    user = f"工程大纲：\n{outline}\n\n候选概念（按统计分排序）：\n" + "\n".join(cand_lines)
    for _attempt in range(2):
        raw = await gw.call_llm(ledger, _CONCEPT_SYSTEM, user, sem=sem, max_tokens=8000)
        if raw and raw.strip():
            items = gw.parse_json_array(raw)
            if items:
                return items
    return None


def _quota() -> int:
    """每工程概念配额（monkeypatch seam：frozen settings 的可测出口）。"""
    from app.config import settings
    return int(getattr(settings, "ingest_max_concepts", 40))


def _item_confidence(it: dict) -> float:
    try:
        conf = float(it.get("confidence", 0.7))
    except (TypeError, ValueError):
        conf = 0.7
    return min(1.0, max(0.0, conf))


def _resolve_id(name: str, batch_names: dict[str, str], batch_aliases: dict[str, str],
                domain_nodes: dict[str, dict]) -> str | None:
    """related 端点解析：本批 canonical/alias → 本域 canonical/alias → None（放弃该边）。"""
    key = name.strip()
    if not key:
        return None
    hit = batch_names.get(key) or batch_aliases.get(key.lower())
    if hit:
        return hit
    for cid, node in domain_nodes.items():
        if node["canonical_name"] == key or key in [str(a) for a in (node["aliases"] or [])]:
            return cid
    return None


async def _write_edges(session_id: str, related_pairs: list[tuple[str, str, str]],
                       co_pairs: set[tuple[str, str]]) -> tuple[int, int]:
    """边落库（全部 session_id=项目 session）：domain_graph + co_occurrence 双 origin。

    幂等：对同 session 已存在的 (source,target,relation,origin) 跳过（重入不重复建边）。
    """
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ConceptEdge

    edges_domain = 0
    edges_cooccur = 0
    if not related_pairs and not co_pairs:
        return 0, 0
    async with session_scope() as s:
        existing = (await s.execute(
            select(ConceptEdge.source_id, ConceptEdge.target_id,
                   ConceptEdge.relation_type, ConceptEdge.origin)
            .where(ConceptEdge.session_id == session_id)
        )).all()
        have = {(str(a), str(b), c, d) for a, b, c, d in existing}
        for src, tgt, rel_type in related_pairs:
            key = (str(src), str(tgt), rel_type or "related", "domain_graph")
            if key in have:
                continue
            s.add(ConceptEdge(session_id=session_id, source_id=src, target_id=tgt,
                              relation_type=rel_type or "related", origin="domain_graph"))
            have.add(key)
            edges_domain += 1
        for a, b in sorted(co_pairs):
            key = (str(a), str(b), "co_occurs", "co_occurrence")
            if key in have:
                continue
            s.add(ConceptEdge(session_id=session_id, source_id=a, target_id=b,
                              relation_type="co_occurs", origin="co_occurrence"))
            have.add(key)
            edges_cooccur += 1
    return edges_domain, edges_cooccur


async def _backfill_l0_concepts(qa_id: str | None, cids: list[str]) -> None:
    """L0 extracted_concept_ids 回填（照 _extract_concepts_from_material 的 sqlite/PG 双路）。"""
    if not qa_id or not cids:
        return
    from sqlalchemy import text

    from app.db import is_sqlite, session_scope

    ids_json = json.dumps(cids)
    async with session_scope() as s:
        if is_sqlite():
            # sqlite 无 json 类型：text() 直传字符串，列声明 JSON 读取时自动反序列化
            await s.execute(text(
                "UPDATE qa_step SET extracted_concept_ids = :ids WHERE qa_id = :qid"),
                {"ids": ids_json, "qid": qa_id})
        else:
            await s.execute(text(
                "UPDATE qa_step SET extracted_concept_ids = CAST(:ids AS jsonb) "
                "WHERE qa_id = CAST(:qid AS uuid)"),
                {"ids": ids_json, "qid": qa_id})


# ---------------------------------------------------------------------------
# S6 阶段入口
# ---------------------------------------------------------------------------

class _BudgetJudge:
    """预算感知灰区判定（SYN-04 全管线硬帽：judge 直呼 complete_text 也必须过账本）。

    normalization.LLMJudge 是 QA 链路既有组件（P4 不可改），它绕过 call_llm 直调
    后端 —— extract 阶段用本包装替身（超帽/账本耗尽 → MockLLMJudge，与 call_llm
    同语义），扣账口径与全管线一致 = complete_text 次数。
    """

    def __init__(self, ledger, inner=None):
        from app.concept.normalization import LLMJudge, MockLLMJudge

        self._ledger = ledger
        self._inner = inner if inner is not None else LLMJudge()
        self._mock = MockLLMJudge()

    async def judge(self, candidate_name, candidate_canonical, matched_alias, similarity):
        if not self._ledger.try_consume(1):
            return await self._mock.judge(candidate_name, candidate_canonical,
                                          matched_alias, similarity)
        return await self._inner.judge(candidate_name, candidate_canonical,
                                       matched_alias, similarity)


async def extract_stage(project_id: str, ctx: dict, *, cancel_check,
                        ledger, sem, progress_cb) -> dict:
    """S6 概念入图。永不抛 LLM 异常（fallback_top 兜底）；DB 异常仍向上抛。

    resume：stage_progress['extracting']=='done' → 直接返回（normalize 对同名同域幂等，
    重入至多多记一次 alias 命中，不会重复建节点）。
    """
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import LearningMaterial

    project = await jobs.get_project(project_id)
    if project is None:
        raise ValueError(f"code_project not found: {project_id}")

    progress = dict(project.stage_progress or {})
    if progress.get("extracting") == "done":
        return {"resumed": True, "concepts_created": 0, "concepts_dropped_quota": 0,
                "edges_domain": 0, "edges_cooccur": 0}

    tag = project_domain_tag(project.name)
    session_id = await _ensure_session(project_id)
    qa_id = await _load_l0_qa_id(session_id)
    if qa_id is None:
        log.warning("extract_stage: project session L0 qa_step missing, qa_id=None (audit/log only)")

    # —— 文本：报告 + 各模块 summary + top-8 文件 summary（sorted 拼接）——
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == project.material_id)
        )).scalar_one_or_none()
        report = (mat.content or "") if mat is not None else ""
    modules = await _module_rollups(project_id)
    file_rows = await jobs.load_file_rows_full(project_id)
    parts = [report]
    parts += [(m.get("summary") or "") for m in sorted(modules, key=lambda x: x["module_path"])]
    parts += [s for _p, s in sorted((f["rel_path"], f["summary"] or "") for f in file_rows)[:8]]
    text = "\n".join(p for p in parts if p.strip())

    # —— 候选（jieba CPU → to_thread）+ 预去重 ——
    candidates = await asyncio.to_thread(generate_candidates, text) if text.strip() else []
    candidates = pre_dedup(candidates)

    # —— 配额前置（建节点前强制）——
    quota = _quota()
    domain_nodes = await _domain_nodes(tag)
    n0 = len(domain_nodes)

    items: list[dict] | None = None
    if candidates and ledger.allowance(0) > 0:
        items = await _llm_refine(text, candidates, ledger, sem)
    if not items:
        items = fallback_top(candidates, n=min(8, max(0, quota - n0)))  # SYN-04 兜底

    # —— 逐项 normalize（域 guard 生效；配额用尽即停）——
    from app.concept.normalization import ConceptNormalizer, normalizer
    from app.schemas import ConceptItem

    # 预算感知 judge（QA 链路复用面不动：normalizer 单例不换，extract 用局部实例）
    stage_normalizer = ConceptNormalizer(embedder=normalizer.embedder,
                                         judge=_BudgetJudge(ledger))

    name_to_id: dict[str, str] = {}
    alias_to_id: dict[str, str] = {}
    resolved_items: list[tuple[dict, dict]] = []
    created = 0
    domain_ids = set(domain_nodes.keys())
    processed = 0
    for it in items:
        if cancel_check():
            break
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        if n0 + created >= quota:
            break  # 配额用尽即停：剩余记 dropped_quota
        try:
            ci = ConceptItem(name=name, aliases=[str(a) for a in (it.get("aliases") or [])],
                             confidence=_item_confidence(it))
            resolved = await stage_normalizer.normalize(ci, qa_id, session_id, domain_tag=tag)
        except Exception as e:  # noqa: BLE001 —— 单项失败不阻断（与 _extract_concepts_from_material 同语义）
            log.warning("normalize %s failed: %s", name, e)
            continue
        resolved_items.append((it, resolved))
        processed += 1
        cid = str(resolved.get("concept_id") or "")
        if cid:
            name_to_id.setdefault(name, cid)
            for a in (it.get("aliases") or []):
                alias_to_id.setdefault(str(a).strip().lower(), cid)
            if cid not in domain_ids:
                domain_ids.add(cid)
                created += 1
    dropped_quota = max(0, len([i for i in items if str(i.get("name") or "").strip()]) - processed)

    # —— 边：domain_graph（LLM related 结构关系）——
    related_pairs: list[tuple[str, str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for it, res in resolved_items:
        src = str(res.get("concept_id") or "")
        if not src:
            continue
        for rel in (it.get("related") or []):
            if not isinstance(rel, dict):
                continue
            rname = str(rel.get("name") or "").strip()
            rel_type = str(rel.get("relation") or "related").strip() or "related"
            tgt = _resolve_id(rname, name_to_id, alias_to_id, domain_nodes)
            if not tgt or tgt == src:
                continue
            key = (src, tgt, rel_type)
            if key not in seen_edges:
                seen_edges.add(key)
                related_pairs.append(key)
    # fallback 路径无 related → 不产 domain_graph 边（如实：该边本就是 LLM 结构关系）

    # —— 边：co_occurrence（同文件 summary 共同出现，n≤配额 O(n²) 有界）——
    file_texts = [(f["rel_path"], (f["summary"] or "")) for f in file_rows
                  if (f["summary"] or "").strip()]
    variants: list[tuple[str, list[str]]] = []
    for it, res in resolved_items:
        cid = str(res.get("concept_id") or "")
        vs = [str(it.get("name") or "")] + [str(a) for a in (it.get("aliases") or [])]
        vs = [v.strip().lower() for v in vs if v and v.strip()]
        if cid and vs:
            variants.append((cid, vs))
    co_pairs: set[tuple[str, str]] = set()
    for _rel, ftext in file_texts:
        low = ftext.lower()
        present = [cid for cid, vs in variants if any(v in low for v in vs)]
        for i in range(len(present)):
            for j in range(i + 1, len(present)):
                a, b = present[i], present[j]
                if a != b:
                    co_pairs.add((min(a, b), max(a, b)))

    edges_domain, edges_cooccur = await _write_edges(session_id, related_pairs, co_pairs)

    # —— L0 extracted_concept_ids 回填 ——
    cids = [str(res.get("concept_id")) for _it, res in resolved_items if res.get("concept_id")]
    await _backfill_l0_concepts(qa_id, cids)

    ctx["concept_count"] = n0 + created
    if progress_cb is not None:
        await progress_cb(concepts_created=created, concepts_dropped_quota=dropped_quota,
                          edges_domain=edges_domain, edges_cooccur=edges_cooccur,
                          llm_calls_used=ledger.used)
    return {
        "concepts_created": created,
        "concepts_dropped_quota": dropped_quota,
        "edges_domain": edges_domain,
        "edges_cooccur": edges_cooccur,
    }


async def _ensure_session(project_id: str) -> str:
    from app.ingest.synthesizer import ensure_project_session
    return await ensure_project_session(project_id)


async def _module_rollups(project_id: str) -> list[dict]:
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ProjectModule

    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectModule)
            .where(ProjectModule.project_id == project_id)
            .order_by(ProjectModule.module_path)
        )).scalars().all()
        return [{"module_path": r.module_path, "file_count": r.file_count,
                 "summary": r.summary, "mechanisms": list(r.mechanisms or [])}
                for r in rows]
