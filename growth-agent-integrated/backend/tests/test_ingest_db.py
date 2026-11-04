"""P4 DB 形状测试：PG16 opt-in（P4_DB_TESTS=1 门控，镜像 test_retrieval_db.py 约定）+ sqlite 默认。

PG16：docker growth-agent-db-1 的 growth_agent_test 库（迁移至 010 已应用）。
不依赖 app.config 的 DATABASE_URL —— fixture 直接 monkeypatch app.db 的
_engine/_SessionLocal（对齐 mem_db 约定），测试数据按 user_id='__p4_db_test__' /
domain_tag LIKE 'project:p4db%' 标记，teardown CASCADE 清除（幂等，不留脏数据）。
127.0.0.1 而非 localhost：Windows asyncpg ::1 先超时（实测 21s/连接，P3 同款教训）。

覆盖：① JSONB mechanisms 写读往返 ② PG 分支 _alias_exact_match 的 domain guard SQL
③ L0 qa_step/material/session UUID 链路 ④ concept_edge origin 双值落库。
"""
from __future__ import annotations

import os

import pytest

PG_GATE = os.getenv("P4_DB_TESTS") == "1"
pg_only = pytest.mark.skipif(
    not PG_GATE, reason="opt-in DB 集成：设 P4_DB_TESTS=1 启用（PG16 测试库）")

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.models.tables import (
    AppUser,
    CodeProject,
    ConceptEdge,
    ConceptNode,
    LearningMaterial,
    ProjectModule,
    QASession,
    QAStep,
)

PG_URL = "postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test"
PROBE_USER = "__p4_db_test__"
PROBE_TAG_PREFIX = "project:p4db"


async def _wipe_pg(engine):
    """幂等清除探针数据（CASCADE 顺序：边随节点、qa_step 随 session、project 随 user）。"""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(text(
            "DELETE FROM concept_edge WHERE session_id IN ("
            "  SELECT session_id FROM qa_session WHERE domain_tag LIKE :p)"),
            {"p": PROBE_TAG_PREFIX + "%"})
        await conn.execute(text(
            "DELETE FROM concept_node WHERE domain_tag LIKE :p"), {"p": PROBE_TAG_PREFIX + "%"})
        await conn.execute(text(
            "DELETE FROM concept_node WHERE canonical_name LIKE 'P4Db%'"))
        await conn.execute(text(
            "DELETE FROM qa_session WHERE domain_tag LIKE :p"), {"p": PROBE_TAG_PREFIX + "%"})
        await conn.execute(text(
            "DELETE FROM app_user WHERE user_id = :u"), {"u": PROBE_USER})


# ---------------------------------------------------------------- PG16（opt-in）

@pytest.fixture
async def pg_db(monkeypatch):
    engine = create_async_engine(PG_URL)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", maker)
    # _IS_SQLITE 保持 False（默认）→ 概念包走 PG 分支
    await _wipe_pg(engine)
    yield engine
    await _wipe_pg(engine)
    monkeypatch.undo()
    await engine.dispose()


async def _seed_pg_project(engine, name: str) -> tuple[str, str, str]:
    """user + material + code_project + module rollup。返回 (user_id, material_id, project_id)。"""
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(text(
            "INSERT INTO app_user (user_id) VALUES (:u) ON CONFLICT DO NOTHING"), {"u": PROBE_USER})
        mid = str((await conn.execute(text(
            "INSERT INTO learning_material (user_id, title, content, content_plain) "
            "VALUES (:u, :t, :c, :c) RETURNING material_id"),
            {"u": PROBE_USER, "t": name, "c": "报告占位"})).scalar_one())
        pid = str((await conn.execute(text(
            "INSERT INTO code_project (material_id, user_id, name, source_type, status) "
            "VALUES (CAST(:m AS uuid), :u, :n, 'zip', 'done') RETURNING project_id"),
            {"m": mid, "u": PROBE_USER, "n": name})).scalar_one())
    return PROBE_USER, mid, pid


@pg_only
async def test_pg_project_module_mechanisms_jsonb_roundtrip(pg_db):
    """010 的 project_module.mechanisms JSONB 写读往返（P4 S4 模块聚合落库形状）。"""
    _u, _m, pid = await _seed_pg_project(pg_db, "p4db-mech")
    mechs = [{"name": "引擎调度", "files": ["src/core/engine.py"]},
             {"name": "RRF 融合", "files": ["src/a.py", "src/b.py"]}]
    async with pg_db.begin() as conn:
        await conn.execute(ProjectModule.__table__.insert().values(
            project_id=pid, module_path="src", file_count=2,
            summary="源码模块", mechanisms=mechs))
    from app.db import session_scope

    async with session_scope() as s:
        row = (await s.execute(
            select(ProjectModule).where(ProjectModule.project_id == pid))).scalar_one()
    assert row.mechanisms == mechs, "JSONB mechanisms 往返保真"
    assert row.file_count == 2 and row.summary == "源码模块"


