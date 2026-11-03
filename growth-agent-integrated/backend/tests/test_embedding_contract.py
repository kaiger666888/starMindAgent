"""Embedder 接口契约测试（MH-6）：MockEmbedder 与 RealConceptEmbedder 同组契约参数化。

契约（对 normalization.py:26 Embedder Protocol 的结构化校验）：
- embed(text) → list 向量，确定性（同输入同输出）
- recall(vec, session_id, topk) → list[tuple[id, float]] 按 sim 降序、长度 ≤ topk
- 空库（无候选）→ 空列表不抛

诚实边界：MockEmbedder.embed 按设计把 query 文本塞进 vec[1]（`[len, text]` 文本相似度
技巧），不是严格 list[float]——严格 1024 维 float 校验只对 RealConceptEmbedder 断言
（real 侧才是真实向量契约；mock 是历史桩，不在本阶段改动范围）。

hermetic：sqlite 内存库（monkeypatch app.db 全局）+ httpx.MockTransport，零网络。
"""
from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import db as app_db
from app.concept.normalization import MockEmbedder, _default_concept_embedder
from app.learning.embedder import EmbeddingClient, RealConceptEmbedder
from app.models.tables import Base, ConceptNode

DIM = 1024
E1 = [1.0] + [0.0] * (DIM - 1)
E2 = [0.0, 1.0] + [0.0] * (DIM - 2)
QV = [0.8, 0.6] + [0.0] * (DIM - 2)  # 与 E1 余弦 0.8 > E2 0.6
NAME_VECS = {"一致性哈希": E1, "Raft": E2, "一致哈希": QV}


def _stub_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json
        texts = _json.loads(request.read())["input"]
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": list(NAME_VECS.get(t, E1))}
            for i, t in enumerate(texts)
        ]})
    return httpx.MockTransport(handler)


def _real() -> RealConceptEmbedder:
    client = EmbeddingClient(base_url="http://embed.test/v1", api_key="k",
                             model="bge-m3", dim=DIM, transport=_stub_transport())
    return RealConceptEmbedder(client=client)


@pytest.fixture
async def mem_db(monkeypatch):
    """sqlite 内存库（含 concept_node 空表）：recall 候选查询隔离。"""
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(app_db, "_engine", engine)
    monkeypatch.setattr(app_db, "_SessionLocal", async_sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(app_db, "_IS_SQLITE", True)
    yield engine
    monkeypatch.undo()
    await engine.dispose()


async def _seed_nodes(engine, names: list[str]) -> dict[str, str]:
    out = {}
    async with engine.begin() as conn:
        for n in names:
            r = await conn.execute(ConceptNode.__table__.insert().values(canonical_name=n))
            out[n] = str(r.inserted_primary_key[0])
    return out


EMBEDDERS = {
    "mock": MockEmbedder,
    "real": _real,
}


@pytest.mark.parametrize("kind", ["mock", "real"])
async def test_embed_contract_deterministic_vector(kind, mem_db):
    emb = EMBEDDERS[kind]()
    v1 = await emb.embed("一致哈希")
    v2 = await emb.embed("一致哈希")
    assert isinstance(v1, list) and len(v1) >= 1
    assert v1 == v2, "同输入必须同输出"


@pytest.mark.parametrize("kind", ["mock", "real"])
async def test_recall_contract_desc_sorted_topk(kind, mem_db):
    ids = await _seed_nodes(mem_db, ["Raft", "一致性哈希"])
    emb = EMBEDDERS[kind]()
    vec = await emb.embed("一致哈希")
    out = await emb.recall(vec, "sess-1", 5)
    assert isinstance(out, list)
    assert all(isinstance(t, tuple) and len(t) == 2 for t in out)
    assert all(isinstance(t[1], float) for t in out)
    assert len(out) <= 5
    sims = [t[1] for t in out]
    assert sims == sorted(sims, reverse=True), "必须按 sim 降序"
    if out:
        # 两实现都应把「一致性哈希」排第一（文本子串 0.9 / 余弦 0.8 > Raft）
        assert out[0][0] == ids["一致性哈希"]


@pytest.mark.parametrize("kind", ["mock", "real"])
async def test_recall_empty_db_returns_empty_no_raise(kind, mem_db):
    emb = EMBEDDERS[kind]()
    vec = await emb.embed("任意")
    out = await emb.recall(vec, "sess-1", 5)
    assert out == []


async def test_real_embedder_strict_float_dim():
    """real 侧严格契约：1024 维全 float（mock 的 vec[1]=文本技巧不受此约束）。"""
    emb = _real()
    v = await emb.embed("一致哈希")
    assert len(v) == DIM
    assert all(isinstance(x, float) for x in v)


# —— 装配路径（_default_concept_embedder）——

def test_factory_default_is_mock(monkeypatch):
    monkeypatch.setattr("app.config.settings", SimpleNamespace(
        embedding_backend="mock", embedding_base_url="http://x/v1",
        embedding_api_key="k", embedding_model="m"))
    assert isinstance(_default_concept_embedder(), MockEmbedder)


def test_factory_real_without_base_url_falls_back_mock(monkeypatch):
    monkeypatch.setattr("app.config.settings", SimpleNamespace(
        embedding_backend="real", embedding_base_url="",
        embedding_api_key="", embedding_model="m"))
    emb = _default_concept_embedder()
    assert isinstance(emb, MockEmbedder)


def test_factory_real_with_base_url_builds_real(monkeypatch):
    monkeypatch.setattr("app.config.settings", SimpleNamespace(
        embedding_backend="real", embedding_base_url="http://x/v1",
        embedding_api_key="k", embedding_model="m"))
    emb = _default_concept_embedder()
    assert isinstance(emb, RealConceptEmbedder)


def test_factory_construction_failure_falls_back_mock(monkeypatch):
    monkeypatch.setattr("app.config.settings", SimpleNamespace(
        embedding_backend="real", embedding_base_url="http://x/v1",
        embedding_api_key="k", embedding_model="m"))
    import app.learning.embedder as emb_mod

    def _boom(**kw):
        raise RuntimeError("no network lib")

    monkeypatch.setattr(emb_mod, "EmbeddingClient", _boom)
    assert isinstance(_default_concept_embedder(), MockEmbedder)
