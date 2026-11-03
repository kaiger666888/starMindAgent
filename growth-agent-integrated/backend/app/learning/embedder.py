"""Embedding 客户端与批量补嵌（EMB-01：bge-m3 批量写入 + embed_model 一致性守门）。

设计要点（PLAN.md Task 2 / STACK.md §3）：
- EmbeddingClient：OpenAI 兼容 /embeddings，batch≤batch_size 切批、响应按 data[i].index
  还原顺序、逐向量 L2 归一化（幂等，防端点不归一）、维度守门 fail-fast（EmbeddingDimError，
  首批即抛整批不落库）、429/5xx/超时指数退避 1s/2s/4s 后 EmbeddingUnavailable、
  其他 4xx 自适应减半重试、401/403 不重试直接 EmbeddingUnavailable。
- NullEmbedder：EMBEDDING_BASE_URL 未配置时的安全桩（available=False），运行时永不因缺配置 crash。
- embed_missing_chunks：P2 runner 将调用的公共契约——只补 embedding IS NULL 或
  embed_model 与当前模型不一致的行，按 id 升序分批补嵌，批量回写。
- 进程级共享 httpx.AsyncClient（对齐 inference/backend.py 惰性单例：免每请求 TLS 握手）。

测试注入：构造参数 transport 仅测试用（httpx.MockTransport），生产恒传 None。
"""
from __future__ import annotations

import asyncio
import logging
import math
from typing import Optional

import httpx
from sqlalchemy import or_, select

from app.config import settings
from app.db import session_scope
from app.models.tables import ConceptNode, KnowledgeChunk

log = logging.getLogger(__name__)


class EmbeddingError(Exception):
    """Embedding 基类异常。"""


class EmbeddingUnavailable(EmbeddingError):
    """端点不可用（网络错/429+5xx 退避穷尽/超时穷尽/鉴权失败）。调用方按降级处理。"""


class EmbeddingDimError(EmbeddingError):
    """维度守门 fail-fast：实际维度 != 期望（EMBEDDING_DIM，默认 1024）。"""


_shared_http: Optional[httpx.AsyncClient] = None


def _shared_client() -> httpx.AsyncClient:
    """进程级 httpx.AsyncClient（连接池保活，uvicorn 单事件循环共享安全）。"""
    global _shared_http
    if _shared_http is None:
        _shared_http = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _shared_http


