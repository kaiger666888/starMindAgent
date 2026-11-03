"""EmbeddingClient hermetic 契约测试（MH-1）：httpx.MockTransport，零网络零 DB。

覆盖：
① 切批（70 条 → 32/32/6 三次请求）与顺序还原   ② L2 归一化范数≈1
③ 维度守门 fail-fast（首批即抛，后续批不发）     ④ 429 退避重试后成功
⑤ 5xx 退避穷尽 → EmbeddingUnavailable            ⑥ 4xx 自适应减半
⑦ NullEmbedder 信号语义                          ⑧ embed_missing_chunks 编排（-k missing；
  session/embedder 桩注入，真实 SQL 过滤由 PG 集成测试 test_retrieval_db.py 覆盖）
⑨ default_embedder 工厂（未配置 → NullEmbedder）
"""
from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
import pytest

from app.learning import embedder as emb_mod
from app.learning.embedder import (
    EmbeddingClient,
    EmbeddingDimError,
    EmbeddingUnavailable,
    NullEmbedder,
)

BASE = "http://embed.test/v1"
DIM = 4


def _ok_response(texts: list[str], dim: int = DIM) -> httpx.Response:
    """确定性向量：vec=[len(t), 1, 0, ...] —— L2 归一化后 v0/v1 == len(t)，可反推原文。"""
    return httpx.Response(200, json={"data": [
        {"index": i, "embedding": [float(len(t)), 1.0] + [0.0] * (dim - 2)}
        for i, t in enumerate(texts)
    ]})


def _mk_client(handler, **kw) -> EmbeddingClient:
    defaults = dict(base_url=BASE, api_key="k", model="bge-m3", dim=DIM, transport=httpx.MockTransport(handler))
    defaults.update(kw)
    return EmbeddingClient(**defaults)


def ratio(vec: list[float]) -> float:
    return vec[0] / vec[1]


# —— ① 切批 + 顺序还原 ——

async def test_batch_split_and_order_restored():
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json
        texts = _json.loads(request.read())["input"]
        sizes.append(len(texts))
        return _ok_response(texts)

    client = _mk_client(handler)
    texts = ["x" * (i + 1) for i in range(70)]  # 长度唯一 → 可反推顺序
    vecs = await client.embed_batch(texts)
    assert sizes == [32, 32, 6]
    assert len(vecs) == 70
    for i, v in enumerate(vecs):
        assert abs(ratio(v) - (i + 1)) < 1e-9, f"order broken at {i}"


# —— ② L2 归一化 ——

async def test_l2_normalized():
    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json
        return _ok_response(_json.loads(request.content)["input"])

    client = _mk_client(handler)
    vecs = await client.embed_batch(["一致性哈希", "Raft", "vector search"])
    for v in vecs:
        norm = sum(x * x for x in v) ** 0.5
        assert abs(norm - 1.0) < 1e-9


# —— ③ 维度守门 fail-fast ——

async def test_dim_mismatch_fails_fast_first_batch():
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json
        texts = _json.loads(request.content)["input"]
        sizes.append(len(texts))
        # 返回 3 维（期望 4 维）
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": [float(len(t)), 1.0, 0.0]} for i, t in enumerate(texts)
        ]})

    client = _mk_client(handler)
    texts = ["x" * (i + 1) for i in range(70)]
    with pytest.raises(EmbeddingDimError, match="expected 4"):
        await client.embed_batch(texts)
    # 首批即抛：后续批不再发起（整批 fail-fast，防 1536 维污染全库）
    assert sizes == [32]


# —— ④ 429 退避重试后成功 ——

async def test_429_retries_then_success(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] <= 2:
            return httpx.Response(429, json={"error": "rate limited"})
        import json as _json
        return _ok_response(_json.loads(request.content)["input"])

    client = _mk_client(handler)
    monkeypatch.setattr(client, "backoff_s", (0.0, 0.0, 0.0))  # 缩短退避
    vecs = await client.embed_batch(["a", "b"])
    assert calls["n"] == 3
    assert len(vecs) == 2


# —— ⑤ 5xx 退避穷尽 ——

async def test_5xx_exhausted_raises_unavailable(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, json={"error": "boom"})

    client = _mk_client(handler)
    monkeypatch.setattr(client, "backoff_s", (0.0, 0.0, 0.0))
    with pytest.raises(EmbeddingUnavailable):
        await client.embed_batch(["a"])
    # max_retries=3 → 首次 + 3 次重试 = 4 次请求
    assert calls["n"] == 4


