"""route_cards：路线记忆卡片生成（P6 Task 2，RTE-05 / LEARNING-SCIENCE R7/R10）。

- 配额（R7 硬规范）：CARD_QUOTAS 全路线总量构造性钳在 12–17；
- 卡型：L1 locate / L2 module / L3 why+trace（trace ≤2）/ L4 tradeoff+what_if 交替；
- 锚定与去重：卡锚 = 已启动引导题 qa_id（index 序）× 目标概念 UUID；沿用
  memory_card 唯一索引 (user_id, qa_id, concept_id) 天然幂等；无概念卡用零 UUID
  哨兵（语义同 app.memory.cards._NO_CONCEPT_ID，为避免触碰并行工作文件而本地重声明）；
- 证据（R7）：knowledge_chunk(source_path, symbol_name 非空) 聚 path#symbol ≤30 +
  project_file.rel_path 兜底；LLM 从候选中选 evidence_pointer，未给/不在池 → 首个候选；
- LLM 全灭 → 兜底卡（卡面=引导问句截断、卡背=原答案切段 + 证据行）；
- 零编辑、零 import 既有卡片模块（并行工作领地）——插入函数与哨兵均为本模块自有。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re

from fastapi import HTTPException
from sqlalchemy import select

from app.db import session_scope
from app.learning.route_mastery import CHECKPOINT_SLOTS
from app.learning.route_service import (
    _FADING_SKELETON_SUFFIX, _is_uuid, derive_level_status,
)
from app.models.tables import (
    CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel, KnowledgeChunk,
    MemoryCard, ProjectFile, QAStep,
)

log = logging.getLogger(__name__)

# R7 配额（min, max）按级：2+3+4+3=12 下限、2+4+6+5=17 上限
CARD_QUOTAS = {1: (2, 2), 2: (3, 4), 3: (4, 6), 4: (3, 5)}

# 无概念卡哨兵（读侧归一化键）：与 app.memory.cards._NO_CONCEPT_ID 同款语义（并行工作
# 领地，本地重声明避免 import）。P6 E2E 修正（Rule 1）：写侧不再把 None 映射成哨兵
# —— memory_card.concept_id 带 FK → concept_node，哨兵行不存在库中，FK 开启的库
# （PG 实证 / sqlite PRAGMA foreign_keys=ON）必然 IntegrityError → rollback 丢卡；
# 写侧直插 NULL，无概念卡幂等由 generate_route_cards 的 null_done 读侧去重承担。
_NO_CONCEPT_ID = "00000000-0000-0000-0000-000000000000"

_EVIDENCE_CAP = 30      # 证据候选帽（R3 硬规范同族）
_RETRY_BACKOFF_S = 2.0  # LLM 重试退避（测试 monkeypatch 为 0 提速；生产值 2s）


def _strip_fading_suffix(text: str) -> str:
    """剥离 fading 骨架后缀（建卡素材去后缀，ORCH-4 语义）。"""
    if text and text.endswith(_FADING_SKELETON_SUFFIX):
        return text[: -len(_FADING_SKELETON_SUFFIX)]
    return text


def _card_type_for(level: int, i: int) -> str:
    """卡型映射（R7）：L1 locate / L2 module / L3 why+trace(全层 trace ≤2) / L4 交替。

    L3：i<2 → why；i≥2 → trace 直至全层 2 张帽（i=2,3），帽满回退 why。
    """
    if level == 1:
        return "locate"
    if level == 2:
        return "module"
    if level == 3:
        if i < 2:
            return "why"
        return "trace" if i < 4 else "why"   # trace ≤2 张（R7）
    return "tradeoff" if i % 2 == 0 else "what_if"


# ---------------------------------------------------------------------------
# 证据候选（确定性构造，R7）
# ---------------------------------------------------------------------------

async def _evidence_candidates(s, material_id: str, project_id: str) -> list[str]:
    """证据候选池：knowledge_chunk path#symbol 去重 ≤30 + project_file 裸路径补位。

    首个元素即兜底指针（LLM 未选/不可用时落它）。
    """
    out: list[str] = []
    seen: set[str] = set()
    rows = (await s.execute(
        select(KnowledgeChunk.source_path, KnowledgeChunk.symbol_name)
        .where(KnowledgeChunk.material_id == material_id,
               KnowledgeChunk.symbol_name.is_not(None),
               KnowledgeChunk.source_path.is_not(None))
    )).all()
    for r in rows:
        ptr = f"{str(r.source_path)}#{str(r.symbol_name)}"
        if ptr not in seen:
            seen.add(ptr)
            out.append(ptr)
        if len(out) >= _EVIDENCE_CAP:
            return out
    if len(out) < _EVIDENCE_CAP:
        frows = (await s.execute(
            select(ProjectFile.rel_path)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.chunk_count.desc())
            .limit(10)
        )).all()
        for r in frows:
            p = str(r.rel_path)
            if p and p not in seen:
                seen.add(p)
                out.append(p)
            if len(out) >= _EVIDENCE_CAP:
                break
    return out


# ---------------------------------------------------------------------------
# LLM 卡生成（自有 seam：default_backend().complete_text，罐头后端可 hermetic 测试）
# ---------------------------------------------------------------------------

_ROUTE_CARD_SYSTEM = """你是记忆卡片制作助手。根据给定的问答素材制作一张命题式记忆卡片。
要求：
1. 卡面 question 是测试性问题：问题先行、不含答案线索（不泄露答案）。
2. 卡背 answer 是命题式要点 3-6 条，每条一行；末行固定格式「证据：<path#symbol>」。
3. evidence_pointer：从给定的证据候选列表中原样选一个最相关的（格式 path#symbol）。
只输出一个 JSON 对象：{"question": "...", "answer": "...", "evidence_pointer": "path#symbol"}"""


def _parse_route_card_json(raw: str, evidence_pool: list[str]) -> dict | None:
    """从 LLM 输出抠 {question, answer, evidence_pointer}；evidence_pointer 不在池 → 首候选。"""
    m = re.search(r"\{[\s\S]*\}", raw or "")
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    q = (obj.get("question") or "").strip()
    a = (obj.get("answer") or "").strip()
    if not q or not a:
        return None
    ptr = (obj.get("evidence_pointer") or "").strip()
    if not ptr or (evidence_pool and ptr not in evidence_pool):
        ptr = evidence_pool[0] if evidence_pool else None
    return {"question": q[:500], "answer": a[:2000], "evidence_pointer": ptr}


def _fallback_route_card(question: str, answer: str,
                         evidence_pool: list[str]) -> dict:
    """LLM 全灭兜底（R7）：卡面=引导问句截断 80、卡背=原答案切段 ≤6 条 + 证据行、证据=首候选。"""
    ptr = evidence_pool[0] if evidence_pool else None
    a = (answer or "").strip()
    parts = [p.strip() for p in re.split(r"[。；;]", a) if len(p.strip()) >= 4][:6]
    if not parts:
        parts = [a[:200]] if a else ["（原文无回答）"]
    front = (question or "").strip()[:80] or "（无引导问句）"
    answer_text = "\n".join(parts)
    if ptr:
        answer_text += f"\n证据：{ptr}"
    return {"question": front, "answer": answer_text[:2000], "evidence_pointer": ptr}


async def _make_route_card(question: str, answer: str, concept_name: str,
                           evidence_pool: list[str]) -> tuple[dict, str]:
    """调 LLM 生成一张路线卡（question-first + path#symbol 证据指针）。

    返回 (card_dict, model_name)。重试 ≤1 次 + 2s 退避；解析失败或全灭 → 兜底卡。
    """
    from app.inference.backend import default_backend  # 惰性：monkeypatch 可见

    backend = default_backend()
    model_name = getattr(backend, "model", None) or "stub"

    cand = "\n".join(f"- {c}" for c in evidence_pool[:_EVIDENCE_CAP]) or "- （无候选）"
    user = (
        f"层引导问题：{_strip_fading_suffix(question or '')[:600]}\n"
        f"概念：{concept_name or '（无）'}\n\n"
        f"回答摘要：\n{(answer or '')[:1500]}\n\n"
        f"证据候选（path#symbol，evidence_pointer 必须原样选其中一个）：\n{cand}"
    )

    for attempt in range(2):
        try:
            raw = await backend.complete_text(_ROUTE_CARD_SYSTEM, user, timeout=120.0)
            parsed = _parse_route_card_json(raw, evidence_pool)
            if parsed:
                # 卡背末行固定「证据：<path#symbol>」（R7）
                if parsed.get("evidence_pointer") and \
                        f"证据：{parsed['evidence_pointer']}" not in parsed["answer"]:
                    parsed["answer"] = parsed["answer"].rstrip() + \
                        f"\n证据：{parsed['evidence_pointer']}"
                return parsed, model_name
            log.warning("route card LLM output unparsable (attempt %d)", attempt + 1)
        except Exception as e:
            log.warning("route card LLM failed (attempt %d): %s", attempt + 1, e)
        if attempt == 0:
            await asyncio.sleep(_RETRY_BACKOFF_S)
    return _fallback_route_card(_strip_fading_suffix(question or ""), answer or "",
                                evidence_pool), model_name


# ---------------------------------------------------------------------------
# 插卡（flush 冲突回滚跳过 —— 语义同 app.memory.cards._insert_card）
# ---------------------------------------------------------------------------

async def _insert_route_card(
    user_id: str, concept_id: str | None, concept_name: str,
    qa_id: str | None, session_id: str | None,
    question: str, answer: str, source_answer: str | None,
    generator_model: str, card_type: str | None, source_level: int | None,
    evidence_pointer: str | None,
) -> str | None:
    """插路线卡（幂等：唯一索引冲突静默跳过）。返回 card_id 或 None。

    concept_id=None 直插 NULL（P6 E2E 修正，Rule 1）：memory_card.concept_id 带 FK →
    concept_node，零值哨兵行不存在库中，原「None -> 哨兵」写法在 FK 开启的库（PG 实证、
    sqlite PRAGMA foreign_keys=ON 同样）必然 IntegrityError → rollback → 静默丢卡。
    无概念卡的幂等改由读侧 null-concept 去重键承担（见 generate_route_cards 的
    null_done 集合），哨兵常量保留为读侧归一化键语义（与 cards.py 读侧同款）。
    """
    async with session_scope() as s:
        card = MemoryCard(
            user_id=user_id,
            concept_id=concept_id,   # NULL 合法（FK 不校验 NULL），去重走读侧 null_done
            qa_id=qa_id,
            session_id=session_id,
            concept_name=concept_name or "未命名概念",
            question=question,
            answer=answer,
            source_answer=source_answer,
            generator_model=generator_model,
            card_type=card_type,
            source_level=source_level,
            evidence_pointer=evidence_pointer,
        )
        s.add(card)
        try:
            await s.flush()
            return str(card.card_id)
        except Exception:
            # 唯一索引冲突（已建卡）或其他约束冲突：整事务回滚即静默跳过
            await s.rollback()
            return None


# ---------------------------------------------------------------------------
# 生成编排（按需端点后端，【ORCH-5】无后台钩子）
# ---------------------------------------------------------------------------

async def generate_route_cards(project_id: str, level_index: int | None = None) -> dict:
    """按需生成路线卡片：默认只处理 checkpoint 已 passed 的层（level_index 给定则单层）。

    返回 {"created", "total_route_cards", "per_level": [{level_index, created,
    skipped_existing, shortfall, quota: {min, max}}]}；配额不足记 shortfall 不硬失败（R7）。
    """
    # —— 读块：route/levels/project/各层状态/锚素材/既有卡集合 ——
    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            raise HTTPException(status_code=404, detail="route not ready")
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if proj is None:
            raise HTTPException(status_code=404, detail="project not found")
        levels = (await s.execute(
            select(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == route.route_id)
            .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()

        user_id = str(proj.user_id)
        material_id = str(proj.material_id)
        qa_checked: dict[str, bool] = {}
        all_started: dict[int, dict] = {}
        qa_rows_by_id: dict[str, QAStep] = {}
        for lv in levels:
            started = {str(k): str(v)
                       for k, v in ((lv.payload or {}).get("started_qa") or {}).items()}
            all_started[lv.level_index] = started
        all_qa_ids = {qa for st in all_started.values() for qa in st.values()}
        if all_qa_ids:
            rows = (await s.execute(
                select(QAStep).where(QAStep.qa_id.in_(all_qa_ids))
            )).scalars().all()
            qa_checked = {str(r.qa_id): bool(r.checked) for r in rows}
            qa_rows_by_id = {str(r.qa_id): r for r in rows}

        evidence_pool = await _evidence_candidates(s, material_id, str(proj.project_id))

        # scope：单层（未 passed → skipped_reason）或全部 passed 层
        scope_levels: list[ExploreRouteLevel] = []
        skipped: dict[int, str] = {}
        for lv in levels:
            if level_index is not None and lv.level_index != level_index:
                continue
            started = all_started[lv.level_index]
            status = derive_level_status(started, qa_checked)
            if status != "passed":
                skipped[lv.level_index] = "level_not_passed"
                continue
            scope_levels.append(lv)

        # 既有卡集合（真实概念锚 → (qa_id, concept_id) 对；无概念锚 → null-concept 去重键）。
        # NULL concept_id 不吃唯一索引（PG/sqlite 同语义），无概念卡的幂等在此应用级承担：
        # 同 (user, qa, concept NULL, source_level 非空) 的路线卡已存在 → 跳过该锚。
        done: set[tuple[str, str]] = set()
        null_done: set[str] = set()
        if all_qa_ids:
            rows = (await s.execute(
                select(MemoryCard.qa_id, MemoryCard.concept_id,
                       MemoryCard.source_level)
                .where(MemoryCard.user_id == user_id,
                       MemoryCard.qa_id.in_(all_qa_ids))
            )).all()
            done = {(str(r.qa_id), str(r.concept_id))
                    for r in rows if r.concept_id is not None}
            null_done = {str(r.qa_id) for r in rows
                         if r.concept_id is None and r.source_level is not None}

        # 逐层构锚（读侧全部素材在块内取齐，写侧只插卡）
        plans: list[dict] = []
        for lv in scope_levels:
            payload = dict(lv.payload or {})
            started = all_started[lv.level_index]
            quota_min, quota_max = CARD_QUOTAS.get(lv.level_index, (0, 0))
            target_ids = [str(c) for c in (lv.target_concept_ids or []) if c]
            uuid_ids = [c for c in target_ids if _is_uuid(c)]
            names = list(lv.target_concept_names or [])
            name_by_id = {}
            if uuid_ids:
                cnodes = (await s.execute(
                    select(ConceptNode.concept_id, ConceptNode.canonical_name)
                    .where(ConceptNode.concept_id.in_(uuid_ids))
                )).all()
                name_by_id = {str(n.concept_id): n.canonical_name for n in cnodes}
                # target_names 兜底（concept_node 行缺失时）
                for i, cid in enumerate(target_ids):
                    if cid in uuid_ids and not name_by_id.get(cid) and i < len(names):
                        name_by_id[cid] = names[i]

            anchors: list[tuple[str, str | None, str]] = []  # (qa_id, concept_id, concept_name)
            questions = sorted(
                (q for q in (payload.get("questions") or []) if isinstance(q, dict)),
                key=lambda q: q.get("index", 0))
            for q in questions:
                qa_id = started.get(str(q.get("index")))
                if not qa_id:
                    continue
                for cid in uuid_ids:
                    anchors.append((qa_id, cid, name_by_id.get(cid, "")))
            # 无概念兜底锚：首个启动题 × 哨兵（仅当 UUID 概念数 < min 配额）
            if len(uuid_ids) < quota_min and started:
                first_qa = next(
                    (started[str(q.get("index"))] for q in questions
                     if started.get(str(q.get("index")))), None)
                if first_qa:
                    anchors.append((first_qa, None, ""))

            fresh = [a for a in anchors
                     if ((a[0], a[1]) not in done if a[1] else a[0] not in null_done)]
            existing_n = len(anchors) - len(fresh)
            # 既有卡（含 worker 建的同锚普通卡）占用该层配额帽：剩余配额 = max - existing。
            # 否则锚空间（题×概念）大于帽时，二次生成会换一批 (qa, concept) 组合继续建卡，
            # 破坏「逐层 ≤ quota max」与「二次 created==0」（MH-2 幂等语义）。
            remaining = max(0, quota_max - existing_n)
            to_create = fresh[:remaining]
            plans.append({
                "level_index": lv.level_index, "quota_min": quota_min,
                "quota_max": quota_max, "anchors": to_create,
                "skipped_existing": existing_n, "existing_n": existing_n,
            })

    # —— 生成 + 插卡（LLM 调用在读块外，不占事务）——
    per_level: list[dict] = []
    created_total = 0
    for plan in plans:
        created = 0
        for i, (qa_id, cid, cname) in enumerate(plan["anchors"]):
            qa_row = qa_rows_by_id.get(qa_id)
            question = _strip_fading_suffix(str(qa_row.question)) if qa_row else ""
            answer = str(qa_row.answer or "") if qa_row else ""
            card, model_name = await _make_route_card(question, answer, cname,
                                                      evidence_pool)
            card_type = _card_type_for(plan["level_index"], i)
            card_id = await _insert_route_card(
                user_id=user_id, concept_id=cid, concept_name=cname,
                qa_id=qa_id, session_id=str(qa_row.session_id) if qa_row else None,
                question=card["question"], answer=card["answer"],
                source_answer=answer[:2000] if answer else None,
                generator_model=model_name, card_type=card_type,
                source_level=plan["level_index"],
                evidence_pointer=card.get("evidence_pointer"),
            )
            if card_id:
                created += 1
        shortfall = max(0, plan["quota_min"] - created - plan["existing_n"])
        created_total += created
        per_level.append({
            "level_index": plan["level_index"], "created": created,
            "skipped_existing": plan["skipped_existing"], "shortfall": shortfall,
            "quota": {"min": plan["quota_min"], "max": plan["quota_max"]},
        })
    # 未 passed 层显式记 skipped_reason（R7：不硬失败，仅跳过）
    for n in sorted(skipped):
        quota_min, quota_max = CARD_QUOTAS.get(n, (0, 0))
        per_level.append({
            "level_index": n, "created": 0, "skipped_existing": 0, "shortfall": 0,
            "skipped_reason": "level_not_passed",
            "quota": {"min": quota_min, "max": quota_max},
        })

    total_route_cards = await count_route_cards(project_id)
    return {"created": created_total, "total_route_cards": total_route_cards,
            "per_level": per_level}


async def count_route_cards(project_id: str) -> int:
    """全路线现有路线卡数（source_level 非空）。"""
    async with session_scope() as s:
        return await _count_route_cards(s, project_id)


async def _count_route_cards(s, project_id: str) -> int:
    from sqlalchemy import func
    proj = (await s.execute(
        select(CodeProject).where(CodeProject.project_id == project_id)
    )).scalar_one_or_none()
    if proj is None:
        return 0
    route = (await s.execute(
        select(ExploreRoute).where(ExploreRoute.project_id == project_id)
    )).scalar_one_or_none()
    if route is None:
        return 0
    levels = (await s.execute(
        select(ExploreRouteLevel)
        .where(ExploreRouteLevel.route_id == route.route_id)
    )).scalars().all()
    qa_ids = {str(v) for lv in levels
              for v in ((lv.payload or {}).get("started_qa") or {}).values()}
    if not qa_ids:
        return 0
    n = (await s.execute(
        select(func.count()).select_from(MemoryCard)
        .where(MemoryCard.user_id == str(proj.user_id),
               MemoryCard.source_level.is_not(None),
               MemoryCard.qa_id.in_(qa_ids))
    )).scalar_one()
    return int(n)


# ---------------------------------------------------------------------------
# 汇总序列化（GET route cards：新列出口 —— 既有 cards 端点不扩，并行工作领地）
# ---------------------------------------------------------------------------

async def list_route_cards(project_id: str) -> list[dict]:
    """路线卡全字段输出（source_level 非空），按层 + 创建序。"""
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if proj is None:
            return []
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            return []
        levels = (await s.execute(
            select(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == route.route_id)
        )).scalars().all()
        qa_ids = {str(v) for lv in levels
                  for v in ((lv.payload or {}).get("started_qa") or {}).values()}
        if not qa_ids:
            return []
        rows = (await s.execute(
            select(MemoryCard)
            .where(MemoryCard.user_id == str(proj.user_id),
                   MemoryCard.source_level.is_not(None),
                   MemoryCard.qa_id.in_(qa_ids))
            .order_by(MemoryCard.source_level, MemoryCard.created_at)
        )).scalars().all()
        name_by_cid: dict[str, str] = {}
        cids = {str(r.concept_id) for r in rows
                if r.concept_id and r.concept_id != _NO_CONCEPT_ID}
        if cids:
            cnodes = (await s.execute(
                select(ConceptNode.concept_id, ConceptNode.canonical_name)
                .where(ConceptNode.concept_id.in_(cids))
            )).all()
            name_by_cid = {str(n.concept_id): n.canonical_name for n in cnodes}
        return [{
            "card_id": str(c.card_id),
            "question": c.question,
            "answer": c.answer,
            "evidence_pointer": c.evidence_pointer,
            "card_type": c.card_type,
            "source_level": c.source_level,
            "concept_name": name_by_cid.get(str(c.concept_id)) if c.concept_id else c.concept_name,
            "status": c.status,
            "due_at": c.due_at.isoformat() if c.due_at else None,
        } for c in rows]
