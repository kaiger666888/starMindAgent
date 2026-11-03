"""混合检索 DB 集成测试（opt-in，本仓库首个触库测试约定）。

启用方式（默认 skip，CI / 无 PG 环境安全）：
    P3_DB_TESTS=1 python -m pytest tests/test_retrieval_db.py -q

- PG16：docker 容器 growth-agent-db-1 的 growth_agent_test 库（dev_test_stack.sh 已建，
  迁移至 010 已应用）。不依赖 app.config 的 DATABASE_URL —— fixture 直接 monkeypatch
  app.db 的 _engine/_SessionLocal（对齐 Phase 2 mem_db 约定），测试数据按
  user_id='__p3_db_test__' 标记插入，teardown CASCADE 清除（幂等，不留脏数据）。
- sqlite：aiosqlite 内存库 + P1 的 with_variant create_all，验证 chunk 路径纯词法不崩。

覆盖：① 词法腿命中排序 ② 向量腿余弦排序确定性（手工 1024 维单位向量直插，绕过 embedder）
③ 混模型防线（embed_model 过滤）④ embed_missing_chunks 补嵌与幂等 ⑤ 全链路返回形状
⑥ sqlite has_chunks + chunk 路径。
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    os.getenv("P3_DB_TESTS") != "1",
    reason="opt-in DB 集成：设 P3_DB_TESTS=1 启用（PG16 测试库 / sqlite 内存）",
)

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.learning import embedder as emb_mod
from app.learning import retrieval as rt
from app.learning.embedder import embed_missing_chunks
from app.learning.service import get_material_context_detail
from app.models.tables import AppUser, Base, KnowledgeChunk, LearningMaterial

# 127.0.0.1 而非 localhost：Windows 下 asyncpg 逐个尝试 ::1 先超时（实测 21s/连接），
# 直连 IPv4 回环 0.05s。
PG_URL = "postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test"
PROBE_USER = "__p3_db_test__"
TARGET_MODEL = "BAAI/bge-m3"  # settings.embedding_model 默认值

E1 = [1.0] + [0.0] * 1023   # 单位向量 e1
E2 = [0.0, 1.0] + [0.0] * 1022  # 单位向量 e2（与 e1 正交）
QVEC = [0.8, 0.6] + [0.0] * 1022  # 与 e1 夹角 < e2（cos 0.8 > 0.6）


async def _wipe(engine):
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": PROBE_USER})


async def _seed_material(engine, title: str) -> str:
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO app_user (user_id) VALUES (:u) ON CONFLICT DO NOTHING"),
            {"u": PROBE_USER})
        mid = (await conn.execute(
            text("INSERT INTO learning_material (user_id, title, content, content_plain) "
                 "VALUES (:u, :t, :c, :c) RETURNING material_id"),
            {"u": PROBE_USER, "t": title, "c": title})).scalar_one()
    return mid


async def _insert_chunk(engine, material_id, idx: int, content: str, *,
                        source_path: str | None = None,
                        module_path: str | None = None,
                        symbol_name: str | None = None,
                        embed_model: str = TARGET_MODEL,
                        embedding: list | None = None) -> int:
    """Core insert 走 ORM 表（向量列 bind_processor 实测路径）。返回 chunk id。"""
    tbl = KnowledgeChunk.__table__
    async with engine.begin() as conn:
        row = await conn.execute(tbl.insert().values(
            material_id=material_id, chunk_index=idx, content=content,
            source_path=source_path, module_path=module_path, symbol_name=symbol_name,
            embed_model=embed_model, embedding=embedding,
        ))
        return row.inserted_primary_key[0]


# ---------------------------------------------------------------- PG16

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


class _FakePGEmbedder:
    """1024 维确定性 embedder（PG 集成用，绕过真实端点）。"""
    available = True

    def __init__(self):
        self.calls = 0

    async def embed_batch(self, texts):
        self.calls += 1
        return [[float(len(t))] + [0.0] * 1023 for t in texts]


async def test_pg_lexical_leg_ordering(pg_db):
    mid = await _seed_material(pg_db, "分布式系统讲义")
    a = await _insert_chunk(pg_db, mid, 0, "一致性哈希通过虚拟节点解决扩容问题", source_path="src/hash.md")
    b = await _insert_chunk(pg_db, mid, 1, "Raft 协议使用随机超时进行领导选举", source_path="src/raft.md")
    ranks = await rt._lexical_leg(mid, rt.extract_query_terms("一致性哈希虚拟节点扩容"))
    assert ranks[a] == 1
    assert b not in ranks or ranks[b] > ranks[a]


class _OKGate:
    """门控桩：default_embedder() 只用于 available 门控，嵌入走注入的 embedder。"""
    available = True


async def _vector_leg_inject(monkeypatch, mid, query, model, embedder):
    """绕过真实端点测向量腿：门控放行 + 固定向量 embedder 注入（生产 embedder=None）。"""
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: _OKGate())
    return await rt._vector_leg(str(mid), query, model, embedder=embedder)


async def test_pg_vector_leg_cosine_ordering(pg_db, monkeypatch):
    mid = await _seed_material(pg_db, "向量检索讲义")
    a = await _insert_chunk(pg_db, mid, 0, "chunk-a", embedding=E1)
    b = await _insert_chunk(pg_db, mid, 1, "chunk-b", embedding=E2)

    class _FixedQ:
        async def embed_batch(self, texts):
            return [list(QVEC)]

    ranks = await _vector_leg_inject(monkeypatch, mid, "q", TARGET_MODEL, _FixedQ())
    assert list(ranks.keys()) == [a, b], "cos 0.8 (e1) 必须排在 cos 0.6 (e2) 前"


async def test_pg_mixed_model_defense(pg_db, monkeypatch):
    mid = await _seed_material(pg_db, "混模型防线")
    a = await _insert_chunk(pg_db, mid, 0, "chunk-a", embedding=E1)
    c = await _insert_chunk(pg_db, mid, 1, "chunk-c-其他模型", embedding=E1, embed_model="other")

    class _FixedQ:
        async def embed_batch(self, texts):
            return [list(E1)]  # 与 a/c 都是零距离

    ranks = await _vector_leg_inject(monkeypatch, mid, "q", TARGET_MODEL, _FixedQ())
    assert a in ranks
    assert c not in ranks, "embed_model != 当前模型 的行绝不参与向量腿"


async def test_pg_embed_missing_chunks_and_idempotent(pg_db, monkeypatch):
    mid = await _seed_material(pg_db, "补嵌幂等")
    fake = _FakePGEmbedder()
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: fake)
    for i in range(5):
        await _insert_chunk(pg_db, mid, i, f"待补嵌内容{i}", embedding=None)

    n = await embed_missing_chunks(str(mid))
    assert n == 5
    assert fake.calls == 1
    async with pg_db.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT embedding IS NOT NULL, embed_model FROM knowledge_chunk "
            "WHERE material_id = CAST(:m AS uuid)"), {"m": str(mid)})).all()
    assert len(rows) == 5 and all(r[0] and r[1] == TARGET_MODEL for r in rows)

    # 幂等重跑：0 行
    assert await embed_missing_chunks(str(mid)) == 0

    # 换模型场景：1 行 embed_model 改旧 → 重嵌（混模型防线自愈）
    async with pg_db.begin() as conn:
        await conn.execute(text(
            "UPDATE knowledge_chunk SET embed_model='legacy' "
            "WHERE material_id = CAST(:m AS uuid) AND chunk_index = 0"), {"m": str(mid)})
    assert await embed_missing_chunks(str(mid)) == 1


async def test_pg_full_chain_shape(pg_db):
    mid = await _seed_material(pg_db, "全链路材料")
    await _insert_chunk(pg_db, mid, 0, "一致性哈希把 key 均匀映射到环形空间",
                        source_path="docs/hash.md",
                        module_path="app/learning", symbol_name="retrieval")
    await _insert_chunk(pg_db, mid, 1, "Raft 随机选举超时避免分票",
                        source_path="docs/raft.md")
    result = await get_material_context_detail(str(mid), "一致性哈希扩容", 2000)
    assert set(result.keys()) == {"context_text", "snippets", "preparation",
                                  "total_chunks", "matched_chunks"}
    assert result["total_chunks"] == 2
    assert result["matched_chunks"] >= 1
    assert 0.0 <= result["preparation"] <= 1.0
    assert any(" — " in s for s in result["snippets"]), "证据前缀必须带 ' — ' 分隔"
    # mp/sym 优先于 source_path（EMB-03 文件级锚点）
    assert any(s.startswith("app/learning/retrieval — ") for s in result["snippets"])


# ---------------------------------------------------------------- sqlite

@pytest.fixture
async def sqlite_db(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", maker)
    monkeypatch.setattr(app_db, "_IS_SQLITE", True)
    yield engine
    monkeypatch.undo()
    await engine.dispose()


async def test_sqlite_chunk_path_lexical_no_crash(sqlite_db):
    async with sqlite_db.begin() as conn:
        await conn.execute(AppUser.__table__.insert().values(user_id=PROBE_USER))
        result = await conn.execute(LearningMaterial.__table__.insert().values(
            user_id=PROBE_USER, title="sqlite 材料", content="c", content_plain="p"))
        mid = result.inserted_primary_key[0]
        await conn.execute(KnowledgeChunk.__table__.insert().values(
            material_id=mid, chunk_index=0, content="一致性哈希虚拟节点",
            source_path="a.md", embed_model=TARGET_MODEL))

    assert await rt.has_chunks(str(mid)) is True
    assert await rt.has_chunks("00000000-0000-0000-0000-000000000000") is False
    detail = await get_material_context_detail(str(mid), "一致性哈希", 2000)
    assert detail["total_chunks"] == 1
    assert detail["matched_chunks"] == 1
    assert "一致性哈希虚拟节点" in detail["snippets"][0]
