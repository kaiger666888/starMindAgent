"""数据模型测试：六个 010 迁移 ORM + KnowledgeChunk 向量列 sqlite 变体。

零 LLM 调用、零真实 PG 依赖：sqlite+aiosqlite 内存库，验证
- 向量列 with_variant 不崩 create_all（OPS-02 核心：免 PG 本地开发路径）
- CodeProject/ProjectFile/KnowledgeChunk/ExploreRoute* 回读默认值与唯一约束
"""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models.tables import (
    AppUser,
    Base,
    CodeProject,
    ExploreRoute,
    ExploreRouteLevel,
    KnowledgeChunk,
    LearningMaterial,
    ProjectFile,
)


@pytest.fixture
async def session():
    """每测试独立的 sqlite 内存库：建全部表后给一个 session。"""
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as s:
        yield s
    await engine.dispose()


async def _seed_user_and_material(session):
    """CodeProject/KnowledgeChunk 的 FK 前置：app_user + learning_material。"""
    session.add(AppUser(user_id="u1"))
    await session.flush()
    mat = LearningMaterial(user_id="u1", title="报告", content="c", content_plain="c")
    session.add(mat)
    await session.flush()
    return mat


async def test_create_all_sqlite_with_vector_variant():
    """核心验收：_VECTOR(1024).with_variant(JSON) 下 create_all 全表建立不抛异常。"""
    engine = create_async_engine("sqlite+aiosqlite://")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        # 向量列存在且 sqlite 方言编译为 JSON（不是 PG VECTOR）
        kc = Base.metadata.tables["knowledge_chunk"]
        assert "embedding" in kc.columns
        from sqlalchemy.dialects import sqlite as sqlite_dialect
        impl = kc.columns["embedding"].type.dialect_impl(sqlite_dialect.dialect())
        assert impl.__visit_name__ == "JSON"
    finally:
        await engine.dispose()


async def test_code_project_roundtrip(session):
    """CodeProject 默认值回读：status='pending'、stage_progress/stats={}、source_type='zip'。"""
    mat = await _seed_user_and_material(session)
    proj = CodeProject(material_id=mat.material_id, user_id="u1", name="starMindAgent")
    session.add(proj)
    await session.flush()

    row = (await session.execute(
        select(CodeProject).where(CodeProject.project_id == proj.project_id)
    )).scalar_one()
    assert row.status == "pending"
    assert row.stage_progress == {}
    assert row.stats == {}
    assert row.source_type == "zip"
    assert row.source_ref is None
    assert row.error is None
    assert row.session_id is None
    assert row.created_at is not None


async def test_project_file_unique_and_defaults(session):
    """ProjectFile：is_summarized 默认 False、sha1 存取；重复 (project_id, rel_path) 炸唯一约束。"""
    mat = await _seed_user_and_material(session)
    proj = CodeProject(material_id=mat.material_id, user_id="u1", name="p")
    session.add(proj)
    await session.flush()

    f1 = ProjectFile(project_id=proj.project_id, rel_path="app/db.py", sha1="a" * 40)
    session.add(f1)
    await session.flush()
    assert f1.module_path == "."
    assert f1.is_summarized is False
    assert f1.chunk_count == 0
    assert f1.size_bytes == 0

    dup = ProjectFile(project_id=proj.project_id, rel_path="app/db.py", sha1="b" * 40)
    session.add(dup)
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_knowledge_chunk_roundtrip(session):
    """KnowledgeChunk：embedding=None、embed_model 默认 'bge-m3'；同 (material_id, chunk_index) 炸。"""
    mat = await _seed_user_and_material(session)
    kc = KnowledgeChunk(material_id=mat.material_id, chunk_index=0, content="x")
    session.add(kc)
    await session.flush()

    # BigInteger 主键 sqlite 下自动赋值
    assert kc.id is not None
    row = (await session.execute(
        select(KnowledgeChunk).where(KnowledgeChunk.id == kc.id)
    )).scalar_one()
    assert row.embedding is None
    assert row.embed_model == "bge-m3"
    assert row.chunk_type == "doc"

    dup = KnowledgeChunk(material_id=mat.material_id, chunk_index=0, content="y")
    session.add(dup)
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_route_tables_roundtrip(session):
    """ExploreRoute + ExploreRouteLevel：plan_version 默认 1、JSONB 列默认 []。"""
    mat = await _seed_user_and_material(session)
    proj = CodeProject(material_id=mat.material_id, user_id="u1", name="p")
    session.add(proj)
    await session.flush()

    route = ExploreRoute(project_id=proj.project_id)
    session.add(route)
    await session.flush()
    lvl = ExploreRouteLevel(
        route_id=route.route_id, level_index=1,
        title="L1 全景", guiding_question="这个工程解决什么问题？",
    )
    session.add(lvl)
    await session.flush()

    r = (await session.execute(
        select(ExploreRoute).where(ExploreRoute.route_id == route.route_id)
    )).scalar_one()
    assert r.plan_version == 1
    assert r.rationale is None

    l = (await session.execute(
        select(ExploreRouteLevel).where(ExploreRouteLevel.id == lvl.id)
    )).scalar_one()
    assert l.target_concept_ids == []
    assert l.target_concept_names == []
    assert l.root_qa_id is None
    assert l.started_at is None

    # 同 route 重复 level_index 炸唯一约束
    dup = ExploreRouteLevel(
        route_id=route.route_id, level_index=1,
        title="重复", guiding_question="?",
    )
    session.add(dup)
    with pytest.raises(IntegrityError):
        await session.flush()
