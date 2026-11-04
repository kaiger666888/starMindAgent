"""探索路线（Phase 5）测试：route_planner / 模板兜底 / validator 钳制。

- Task 1：ORM payload 往返（JSONB→sqlite JSON with_variant 无损）。
- Task 2：LLM 规划（mock backend，绝不真调网关）、模板兜底（MH-2）、validator 钳制、幂等、取消。

全部 hermetic（mem_db + monkeypatch LLM），照 test_ingest_api.py / conftest.py 约定。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.models.tables import (
    AppUser, CodeProject, ExploreRoute, ExploreRouteLevel, LearningMaterial,
)

# ---------------------------------------------------------------------------
# seed helpers（Task 2 各用例共用；保持最小行集，FK 全齐）
# ---------------------------------------------------------------------------

FULL_PAYLOAD = {
    "questions": [
        {"index": 0, "text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？",
         "q_type": "how", "role": "primary"},
        {"index": 1, "text": "模块 A 的职责边界在哪里？",
         "q_type": "where", "role": "fork"},
    ],
    "teaser_question": {"text": "你已知道A负责X；但它是如何与B协作的？", "anchored_on": ["A", "B"]},
    "pretest_question": {"text": "在开始前先猜猜：…", "q_type": "what"},
    "answer_len_cap": 500,
    "started_qa": {},
}


async def _seed_project(user_id: str = "__p5_planner__") -> tuple[str, str]:
    """seed app_user + learning_material + code_project，返回 (project_id, material_id)。"""
    async with appdb_session() as s:
        s.add(AppUser(user_id=user_id))
        await s.flush()
        mat = LearningMaterial(
            user_id=user_id, title="mini-repo 全景报告",
            content="# 报告\n\n正文", content_plain="报告 正文",
            size_bytes=64,
        )
        s.add(mat)
        await s.flush()
        proj = CodeProject(
            material_id=mat.material_id, user_id=user_id, name="mini-repo",
            source_type="zip", source_ref="mini_repo.zip", status="done",
            stage_progress={}, stats={}, session_id=str(uuid.uuid4()),
        )
        s.add(proj)
        await s.flush()
        return str(proj.project_id), str(mat.material_id)


def appdb_session():
    from app.db import session_scope
    return session_scope()


# ---------------------------------------------------------------------------
# Task 1：ORM 往返
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_orm_payload_roundtrip(mem_db):
    """explore_route.planner + explore_route_level.payload 落库重读无损（sqlite JSON 变体）。"""
    pid, _mid = await _seed_project()
    async with appdb_session() as s:
        route = ExploreRoute(project_id=pid, plan_version=1,
                             rationale="模板路线", planner="template")
        s.add(route)
        await s.flush()
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=1, title="L1 全景鸟瞰",
            guiding_question=FULL_PAYLOAD["questions"][0]["text"],
            target_concept_ids=["11111111-1111-1111-1111-111111111111"],
            target_concept_names=["模块A"],
            payload=dict(FULL_PAYLOAD),
        ))
        rid, rid_level = str(route.route_id), None

    async with appdb_session() as s:
        r = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one()
        assert r.planner == "template"
        lv = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == r.route_id)
        )).scalar_one()
        rid_level = str(lv.id)
        assert lv.payload == FULL_PAYLOAD          # dict 逐键相等（往返无损）
        assert lv.payload["started_qa"] == {}
        assert lv.target_concept_ids[0] == "11111111-1111-1111-1111-111111111111"
    assert rid and rid_level
