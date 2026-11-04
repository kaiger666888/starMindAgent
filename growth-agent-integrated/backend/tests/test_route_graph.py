"""概念图路线视图测试（P6 Task 4，MH-4 / CLO-02 / R9）。

直呼 service/端点函数 + mem_db（照 test_route_api.py 约定）。
覆盖：≤30 节点护栏（filtered/total_before_cap）、节点三态与 level_tags、
understood 兜底 mastered、cross-links 仅 L4、level=N 种子范围、route 缺失 404、
level 越界 422。
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api import routes_learning
from app.db import session_scope
from app.learning import route_graph
from app.models.tables import (
    AppUser, CodeProject, ConceptEdge, ConceptNode, ExploreRoute,
    ExploreRouteLevel, LearningMaterial, QAStep, QASession,
)


def _q(i: int, text: str) -> dict:
    return {"index": i, "text": text, "q_type": "what",
            "role": "primary" if i == 0 else "fork"}


def _payload(started_qa: dict) -> dict:
    return {
        "questions": [_q(i, f"题{i}") for i in range(3)],
        "teaser_question": {"text": "预告"},
        "pretest_question": {"text": "自测"},
        "answer_len_cap": 500,
        "started_qa": dict(started_qa),
    }


async def _seed_project_with_session(user_id: str, name: str) -> tuple[str, str]:
    """seed 用户 + 材料 + 会话 + 项目（session_id 已挂接）；返回 (project_id, session_id)。"""
    async with session_scope() as s:
        s.add(AppUser(user_id=user_id))
        await s.flush()
        mat = LearningMaterial(user_id=user_id, title=f"{name} 报告",
                               content="# 报告", content_plain="报告", size_bytes=16)
        s.add(mat)
        await s.flush()
        sess = QASession(user_id=user_id, domain_tag=f"project:{name}")
        s.add(sess)
        await s.flush()
        proj = CodeProject(material_id=str(mat.material_id), user_id=user_id, name=name,
                           source_type="zip", source_ref=f"{name}.zip", status="done",
                           stage_progress={}, stats={}, session_id=sess.session_id)
        s.add(proj)
        await s.flush()
        return str(proj.project_id), str(sess.session_id)


async def _seed_route(pid: str, session_id: str, material_id: str,
                      level_specs: list[dict]) -> str:
    """seed 路线 + 层。level_specs: [{level_index, targets, checked_slots, started_slots}]。

    started_slots 缺省 = 3（全启动）；0 → 未启动层（pending）。
    """
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(
                LearningMaterial.material_id == material_id))).scalar_one()
        route = ExploreRoute(project_id=pid, plan_version=1, rationale="test", planner="llm")
        s.add(route)
        await s.flush()
        rid = str(route.route_id)
        for spec in level_specs:
            started: dict[str, str] = {}
            n_started = spec.get("started_slots", 3)
            for i in range(n_started):
                qa = QAStep(session_id=session_id, question=f"L{spec['level_index']} 题{i}",
                            answer="ans", status="waiting", depth=1,
                            checked=(i in spec.get("checked_slots", [])),
                            material_id=mat.material_id)
                s.add(qa)
                await s.flush()
                started[str(i)] = str(qa.qa_id)
            s.add(ExploreRouteLevel(
                route_id=route.route_id, level_index=spec["level_index"],
                title=f"L{spec['level_index']} 层",
                guiding_question=f"L{spec['level_index']} 主线",
                target_concept_ids=spec.get("targets") or [],
                target_concept_names=[],
                root_qa_id=started.get("0"),
                payload=_payload(started),
            ))
    return rid


async def _seed_concept(name: str, *, explore_count: int = 0,
                        understood: bool = False) -> str:
    async with session_scope() as s:
        c = ConceptNode(canonical_name=name, aliases=[], explore_count=explore_count,
                        understood=understood)
        s.add(c)
        await s.flush()
        return str(c.concept_id)


async def _seed_edge(session_id: str, source: str, target: str, origin: str) -> str:
    async with session_scope() as s:
        e = ConceptEdge(session_id=session_id, source_id=source, target_id=target,
                        relation_type="related", origin=origin)
        s.add(e)
        await s.flush()
        return str(e.edge_id)


# ---------------------------------------------------------------------------
# ≤30 护栏
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cap_30_filtered(mem_db):
    """40 候选（1 种子 + 39 个 1-hop）→ 输出 30、filtered=True、total_before_cap=40。"""
    pid, sid = await _seed_project_with_session("__p6_rg_cap__", "cap-repo")
    seed_cid = await _seed_concept("cap-seed")
    await _seed_route(pid, sid, await _get_material_id("__p6_rg_cap__"),
                      [{"level_index": 1, "targets": [seed_cid]}])
    for i in range(39):
        nid = await _seed_concept(f"cap-nbr-{i:02d}")
        await _seed_edge(sid, seed_cid, nid, "user_click")

    out = await route_graph.get_route_graph(pid)
    assert out is not None
    assert out["total_before_cap"] == 40
    assert out["filtered"] is True
    assert len(out["nodes"]) == route_graph.VIEW_CAP
    assert len(out["nodes"]) <= 30


async def _get_material_id(user_id: str) -> str:
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.user_id == user_id)
        )).scalars().first()
        return str(mat.material_id)


# ---------------------------------------------------------------------------
# 节点三态与 level_tags
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_node_states_and_tags(mem_db):
    """passed 层目标=mastered；active 层目标 understood 兜底=mastered；普通 active 目标=
    route_touched；1-hop=untouched；level_tags 正确。"""
    uid = "__p6_rg_states__"
    pid, sid = await _seed_project_with_session(uid, "states-repo")
    c_a = await _seed_concept("state-a")                       # L1 目标（passed）→ mastered
    c_b = await _seed_concept("state-b", understood=True)      # L2 目标（active）→ understood 兜底
    c_c = await _seed_concept("state-c")                       # L3 目标（pending）→ route_touched
    c_d = await _seed_concept("state-d")                       # c_c 的 1-hop → untouched
    await _seed_route(pid, sid, await _get_material_id(uid), [
        {"level_index": 1, "targets": [c_a], "checked_slots": [0, 1]},   # 2/3 → passed
        {"level_index": 2, "targets": [c_b], "started_slots": 1},        # 1 槽 0 勾 → active
        {"level_index": 3, "targets": [c_c], "started_slots": 0},        # pending
        {"level_index": 4, "targets": [], "started_slots": 0},           # pending（占位）
    ])
    await _seed_edge(sid, c_c, c_d, "user_click")

    out = await route_graph.get_route_graph(pid)
    by_id = {n["concept_id"]: n for n in out["nodes"]}
    assert by_id[c_a]["route_state"] == "mastered"
    assert by_id[c_a]["level_tags"] == [1]
    assert by_id[c_b]["route_state"] == "mastered"             # understood 兜底（L2 active）
    assert by_id[c_b]["level_tags"] == [2]
    assert by_id[c_c]["route_state"] == "route_touched"
    assert by_id[c_c]["level_tags"] == [3]
    assert by_id[c_d]["route_state"] == "untouched"
    assert by_id[c_d]["level_tags"] == []
    # levels 进度（前端 4 段进度条数据源）
    lv = {l["level_index"]: l for l in out["levels"]}
    assert lv[1]["status"] == "passed" and lv[1]["checkpoint_score"] == 2
    assert lv[2]["status"] == "active" and lv[2]["checkpoint_score"] == 0
    assert lv[3]["status"] == "pending"
    assert out["cross_links"] is False                         # 缺省总览：无 cross-links（R9 仅 L4）
    assert out["filtered"] is False


# ---------------------------------------------------------------------------
# cross-links 仅 L4
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cross_links_only_l4(mem_db):
    """L1 视图无 co_occurrence 边、cross_links=False；L4 视图有、cross_links=True。"""
    uid = "__p6_rg_cross__"
    pid, sid = await _seed_project_with_session(uid, "cross-repo")
    c_a = await _seed_concept("cross-a")
    c_x = await _seed_concept("cross-x")
    await _seed_route(pid, sid, await _get_material_id(uid), [
        {"level_index": 1, "targets": [c_a], "checked_slots": [0, 1]},
        {"level_index": 2, "targets": [], "started_slots": 0},
        {"level_index": 3, "targets": [], "started_slots": 0},
        {"level_index": 4, "targets": [c_x], "started_slots": 0},
    ])
    await _seed_edge(sid, c_a, c_x, "user_click")
    await _seed_edge(sid, c_a, c_x, "co_occurrence")

    out_l1 = await route_graph.get_route_graph(pid, 1)
    assert out_l1["cross_links"] is False
    assert all(e["origin"] == "user_click" for e in out_l1["edges"])
    assert not any(e["origin"] == "co_occurrence" for e in out_l1["edges"])

    out_l4 = await route_graph.get_route_graph(pid, 4)
    assert out_l4["cross_links"] is True
    assert any(e["origin"] == "co_occurrence" for e in out_l4["edges"])


# ---------------------------------------------------------------------------
# level 范围
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_level_scope(mem_db):
    """level=2 种子仅 L2 目标：视图集合只含 L2 种子及其 1-hop（他层邻居不在场）；
    节点态/level_tags 是全局学习者状态（R9「属任一层」）——scope 只裁剪展示集。"""
    uid = "__p6_rg_scope__"
    pid, sid = await _seed_project_with_session(uid, "scope-repo")
    c_a = await _seed_concept("scope-a")     # L1 目标（passed）
    c_b = await _seed_concept("scope-b")     # L2 目标（active）
    c_e = await _seed_concept("scope-e")     # 只与 c_a 相邻（L1 侧 1-hop）
    await _seed_route(pid, sid, await _get_material_id(uid), [
        {"level_index": 1, "targets": [c_a], "checked_slots": [0, 1]},
        {"level_index": 2, "targets": [c_b], "started_slots": 1},
        {"level_index": 3, "targets": [], "started_slots": 0},
        {"level_index": 4, "targets": [], "started_slots": 0},
    ])
    await _seed_edge(sid, c_a, c_b, "user_click")
    await _seed_edge(sid, c_a, c_e, "user_click")

    out_l2 = await route_graph.get_route_graph(pid, 2)
    by_id_l2 = {n["concept_id"]: n for n in out_l2["nodes"]}
    # 展示集 = L2 种子 {c_b} ∪ 1-hop {c_a}；c_e 只挂在 L1 种子侧 → 不在场
    assert c_e not in by_id_l2
    assert c_b in by_id_l2 and c_a in by_id_l2
    assert by_id_l2[c_b]["route_state"] == "route_touched"
    assert by_id_l2[c_b]["level_tags"] == [2]
    # c_a 全局语义：L1 passed → mastered、tags [1]（scope 不改学习者已掌握的事实）
    assert by_id_l2[c_a]["route_state"] == "mastered"
    assert by_id_l2[c_a]["level_tags"] == [1]

    out_all = await route_graph.get_route_graph(pid)
    by_id_all = {n["concept_id"]: n for n in out_all["nodes"]}
    assert c_e in by_id_all and by_id_all[c_e]["route_state"] == "untouched"
    assert by_id_all[c_a]["level_tags"] == [1]
    assert by_id_all[c_a]["route_state"] == "mastered"
    assert by_id_all[c_b]["level_tags"] == [2]


# ---------------------------------------------------------------------------
# 缺失/越界（端点换算）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_route_missing_404(mem_db):
    """route 缺失 → service None → 端点 404。"""
    pid, _sid = await _seed_project_with_session("__p6_rg_missing__", "missing-repo")
    with pytest.raises(HTTPException) as ei:
        await routes_learning.get_project_route_graph(pid, None)
    assert ei.value.status_code == 404


@pytest.mark.asyncio
async def test_level_out_of_range_422(mem_db):
    """level=0/5 → service ValueError → 端点 422。"""
    uid = "__p6_rg_range__"
    pid, sid = await _seed_project_with_session(uid, "range-repo")
    await _seed_route(pid, sid, await _get_material_id(uid), [
        {"level_index": 1, "targets": [], "started_slots": 0},
    ])
    for bad in (0, 5):
        with pytest.raises(HTTPException) as ei:
            await routes_learning.get_project_route_graph(pid, bad)
        assert ei.value.status_code == 422


@pytest.mark.asyncio
async def test_no_session_empty_graph(mem_db):
    """项目未挂接探索会话（session_id=None）→ 合法早退：空图 + levels 进度。"""
    uid = "__p6_rg_nosess__"
    async with session_scope() as s:
        s.add(AppUser(user_id=uid))
        await s.flush()
        mat = LearningMaterial(user_id=uid, title="t", content="c", content_plain="c",
                               size_bytes=8)
        s.add(mat)
        await s.flush()
        proj = CodeProject(material_id=str(mat.material_id), user_id=uid, name="nosess",
                           source_type="zip", source_ref="n.zip", status="done",
                           stage_progress={}, stats={}, session_id=None)
        s.add(proj)
        await s.flush()
        pid = str(proj.project_id)
        route = ExploreRoute(project_id=pid, plan_version=1, rationale="r", planner="llm")
        s.add(route)
        await s.flush()
        s.add(ExploreRouteLevel(route_id=route.route_id, level_index=1, title="L1",
                                guiding_question="g", target_concept_ids=[],
                                target_concept_names=[], root_qa_id=None,
                                payload=_payload({})))
    out = await route_graph.get_route_graph(pid)
    assert out is not None
    assert out["nodes"] == [] and out["edges"] == []
    assert out["levels"][0]["status"] == "pending"
    assert out["filtered"] is False and out["total_before_cap"] == 0
