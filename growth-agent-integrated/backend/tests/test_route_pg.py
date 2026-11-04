"""探索路线 PG16 集成测试（opt-in，照 test_retrieval_db.py 约定）。

启用方式（默认 skip，CI / 无 PG 环境安全）：
    P5_DB_TESTS=1 python -m pytest tests/test_route_pg.py -q

- PG16：docker 容器 growth-agent-db-1 的 growth_agent_test 库（dev_test_stack.sh 已建，
  迁移至 010；011 由本文件用例幂等应用 —— 连跑两次不报错即 MH-8 的幂等门）。
- 数据按 user_id='__p5_db_test__' 标记插入，teardown CASCADE 清除（幂等，不留脏数据）。
- 覆盖：① 011 迁移幂等重放 ×2 + information_schema 查得 payload/planner 两列
  ② explore_route_level.payload JSONB 全形状往返无损 + explore_route.planner 落库。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("P5_DB_TESTS") != "1",
    reason="opt-in DB 集成：设 P5_DB_TESTS=1 启用（PG16 测试库）",
)

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.models.tables import (
    AppUser, CodeProject, ExploreRoute, ExploreRouteLevel, LearningMaterial,
)

# 127.0.0.1 而非 localhost：Windows 下 asyncpg 逐个尝试 ::1 先超时（P3 实测 21s/连接）
PG_URL = "postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test"
PROBE_USER = "__p5_db_test__"
MIGRATION_011 = Path(__file__).parent.parent / "migrations" / "011_route_payload.sql"

FULL_PAYLOAD = {
    "questions": [
        {"index": 0, "text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？",
         "q_type": "how", "role": "primary"},
        {"index": 1, "text": "app/ingest 模块的职责是什么？", "q_type": "where", "role": "fork"},
        {"index": 2, "text": "为什么要这样分层？", "q_type": "why", "role": "fork"},
    ],
    "teaser_question": {"text": "你已知道导入负责建档；但它是如何与检索协作的？",
                        "anchored_on": ["导入", "检索"]},
    "pretest_question": {"text": "在开始前先猜猜：最核心的模块是哪个？", "q_type": "what"},
    "answer_len_cap": 500,
    "started_qa": {"0": "22222222-2222-2222-2222-222222222222"},
}


async def _apply_011(engine) -> None:
    """011 内容经 text() 逐句执行（全幂等：ADD COLUMN IF NOT EXISTS）。

    先剥注释行再按 ';' 切分 —— 首条 ALTER 前有文件头注释，不能整块跳过。
    """
    body = "\n".join(ln for ln in MIGRATION_011.read_text(encoding="utf-8").splitlines()
                     if not ln.strip().startswith("--"))
    stmts = [s.strip() for s in body.split(";") if s.strip()]
    assert len(stmts) == 2, f"011 应为两条 ALTER，实得 {len(stmts)}"
    async with engine.begin() as conn:
        for stmt in stmts:
            await conn.execute(text(stmt))


async def _wipe(engine) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": PROBE_USER})


@pytest.fixture
async def pg_db(monkeypatch):
    engine = create_async_engine(PG_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", maker)
    await _wipe(engine)  # 幂等清历史
    yield engine
    await _wipe(engine)
    monkeypatch.undo()
    await engine.dispose()


# ---------------------------------------------------------------------------
# MH-8：011 迁移幂等重放 + 双列就位
# ---------------------------------------------------------------------------

async def test_migration_011_idempotent_twice(pg_db):
    """011 连跑两次不报错；information_schema 查得 payload/planner 两列。"""
    await _apply_011(pg_db)  # 第 1 次（dev_test_stack.sh 可能已应用过 —— 幂等无害）
    await _apply_011(pg_db)  # 第 2 次：MH-8 幂等门（任何报错即失败）

    async with pg_db.begin() as conn:
        rows = (await conn.execute(text(
            "SELECT table_name, column_name, data_type FROM information_schema.columns "
            "WHERE table_name IN ('explore_route','explore_route_level') "
            "AND column_name IN ('planner','payload')"))).all()
    got = {(r[0], r[1], r[2]) for r in rows}
    assert ("explore_route_level", "payload", "jsonb") in got
    assert ("explore_route", "planner", "text") in got


# ---------------------------------------------------------------------------
# MH-8：PG JSONB payload 往返无损
# ---------------------------------------------------------------------------

async def test_pg_route_payload_roundtrip(pg_db):
    """插入 route(planner) + level(payload 全形状) → ORM 读回 dict 相等。"""
    await _apply_011(pg_db)
    async with pg_db.begin() as conn:
        await conn.execute(text(
            "INSERT INTO app_user (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
            {"u": PROBE_USER})
        mid = (await conn.execute(text(
            "INSERT INTO learning_material (user_id, title, content, content_plain) "
            "VALUES (:u, :t, :c, :c) RETURNING material_id"),
            {"u": PROBE_USER, "t": "route-pg", "c": "# 报告"})).scalar_one()
        pid = (await conn.execute(text(
            "INSERT INTO code_project (material_id, user_id, name, source_type, status) "
            "VALUES (:m, :u, :n, 'zip', 'done') RETURNING project_id"),
            {"m": str(mid), "u": PROBE_USER, "n": "route-pg"})).scalar_one()

    async with app_db.session_scope() as s:
        route = ExploreRoute(project_id=str(pid), plan_version=1,
                             rationale="PG 往返", planner="template")
        s.add(route)
        await s.flush()
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=2, title="L2 架构地图",
            guiding_question=FULL_PAYLOAD["questions"][0]["text"],
            target_concept_ids=["33333333-3333-3333-3333-333333333333"],
            target_concept_names=["模块A", "模块B"],
            payload=dict(FULL_PAYLOAD),
        ))
        route_id = str(route.route_id)

    async with app_db.session_scope() as s:
        r = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.route_id == route_id))).scalar_one()
        assert r.planner == "template"            # planner 列（MH-2 判据）
        lv = (await s.execute(
            select(ExploreRouteLevel).where(
                ExploreRouteLevel.route_id == r.route_id,
                ExploreRouteLevel.level_index == 2))).scalar_one()
        assert lv.payload == FULL_PAYLOAD         # PG JSONB 往返逐键无损
        assert lv.payload["started_qa"] == {"0": "22222222-2222-2222-2222-222222222222"}
        assert lv.payload["questions"][0]["q_type"] == "how"
        assert lv.payload["answer_len_cap"] == 500
