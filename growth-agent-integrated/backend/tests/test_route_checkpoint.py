"""checkpoint 规则测试（P6 Task 1，MH-1）：3题≥2对判分 + fading + remediation。

直呼端点函数 + mem_db + fake seam（照 test_route_api.py 约定，绕开 TestClient）。
覆盖：checkpoint_score 表驱动 / derive 三态经 score 判定 / compute_fading 表 /
remediate 幂等与 409 / 概念挑选偏向未掌握 / fading 持久化 + 骨架后缀 / 不锁死。
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api import routes_learning
from app.db import session_scope
from app.learning import route_mastery, route_service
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


def _level_payload(questions: list[dict], started_qa: dict | None = None,
                   remediation: dict | None = None) -> dict:
    payload = {
        "questions": questions,
        "teaser_question": {"text": "你已知道A负责X；但它是如何与B协作的？"},
        "pretest_question": {"text": "在开始前先猜猜：…", "q_type": "what"},
        "answer_len_cap": 500,
        "started_qa": dict(started_qa or {}),
    }
    if remediation is not None:
        payload["remediation"] = remediation
    return payload


async def _seed_project(user_id: str = "__p6_checkpoint__",
                        with_l0: bool = True) -> tuple[str, str, str, str | None]:
    """seed app_user + material + code_project + qa_session + L0 根（depth=0）。"""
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
                       depth: int = 1, material_id: str | None = None) -> str:
    async with appdb_session() as s:
        qa = QAStep(session_id=session_id, question=question, answer="ans",
                    status="waiting", depth=depth, checked=checked,
                    material_id=material_id)
        s.add(qa)
        await s.flush()
        return str(qa.qa_id)


async def _seed_checkpoint_level(pid: str, level_index: int, session_id: str,
                                 material_id: str, checked_slots: list[int],
                                 *, concepts: list[str] | None = None,
                                 concept_names: list[str] | None = None,
                                 remediation: dict | None = None,
                                 total_slots: int = 3) -> None:
    """seed 一个已启动层：total_slots 题全启动、checked_slots 勾选（checkpoint 夹具）。"""
    started_qa: dict[str, str] = {}
    for i in range(total_slots):
        qa_id = await _add_qa_step(session_id, f"L{level_index} 题{i}",
                                   checked=(i in checked_slots), material_id=material_id)
        started_qa[str(i)] = qa_id
    await _seed_route(pid, [{
        "level_index": level_index,
        "root_qa_id": started_qa["0"],
        "concepts": concepts or [],
        "concept_names": concept_names or [],
        "payload": _level_payload(
            [_q(i, f"L{level_index} 题{i}", "what", "primary" if i == 0 else "fork")
             for i in range(total_slots)],
            started_qa=started_qa, remediation=remediation),
    }])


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
    （remediate 与 start 共用本 seam；不落库会让 remediation 幂等回读查不到行）。"""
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
# 纯函数表驱动
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("started,checked,expected", [
    ({}, {}, 0),                                                    # 无启动
    ({"0": "qa1", "1": "qa2", "2": "qa3"}, {}, 0),                  # 3 启动 0 勾
    ({"0": "qa1", "1": "qa2", "2": "qa3"},
     {"qa1": True, "qa2": True}, 2),                                # 3 启动 2 勾
    ({"0": "qa1", "1": "qa2", "2": "qa3"},
     {"qa1": True, "qa2": True, "qa3": True}, 3),                   # 3 启动 3 勾
    ({"0": "qa1", "1": "qa2", "2": "qa3"},
     {"qa2": True, "qa3": True}, 2),                                # 主线未勾 + 支线 2 勾
    ({"0": "qa1", "1": "qa2", "2": "qa3", "3": "qa4", "4": "qa5"},
     {"qa4": True, "qa5": True}, 0),                                # 5 题勾 3/4/5 号 → 只计前 3 槽
])
def test_checkpoint_score_table(started, checked, expected):
    """3 槽计分表：|{i ∈ {0,1,2} : started 且 checked}|。"""
    assert route_mastery.checkpoint_score(started, checked) == expected


def test_derive_status_checkpoint_rule():
    """pending/active/passed 经 score 判定（R6 3题≥2对，P5 临时规则退役）。"""
    f = route_service.derive_level_status
    assert f({}, {}) == "pending"
    assert f({"0": "qa1"}, {"qa1": True}) == "active"       # 1/3 未达线
    assert f({"0": "qa1", "1": "qa2"}, {"qa1": True, "qa2": True}) == "passed"  # 2/3
    assert f({"0": "qa1", "1": "qa2", "2": "qa3"},
             {"qa1": True, "qa3": True}) == "passed"        # 主线未勾 2/3 仍过
    # understood 不参与判分（ORCH-1 checked 单信号）
    assert f({"0": "qa1"}, {}) == "active"


