"""混合检索（EMB-02）：jieba 词法腿 + pgvector 向量腿，RRF k=60 融合，可降级。

升级 `get_material_context_detail` 的 chunk 路径（service.py dispatch 调入），
签名与返回形状不变，routes_qa.py 三个调用点零改动。

- 词法腿：ORM select + content ILIKE OR 链（PG/sqlite 双方言可移植），应用侧
  `sum(t in content.lower() for t in terms)` 打分（大小写不敏感，与 ILIKE 同口径），
  top20 rank。
- 向量腿：`cosine_distance` 排序 + **embed_model == 当前模型过滤（混模型防线，永不省略）**
  + embedding IS NOT NULL；未配置 embedder / sqlite / embedder 抛任何异常 → 空向量腿
  （降级纯词法，不 crash）。检索用 retrieval_embedder（max_retries=1 快速失败）。
- RRF：`1/(k+rank)` 两腿相加，缺腿贡献 0，k=60（论文默认）。
- 证据前缀（EMB-03 文件级锚点）：`module_path/symbol_name — 内容[:160]`，
  module_path 缺失回退 source_path。

诚实边界（PLAN.md Must-have 备注）：EMB-03 落地为**文件级锚点**（module_path ↔ 目录
路径、source_path ↔ 文件路径），无行号——行号精度需 P2 chunker 增加 line 列后才有
数据源。mp/sym 由 P2 的 ORM 补列（6ce4fb7）接入本模块 select，未填充时前缀按
evidence_prefix 退化链回退 source_path。
"""
from __future__ import annotations

import logging
import re

from sqlalchemy import or_, select, text

from app.config import settings
from app.db import is_sqlite, session_scope
from app.learning.embedder import retrieval_embedder
from app.models.tables import KnowledgeChunk

log = logging.getLogger(__name__)

LEX_TOP = 20       # 词法腿 rank 截断
VEC_TOP = 20       # 向量腿 rank 截断
FUSED_TOP = 12     # RRF 融合后取前 12 条组装
SNIPPET_CHARS = 160
BIG_RANK = 10 ** 9  # 缺腿 rank 兜底（贡献 0）


async def has_chunks(material_id: str) -> bool:
    """材料是否已有 knowledge_chunk 行（dispatch 门禁；material_id 有 btree 索引，LIMIT 1 微秒级）。"""
    if is_sqlite():
        sql = "SELECT 1 FROM knowledge_chunk WHERE material_id = :mid LIMIT 1"
    else:
        # CAST 先例沿用 service.py 现有 text() 用法（asyncpg 需显式 uuid）
        sql = "SELECT 1 FROM knowledge_chunk WHERE material_id = CAST(:mid AS uuid) LIMIT 1"
    async with session_scope() as s:
        r = await s.execute(text(sql), {"mid": material_id})
        return r.first() is not None


def rrf_fuse(lex_rank: dict[int, int], vec_rank: dict[int, int], k: int = 60) -> list[int]:
    """RRF 融合（纯函数）：score = 1/(k+lex_rank) + 1/(k+vec_rank)，缺腿贡献 0。

    lex_rank/vec_rank: chunk_id -> 名次（1 起）。返回按融合分降序的 id 列表。
    """
    ids = set(lex_rank) | set(vec_rank)
    return sorted(
        ids,
        key=lambda i: -(
            1 / (k + lex_rank.get(i, BIG_RANK)) + 1 / (k + vec_rank.get(i, BIG_RANK))
        ),
    )


def extract_query_terms(query: str) -> list[str]:
    """查询词提取：jieba 切词过滤 ≥2 字、去重、截断 12。

    jieba 缺失时回退标点切词（复刻 service.py 现有逻辑：中文问句无空格，
    re 按标点分词兜底）。返回词序稳定（dict.fromkeys 保序去重）。
    """
    terms = [w for w in re.split(r"[\s，。、；？?]+", query) if len(w) >= 2]
    try:
        import jieba
        jieba_terms = [w for w in jieba.lcut(query) if len(w) >= 2]
        terms = list(dict.fromkeys(terms + jieba_terms))
    except ImportError:
        pass
    return terms[:12]


def evidence_prefix(mp: str | None, sym: str | None, source_path: str | None) -> str:
    """证据前缀（EMB-03 文件级锚点）：`mp/sym` 优先，退化 sym → mp → source_path → ""。"""
    if mp and sym:
        return f"{mp}/{sym}"
    if sym:
        return sym
    if mp:
        return mp
    if source_path:
        return source_path
    return ""


def pack_budget(snippets: list[str], max_chars: int) -> tuple[list[str], str]:
    """预算装箱（纯函数，复刻 service.py 现语义）：按序贪心装、超预算跳过（不 break，
    后面可能更小）；全空但首命中存在 → 截断保留首命中（相关性优先，不塞无关内容）。

    返回 (装箱后的 snippets, 拼接的 context_text)。
    """
    out: list[str] = []
    total = 0
    for snip in snippets:
        if total + len(snip) > max_chars:
            continue
        out.append(snip)
        total += len(snip)
    if not out and snippets:
        out.append(snippets[0][:max_chars])
    return out, "\n\n".join(out)


# ---------------------------------------------------------------- 内部腿