@pg_only
async def test_pg_alias_exact_match_domain_guard(pg_db, monkeypatch):
    """PG 分支 domain guard SQL：异 project:* 行被排除，preset/NULL 行可命中。

    注：005 迁移对 concept_node.canonical_name 有全局唯一索引（uq_concept_canonical_name），
    PG 里跨项目同名节点结构性不可能 —— 故本测试用不同名目种子分别验证「排除」与「命中」
    两条 SQL 路径（sqlite 路径的跨项目同名隔离语义见 test_ingest_extractor.py）。
    """
    from app.concept.normalization import normalizer

    tag_a, tag_b = PROBE_TAG_PREFIX + "-a", PROBE_TAG_PREFIX + "-b"
    async with pg_db.begin() as conn:
        # project:a 域的 EngineX（异域查询同名 → 应被 guard 排除）
        await conn.execute(ConceptNode.__table__.insert().values(
            canonical_name="P4DbEngineX", aliases=[], source="llm_extracted", domain_tag=tag_a))
        # NULL 域 preset 的 Engine（任何 project 域查询都可命中）
        await conn.execute(ConceptNode.__table__.insert().values(
            canonical_name="P4DbEngine", aliases=[], source="preset", domain_tag=None))

    # 查 project:b 的 EngineX：project:a 行被 guard SQL 排除 → 无命中
    hit_miss = await normalizer._alias_exact_match(
        "P4DbEngineX", "00000000-0000-0000-0000-000000000000", domain_tag=tag_b)
    assert hit_miss is None, "异 project:* 行被 guard SQL 排除"

    # 查 project:a 的 EngineX：同域命中
    hit_same = await normalizer._alias_exact_match(
        "P4DbEngineX", "00000000-0000-0000-0000-000000000000", domain_tag=tag_a)
    assert hit_same is not None
    from app.db import session_scope

    async with session_scope() as s:
        node2 = (await s.execute(
            select(ConceptNode).where(ConceptNode.concept_id == hit_same["concept_id"]))).scalar_one()
    assert node2.domain_tag == tag_a

    # 查 project:b 的 Engine：NULL 域 preset 可命中（全局知识复用）
    hit = await normalizer._alias_exact_match(
        "P4DbEngine", "00000000-0000-0000-0000-000000000000", domain_tag=tag_b)
    assert hit is not None and hit["canonical_name"] == "P4DbEngine"
    async with session_scope() as s:
        node = (await s.execute(
            select(ConceptNode).where(ConceptNode.concept_id == hit["concept_id"]))).scalar_one()
    assert node.domain_tag is None, "命中 NULL 域节点（非异项目）"

    # 无 domain_tag（QA 路径）：全局命中旧行为
    hit3 = await normalizer._alias_exact_match("P4DbEngineX", "00000000-0000-0000-0000-000000000000")
    assert hit3 is not None


@pg_only
async def test_pg_l0_uuid_chain(pg_db):
    """material + session + L0 qa_step UUID 链路（P4 S5 落库形状，PG UUID 列）。"""
    from app.db import session_scope

    _u, mid, pid = await _seed_pg_project(pg_db, "p4db-chain")
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        sess = QASession(user_id=PROBE_USER, domain_tag="project:p4db-chain")
        s.add(sess)
        await s.flush()
        proj.session_id = sess.session_id
        qa = QAStep(session_id=sess.session_id, question="p4db-chain", answer="报告原文",
                    status="waiting", depth=0, material_id=mid)
        s.add(qa)
        await s.flush()
        qa_id = str(qa.qa_id)
        sess_id = str(sess.session_id)

    async with session_scope() as s:
        back = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        l0 = (await s.execute(
            select(QAStep).where(QAStep.qa_id == qa_id))).scalar_one()
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == mid))).scalar_one()
    assert str(back.session_id) == sess_id, "code_project.session_id 回填"
    assert l0.depth == 0 and l0.status == "waiting"
    assert str(l0.material_id) == str(mat.material_id)
    assert l0.answer == "报告原文"


