"""探索路线 API 测试（P5 Task 4）：GET route 契约 + start=drilldown 编排。

直呼端点函数 + mem_db（照 test_ingest_api.py 约定，绕开 TestClient）。
_drilldown_via_qa monkeypatch 为 fake seam（记录调用、返回罐头 qa_id）——
真实 seam 链路（_pipeline_for + pipe.drill_down）由真栈 E2E 覆盖。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.api import routes_learning
from app.db import session_scope
from app.learning import route_service
from app.models.tables import (
    AppUser, CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel,
    LearningMaterial, QASession, QAStep,
)

# 端点请求体（routes_learning 追加段定义）
RouteLevelStartRequest = routes_learning.RouteLevelStartRequest


def appdb_session():
    from app.db import session_scope
    return session_scope()


def _q(i: int, text: str, q_type: str, role: str) -> dict:
    return {"index": i, "text": text, "q_type": q_type, "role": role}


def _level_payload(questions: list[dict], started_qa: dict | None = None) -> dict:
    return {
        "questions": questions,
        "teaser_question": {"text": "你已知道A负责X；但它是如何与B协作的？"},
        "pretest_question": {"text": "在开始前先猜猜：…", "q_type": "what"},
        "answer_len_cap": 500,
        "started_qa": dict(started_qa or {}),
    }


async def _seed_project(user_id: str = "__p5_route_api__",
                        with_l0: bool = True) -> tuple[str, str, str, str | None]:
    """seed app_user + material + code_project + qa_session + L0 根（depth=0）。

    返回 (project_id, material_id, session_id, l0_qa_id|None)。
    """
    async with appdb_session() as s:
        s.add(AppUser(user_id=user_id))
        await s.flush()
        mat = LearningMaterial(user_id=user_id, title="mini-repo 全景报告",
                               content="# 报告", content_plain="报告", size_bytes=16)
        s.add(mat)
        await s.flush()
        material_id = str(mat.material_id)
        proj = CodeProject(material_id=material_id, user_id=user_id, name="mini-repo",
                           source_type="zip", source_ref="mini_repo.zip", status="done",
                           stage_progress={}, stats={}, session_id=None)
        s.add(proj)
        await s.flush()
        pid = str(proj.project_id)
        sess = QASession(user_id=user_id, domain_tag="project:mini-repo")
        s.add(sess)
        await s.flush()
        session_id = str(sess.session_id)
        l0_qa_id = None
        if with_l0:
            qa = QAStep(session_id=sess.session_id, question="mini-repo", answer="# 报告",
                        status="waiting", depth=0, material_id=material_id)
            s.add(qa)
            await s.flush()
            l0_qa_id = str(qa.qa_id)
    return pid, material_id, session_id, l0_qa_id


async def _seed_route(pid: str, level_specs: list[dict]) -> str:
    """seed explore_route + 指定层（level_specs: [{level_index, payload, root_qa_id?, concepts?}]）。"""
    async with appdb_session() as s:
        route = ExploreRoute(project_id=pid, plan_version=1, rationale="test", planner="llm")
        s.add(route)
        await s.flush()
        rid = str(route.route_id)
        for spec in level_specs:
            s.add(ExploreRouteLevel(
                route_id=route.route_id, level_index=spec["level_index"],
                title=spec.get("title") or f"L{spec['level_index']} 层",
                guiding_question=spec["payload"]["questions"][0]["text"],
                target_concept_ids=spec.get("concepts") or [],
                target_concept_names=spec.get("concept_names") or [],
                root_qa_id=spec.get("root_qa_id"),
                payload=spec["payload"],
            ))
    return rid


async def _add_qa_step(session_id: str, question: str, checked: bool = False,
                       depth: int = 1, material_id: str | None = None,
                       parent_qa_id: str | None = None) -> str:
    async with appdb_session() as s:
        qa = QAStep(session_id=session_id, question=question, answer="ans",
                    status="waiting", depth=depth, checked=checked,
                    material_id=material_id, parent_qa_id=parent_qa_id)
        s.add(qa)
        await s.flush()
        return str(qa.qa_id)


async def _level_row(pid: str, level_index: int) -> ExploreRouteLevel:
    async with appdb_session() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid))).scalar_one()
        return (await s.execute(
            select(ExploreRouteLevel).where(
                ExploreRouteLevel.route_id == route.route_id,
                ExploreRouteLevel.level_index == level_index))).scalar_one()


@pytest.fixture
def fake_seam(monkeypatch):
    """_drilldown_via_qa fake：记录调用 + 照 fork_child 语义真实落一行 QAStep
    （真实 seam 会 fork_child 落库 —— fake 不落库会让幂等回读/L2 父锚查不到行）。"""
    calls: list[dict] = []

    async def _fake(parent_qa_id, session_id, question, concept_id):
        calls.append({"parent_qa_id": parent_qa_id, "session_id": session_id,
                      "question": question, "concept_id": concept_id})
        async with appdb_session() as s:
            parent = (await s.execute(
                select(QAStep).where(QAStep.qa_id == parent_qa_id))).scalar_one()
            child = QAStep(session_id=parent.session_id, parent_qa_id=parent.qa_id,
                           question=question, status="generating",
                           depth=parent.depth + 1, material_id=parent.material_id)
            s.add(child)
            await s.flush()
            return {"qa_id": str(child.qa_id), "session_id": str(parent.session_id),
                    "question": question}

    monkeypatch.setattr(route_service, "_drilldown_via_qa", _fake)
    return calls


# ---------------------------------------------------------------------------
# MH-6：GET route 契约 + 状态派生
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_route_contract(mem_db, fake_seam):
    """未规划 404；已规划 200：status pending/active/passed、questions[].checked、progress 数字。"""
    pid, material_id, session_id, _l0 = await _seed_project()

    # 未规划 → 404
    with pytest.raises(HTTPException) as ei:
        await routes_learning.get_route(pid)
    assert ei.value.status_code == 404
    assert ei.value.detail == "route not ready"

    # 已规划：L1 pending / L2 active（已启动未 checked）/ L3 passed（2 槽勾）/
    # L4 passed（2 槽勾 —— P6 checkpoint 语义，概念 understood 不再参与判分）
    qa_a = await _add_qa_step(session_id, "L2 主线", checked=False, material_id=material_id)
    qa_b = await _add_qa_step(session_id, "L3 主线", checked=True, material_id=material_id)
    qa_b2 = await _add_qa_step(session_id, "L3 支线1", checked=True, material_id=material_id)
    qa_c = await _add_qa_step(session_id, "L4 主线", checked=True, material_id=material_id)
    qa_d = await _add_qa_step(session_id, "L4 支线1", checked=True, material_id=material_id)
    c1, c2 = str(uuid.uuid4()), str(uuid.uuid4())
    async with appdb_session() as s:
        s.add(ConceptNode(concept_id=c1, canonical_name="概念一", understood=True))
        s.add(ConceptNode(concept_id=c2, canonical_name="概念二", understood=False))
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
        {"level_index": 2,
         "payload": _level_payload([_q(0, "L2 主线", "how", "primary"),
                                    _q(1, "L2 支线1", "where", "fork"),
                                    _q(2, "L2 支线2", "why", "fork")],
                                   started_qa={"0": qa_a})},
        {"level_index": 3, "root_qa_id": qa_b,
         "payload": _level_payload([_q(0, "L3 主线", "how", "primary"),
                                    _q(1, "L3 支线1", "why", "fork"),
                                    _q(2, "L3 支线2", "what-if", "fork")],
                                   started_qa={"0": qa_b, "1": qa_b2})},
        {"level_index": 4, "concepts": [c1, c2], "concept_names": ["概念一", "概念二"],
         "payload": _level_payload([_q(0, "L4 主线", "learner", "primary"),
                                    _q(1, "L4 支线1", "tradeoff", "fork"),
                                    _q(2, "L4 支线2", "what-if", "fork")],
                                   started_qa={"0": qa_c, "1": qa_d})},
    ])

    result = await routes_learning.get_route(pid)
    assert result["project_id"] == pid
    assert result["material_id"] == material_id
    assert result["planner"] == "llm"
    levels = result["levels"]
    assert [lv["level_index"] for lv in levels] == [1, 2, 3, 4]
    assert [lv["status"] for lv in levels] == ["pending", "active", "passed", "passed"]
    # per-question checked（L3 主线 checked=True）
    l2_q0 = next(q for q in levels[1]["questions"] if q["index"] == 0)
    assert l2_q0["qa_id"] == qa_a and l2_q0["checked"] is False
    l3_q0 = next(q for q in levels[2]["questions"] if q["index"] == 0)
    assert l3_q0["qa_id"] == qa_b and l3_q0["checked"] is True
    l1_q0 = levels[0]["questions"][0]
    assert l1_q0["qa_id"] is None and l1_q0["checked"] is False
    # 顶层进度：12 题、5 已启动、4 已核对、2 层已通过（P6 增 checkpoints_passed）
    assert result["progress"] == {
        "levels_passed": 2, "levels_total": 4, "checkpoints_passed": 2,
        "questions_started": 5, "questions_checked": 4, "questions_total": 12,
    }
    # root_qa_id / started_at 透出
    assert levels[2]["root_qa_id"] == qa_b


def test_derive_level_status():
    """纯函数三态（P6 checkpoint 规则：3题≥2对，P5 临时规则断言同步——先例：P5 对 P4 桩断言同步）。"""
    f = route_service.derive_level_status
    assert f({}, {}) == "pending"
    assert f({"0": "qa"}, {}) == "active"
    assert f({"0": "qa1", "1": "qa2"}, {"qa1": True, "qa2": True}) == "passed"
    assert f({"0": "qa1", "1": "qa2"}, {"qa1": True}) == "active"
    # 主线未勾 + 支线 2 勾 → passed（checked 单信号，与槽位顺序无关）
    assert f({"0": "qa1", "1": "qa2", "2": "qa3"},
             {"qa2": True, "qa3": True}) == "passed"
    # threshold/slots 显式参数仍可调（纯函数契约）
    assert f({"0": "qa1"}, {"qa1": True}, threshold=1) == "passed"
    assert f({"0": "qa1", "1": "qa2", "2": "qa3"},
             {"qa1": True, "qa2": True}, slots=2) == "passed"


# ---------------------------------------------------------------------------
# MH-5：start=drilldown
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_start_l1_drills_from_l0_root(mem_db, fake_seam):
    """start L1 对 L0 根（depth=0）fork：parent==L0 id、root_qa_id/started_at/started_qa 落库。"""
    pid, material_id, session_id, l0_qa_id = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])

    res = await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    assert res["already_started"] is False
    assert res["parent_qa_id"] == l0_qa_id
    assert res["session_id"] == session_id
    assert res["question"] == "L1 主线"
    assert fake_seam[0]["parent_qa_id"] == l0_qa_id

    lv = await _level_row(pid, 1)
    assert str(lv.root_qa_id) == res["qa_id"]
    assert lv.started_at is not None
    assert lv.payload["started_qa"]["0"] == res["qa_id"]


@pytest.mark.asyncio
async def test_start_l2_requires_prev_started(mem_db, fake_seam):
    """L2+ 对上一层 root_qa_id fork：未开始 → 409；seed prev.root_qa_id 后 → 200。"""
    pid, material_id, session_id, _l0 = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
        {"level_index": 2,
         "payload": _level_payload([_q(0, "L2 主线", "how", "primary"),
                                    _q(1, "L2 支线1", "where", "fork"),
                                    _q(2, "L2 支线2", "why", "fork")])},
    ])

    with pytest.raises(HTTPException) as ei:
        await routes_learning.start_route(pid, 2, RouteLevelStartRequest())
    assert ei.value.status_code == 409
    assert ei.value.detail == "previous level not started"
    assert fake_seam == []

    # L1 未真正"启动"过 qa_step 也可用既有 qa 行作 root（树内已存在的层）
    prev_root = await _add_qa_step(session_id, "L1 主线", depth=1, material_id=material_id)
    async with appdb_session() as s:
        lv1 = await _level_row(pid, 1)  # detached 读 → 重开 session 更新
    async with appdb_session() as s:
        lv = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.id == lv1.id))).scalar_one()
        lv.root_qa_id = prev_root
    res = await routes_learning.start_route(pid, 2, RouteLevelStartRequest())
    assert res["parent_qa_id"] == prev_root
    assert fake_seam[0]["parent_qa_id"] == prev_root


@pytest.mark.asyncio
async def test_start_l1_without_report_root_409(mem_db, fake_seam):
    """A2 兜底：L0 根缺失 → 409 "report root not ready"（前端提示重试）。"""
    pid, _mid, _sid, _l0 = await _seed_project(with_l0=False)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])
    with pytest.raises(HTTPException) as ei:
        await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    assert ei.value.status_code == 409
    assert ei.value.detail == "report root not ready"


@pytest.mark.asyncio
async def test_start_same_question_idempotent(mem_db, fake_seam):
    """二次 start 同题 → 同 qa_id、already_started=True、seam 只调用一次（无重复 fork）。"""
    pid, material_id, session_id, l0_qa_id = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])
    first = await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    second = await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    assert second["qa_id"] == first["qa_id"]
    assert second["already_started"] is True
    assert len(fake_seam) == 1  # 只 fork 过一次


@pytest.mark.asyncio
async def test_start_fork_question_keeps_root(mem_db, fake_seam):
    """question_index=2 → started_qa["2"] 写入、root_qa_id 不变（支线不夺主线）。"""
    pid, material_id, session_id, l0_qa_id = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])
    first = await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    root_before = (await _level_row(pid, 1)).root_qa_id
    started_at_before = (await _level_row(pid, 1)).started_at

    second = await routes_learning.start_route(pid, 1, RouteLevelStartRequest(question_index=2))
    assert second["question_index"] == 2
    assert second["already_started"] is False

    lv = await _level_row(pid, 1)
    assert str(lv.root_qa_id) == root_before == first["qa_id"]
    assert lv.started_at == started_at_before
    assert lv.payload["started_qa"] == {"0": first["qa_id"], "2": second["qa_id"]}


@pytest.mark.asyncio
async def test_start_question_text_override_primary(mem_db, fake_seam):
    """question_text 只在 primary 生效（R2 L4 学习者自拟）；支线覆写无效。"""
    pid, material_id, session_id, l0_qa_id = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])
    res = await routes_learning.start_route(
        pid, 1, RouteLevelStartRequest(question_text="我最想搞懂模块划分"))
    assert res["question"] == "我最想搞懂模块划分"
    assert fake_seam[0]["question"] == "我最想搞懂模块划分"

    res2 = await routes_learning.start_route(
        pid, 1, RouteLevelStartRequest(question_index=1, question_text="试图覆盖支线"))
    assert res2["question"] == "L1 支线1"  # 支线不受覆写
    assert fake_seam[1]["question"] == "L1 支线1"


@pytest.mark.asyncio
async def test_start_depth_limit_422(mem_db, monkeypatch):
    """DepthLimitReached → 端点 422 换算。"""
    from app.qastep import DepthLimitReached

    pid, _mid, _sid, _l0 = await _seed_project(with_l0=True)
    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])

    async def _boom(parent_qa_id, session_id, question, concept_id):
        raise DepthLimitReached("explore depth limit reached (max 6)")

    monkeypatch.setattr(route_service, "_drilldown_via_qa", _boom)
    with pytest.raises(HTTPException) as ei:
        await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    assert ei.value.status_code == 422
    assert "depth limit" in ei.value.detail


@pytest.mark.asyncio
async def test_start_uses_target_concept_uuid(mem_db, fake_seam):
    """concept_id 取首个 UUID 形状目标概念；非 UUID（空串）跳过不炸。"""
    pid, material_id, session_id, l0_qa_id = await _seed_project(with_l0=True)
    cid = str(uuid.uuid4())
    await _seed_route(pid, [
        {"level_index": 1, "concepts": [cid], "concept_names": ["概念一"],
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
        {"level_index": 2,
         "payload": _level_payload([_q(0, "L2 主线", "how", "primary"),
                                    _q(1, "L2 支线1", "where", "fork"),
                                    _q(2, "L2 支线2", "why", "fork")])},
    ])
    await routes_learning.start_route(pid, 1, RouteLevelStartRequest())
    assert fake_seam[0]["concept_id"] == cid

    # L2（无概念）→ 空串，fork_child 对非 UUID 跳过建边
    prev_root = (await _level_row(pid, 1)).root_qa_id
    await routes_learning.start_route(pid, 2, RouteLevelStartRequest())
    assert fake_seam[1]["concept_id"] == ""
    assert fake_seam[1]["parent_qa_id"] == str(prev_root)


@pytest.mark.asyncio
async def test_get_route_404_chain(mem_db, fake_seam):
    """project 不存在 → 404；route 缺失 → 404；level 越界 → 404。"""
    pid, _mid, _sid, _l0 = await _seed_project(with_l0=True)
    with pytest.raises(HTTPException) as ei:
        await routes_learning.get_route(str(uuid.uuid4()))
    assert ei.value.status_code == 404

    await _seed_route(pid, [
        {"level_index": 1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线1", "where", "fork"),
                                    _q(2, "L1 支线2", "why", "fork")])},
    ])
    with pytest.raises(HTTPException) as ei:
        await routes_learning.start_route(pid, 9, RouteLevelStartRequest())
    assert ei.value.status_code == 404
    with pytest.raises(HTTPException) as ei:
        await routes_learning.start_route(pid, 1, RouteLevelStartRequest(question_index=99))
    assert ei.value.status_code == 404