async def _lexical_leg(material_id: str, terms: list[str]) -> dict[int, int]:
    """词法腿：ILIKE OR 链召回 + 应用侧打分排序，返回 {chunk_id: rank(1起)} top20。

    打分必须与 ILIKE 同为大小写不敏感（terms 保留查询原文大小写）：不变量
    「凡被 ILIKE 召回者 score>=1」，否则 0 分行进 lex rank 污染 RRF 与 matched。
    """
    if not terms:
        return {}
    conds = [KnowledgeChunk.content.ilike(f"%{t}%") for t in terms]
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(KnowledgeChunk.id, KnowledgeChunk.content)
                    .where(KnowledgeChunk.material_id == material_id, or_(*conds))
                )
            )
            .all()
        )
    terms_lower = [t.lower() for t in terms]  # 与 ILIKE 口径对齐，见 docstring 不变量
    scored = sorted(
        ((r[0], sum(1 for t in terms_lower if t in r[1].lower())) for r in rows),
        key=lambda x: (-x[1], x[0]),
    )
    return {cid: rank + 1 for rank, (cid, _sc) in enumerate(scored[:LEX_TOP])}


async def _vector_leg(material_id: str, query: str, model: str,
                      embedder=None) -> dict[int, int]:
    """向量腿：embed 查询 → cosine_distance 排序 top20，返回 {chunk_id: rank(1起)}。

    门控（sqlite / 未配置 embedder）与失败（embedder 异常 / DB 异常）一律空腿降级，
    log.warning 不 crash。embed_model 过滤是混模型防线，永不省略。
    embedder 参数仅供 DB 集成测试注入固定向量 embedder（生产恒 None）。
    """
    if is_sqlite():
        return {}
    try:
        gate = default_embedder_gate()
        if not getattr(gate, "available", False):
            return {}
        if embedder is None:
            embedder = retrieval_embedder()  # max_retries=1：检索快速失败，不让重试拖慢问答
        qvec = (await embedder.embed_batch([query]))[0]
        async with session_scope() as s:
            rows = (
                (
                    await s.execute(
                        select(KnowledgeChunk.id)
                        .where(
                            KnowledgeChunk.material_id == material_id,
                            KnowledgeChunk.embed_model == model,  # 混模型防线
                            KnowledgeChunk.embedding.is_not(None),
                        )
                        .order_by(KnowledgeChunk.embedding.cosine_distance(qvec))
                        .limit(VEC_TOP)
                    )
                )
                .all()
            )
        return {r[0]: rank + 1 for rank, r in enumerate(rows)}
    except Exception as e:  # 降级契约：向量腿任何异常都不影响词法结果
        log.warning("vector leg degraded for material=%s: %s", material_id, e)
        return {}


def default_embedder_gate():
    """向量腿门控对象（独立小函数：hermetic 测试 monkeypatch 点，语义 = default_embedder）。"""
    from app.learning.embedder import default_embedder
    return default_embedder()


async def _fetch_chunks(
    material_id: str, ids: list[int]
) -> dict[int, tuple[str, str | None, str | None, str | None]]:
    """按 id 取回 (content, module_path, symbol_name, source_path)（证据前缀数据源）。"""
    if not ids:
        return {}
    async with session_scope() as s:
        rows = (
            (
                await s.execute(
                    select(
                        KnowledgeChunk.id,
                        KnowledgeChunk.content,
                        KnowledgeChunk.module_path,
                        KnowledgeChunk.symbol_name,
                        KnowledgeChunk.source_path,
                    )
                    .where(KnowledgeChunk.id.in_(ids))
                )
            )
            .all()
        )
    return {r[0]: (r[1], r[2], r[3], r[4]) for r in rows}


async def _count_chunks(material_id: str) -> int:
    if is_sqlite():
        sql = "SELECT COUNT(*) FROM knowledge_chunk WHERE material_id = :mid"
    else:
        sql = "SELECT COUNT(*) FROM knowledge_chunk WHERE material_id = CAST(:mid AS uuid)"
    async with session_scope() as s:
        r = await s.execute(text(sql), {"mid": material_id})
        return int(r.scalar_one())


# ---------------------------------------------------------------- 组装入口

async def context_from_chunks(material_id: str, query: str, max_chars: int = 2000) -> dict:
    """chunk 化材料的混合检索组装。返回形状与 get_material_context_detail 完全一致：
    {context_text, snippets, preparation, total_chunks, matched_chunks}。

    零命中 → 空返回（防同质化决策保留：不塞材料开头）。
    """
    total = await _count_chunks(material_id)
    terms = extract_query_terms(query)
    lex_rank = await _lexical_leg(material_id, terms)
    vec_rank = await _vector_leg(material_id, query, settings.embedding_model)
    fused = rrf_fuse(lex_rank, vec_rank)[:FUSED_TOP]
    if not fused:
        return {"context_text": "", "snippets": [], "preparation": 0.0,
                "total_chunks": total, "matched_chunks": 0}
    chunks = await _fetch_chunks(material_id, fused)
    snippets: list[str] = []
    for cid in fused:
        info = chunks.get(cid)
        if not info:
            continue  # 融合后行已被删除（并发安全）
        content, mp, sym, source_path = info
        prefix = evidence_prefix(mp, sym, source_path)
        snippets.append(f"{prefix} — {content[:SNIPPET_CHARS]}" if prefix
                        else content[:SNIPPET_CHARS])
    out, ctx_text = pack_budget(snippets, max_chars)
    matched = len(fused)
    prep = round(matched / total, 3) if total else 0.0
    return {
        "context_text": ctx_text,
        "snippets": out,
        "preparation": prep,
        "total_chunks": total,
        "matched_chunks": matched,
    }