class EmbeddingClient:
    """批量 embedding 客户端（OpenAI 兼容 /embeddings）。

    检索向量腿建议 max_retries=1（快速失败降级词法），写路径（补嵌）用默认 3 次。
    """

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        *,
        batch_size: int = 32,
        timeout: float = 60.0,
        max_retries: int = 3,
        dim: int | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.batch_size = max(1, int(batch_size))
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        # 退避序列（测试可 monkeypatch 缩短）；长度不足时取末位兜底
        self.backoff_s = (1.0, 2.0, 4.0)
        self._dim = dim  # None → 惰性取 settings.embedding_dim（EMBEDDING_DIM）
        self._own_client: httpx.AsyncClient | None = None
        if transport is not None:
            # 测试注入：独立 client 挂 MockTransport，绝不写进程级单例
            self._own_client = httpx.AsyncClient(
                base_url=self.base_url, timeout=timeout, transport=transport,
            )
        self.available = True

    @property
    def dim(self) -> int:
        return self._dim if self._dim is not None else settings.embedding_dim

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """批量嵌入：按 batch_size 切批，拼接结果（顺序与输入一致）。

        任一批失败（维度/退避穷尽/单文本 4xx）即抛异常——整批 fail-fast 语义由调用方
        的事务边界保证（embed_missing_chunks 单 session_scope，异常即全量回滚）。
        """
        if not texts:
            return []
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            out.extend(await self._embed_one(list(texts[i:i + self.batch_size])))
        return out

    # —— 内部 ——

    async def _embed_one(self, batch: list[str]) -> list[list[float]]:
        """单批：请求（含重试）→ 4xx 减半 → 解析校验 → L2 归一化。"""
        payload = await self._request_with_retry(batch)
        if payload is None:
            # 其他 4xx：自适应减半（Spike 探针 B 依据）；单文本仍 4xx → 放弃
            if len(batch) <= 1:
                raise EmbeddingUnavailable(
                    f"embedding 4xx persists for single text (model={self.model})")
            mid = len(batch) // 2
            return await self._embed_one(batch[:mid]) + await self._embed_one(batch[mid:])
        vecs = self._parse_validate(payload, n=len(batch))
        return [self._l2_normalize(v) for v in vecs]

    async def _request_with_retry(self, batch: list[str]) -> dict | None:
        """POST /embeddings。200 → 响应 JSON；可减半 4xx → None；其余失败路径抛 EmbeddingUnavailable。"""
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        body = {"model": self.model, "input": batch}
        client = self._own_client or _shared_client()
        url = "/embeddings" if self._own_client is not None else f"{self.base_url}/embeddings"
        last_desc = ""
        for attempt in range(self.max_retries + 1):
            try:
                r = await client.post(url, json=body, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_desc = f"{type(e).__name__}: {e}"
                if attempt < self.max_retries:
                    delay = self._backoff(attempt)
                    log.warning("embedding endpoint %s (attempt %d/%d), retry in %.1fs",
                                last_desc, attempt + 1, self.max_retries + 1, delay)
                    await asyncio.sleep(delay)
                    continue
                raise EmbeddingUnavailable(f"embedding endpoint unreachable: {last_desc}") from e
            if r.status_code == 200:
                return r.json()
            if r.status_code in (401, 403):
                # 鉴权失败不重试（配置错误，退避无意义）
                raise EmbeddingUnavailable(
                    f"embedding endpoint auth failed ({r.status_code})")
            if r.status_code == 429 or r.status_code >= 500:
                last_desc = f"HTTP {r.status_code}: {r.text[:200]}"
                if attempt < self.max_retries:
                    delay = self._backoff(attempt)
                    log.warning("embedding endpoint %s (attempt %d/%d), retry in %.1fs",
                                last_desc, attempt + 1, self.max_retries + 1, delay)
                    await asyncio.sleep(delay)
                    continue
                raise EmbeddingUnavailable(
                    f"embedding endpoint busy after {self.max_retries + 1} attempts: {last_desc}")
            # 其他 4xx（400/404/422...）：可减半重试，由 _embed_one 处理
            log.info("embedding batch HTTP %d -> adaptive halve (n=%d)", r.status_code, len(batch))
            return None
        raise EmbeddingUnavailable(f"embedding request failed: {last_desc}")

    def _backoff(self, attempt: int) -> float:
        if not self.backoff_s:
            return 0.0
        return self.backoff_s[min(attempt, len(self.backoff_s) - 1)]

    def _parse_validate(self, payload: dict, n: int) -> list[list[float]]:
        """响应解析：按 data[i].index 还原顺序 + 维度守门（不等长/维度错均 fail-fast）。"""
        data = payload.get("data")
        if not isinstance(data, list) or len(data) != n:
            raise EmbeddingError(
                f"embedding response malformed: expected {n} items, got {type(data).__name__}")
        data_sorted = sorted(data, key=lambda d: d.get("index", 0))
        vecs = [d.get("embedding") for d in data_sorted]
        for i, v in enumerate(vecs):
            if not isinstance(v, list):
                raise EmbeddingError(f"embedding item {i} is not a list")
            if len(v) != self.dim:
                raise EmbeddingDimError(
                    f"embedding dim mismatch: expected {self.dim}, got {len(v)} "
                    f"(model={self.model})")
        return vecs

    @staticmethod
    def _l2_normalize(vec: list[float]) -> list[float]:
        """L2 归一化（幂等）：范数 0（全零向量）原样返回，防除零。"""
        n = math.sqrt(sum(x * x for x in vec))
        if n <= 0:
            return vec
        return [x / n for x in vec]


class NullEmbedder:
    """无向量腿信号：EMBEDDING_BASE_URL 未配置时的安全桩。

    embed_batch 返回 None（区别于「成功嵌入 0 条」），available=False 供门控判断。
    """

    available = False

    async def embed_batch(self, texts: list[str]) -> None:
        return None


_default_embedder: EmbeddingClient | NullEmbedder | None = None


def default_embedder() -> EmbeddingClient | NullEmbedder:
    """工厂：按 settings 判定真实客户端或 NullEmbedder（模块内惰性缓存）。

    EMBEDDING_BASE_URL 未配置 → NullEmbedder：检索退纯词法、补嵌返回 0，永不 crash。
    """
    global _default_embedder
    if _default_embedder is None:
        if not settings.embedding_base_url:
            _default_embedder = NullEmbedder()
        else:
            _default_embedder = EmbeddingClient(
                base_url=settings.embedding_base_url,
                api_key=settings.embedding_api_key,
                model=settings.embedding_model,
                batch_size=settings.ingest_embed_batch,
            )
    return _default_embedder


_retrieval_embedder: EmbeddingClient | NullEmbedder | None = None


def retrieval_embedder() -> EmbeddingClient | NullEmbedder:
    """检索向量腿专用客户端（独立缓存）。

    风险表缓解：端点宕机/网络抖动不让检索变慢——max_retries 收紧为 1、timeout 15s，
    失败即降级词法（写路径 default_embedder 保持 3 次/60s）。未配置端点 → 复用
    NullEmbedder 语义（available=False，门控在 retrieval.py 侧）。
    """
    global _retrieval_embedder
    if _retrieval_embedder is None:
        if not settings.embedding_base_url:
            _retrieval_embedder = NullEmbedder()
        else:
            _retrieval_embedder = EmbeddingClient(
                base_url=settings.embedding_base_url,
                api_key=settings.embedding_api_key,
                model=settings.embedding_model,
                batch_size=8,
                max_retries=1,
                timeout=15.0,
            )
    return _retrieval_embedder


async def embed_missing_chunks(
    material_id: str, *, batch_size: int = 32, model: str | None = None
) -> int:
    """补嵌缺失/过期向量的 chunk 行（EMB-01 公共契约，P2 runner 调用）。

    选择条件：embedding IS NULL **或** embed_model != 当前模型（混模型防线：
    换模型后旧行自动重嵌；embed_model 过滤保证旧向量不参与向量腿查询）。
    单 session_scope 事务：任一批维度错配（EmbeddingDimError）向上抛、全量回滚
    （整批不落库）。幂等：全部行已嵌入且模型一致时返回 0。

    返回补嵌行数；NullEmbedder（未配置端点）直接返回 0。
    """
    emb = default_embedder()
    if not getattr(emb, "available", False):
        return 0
    target_model = model or settings.embedding_model
    if batch_size <= 0:
        batch_size = 32
    count = 0
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(KnowledgeChunk)
                    .where(
                        KnowledgeChunk.material_id == material_id,
                        or_(
                            KnowledgeChunk.embedding.is_(None),
                            KnowledgeChunk.embed_model != target_model,
                        ),
                    )
                    .order_by(KnowledgeChunk.id.asc())
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return 0
        for i in range(0, len(rows), batch_size):
            batch = rows[i:i + batch_size]
            vecs = await emb.embed_batch([r.content for r in batch])
            for row, vec in zip(batch, vecs):
                # Python list 直赋：PG 走 pgvector bind_processor，sqlite 走 JSON 变体
                row.embedding = vec
                row.embed_model = target_model
                count += 1
        await s.flush()
    log.info("embed_missing_chunks material=%s model=%s embedded=%d",
             material_id, target_model, count)
    return count


class RealConceptEmbedder:
    """真实概念归一化 Embedder（EMBEDDING_BACKEND=real 时接入 ConceptNormalizer）。

    满足 normalization.py 的 Embedder Protocol（embed/recall）：
    - embed：单文本 → 真向量（EMBEDDING_DIM 维，L2 已归一化），替换 MockEmbedder
      的 `[len, text]` 塞文本技巧；
    - recall：ConceptNode 规范名批量嵌入 + Python 余弦相似度（向量已 L2 归一化，
      点积即余弦），降序 topk。取样宽度 topk*8 对齐 MockEmbedder 现有行为；
    - 候选批量嵌入失败 → EmbeddingUnavailable（normalizer 调用方已有 try/except）。
    """

    def __init__(self, client: EmbeddingClient):
        self._client = client

    async def embed(self, text: str) -> list[float]:
        return (await self._client.embed_batch([text]))[0]

    async def recall(self, vec: list[float], session_id: str,
                     topk: int) -> list[tuple[str, float]]:
        async with session_scope() as s:
            rows = (
                (
                    await s.execute(
                        select(ConceptNode.concept_id, ConceptNode.canonical_name)
                        .order_by(ConceptNode.canonical_name)
                        .limit(topk * 8)
                    )
                )
                .all()
            )
        if not rows:
            return []
        try:
            cvecs = await self._client.embed_batch([r[1] for r in rows])
        except EmbeddingError as e:
            raise EmbeddingUnavailable(f"concept recall embed failed: {e}") from e
        out = [
            (cid, round(sum(a * b for a, b in zip(vec, cvec)), 4))
            for (cid, _name), cvec in zip(rows, cvecs)
        ]
        out.sort(key=lambda x: x[1], reverse=True)
        return out[:topk]