async def test_401_no_retry():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"error": "unauthorized"})

    client = _mk_client(handler)
    with pytest.raises(EmbeddingUnavailable, match="auth"):
        await client.embed_batch(["a"])
    assert calls["n"] == 1  # 鉴权失败不重试


# —— ⑥ 4xx 自适应减半 ——

async def test_4xx_adaptive_halve():
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json
        texts = _json.loads(request.content)["input"]
        sizes.append(len(texts))
        if len(texts) > 2:  # 整批 4xx，半批放行
            return httpx.Response(400, json={"error": "too many inputs"})
        return _ok_response(texts)

    client = _mk_client(handler)
    vecs = await client.embed_batch(["a", "b", "c", "d"])
    assert sizes == [4, 2, 2]
    assert len(vecs) == 4


async def test_single_text_4xx_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"error": "nope"})

    client = _mk_client(handler)
    with pytest.raises(EmbeddingUnavailable):
        await client.embed_batch(["only"])


# —— ⑦ NullEmbedder ——

async def test_null_embedder_signals_unavailable():
    ne = NullEmbedder()
    assert ne.available is False
    assert await ne.embed_batch(["any"]) is None


# —— ⑧ embed_missing_chunks 编排（-k missing 命中）——

class _StubChunk:
    def __init__(self, cid: int, content: str):
        self.id = cid
        self.content = content
        self.embedding = None
        self.embed_model = "old-model"


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.flushed = False

    async def execute(self, stmt):
        return _FakeResult(self.rows)

    async def flush(self):
        self.flushed = True


@asynccontextmanager
async def _fake_scope(rows):
    yield _FakeSession(rows)


class _FakeEmbedder:
    available = True

    def __init__(self):
        self.batches: list[list[str]] = []

    async def embed_batch(self, texts):
        self.batches.append(list(texts))
        # 与真实向量形状一致：每文本一个 4 维 list（长度可区分顺序）
        return [[float(len(t)), 1.0, 0.0, 0.0] for t in texts]


async def test_embed_missing_chunks_writes_back(monkeypatch):
    rows = [_StubChunk(i, f"chunk-{i}") for i in range(5)]
    monkeypatch.setattr(emb_mod, "session_scope", lambda: _fake_scope(rows))
    fake = _FakeEmbedder()
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: fake)

    n = await emb_mod.embed_missing_chunks("mat-1", model="test-model")
    assert n == 5
    assert fake.batches == [["chunk-0", "chunk-1", "chunk-2", "chunk-3", "chunk-4"]]
    for i, r in enumerate(rows):
        assert r.embed_model == "test-model"
        assert r.embedding == [float(len(r.content)), 1.0, 0.0, 0.0]


async def test_embed_missing_chunks_idempotent_rerun(monkeypatch):
    monkeypatch.setattr(emb_mod, "session_scope", lambda: _fake_scope([]))
    fake = _FakeEmbedder()
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: fake)
    n = await emb_mod.embed_missing_chunks("mat-1", model="test-model")
    assert n == 0
    assert fake.batches == []  # 无行则不发嵌入请求


async def test_embed_missing_chunks_null_embedder_returns_zero(monkeypatch):
    def _boom_scope():
        raise AssertionError("NullEmbedder 时不得触库")

    monkeypatch.setattr(emb_mod, "session_scope", _boom_scope)
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: NullEmbedder())
    assert await emb_mod.embed_missing_chunks("mat-1") == 0


# —— ⑨ default_embedder 工厂 ——

async def test_default_embedder_unset_base_url_returns_null(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(emb_mod, "_default_embedder", None)
    monkeypatch.setattr(emb_mod, "settings", SimpleNamespace(
        embedding_base_url="", embedding_api_key="", embedding_model="BAAI/bge-m3",
        embedding_dim=1024, ingest_embed_batch=32))
    assert isinstance(emb_mod.default_embedder(), NullEmbedder)


async def test_default_embedder_configured_returns_client(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(emb_mod, "_default_embedder", None)
    monkeypatch.setattr(emb_mod, "settings", SimpleNamespace(
        embedding_base_url="http://emb.local/v1", embedding_api_key="sk", embedding_model="m",
        embedding_dim=1024, ingest_embed_batch=16))
    emb = emb_mod.default_embedder()
    assert isinstance(emb, EmbeddingClient)
    assert emb.base_url == "http://emb.local/v1"
    assert emb.batch_size == 16
    assert emb.available is True
    monkeypatch.undo()  # 立即还原缓存，防污染后续测试