@pg_only
async def test_pg_concept_edge_dual_origin(pg_db):
    """concept_edge origin 双值落库（domain_graph / co_occurrence）+ session 绑定。"""
    from app.db import session_scope

    tag = PROBE_TAG_PREFIX + "-edges"
    async with session_scope() as s:
        n1 = ConceptNode(canonical_name="A 概念", aliases=[], source="llm_extracted", domain_tag=tag)
        n2 = ConceptNode(canonical_name="B 概念", aliases=[], source="llm_extracted", domain_tag=tag)
        s.add(n1)
        s.add(n2)
        await s.flush()
        sess = QASession(user_id=PROBE_USER, domain_tag=tag)
        s.add(sess)
        await s.flush()
        s.add(ConceptEdge(session_id=sess.session_id, source_id=n1.concept_id,
                          target_id=n2.concept_id, relation_type="uses", origin="domain_graph"))
        s.add(ConceptEdge(session_id=sess.session_id, source_id=n1.concept_id,
                          target_id=n2.concept_id, relation_type="co_occurs",
                          origin="co_occurrence"))
        sess_id = str(sess.session_id)

    async with session_scope() as s:
        rows = (await s.execute(
            select(ConceptEdge).where(ConceptEdge.session_id == sess_id))).scalars().all()
    origins = sorted(e.origin for e in rows)
    assert origins == ["co_occurrence", "domain_graph"], "双 origin 均落库"
    assert {e.relation_type for e in rows} == {"uses", "co_occurs"}


# ---------------------------------------------------------------- sqlite（默认非门控）

@pytest.fixture
async def sqlite_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(__import__("app.models.tables", fromlist=["Base"]).Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", maker)
    monkeypatch.setattr(app_db, "_IS_SQLITE", True)
    yield engine
    monkeypatch.undo()
    await engine.dispose()


async def test_sqlite_mechanisms_and_edge_shapes(sqlite_db):
    """sqlite 分支同形状（默认跑）：mechanisms 往返 + 双 origin 边 + L0 链。"""
    from app.db import session_scope

    async with session_scope() as s:
        s.add(AppUser(user_id=PROBE_USER))
        mat = LearningMaterial(user_id=PROBE_USER, title="t", content="c", content_plain="p")
        s.add(mat)
        await s.flush()
        proj = CodeProject(material_id=mat.material_id, user_id=PROBE_USER,
                           name="p4db-sqlite", source_type="zip", status="done")
        s.add(proj)
        await s.flush()
        s.add(ProjectModule(project_id=proj.project_id, module_path="src", file_count=1,
                            summary="s", mechanisms=[{"name": "m", "files": ["a.py"]}]))
        n1 = ConceptNode(canonical_name="A", aliases=[], source="llm_extracted",
                         domain_tag="project:p4db-sqlite")
        n2 = ConceptNode(canonical_name="B", aliases=[], source="llm_extracted",
                         domain_tag="project:p4db-sqlite")
        s.add(n1)
        s.add(n2)
        await s.flush()
        sess = QASession(user_id=PROBE_USER, domain_tag="project:p4db-sqlite")
        s.add(sess)
        await s.flush()
        s.add(ConceptEdge(session_id=sess.session_id, source_id=n1.concept_id,
                          target_id=n2.concept_id, relation_type="uses", origin="domain_graph"))
        s.add(ConceptEdge(session_id=sess.session_id, source_id=n2.concept_id,
                          target_id=n1.concept_id, relation_type="co_occurs",
                          origin="co_occurrence"))
        s.add(QAStep(session_id=sess.session_id, question="q", answer="a",
                     status="waiting", depth=0, material_id=mat.material_id))
    from app.db import session_scope as _ss

    async with _ss() as s:
        mod = (await s.execute(
            select(ProjectModule).where(ProjectModule.project_id == proj.project_id))).scalar_one()
        edges = (await s.execute(
            select(ConceptEdge).where(ConceptEdge.session_id == sess.session_id))).scalars().all()
        l0 = (await s.execute(
            select(QAStep).where(QAStep.depth == 0))).scalar_one()
    assert mod.mechanisms == [{"name": "m", "files": ["a.py"]}]
    assert sorted(e.origin for e in edges) == ["co_occurrence", "domain_graph"]
    assert l0.status == "waiting" and l0.depth == 0


async def test_sqlite_alias_guard_same_shape(sqlite_db):
    """sqlite 分支域 guard 同形状：异 project 排除、preset 命中。"""
    from app.concept.normalization import normalizer
    from app.db import session_scope

    async with session_scope() as s:
        s.add(ConceptNode(canonical_name="P4DbEngineX", aliases=[], source="llm_extracted",
                          domain_tag="project:x"))
        s.add(ConceptNode(canonical_name="P4DbEngine", aliases=[], source="preset",
                          domain_tag=None))
    # 异域查询同名 → project:x 行被排除 → 无命中
    hit_miss = await normalizer._alias_exact_match("P4DbEngineX", None, domain_tag="project:y")
    assert hit_miss is None
    # preset（NULL 域）同名可命中
    hit = await normalizer._alias_exact_match("P4DbEngine", None, domain_tag="project:y")
    assert hit is not None
    async with session_scope() as s:
        node = (await s.execute(
            select(ConceptNode).where(ConceptNode.concept_id == hit["concept_id"]))).scalar_one()
    assert node.domain_tag is None
