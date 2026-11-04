"""route_service：探索路线读侧（GET 组装）+ start 编排（P5 Task 4）+ 学习闭环（P6 Task 1）。

- get_project_route：route + levels + per-question checked + 进度派生（零新写路径，
  checked/understood 均为既有列）；P6 增量输出 checkpoint/fading/suggest_remediation/
  remediation/failed_concepts。
- derive_level_status：纯函数状态派生 —— P6 已换 checkpoint 规则（3题≥2对，
  【ORCH-1】checked 单信号），判分纯函数在 route_mastery，本函数仍是唯一换规则单点。
- start_route_level：start=drilldown 语义（ARCHITECTURE §Exploration Route Design）——
  L1 对 L0 根 fork、L2+ 对上一层 root_qa_id fork，复用 fork_child/SSE 全套
  （经 _drilldown_via_qa seam 只读复用 routes_qa._pipeline_for，本文件零编辑 routes_qa）；
  P6 增 fading 钩子（payload 持久化 + 问句骨架后缀，ORCH-4）。
- remediate_level（P6）：补救下钻（RTE-04 建议而非闸门，从不锁死路线）。
- 幂等（ORCH-2）：started_qa 显式 qa_id 映射，重复 start 同题返回同一 qa_id。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from app.db import session_scope
from app.learning.route_mastery import (
    CHECKPOINT_SLOTS, checkpoint_score, compute_fading, suggest_remediation,
)
from app.models.tables import (
    CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel, QAStep,
)

log = logging.getLogger(__name__)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

# fading 激活层的问句后缀（ORCH-4：「完整答案→骨架」经问句后缀进答案生成，
# qastep/routes_qa 管线零编辑；route_cards 建卡素材剥离该后缀）
_FADING_SKELETON_SUFFIX = "（引导降档：请给骨架式要点，留白细节由我补全）"


def _is_uuid(value: str | None) -> bool:
    return bool(value) and bool(_UUID_RE.match(str(value)))


# ---------------------------------------------------------------------------
# A2 锚：L0 报告根（P4 synthesizer 落库，depth=0 material_id=项目材料）
# ---------------------------------------------------------------------------

async def _project_l0_qa_id(s, material_id: str) -> str | None:
    """项目材料的 L0 根 qa_step（depth=0）。

    必须 depth=0 过滤 —— 路线 fork 的子层共享同一 material_id，
    不能学 get_material 的 limit-1 写法（那会捞到子层）。
    """
    row = (await s.execute(
        select(QAStep.qa_id)
        .where(QAStep.material_id == material_id, QAStep.depth == 0)
        .order_by(QAStep.created_at)
        .limit(1)
    )).scalar_one_or_none()
    return str(row) if row is not None else None


# ---------------------------------------------------------------------------
# 状态派生（P6 单点换规则：R6 checkpoint 3题≥2对，【ORCH-1】checked 单信号；
# P5 临时规则「root checked / 概念半数 understood」随本函数换体退役）
# ---------------------------------------------------------------------------

def derive_level_status(started_qa: dict, qa_checked: dict, *,
                        slots: int = CHECKPOINT_SLOTS, threshold: int = 2) -> str:
    """'pending' | 'active' | 'passed'（API 值；前端徽标 未开始/进行中/已通过）。

    R6 3题≥2对（【ORCH-1】2026-11-04 裁定）：未启动任何题 → pending；
    checkpoint_score（前 3 槽 checked 对数）≥ threshold → passed；其余 → active。
    枚举与表结构不变，调用点仅 get_project_route 一处。
    """
    if not started_qa:
        return "pending"
    if checkpoint_score(started_qa, qa_checked, slots) >= threshold:
        return "passed"
    return "active"


# ---------------------------------------------------------------------------
# GET 组装
# ---------------------------------------------------------------------------

async def get_project_route(project_id: str) -> dict | None:
    """路线未规划 → None（端点转 404）；否则完整 GET 契约（ARCHITECTURE）。"""
    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            return None
        proj = (await s.execute(
            select(CodeProject.material_id).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        levels = (await s.execute(
            select(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == route.route_id)
            .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()

        # 批量查 started qa 的 checked 与目标概念的 understood（零新写路径）
        started_map: dict[int, dict] = {}
        all_qa_ids: set[str] = set()
        all_concept_ids: set[str] = set()
        for lv in levels:
            payload = dict(lv.payload or {})
            started = {str(k): str(v) for k, v in (payload.get("started_qa") or {}).items()}
            started_map[lv.level_index] = started
            all_qa_ids.update(started.values())
            for cid in (lv.target_concept_ids or []):
                if cid:
                    all_concept_ids.add(str(cid))

        qa_checked: dict[str, bool] = {}
        if all_qa_ids:
            rows = (await s.execute(
                select(QAStep.qa_id, QAStep.checked).where(QAStep.qa_id.in_(all_qa_ids))
            )).all()
            qa_checked = {str(r.qa_id): bool(r.checked) for r in rows}
        concepts_understood: dict[str, bool] = {}
        if all_concept_ids:
            rows = (await s.execute(
                select(ConceptNode.concept_id, ConceptNode.understood)
                .where(ConceptNode.concept_id.in_(all_concept_ids))
            )).all()
            concepts_understood = {str(r.concept_id): bool(r.understood) for r in rows}

        out_levels: list[dict] = []
        questions_started = 0
        questions_checked = 0
        questions_total = 0
        levels_passed = 0
        level_ctx: list[dict] = []   # fading 读侧重算素材（真相源 = 各层 status + remediation 存在性）
        for lv in levels:
            payload = dict(lv.payload or {})
            started = started_map[lv.level_index]
            questions = []
            for q in (payload.get("questions") or []):
                if not isinstance(q, dict):
                    continue
                qa_id = started.get(str(q.get("index")))
                checked = bool(qa_checked.get(str(qa_id))) if qa_id else False
                if qa_id:
                    questions_started += 1
                if checked:
                    questions_checked += 1
                questions.append({
                    "index": q.get("index"), "text": q.get("text"),
                    "q_type": q.get("q_type"), "role": q.get("role"),
                    "qa_id": qa_id, "checked": checked,
                })
            questions_total += len(questions)
            status = derive_level_status(started, qa_checked)
            if status == "passed":
                levels_passed += 1
            score = checkpoint_score(started, qa_checked)
            started_slots = [i for i in range(CHECKPOINT_SLOTS) if str(i) in started]
            do_suggest = suggest_remediation(len(started_slots), score)
            # failed_concepts：suggest 时 = 该层目标概念中 understood==False 的名字列表
            # （复用已批量加载的 concepts_understood，零额外查询）
            failed_concepts: list[str] = []
            if do_suggest:
                ids = [str(c) for c in (lv.target_concept_ids or []) if c]
                names = list(lv.target_concept_names or [])
                failed_concepts = [
                    names[i] if i < len(names) and names[i] else cid
                    for i, cid in enumerate(ids) if not concepts_understood.get(cid)
                ]
            level_ctx.append({
                "level_index": lv.level_index, "status": status,
                "has_remediation": bool(payload.get("remediation")),
            })
            out_levels.append({
                "level_index": lv.level_index,
                "title": lv.title,
                "guiding_question": lv.guiding_question,
                "target_concept_names": list(lv.target_concept_names or []),
                "target_concept_ids": [str(c) for c in (lv.target_concept_ids or [])],
                "status": status,
                "root_qa_id": str(lv.root_qa_id) if lv.root_qa_id else None,
                "started_at": lv.started_at.isoformat() if lv.started_at else None,
                "answer_len_cap": payload.get("answer_len_cap"),
                "questions": questions,
                # ==== P6 学习闭环增量（RTE-04）====
                "checkpoint": {"score": score, "total": CHECKPOINT_SLOTS,
                               "started_slots": started_slots},
                "suggest_remediation": do_suggest,
                "failed_concepts": failed_concepts,
                "remediation": payload.get("remediation"),   # 原样或 None
            })

        # fading 读侧始终重算（payload 记录为授予留痕，真相源 = status + remediation 存在性）
        fading_map = compute_fading(level_ctx)
        for out in out_levels:
            out["fading"] = fading_map.get(out["level_index"], {"active": False, "based_on": []})

    return {
        "route_id": str(route.route_id),
        "planner": route.planner,
        "rationale": route.rationale,
        "project_id": str(route.project_id),
        "material_id": str(proj) if proj else None,
        "levels": out_levels,
        "progress": {
            "levels_passed": levels_passed,
            "levels_total": 4,
            "checkpoints_passed": levels_passed,   # P6：checkpoint 口径的通过层数（与 levels_passed 同源）
            "questions_started": questions_started,
            "questions_checked": questions_checked,
            "questions_total": questions_total,
        },
    }


# ---------------------------------------------------------------------------
# start=drilldown（测试 seam：真实实现只读复用 routes_qa._pipeline_for）
# ---------------------------------------------------------------------------

async def _drilldown_via_qa(parent_qa_id: str, session_id: str,
                            question: str, concept_id: str) -> dict:
    """对父层 fork 子层（概念链注入 + harness 会话全继承，mode 语义即 ask）。

    不复刻 routes_qa 的 selection 缓存与 diff-hint（路线问句本身完整）。
    DepthLimitReached 向上抛（端点转 422）。
    """
    from app.api.routes_qa import _pipeline_for  # 只读复用，零编辑 routes_qa

    pipe = await _pipeline_for(parent_qa_id, session_id, question)
    new_pipe = await pipe.drill_down(
        parent_qa_id=parent_qa_id, concept_id=concept_id, question=question)
    return {"qa_id": str(new_pipe.qa_id), "session_id": str(new_pipe.session_id),
            "question": new_pipe.question}


# ---------------------------------------------------------------------------
# start 编排
# ---------------------------------------------------------------------------

async def _fading_for_route(s, route_id, level_index: int) -> dict:
    """按 1..level_index-1 各层（derive 重算 + payload.remediation 存在性）算该层 fading。

    纯读（RTE-04）：start 读块用于问句后缀判定，写块用于 payload.fading 持久化。
    """
    levels = (await s.execute(
        select(ExploreRouteLevel)
        .where(ExploreRouteLevel.route_id == route_id,
               ExploreRouteLevel.level_index < level_index)
        .order_by(ExploreRouteLevel.level_index)
    )).scalars().all()
    if not levels:
        return {"active": False, "based_on": []}
    qa_ids: set[str] = set()
    for lv in levels:
        started = {str(k): str(v) for k, v in ((lv.payload or {}).get("started_qa") or {}).items()}
        qa_ids.update(started.values())
    qa_checked: dict[str, bool] = {}
    if qa_ids:
        rows = (await s.execute(
            select(QAStep.qa_id, QAStep.checked).where(QAStep.qa_id.in_(qa_ids))
        )).all()
        qa_checked = {str(r.qa_id): bool(r.checked) for r in rows}
    ctx = []
    for lv in levels:
        started = {str(k): str(v) for k, v in ((lv.payload or {}).get("started_qa") or {}).items()}
        ctx.append({
            "level_index": lv.level_index,
            "status": derive_level_status(started, qa_checked),
            "has_remediation": bool((lv.payload or {}).get("remediation")),
        })
    # 目标层自身占位（其 fading 只由 n-2/n-1 决定，自身 status 不参与）
    ctx.append({"level_index": level_index, "status": "pending", "has_remediation": False})
    return compute_fading(ctx).get(level_index, {"active": False, "based_on": []})


async def start_route_level(project_id: str, level_index: int,
                            question_index: int = 0,
                            question_text: str | None = None) -> dict:
    """启动某层某题：对父锚 drilldown，qa_id 写入 payload.started_qa（ORCH-2 显式映射）。

    404 链：project → route → level → question_index 越界；
    409：L0 报告根缺失（"report root not ready"）/ 上一层未开始（"previous level not started"）；
    DepthLimitReached 上抛（端点转 422）。

    会话切分：读块（校验/幂等）→ fork（_drilldown_via_qa 自持会话）→ 写块（落链），
    避免读事务持锁期间嵌套写会话（sqlite BUSY 风险）。
    """
    # —— 读块：404 链 + 幂等判定 + 父锚 + 父 session ——
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if proj is None:
            raise HTTPException(status_code=404, detail="project not found")
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            raise HTTPException(status_code=404, detail="route not ready")
        level = (await s.execute(
            select(ExploreRouteLevel).where(
                ExploreRouteLevel.route_id == route.route_id,
                ExploreRouteLevel.level_index == level_index,
            )
        )).scalar_one_or_none()
        if level is None:
            raise HTTPException(status_code=404, detail="level not found")
        payload = dict(level.payload or {})
        questions = [q for q in (payload.get("questions") or []) if isinstance(q, dict)]
        q = next((x for x in questions if x.get("index") == question_index), None)
        if q is None:
            raise HTTPException(status_code=404, detail="question index out of range")

        # (d) 问句：question_text 仅在主线（role=='primary'）生效（R2 L4 学习者自拟）
        role = q.get("role")
        text = (question_text or "").strip() if (
            question_text and question_text.strip() and role == "primary") else str(q.get("text") or "")

        # (c) 父锚：L1 → L0 报告根；L2+ → 上一层 root_qa_id（导轨非围栏：层内自由下钻不受此限）
        if level_index == 1:
            parent_qa_id = await _project_l0_qa_id(s, str(proj.material_id))
            if parent_qa_id is None:
                raise HTTPException(status_code=409, detail="report root not ready")
        else:
            prev = (await s.execute(
                select(ExploreRouteLevel).where(
                    ExploreRouteLevel.route_id == route.route_id,
                    ExploreRouteLevel.level_index == level_index - 1,
                )
            )).scalar_one_or_none()
            parent_qa_id = str(prev.root_qa_id) if (prev is not None and prev.root_qa_id) else None
            if parent_qa_id is None:
                raise HTTPException(status_code=409, detail="previous level not started")

        # (f) 父 session_id：从父 qa_step 行读
        parent_row = (await s.execute(
            select(QAStep).where(QAStep.qa_id == parent_qa_id)
        )).scalar_one_or_none()
        if parent_row is None:
            raise HTTPException(status_code=409, detail="parent qa step missing")
        session_id = str(parent_row.session_id)
        level_id = str(level.id)

        # (b) 幂等（ORCH-2）：显式 qa_id 映射命中 → 返回既有，不重复 fork
        started_qa = {str(k): str(v) for k, v in (payload.get("started_qa") or {}).items()}
        existing = started_qa.get(str(question_index))
        if existing:
            row = (await s.execute(
                select(QAStep).where(QAStep.qa_id == existing)
            )).scalar_one_or_none()
            if row is not None:
                return {
                    "qa_id": str(row.qa_id), "session_id": str(row.session_id),
                    "parent_qa_id": str(row.parent_qa_id) if row.parent_qa_id else parent_qa_id,
                    "question": row.question, "level_index": level_index,
                    "question_index": question_index, "already_started": True,
                }
            # 映射指向的行已被删：视为未启动，走正常 fork（映射在落库时被覆盖）

        # (e) concept_id：首个目标概念为 UUID 形状则用之，否则空串（fork_child 跳过建边不炸）
        first_concept = next(iter(level.target_concept_ids or []), None)
        concept_id = str(first_concept) if _is_uuid(first_concept) else ""

        # (g) fading 钩子（P6，RTE-04/SC2）：L1/L2 恒无 fading；连续 2 层首轮过 → 本层
        #     问句追加骨架后缀（ORCH-4：仅拼接当次 fork 问句，不改 payload.questions 原文）。
        #     幂等路径（already_started）已在上方早退，不加后缀、不改 payload。
        route_id = str(route.route_id)
        fading = await _fading_for_route(s, route_id, level_index)
        if fading.get("active"):
            text = text + _FADING_SKELETON_SUFFIX

    # —— fork 子层（DepthLimitReached 上抛；自持会话）——
    res = await _drilldown_via_qa(parent_qa_id, session_id, text, concept_id)

    # —— 写块：落链（整体重赋值 payload —— expire_on_commit=False 下原位改 dict
    #    不触发 UPDATE，jobs.py 同款纪律）——
    async with session_scope() as s:
        lv = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.id == level_id)
        )).scalar_one()
        old = dict(lv.payload or {})
        new_started = {**{str(k): str(v) for k, v in (old.get("started_qa") or {}).items()},
                       str(question_index): res["qa_id"]}
        if question_index == 0:
            lv.root_qa_id = res["qa_id"]
        if lv.started_at is None:
            lv.started_at = datetime.now(timezone.utc)
        new_payload = {**old, "started_qa": new_started}
        # fading 持久化（SC2 判据可观测）：写块重算（真相源）后授予落库为留痕
        fading = await _fading_for_route(s, str(lv.route_id), level_index)
        if fading.get("active"):
            new_payload["fading"] = fading
        lv.payload = new_payload

    return {
        "qa_id": res["qa_id"], "session_id": res["session_id"],
        "parent_qa_id": parent_qa_id, "question": res["question"],
        "level_index": level_index, "question_index": question_index,
        "already_started": False,
    }


# ---------------------------------------------------------------------------
# remediate 编排（P6，RTE-04：补救下钻 = 建议而非闸门，从不锁死路线）
# ---------------------------------------------------------------------------

async def remediate_level(project_id: str, level_index: int) -> dict:
    """对层根 fork 1 个补救下钻：概念取该层首个未 understood 的 UUID 目标概念。

    - 404 链同 start（project → route → level）；
    - 幂等：payload.remediation 已存在 → 原样返回 already_created=True（不重复 fork）；
    - 409：层未启动（root_qa_id 缺失，"level not started"）/ 层根 qa_step 行缺失；
    - DepthLimitReached 上抛（端点转 422）。补救 fork 挂层根（最深 L4 → depth 5 ≤ max 6），
      不占自由下钻预算（GET 输出 remediation 字段标记归属路线，文档级语义）。
    """
    # —— 读块：404 链 + 幂等 + 父锚 + session + 概念挑选 ——
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if proj is None:
            raise HTTPException(status_code=404, detail="project not found")
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            raise HTTPException(status_code=404, detail="route not ready")
        level = (await s.execute(
            select(ExploreRouteLevel).where(
                ExploreRouteLevel.route_id == route.route_id,
                ExploreRouteLevel.level_index == level_index,
            )
        )).scalar_one_or_none()
        if level is None:
            raise HTTPException(status_code=404, detail="level not found")

        payload = dict(level.payload or {})
        existing = payload.get("remediation")
        if isinstance(existing, dict) and existing.get("qa_id"):
            return {
                "qa_id": str(existing["qa_id"]), "already_created": True,
                "concept_name": existing.get("concept_name"),
                "level_index": level_index,
            }
        root_qa_id = str(level.root_qa_id) if level.root_qa_id else None
        if root_qa_id is None:
            raise HTTPException(status_code=409, detail="level not started")
        root_row = (await s.execute(
            select(QAStep).where(QAStep.qa_id == root_qa_id)
        )).scalar_one_or_none()
        if root_row is None:
            raise HTTPException(status_code=409, detail="parent qa step missing")
        session_id = str(root_row.session_id)

        # 概念挑选：首个未 understood 的 UUID 形状 id → 无则首个 UUID 形状目标 → 再无则空串
        target_ids = [str(c) for c in (level.target_concept_ids or []) if c]
        uuid_ids = [c for c in target_ids if _is_uuid(c)]
        if not uuid_ids:
            concept_id = ""
        else:
            rows = (await s.execute(
                select(ConceptNode.concept_id, ConceptNode.understood)
                .where(ConceptNode.concept_id.in_(uuid_ids))
            )).all()
            understood = {str(r.concept_id): bool(r.understood) for r in rows}
            concept_id = next(
                (c for c in uuid_ids if not understood.get(c, False)), uuid_ids[0])
        names = list(level.target_concept_names or [])
        concept_name = ""
        if concept_id and concept_id in target_ids:
            idx = target_ids.index(concept_id)
            concept_name = names[idx] if idx < len(names) else ""
        if not concept_name:
            concept_name = names[0] if names else ""
        question = (f"补救下钻：请换一种方式再讲讲「{concept_name}」"
                    if concept_name else f"补救下钻：{level.guiding_question}")
        level_pk = str(level.id)

    # —— fork 子层（DepthLimitReached 上抛；自持会话）——
    res = await _drilldown_via_qa(root_qa_id, session_id, question, concept_id)

    # —— 写块：payload.remediation 落库（整体重赋值纪律）——
    created_at = datetime.now(timezone.utc).isoformat()
    async with session_scope() as s:
        lv = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.id == level_pk)
        )).scalar_one()
        old = dict(lv.payload or {})
        lv.payload = {**old, "remediation": {
            "qa_id": res["qa_id"], "created_at": created_at,
            "concept_name": concept_name,
        }}

    return {
        "qa_id": res["qa_id"], "already_created": False,
        "concept_id": concept_id, "concept_name": concept_name,
        "parent_qa_id": root_qa_id, "question": res["question"],
        "level_index": level_index,
    }