def test_fading_table():
    """L1/L2 恒无 fading；L1+L2 首轮过 → L3 激活；补救破坏首轮性 / L1 未过 → 不激活。"""
    f = route_mastery.compute_fading
    # 只有 L1：L2 前驱不足
    assert f([{"level_index": 1, "status": "passed", "has_remediation": False}]) \
        == {1: {"active": False, "based_on": []}}
    # L1+L2 首轮过 → L3 激活（based_on = [1, 2]）
    ctx = [{"level_index": i, "status": "passed", "has_remediation": False}
           for i in (1, 2, 3)]
    out = f(ctx)
    assert out[3] == {"active": True, "based_on": [1, 2]}
    assert out[1]["active"] is False and out[2]["active"] is False
    # L2 带 remediation（首轮性破坏）→ L3 不激活
    ctx = [{"level_index": 1, "status": "passed", "has_remediation": False},
           {"level_index": 2, "status": "passed", "has_remediation": True},
           {"level_index": 3, "status": "active", "has_remediation": False}]
    assert f(ctx)[3]["active"] is False
    # L1 未过 → L3 不激活
    ctx = [{"level_index": 1, "status": "active", "has_remediation": False},
           {"level_index": 2, "status": "passed", "has_remediation": False},
           {"level_index": 3, "status": "pending", "has_remediation": False}]
    assert f(ctx)[3]["active"] is False
    # L4：L2+L3 首轮过 → 激活
    ctx = [{"level_index": 2, "status": "passed", "has_remediation": False},
           {"level_index": 3, "status": "passed", "has_remediation": False},
           {"level_index": 4, "status": "pending", "has_remediation": False}]
    assert f(ctx)[4] == {"active": True, "based_on": [2, 3]}


# ---------------------------------------------------------------------------
# remediate 端点（幂等 / 409 / 概念挑选）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_remediate_idempotent(mem_db, fake_seam):
    """补救 fork 落 payload.remediation；二次调用 already_created=True 同 qa_id、不重复 fork。"""
    pid, material_id, session_id, _l0 = await _seed_project()
    await _seed_checkpoint_level(pid, 1, session_id, material_id, checked_slots=[0])
    lv = await _level_row(pid, 1)
    assert str(lv.root_qa_id)  # 层已启动

    first = await routes_learning.remediate_route_level(pid, 1)
    assert first["already_created"] is False
    assert first["parent_qa_id"] == str(lv.root_qa_id)
    assert len(fake_seam) == 1

    lv2 = await _level_row(pid, 1)
    assert lv2.payload["remediation"]["qa_id"] == first["qa_id"]
    assert lv2.payload["remediation"]["created_at"]
    assert lv2.payload["remediation"]["concept_name"] is not None

    second = await routes_learning.remediate_route_level(pid, 1)
    assert second["already_created"] is True
    assert second["qa_id"] == first["qa_id"]
    assert len(fake_seam) == 1  # 幂等：不重复 fork


@pytest.mark.asyncio
async def test_remediate_requires_started_level(mem_db, fake_seam):
    """层未启动（root_qa_id 缺失）→ 409 "level not started"；fork 不发生。"""
    pid, material_id, session_id, _l0 = await _seed_project()
    await _seed_route(pid, [{
        "level_index": 2,
        "payload": _level_payload([_q(0, "L2 主线", "what", "primary"),
                                   _q(1, "L2 支线", "why", "fork"),
                                   _q(2, "L2 支线2", "how", "fork")]),
    }])
    with pytest.raises(HTTPException) as ei:
        await routes_learning.remediate_route_level(pid, 2)
    assert ei.value.status_code == 409
    assert ei.value.detail == "level not started"
    assert fake_seam == []


@pytest.mark.asyncio
async def test_remediate_concept_prefers_unmastered(mem_db, fake_seam):
    """概念挑选：首个未 understood 的 UUID 目标概念；非 UUID / 无概念 → 空串不炸。"""
    pid, material_id, session_id, _l0 = await _seed_project()
    c1, c2, c3 = str(uuid.uuid4()), str(uuid.uuid4()), "not-a-uuid"
    async with appdb_session() as s:
        s.add(ConceptNode(concept_id=c1, canonical_name="已懂概念", understood=True))
        s.add(ConceptNode(concept_id=c2, canonical_name="没懂概念", understood=False))
    await _seed_checkpoint_level(
        pid, 1, session_id, material_id, checked_slots=[0],
        concepts=[c1, c2, c3], concept_names=["已懂概念", "没懂概念", "无效id"])

    res = await routes_learning.remediate_route_level(pid, 1)
    assert res["concept_id"] == c2                # 首个未 understood 的 UUID
    assert res["concept_name"] == "没懂概念"
    assert fake_seam[0]["concept_id"] == c2
    lv = await _level_row(pid, 1)
    assert lv.payload["remediation"]["concept_name"] == "没懂概念"

    # 无目标概念层：concept_id 空串（fork_child 跳过建边不炸），问句回退层引导问题
    pid2, _m2, sid2, _l0b = await _seed_project(user_id="__p6_checkpoint_b__")
    await _seed_checkpoint_level(pid2, 1, sid2, _m2, checked_slots=[0])
    res2 = await routes_learning.remediate_route_level(pid2, 1)
    assert res2["concept_id"] == ""
    assert res2["concept_name"] == ""
    assert fake_seam[1]["question"].startswith("补救下钻：")


