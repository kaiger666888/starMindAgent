"""Embedding 端点探针 + pgvector 绑定实测（Phase 3 Spike，Task 1）。

一次性探针脚本，不进 pytest。目标（PLAN.md Spike 判定程序）：
- 探测配置的 / OpenAI 兼容 embedding 端点：维度、L2 归一化、批量上限、错误形态
- --pg：对真实 PG16 knowledge_chunk 实测两条向量绑定路（ORM pgvector vs CAST 字面量），
  消解 PROJECT.md「pgvector pip 包 vs CAST」挂起决策
- 端点全部不可达 / 未配置 → `{"available": false, ...}` 且 **exit 0**
  （降级是合法结论：EMBEDDING_BASE_URL 留空即 NullEmbedder 纯词法，永不 crash）

用法（cwd = backend）：
    python scripts/embedding_spike.py --json           # 端点探测
    python scripts/embedding_spike.py --json --pg      # + pgvector 绑定实测
    python scripts/embedding_spike.py --pg --pg-cleanup  # 先清历史探针行（幂等）

探测目标顺序（EMBEDDING_BASE_URL 未设时逐个回退）：
    1. $EMBEDDING_BASE_URL（+ $EMBEDDING_API_KEY / $EMBEDDING_MODEL，默认 BAAI/bge-m3）
    2. $LLM_BASE_URL 的 /embeddings（higress 网关；LLM_API_KEY 缺失/无效 → 401 记录，不 crash）
    3. Ollama http://localhost:11434/v1（本地回退，key 任意非空串）

import 期零副作用（无网络调用、无 DB 连接）——`python -c "import scripts.embedding_spike"` 必须干净。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from typing import Any

# ---------------------------------------------------------------- 常量
PROBE_TEXTS = [
    "一致性哈希如何解决分布式缓存的扩容问题？",
    "Raft leader election uses randomized timeouts.",
    "向量检索的召回率与 topk 截断相关。",
]
BATCH_SAFE = 32      # 探针 B：安全批量（research/STACK §3 社区情报值）
BATCH_OVER = 33      # 探针 B：越界批量（期望 4xx；若 200 则记录实际上限）
WRONG_MODEL = "__definitely_not_a_real_model__"  # 探针 C：错误模型名
OLLAMA_URL = "http://localhost:11434/v1"
# 127.0.0.1 而非 localhost：Windows 下 asyncpg 先试 ::1 超时（实测 21s/连接）
PG_DEFAULT_URL = "postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test"
PROBE_USER_ID = "__emb_spike_probe__"      # --pg 探针行标记（cleanup 按 user_id 定位）
PROBE_TITLE = "__emb_spike_probe__ material"
REQ_TIMEOUT = 15.0  # 秒；探针要求快速失败，生产路径的 60s 不适用


# ---------------------------------------------------------------- HTTP 探针
def _candidate_endpoints() -> list[dict]:
    """按优先级组装待探测端点列表。"""
    out: list[dict] = []
    base = os.getenv("EMBEDDING_BASE_URL", "").strip()
    if base:
        out.append({
            "name": "env:EMBEDDING_BASE_URL", "base": base.rstrip("/"),
            "key": os.getenv("EMBEDDING_API_KEY", "").strip(),
            "model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3").strip() or "BAAI/bge-m3",
        })
    llm_base = os.getenv("LLM_BASE_URL", "").strip()
    if llm_base:
        out.append({
            "name": "gateway:LLM_BASE_URL/embeddings", "base": llm_base.rstrip("/"),
            "key": os.getenv("LLM_API_KEY", "").strip(),
            "model": os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3").strip() or "BAAI/bge-m3",
        })
    out.append({
        "name": "ollama:local", "base": OLLAMA_URL,
        "key": os.getenv("EMBEDDING_API_KEY", "ollama").strip() or "ollama",
        "model": os.getenv("EMBEDDING_MODEL", "nomic-embed-text").strip() or "nomic-embed-text",
    })
    return out


async def _post_embeddings(client, base: str, key: str, model: str,
                           texts: list[str]) -> tuple[int | None, Any]:
    """POST /embeddings，返回 (status, 解析后的 JSON 或原始文本片段)。网络错 → (None, 原因)。"""
    import httpx
    headers = {"Authorization": f"Bearer {key}"} if key else {}  # 空 key 不发头（b'Bearer ' 非法）
    try:
        r = await client.post(
            f"{base}/embeddings",
            json={"model": model, "input": texts},
            headers=headers,
            timeout=REQ_TIMEOUT,
        )
        try:
            body: Any = r.json()
        except ValueError:
            body = r.text[:300]
        return r.status_code, body
    except httpx.TimeoutException:
        return None, "timeout"
    except OSError as e:  # ConnectionRefused/NameResolution 等
        return None, f"{type(e).__name__}: {e}"


def _l2(vec: list[float]) -> float:
    return math.sqrt(sum(x * x for x in vec))


async def probe_endpoint(base: str, key: str, model: str) -> dict:
    """探针 A/B/C 串行执行。返回该端点的完整结论。"""
    import httpx
    res: dict[str, Any] = {"endpoint": base, "model": model, "available": False}
    async with httpx.AsyncClient() as client:
        # —— 探针 A：3 条短文本 → 维度 + L2 范数 ——
        status, body = await _post_embeddings(client, base, key, model, PROBE_TEXTS)
        res["probe_a"] = {"status": status}
        if status != 200:
            res["probe_a"]["error"] = body if isinstance(body, str) else json.dumps(body)[:300]
            # 401/403：端点活着但 key 无效 —— 可达性与授权分开记录
            if status in (401, 403):
                res["reachable_unauthorized"] = True
            return res
        data = sorted(body["data"], key=lambda d: d.get("index", 0))
        dims = sorted({len(d["embedding"]) for d in data})
        norms = [round(_l2(d["embedding"]), 4) for d in data]
        res["probe_a"].update({
            "dims": dims,
            "l2_norms": norms,
            "l2_normalized": all(abs(n - 1.0) < 0.01 for n in norms),
        })
        res["available"] = True

        # —— 探针 B：批量上限（batch=32 期望 200；batch=33 期望 4xx）——
        filler = ["批量大小的探针填充文本。" * 3] * BATCH_SAFE
        s32, _ = await _post_embeddings(client, base, key, model, filler)
        over_filler = ["批量大小的探针填充文本。" * 3] * BATCH_OVER
        s33, b33 = await _post_embeddings(client, base, key, model, over_filler)
        res["probe_b"] = {
            f"batch_{BATCH_SAFE}_status": s32,
            f"batch_{BATCH_OVER}_status": s33,
            "batch_33_error": b33 if isinstance(b33, str) else json.dumps(b33)[:200],
            "batch_max": BATCH_SAFE if (s32 == 200 and s33 is not None and s33 >= 400)
                         else (BATCH_OVER if s33 == 200 else None),
        }

        # —— 探针 C：错误模型名 → 错误形态（fail-fast 分类依据）——
        sc, bc = await _post_embeddings(client, base, key, WRONG_MODEL, ["x"])
        res["probe_c"] = {"wrong_model_status": sc,
                          "error_shape": bc if isinstance(bc, str) else json.dumps(bc)[:300]}
    return res


async def run_http_probe() -> dict:
    """逐端点探测，首个 available 即停。全部失败 → available:false + fallback 标记。"""
    candidates = _candidate_endpoints()
    env_configured = bool(os.getenv("EMBEDDING_BASE_URL", "").strip())
    attempts = []
    for cand in candidates:
        try:
            r = await probe_endpoint(cand["base"], cand["key"], cand["model"])
        except Exception as e:  # 探针自身异常也记入结论，永不 crash
            r = {"endpoint": cand["base"], "available": False,
                 "probe_a": {"status": None, "error": f"{type(e).__name__}: {e}"}}
        r["source"] = cand["name"]
        attempts.append(r)
        if r.get("available"):
            return {"available": True, "fallback": None, "attempts": attempts}
    # 全部不可用：区分 ollama 兜底与彻底没有
    fallback = "ollama" if any(a.get("source") == "ollama:local" for a in candidates) else "none"
    return {"available": False, "fallback": fallback,
            "env_configured": env_configured, "attempts": attempts}


# ---------------------------------------------------------------- PG 探针
async def _pg_cleanup(engine) -> int:
    """删除历史探针行（按 user_id 标记定位，CASCADE 带走 material + chunks）。幂等。"""
    from sqlalchemy import text
    async with engine.begin() as conn:
        r = await conn.execute(text("DELETE FROM app_user WHERE user_id = :u"), {"u": PROBE_USER_ID})
        return r.rowcount or 0


async def run_pg_probe(cleanup: bool) -> dict:
    """对真实 PG16 knowledge_chunk 实测两条向量绑定路。

    - orm_bind：pgvector.sqlalchemy.VECTOR ORM 赋 Python list + cosine_distance 查询
    - cast_literal：裸 SQL CAST(:v AS vector) 字符串绑定
    默认事务回滚不留数据；--pg-cleanup 先删历史探针行（幂等）。
    """
    from sqlalchemy import text, select
    from sqlalchemy.ext.asyncio import create_async_engine

    # `python scripts/embedding_spike.py` 时 sys.path 只有 scripts/，补 backend 根
    # 以便 import app.*（python -m scripts.embedding_spike / pytest 环境下是幂等 no-op）
    _backend_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _backend_root not in sys.path:
        sys.path.insert(0, _backend_root)

    url = os.getenv("DATABASE_URL", PG_DEFAULT_URL)
    if url.startswith("sqlite"):
        return {"orm_bind": "skipped", "cast_literal": "skipped", "reason": "sqlite 不适用 --pg 探针"}
    if "+asyncpg" not in url and url.startswith("postgresql"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)

    out: dict[str, Any] = {}
    try:
        if cleanup:
            out["cleaned_rows"] = await _pg_cleanup(engine)
    except Exception as e:
        out["cleanup_error"] = f"{type(e).__name__}: {e}"

    try:
        # 全程单事务，末尾回滚 → 默认零残留
        async with engine.connect() as conn:
            trans = await conn.begin()
            try:
                vec_a = [1.0] + [0.0] * 1023          # 单位向量 A（1024 维，满足 typmod）
                vec_b = [0.0, 1.0] + [0.0] * 1022     # 与 A 正交
                from app.models.tables import AppUser, KnowledgeChunk, LearningMaterial
                from app.db import session_scope  # noqa: F401  (仅确认 app 包可导入)

                conn_exec = conn  # 共用连接

                # 基础行：app_user + learning_material（FK 链）
                await conn_exec.execute(text(
                    "INSERT INTO app_user (user_id) VALUES (:u) ON CONFLICT DO NOTHING"
                ), {"u": PROBE_USER_ID})
                row = (await conn_exec.execute(text(
                    "INSERT INTO learning_material (user_id, title, content, content_plain) "
                    "VALUES (:u, :t, :c, :c) RETURNING material_id"
                ), {"u": PROBE_USER_ID, "t": PROBE_TITLE, "c": "spike"}))
                material_id = row.scalar_one()

                # —— 路 1：pgvector ORM 绑定（真实 P3 写入路径）——
                try:
                    from pgvector.sqlalchemy import VECTOR
                    # 借 ORM 单元但走同一连接：直接用 Core insert + VECTOR 类型处理器
                    import sqlalchemy as sa
                    tbl = KnowledgeChunk.__table__
                    ins = tbl.insert().values(
                        material_id=material_id, chunk_index=0, content="orm path",
                        embedding=vec_a, embed_model="spike-probe",
                    )
                    await conn_exec.execute(ins)
                    got = (await conn_exec.execute(
                        select(KnowledgeChunk.id).where(
                            KnowledgeChunk.material_id == material_id,
                            KnowledgeChunk.embed_model == "spike-probe",
                        ).order_by(KnowledgeChunk.embedding.cosine_distance(vec_b)).limit(1)
                    )).scalar_one_or_none()
                    # cosine_distance(A, B)=1（正交）→ 有 id 返回即查询通路 OK；
                    # 再用同向量查（距离 0）验证排序方向
                    got_self = (await conn_exec.execute(
                        select(KnowledgeChunk.id).where(
                            KnowledgeChunk.material_id == material_id,
                            KnowledgeChunk.embed_model == "spike-probe",
                        ).order_by(KnowledgeChunk.embedding.cosine_distance(vec_a)).limit(1)
                    )).scalar_one()
                    dist = (await conn_exec.execute(text(
                        "SELECT embedding <=> CAST(:v AS vector) FROM knowledge_chunk "
                        "WHERE material_id = :m AND embed_model = 'spike-probe'"
                    ), {"v": "[" + ",".join(f"{x:g}" for x in vec_a) + "]", "m": str(material_id)})).scalar_one()
                    out["orm_bind"] = "pass" if (got_self is not None and abs(dist) < 1e-6) else "fail"
                    out["orm_bind_detail"] = {"self_distance": round(float(dist), 6)}
                except Exception as e:
                    out["orm_bind"] = "fail"
                    out["orm_bind_detail"] = f"{type(e).__name__}: {e}"

                # —— 路 2：裸 SQL CAST(:v AS vector) 字符串绑定 ——
                try:
                    vec_lit = "[" + ",".join(f"{x:g}" for x in vec_b) + "]"
                    await conn_exec.execute(text(
                        "INSERT INTO knowledge_chunk (material_id, chunk_index, content, "
                        "embedding, embed_model) VALUES (CAST(:m AS uuid), 1, :c, "
                        "CAST(:v AS vector), 'spike-probe-cast')"
                    ), {"m": str(material_id), "c": "cast path", "v": vec_lit})
                    near = (await conn_exec.execute(text(
                        "SELECT content FROM knowledge_chunk "
                        "WHERE material_id = CAST(:m AS uuid) AND embed_model = 'spike-probe-cast' "
                        "ORDER BY embedding <=> CAST(:v AS vector) LIMIT 1"
                    ), {"m": str(material_id), "v": vec_lit})).scalar_one()
                    out["cast_literal"] = "pass" if near == "cast path" else "fail"
                except Exception as e:
                    out["cast_literal"] = "fail"
                    out["cast_literal_detail"] = f"{type(e).__name__}: {e}"
            finally:
                await trans.rollback()  # 探针数据零残留
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        out.setdefault("orm_bind", "fail")
        out.setdefault("cast_literal", "fail")
    finally:
        await engine.dispose()
    return out


# ---------------------------------------------------------------- 入口
async def _main() -> dict:
    ap = argparse.ArgumentParser(description="Embedding 端点 + pgvector 绑定探针（Phase 3 Spike）")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出（人类可读也用 JSON，简化）")
    ap.add_argument("--pg", action="store_true", help="附加 pgvector ORM/CAST 绑定实测（需 PG16 测试库）")
    ap.add_argument("--pg-cleanup", action="store_true", help="--pg 前先删除历史探针行（幂等）")
    args = ap.parse_args()

    result: dict[str, Any] = await run_http_probe()
    if args.pg:
        result["pg"] = await run_pg_probe(args.pg_cleanup)
    return result


def main() -> int:
    result = asyncio.run(_main())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0  # 降级是合法结论：端点缺失/401 都不改变退出码


if __name__ == "__main__":
    sys.exit(main())
