"""画像 route_mastery 测试（P6 Task 3，MH-3 / CLO-01 / R8）。

直呼端点函数 + mem_db（照 test_route_api.py / test_route_checkpoint.py 约定）。
覆盖：get_route_mastery 分层形状（status/score/fading/remediation）、多项目聚合
（一有一无）、profile 端点读侧合并（mastered/weak 原样 + route_mastery 携带）、
合并失败不炸画像读取（ORCH-6 绝不阻塞语义）。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.api import routes_memory
from app.db import session_scope
from app.learning import route_mastery
from app.models.tables import (
    AppUser, CodeProject, ExploreRoute, ExploreRouteLevel, LearningMaterial,
    QAStep, QASession, UserProfile,
)


# —— 夹具辅助（seed 模式照 test_route_checkpoint.py） ——

def _q(i: int, text: str) -> dict:
    return {"index": i, "text": text, "q_type": "what",
            "role": "primary" if i == 0 else "fork"}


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


async def _seed_project(user_id: str, name: str) -> str:
    """seed app_user(幂等) + material + code_project(status=done) + qa_session；返回 project_id。"""
    async with session_scope() as s:
        if (await s.execute(
            select(AppUser).where(AppUser.user_id == user_id)
        )).scalar_one_or_none() is None:
            s.add(AppUser(user_id=user_id))
            await s.flush()
        mat = LearningMaterial(user_id=user_id, title=f"{name} 全景报告",
                               content="# 报告", content_plain="报告", size_bytes=16)
        s.add(mat)
        await s.flush()
        proj = CodeProject(material_id=str(mat.material_id), user_id=user_id, name=name,
                           source_type="zip", source_ref=f"{name}.zip", status="done",
                           stage_progress={}, stats={}, session_id=None)
        s.add(proj)
        await s.flush()
        sess = QASession(user_id=user_id, domain_tag=f"project:{name}")
        s.add(sess)
        await s.flush()
        return str(proj.project_id)


async def _seed_route_with_level(pid: str, level_index: int, session_id: str,
                                 material_id: str, checked_slots: list[int],
                                 *, remediation: dict | None = None,
                                 total_slots: int = 3) -> None:
    """seed 路线（首个调用建 ExploreRoute）+ 一个已启动层（全槽启动、checked_slots 勾选）。"""
    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one_or_none()
        if route is None:
            route = ExploreRoute(project_id=pid, plan_version=1, rationale="test",
                                 planner="llm")
            s.add(route)
            await s.flush()
        started_qa: dict[str, str] = {}
        for i in range(total_slots):
            qa = QAStep(session_id=session_id,
                        question=f"L{level_index} 题{i}", answer="ans",
                        status="waiting", depth=1, checked=(i in checked_slots),
                        material_id=material_id)
            s.add(qa)
            await s.flush()
            started_qa[str(i)] = str(qa.qa_id)
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=level_index,
            title=f"L{level_index} 层",
            guiding_question=f"L{level_index} 题0",
            target_concept_ids=[], target_concept_names=[],
            root_qa_id=started_qa["0"],
            payload=_level_payload([_q(i, f"L{level_index} 题{i}")
                                    for i in range(total_slots)],
                                   started_qa=started_qa, remediation=remediation),
        ))


async def _seed_profile(user_id: str) -> None:
    """seed UserProfile 行绕过 LLM refresh（mastered/weak 罐头内容供原样断言）。"""
    async with session_scope() as s:
        s.add(UserProfile(
            user_id=user_id,
            profile={"mastered": ["检索增强生成"], "weak": ["向量数据库"],
                     "interests": [], "recommendation": "罐头建议", "summary": "罐头总结"},
            qa_count=0, concept_count=2, version=1,
        ))


# ---------------------------------------------------------------------------
# get_route_mastery：分层形状
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_route_mastery_shape(mem_db):
    """seed L1 passed(2/3) + L2 passed 首轮(3/3) + L3 带 remediation → 分层 status/score/fading。"""
    uid = "__p6_mastery_shape__"
    pid = await _seed_project(uid, "shape-repo")
    # session: 单会话，用真实 session_id —— 简化：每个层建独立 QAStep 需同会话；
    # _seed_route_with_level 直接传 session_id 字符串。
    from app.models.tables import QASession
    async with session_scope() as s:
        sess = (await s.execute(
            select(QASession).where(QASession.user_id == uid))).scalar_one()
        session_id = str(sess.session_id)

    # 需要 material_id：从库里读回
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.user_id == uid))).scalar_one()
        material_id = str(mat.material_id)

    await _seed_route_with_level(pid, 1, session_id, material_id, checked_slots=[0, 1])
    await _seed_route_with_level(pid, 2, session_id, material_id, checked_slots=[0, 1, 2])
    # L3：2/3 过线（derive 只看 checked → passed）但带 remediation
    # （补救破坏首轮性 → L4 不激活 fading；status 仍 mastered，R6 判分单信号）
    await _seed_route_with_level(pid, 3, session_id, material_id, checked_slots=[0, 1],
                                 remediation={"qa_id": str(uuid.uuid4()),
                                              "concept_name": "模块A",
                                              "created_at": "2026-11-04T00:00:00"})
    # L4：未启动 → pending
    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid))).scalar_one()
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=4, title="L4 层",
            guiding_question="L4 题0", target_concept_ids=[], target_concept_names=[],
            root_qa_id=None,
            payload=_level_payload([_q(i, f"L4 题{i}") for i in range(3)]),
        ))

    m = await route_mastery.get_route_mastery(pid)
    assert m is not None
    assert m["project_id"] == pid
    assert m["name"] == "shape-repo"
    assert m["planner"] == "llm"
    assert m["levels_passed"] == 3
    assert m["route_complete"] is False          # L4 pending
    # L1：mastered + score 2 + 无 fading + 无 remediation
    l1 = m["levels"]["1"]
    assert l1["status"] == "mastered"
    assert l1["checkpoint_score"] == 2
    assert l1["fading"]["active"] is False
    assert l1["remediation"] is None
    # L2：mastered + score 3
    assert m["levels"]["2"]["status"] == "mastered"
    assert m["levels"]["2"]["checkpoint_score"] == 3
    # L3：open 判定不因 remediation 改变（derive 只看 checked）→ mastered + score 2
    l3 = m["levels"]["3"]
    assert l3["status"] == "mastered"
    assert l3["checkpoint_score"] == 2
    assert l3["remediation"]["concept_name"] == "模块A"
    assert l3["fading"] == {"active": True, "based_on": [1, 2]}
    # L4：pending → open + fading 不激活（L3 带 remediation 破坏首轮连续性）
    l4 = m["levels"]["4"]
    assert l4["status"] == "open"
    assert l4["checkpoint_score"] == 0
    assert l4["fading"]["active"] is False
    # first_pass_streak：L1、L2 首轮过 → 2（L3 带 remediation 截断）
    assert m["first_pass_streak"] == 2


@pytest.mark.asyncio
async def test_get_route_mastery_no_route(mem_db):
    """无路线项目 → get_route_mastery 返回 None（端点层不炸）。"""
    uid = "__p6_mastery_noroute__"
    pid = await _seed_project(uid, "noroute-repo")
    assert await route_mastery.get_route_mastery(pid) is None


# ---------------------------------------------------------------------------
# collect_user_route_mastery：多项目聚合
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_collect_multi_project(mem_db):
    """两项目一有一无：有路线 → 完整形状；无路线 → {name, route: false}。"""
    uid = "__p6_mastery_multi__"
    pid_with = await _seed_project(uid, "with-route")
    pid_without = await _seed_project(uid, "without-route")

    async with session_scope() as s:
        # _seed_project 每项目各建 1 会话，取首个即可（层内 QAStep 只需挂在某会话下）
        sess = (await s.execute(
            select(QASession).where(QASession.user_id == uid))).scalars().first()
        session_id = str(sess.session_id)
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.user_id == uid)
        )).scalars().first()
        material_id = str(mat.material_id)
    await _seed_route_with_level(pid_with, 1, session_id, material_id,
                                 checked_slots=[0, 1])

    out = await route_mastery.collect_user_route_mastery(uid)
    assert set(out.keys()) == {pid_with, pid_without}
    # 有路线项目：完整掌握度形状
    full = out[pid_with]
    assert full["name"] == "with-route"
    assert full["levels_passed"] == 1
    assert full["levels"]["1"]["status"] == "mastered"
    # 无路线项目：route=false 兜底形状
    bare = out[pid_without]
    assert bare == {"name": "without-route", "route": False}


# ---------------------------------------------------------------------------
# profile 端点读侧合并（ORCH-6）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_profile_response_contains_route_mastery(mem_db):
    """直呼 get_profile 端点函数：响应含 route_mastery 且 mastered/weak 原样保留。"""
    uid = "__p6_mastery_profile__"
    pid = await _seed_project(uid, "profile-repo")
    async with session_scope() as s:
        sess = (await s.execute(
            select(QASession).where(QASession.user_id == uid))).scalar_one()
        session_id = str(sess.session_id)
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.user_id == uid))).scalar_one()
        material_id = str(mat.material_id)
    await _seed_route_with_level(pid, 1, session_id, material_id, checked_slots=[0, 1])
    await _seed_profile(uid)

    resp = await routes_memory.get_profile(uid)
    assert resp["user_id"] == uid
    # 画像原有字段原样
    assert resp["profile"]["mastered"] == ["检索增强生成"]
    assert resp["profile"]["weak"] == ["向量数据库"]
    assert resp["profile"]["summary"] == "罐头总结"
    # route_mastery 合并块
    rm = resp["route_mastery"]
    assert pid in rm
    assert rm[pid]["name"] == "profile-repo"
    assert rm[pid]["levels"]["1"]["status"] == "mastered"
    assert rm[pid]["levels_passed"] == 1


@pytest.mark.asyncio
async def test_profile_survives_mastery_failure(mem_db, monkeypatch):
    """collect 抛 RuntimeError → 端点仍返回画像（route_mastery 缺省），绝不阻塞读取。"""
    uid = "__p6_mastery_fail__"
    await _seed_project(uid, "fail-repo")
    await _seed_profile(uid)

    async def _bomb(user_id):
        raise RuntimeError("fake mastery bomb")

    monkeypatch.setattr(route_mastery, "collect_user_route_mastery", _bomb)

    resp = await routes_memory.get_profile(uid)
    assert resp["user_id"] == uid
    assert resp["profile"]["mastered"] == ["检索增强生成"]
    assert "route_mastery" not in resp or resp["route_mastery"] is None
