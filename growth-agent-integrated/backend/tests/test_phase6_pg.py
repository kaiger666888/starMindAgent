"""Phase 6 PG16 集成测试（opt-in，照 test_route_pg.py 约定）。

启用方式（默认 skip，CI / 无 PG 环境安全）：
    P6_DB_TESTS=1 python -m pytest tests/test_phase6_pg.py -q

- PG16：docker 容器 growth-agent-db-1 的 growth_agent_test 库（dev_test_stack.sh 已建）。
- 012 由本文件用例幂等应用（dev_test_stack.sh 亦重放）——连跑两次不报错即 MH-8 幂等门。
- 数据按 user_id='__p6_db_test__' 标记插入，teardown CASCADE 清除（幂等，不留脏数据）。
- 覆盖：① 012 迁移幂等重放 ×2 + information_schema 查得 memory_card 3 新列
  ② 带新列 MemoryCard 行 PG 往返无损 ③ route_graph 真库查询形状（种子/三态/护栏）。
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("P6_DB_TESTS") != "1",
    reason="opt-in DB 集成：设 P6_DB_TESTS=1 启用（PG16 测试库）",
)

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.learning import route_graph
from app.models.tables import (
    AppUser, CodeProject, ConceptEdge, ConceptNode, ExploreRoute,
    ExploreRouteLevel, LearningMaterial, MemoryCard, QAStep, QASession,
)

# 127.0.0.1 而非 localhost：Windows 下 asyncpg 逐个尝试 ::1 先超时（P3 实测 21s/连接）
PG_URL = "postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test"
PROBE_USER = "__p6_db_test__"
MIGRATION_012 = Path(__file__).parent.parent / "migrations" / "012_route_cards.sql"


async def _apply_012(engine) -> None:
    """012 内容经 text() 逐句执行（全幂等：ADD COLUMN IF NOT EXISTS）。

    先剥注释行再按 ';' 切分 —— 文件头注释块不含分号内语句，切分后空语句被丢弃。
    """
    body = "\n".join(ln for ln in MIGRATION_012.read_text(encoding="utf-8").splitlines()
                     if not ln.strip().startswith("--"))
    stmts = [s.strip() for s in body.split(";") if s.strip()]
    assert len(stmts) == 3, f"012 应为三条 ALTER，实得 {len(stmts)}"
    async with engine.begin() as conn:
        for stmt in stmts:
            await conn.execute(text(stmt))


async def _wipe(engine) -> None:
    """CASCADE 清 app_user 挂链数据；concept_node 无 user_id 外键路径 → 按种子名单显式清。"""
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": PROBE_USER})
        await conn.execute(text(
            "DELETE FROM concept_node WHERE canonical_name IN ('pg-a','pg-b','pg-c')"))


@pytest.fixture
async def pg_db(monkeypatch):
    engine = create_async_engine(PG_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", maker)
    await _apply_012(engine)   # 幂等：容器可能尚未应用 012（dev_test_stack.sh 之外）
    await _wipe(engine)
    yield engine
    await _wipe(engine)
    monkeypatch.undo()
    await engine.dispose()


# ---------------------------------------------------------------------------
# 012 迁移幂等 + 3 新列就位
# ---------------------------------------------------------------------------

async def test_migration_012_idempotent_twice(pg_db):
    """012 连跑两次不报错；information_schema 查得 memory_card 三新列。"""
    await _apply_012(pg_db)   # 第 2 次（fixture 已应用第 1 次）—— MH-8 幂等门
    async with pg_db.begin() as conn:
        rows = (await conn.execute(text(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_name = 'memory_card' "
            "AND column_name IN ('card_type','source_level','evidence_pointer')"))).all()
    got = {r[0]: r[1] for r in rows}
    assert got.get("card_type") == "text"
    assert got.get("source_level") == "integer"
    assert got.get("evidence_pointer") == "text"


# ---------------------------------------------------------------------------
# 带新列 MemoryCard 行 PG 往返无损
# ---------------------------------------------------------------------------

async def test_pg_memory_card_new_columns_roundtrip(pg_db):
    """插入带 card_type/source_level/evidence_pointer 的卡 → ORM 读回逐字段相等；
    普通卡（三列 NULL）同表共存。"""
    async with pg_db.begin() as conn:
        await conn.execute(text(
            "INSERT INTO app_user (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
            {"u": PROBE_USER})

    async with app_db.session_scope() as s:
        s.add(MemoryCard(
            user_id=PROBE_USER, concept_id=None, qa_id=None, session_id=None,
            concept_name="route_mastery", question="route_mastery 聚合在哪一层？",
            answer="读侧合并进 profile。\n证据：app/learning/route_mastery.py#collect_user_route_mastery",
            card_type="locate", source_level=1,
            evidence_pointer="app/learning/route_mastery.py#collect_user_route_mastery",
            generator_model="pg-test",
        ))
        s.add(MemoryCard(   # 普通卡：新列恒 NULL（加性无害共存）
            user_id=PROBE_USER, concept_id=None, qa_id=None, session_id=None,
            concept_name="普通概念", question="普通卡问题", answer="普通卡答案",
        ))

    async with app_db.session_scope() as s:
        rows = (await s.execute(
            select(MemoryCard).where(MemoryCard.user_id == PROBE_USER)
            .order_by(MemoryCard.card_type.is_(None)))).scalars().all()
        assert len(rows) == 2
        route_card = next(r for r in rows if r.card_type is not None)
        assert route_card.card_type == "locate"
        assert route_card.source_level == 1
        assert route_card.evidence_pointer == \
            "app/learning/route_mastery.py#collect_user_route_mastery"
        plain_card = next(r for r in rows if r.card_type is None)
        assert plain_card.source_level is None
        assert plain_card.evidence_pointer is None


# ---------------------------------------------------------------------------
# route_graph 真库查询（PG）
# ---------------------------------------------------------------------------

async def test_pg_route_graph_shape(pg_db):
    """PG 真库：seed 项目/概念/边/路线 → get_route_graph 返回形状（种子三态 + 护栏 + 边）。"""
    async with app_db.session_scope() as s:
        s.add(AppUser(user_id=PROBE_USER))
        await s.flush()
        mat = LearningMaterial(user_id=PROBE_USER, title="pg route graph",
                               content="# r", content_plain="r", size_bytes=8)
        s.add(mat)
        await s.flush()
        sess = QASession(user_id=PROBE_USER, domain_tag="pg-route-graph")
        s.add(sess)
        await s.flush()
        sid = str(sess.session_id)
        proj = CodeProject(material_id=str(mat.material_id), user_id=PROBE_USER,
                           name="pg-rg", source_type="zip", source_ref="pg.zip",
                           status="done", stage_progress={}, stats={},
                           session_id=sess.session_id)
        s.add(proj)
        await s.flush()
        pid = str(proj.project_id)
        # 3 概念：c_a（L1 目标，passed）、c_b（L2 目标，active）、c_c（1-hop untouched）
        c_a = ConceptNode(canonical_name="pg-a", aliases=[], explore_count=3,
                          understood=False)
        c_b = ConceptNode(canonical_name="pg-b", aliases=[], explore_count=1)
        c_c = ConceptNode(canonical_name="pg-c", aliases=[], explore_count=0)
        s.add_all([c_a, c_b, c_c])
        await s.flush()
        s.add(ConceptEdge(session_id=sess.session_id, source_id=c_a.concept_id,
                          target_id=c_c.concept_id, relation_type="related",
                          origin="user_click"))
        s.add(ConceptEdge(session_id=sess.session_id, source_id=c_a.concept_id,
                          target_id=c_b.concept_id, relation_type="related",
                          origin="co_occurrence"))
        qa = QAStep(session_id=sess.session_id, question="L1 题0", answer="a",
                    status="waiting", depth=1, checked=True, material_id=mat.material_id)
        s.add(qa)
        qa2 = QAStep(session_id=sess.session_id, question="L1 题1", answer="a",
                     status="waiting", depth=1, checked=True, material_id=mat.material_id)
        s.add(qa2)
        await s.flush()
        route = ExploreRoute(project_id=pid, plan_version=1, rationale="pg",
                             planner="llm")
        s.add(route)
        await s.flush()
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=1, title="L1",
            guiding_question="L1 主线",
            target_concept_ids=[str(c_a.concept_id)], target_concept_names=["pg-a"],
            root_qa_id=str(qa.qa_id),
            payload={"questions": [{"index": 0, "text": "L1 题0", "q_type": "what",
                                    "role": "primary"}],
                     "started_qa": {"0": str(qa.qa_id), "1": str(qa2.qa_id)},
                     "answer_len_cap": 500},
        ))
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=2, title="L2",
            guiding_question="L2 主线",
            target_concept_ids=[str(c_b.concept_id)], target_concept_names=["pg-b"],
            root_qa_id=None, payload={"questions": [], "started_qa": {}},
        ))

    out = await route_graph.get_route_graph(pid)
    assert out is not None
    assert out["project_id"] == pid
    assert out["cross_links"] is False            # PG 上缺省总览仍无 cross-links
    names = {n["canonical_name"]: n for n in out["nodes"]}
    assert names["pg-a"]["route_state"] == "mastered"      # L1 passed（2/3 槽勾选）目标
    assert names["pg-a"]["level_tags"] == [1]
    assert names["pg-b"]["route_state"] == "route_touched"  # L2 active 目标
    assert names["pg-c"]["route_state"] == "untouched"      # 仅 1-hop
    assert out["filtered"] is False and out["total_before_cap"] == 3
    # 缺省总览边集仅 user_click（co_occurrence 只在 L4 视图出现）
    assert all(e["origin"] == "user_click" for e in out["edges"])
