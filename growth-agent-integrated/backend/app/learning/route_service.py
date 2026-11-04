"""route_service：探索路线读侧（GET 组装）+ start 编排（P5 Task 4）。

- get_project_route：route + levels + per-question checked + 进度派生（零新写路径，
  checked/understood 均为既有列）。
- derive_level_status：纯函数状态派生（ORCH-3）—— P6 换 checkpoint 规则只改这一个函数。
- start_route_level：start=drilldown 语义（ARCHITECTURE §Exploration Route Design）——
  L1 对 L0 根 fork、L2+ 对上一层 root_qa_id fork，复用 fork_child/SSE 全套
  （经 _drilldown_via_qa seam 只读复用 routes_qa._pipeline_for，本文件零编辑 routes_qa）。
- 幂等（ORCH-2）：started_qa 显式 qa_id 映射，重复 start 同题返回同一 qa_id。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select

from app.db import session_scope
from app.models.tables import (
    CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel, QAStep,
)

log = logging.getLogger(__name__)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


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
# 状态派生（ORCH-3，纯函数；P6 换规则只动这里）
# ---------------------------------------------------------------------------

def derive_level_status(root_qa_id, started_qa, target_concept_ids,
                        qa_checked: dict, concepts_understood: dict) -> str:
    """'pending' | 'active' | 'passed'（API 值；前端徽标 未开始/进行中/已通过）。

    P5 临时规则：全空 → pending；root checked 或目标概念 ≥ 半数 understood → passed；
    其余 → active。P6 换成 checkpoint 3 题 ≥2 对时只改本函数（枚举与表结构不变）。
    """
    started = bool(root_qa_id) or bool(started_qa)
    if not started:
        return "pending"
    if root_qa_id and qa_checked.get(str(root_qa_id)):
        return "passed"
    ids = [str(c) for c in (target_concept_ids or []) if c]
    if ids:
        understood = sum(1 for c in ids if concepts_understood.get(c))
        if understood * 2 >= len(ids):  # ≥ 半数（向上取整语义）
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
            status = derive_level_status(
                lv.root_qa_id, started, lv.target_concept_ids,
                qa_checked, concepts_understood)
            if status == "passed":
                levels_passed += 1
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
            })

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
        lv.payload = {**old, "started_qa": new_started}

    return {
        "qa_id": res["qa_id"], "session_id": res["session_id"],
        "parent_qa_id": parent_qa_id, "question": res["question"],
        "level_index": level_index, "question_index": question_index,
        "already_started": False,
    }