# ---------------------------------------------------------------------------
# fading 钩子（start 路径）与不锁死
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_start_with_fading_persists_flag_and_suffix(mem_db, fake_seam):
    """L1+L2 首轮过 → start L3：payload.fading 落库 + 问句带骨架后缀；对照组（L2 有补救）无。"""
    # 组 1：L1/L2 首轮过（2/3、无补救）→ L3 fading 激活
    pid, material_id, session_id, l0 = await _seed_project()
    specs = []
    for idx in (1, 2):
        started = {}
        for i in range(3):
            started[str(i)] = await _add_qa_step(session_id, f"L{idx} 题{i}",
                                                 checked=(i < 2), material_id=material_id)
        specs.append({
            "level_index": idx, "root_qa_id": started["0"],
            "payload": _level_payload(
                [_q(i, f"L{idx} 题{i}", "what", "primary" if i == 0 else "fork")
                 for i in range(3)],
                started_qa=started),
        })
    specs.append({
        "level_index": 3,
        "payload": _level_payload([_q(0, "L3 主线", "what", "primary"),
                                   _q(1, "L3 支线", "why", "fork"),
                                   _q(2, "L3 支线2", "how", "fork")]),
    })
    await _seed_route(pid, specs)

    res = await routes_learning.start_route(pid, 3, RouteLevelStartRequest())
    assert res["already_started"] is False
    assert fake_seam[-1]["question"].endswith(
        route_service._FADING_SKELETON_SUFFIX)   # 问句带骨架后缀
    lv3 = await _level_row(pid, 3)
    assert lv3.payload["fading"]["active"] is True
    assert lv3.payload["fading"]["based_on"] == [1, 2]
    # payload.questions 原文不被改写（仅当次 fork 问句拼后缀）
    assert lv3.payload["questions"][0]["text"] == "L3 主线"

    # 组 2（对照）：L2 带 remediation（首轮性破坏）→ L3 无 fading、问句无后缀
    pid2, m2, sid2, _l0b = await _seed_project(user_id="__p6_fading_ctrl__")
    specs2 = []
    for idx in (1, 2):
        started = {}
        for i in range(3):
            started[str(i)] = await _add_qa_step(sid2, f"L{idx}b 题{i}",
                                                 checked=(i < 2), material_id=m2)
        spec = {
            "level_index": idx, "root_qa_id": started["0"],
            "payload": _level_payload(
                [_q(i, f"L{idx}b 题{i}", "what", "primary" if i == 0 else "fork")
                 for i in range(3)],
                started_qa=started),
        }
        if idx == 2:
            spec["payload"]["remediation"] = {"qa_id": "fake", "created_at": "t",
                                              "concept_name": "x"}
        specs2.append(spec)
    specs2.append({
        "level_index": 3,
        "payload": _level_payload([_q(0, "L3 主线", "what", "primary"),
                                   _q(1, "L3 支线", "why", "fork"),
                                   _q(2, "L3 支线2", "how", "fork")]),
    })
    await _seed_route(pid2, specs2)
    res2 = await routes_learning.start_route(pid2, 3, RouteLevelStartRequest())
    assert res2["question"].endswith(route_service._FADING_SKELETON_SUFFIX) is False
    lv3b = await _level_row(pid2, 3)
    assert "fading" not in lv3b.payload


@pytest.mark.asyncio
async def test_next_level_startable_when_prev_not_passed(mem_db, fake_seam):
    """不锁死：L1 active（1/3、2 启动）→ start L2 仍 200；GET L1 带建议修复标记。"""
    pid, material_id, session_id, l0 = await _seed_project()
    qa1 = await _add_qa_step(session_id, "L1 主线", checked=True, material_id=material_id)
    qa2 = await _add_qa_step(session_id, "L1 支线", checked=False, material_id=material_id)
    await _seed_route(pid, [
        {"level_index": 1, "root_qa_id": qa1,
         "payload": _level_payload([_q(0, "L1 主线", "what", "primary"),
                                    _q(1, "L1 支线", "why", "fork"),
                                    _q(2, "L1 支线2", "how", "fork")],
                                   started_qa={"0": qa1, "1": qa2})},
        {"level_index": 2,
         "payload": _level_payload([_q(0, "L2 主线", "what", "primary"),
                                    _q(1, "L2 支线", "why", "fork"),
                                    _q(2, "L2 支线2", "how", "fork")])},
    ])

    # start L2 不被 L1 未过阻塞（409 链只剩「上一层已启动」语义）
    res = await routes_learning.start_route(pid, 2, RouteLevelStartRequest())
    assert res["already_started"] is False
    assert res["parent_qa_id"] == qa1
    assert len(fake_seam) == 1

    # GET 输出：L1 active + checkpoint 1/3 + suggest_remediation=true + failed_concepts
    out = await routes_learning.get_route(pid)
    l1 = out["levels"][0]
    assert l1["status"] == "active"
    assert l1["checkpoint"] == {"score": 1, "total": 3, "started_slots": [0, 1]}
    assert l1["suggest_remediation"] is True
    assert l1["remediation"] is None
    assert l1["fading"]["active"] is False
    assert out["progress"]["checkpoints_passed"] == 0
