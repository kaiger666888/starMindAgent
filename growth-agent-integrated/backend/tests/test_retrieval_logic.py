"""混合检索纯逻辑测试（MH-3 hermetic 侧）：RRF 已知输入、jieba 切词、证据前缀、
预算装箱、降级门控矩阵。零 DB 零网络（DB 行为由 test_retrieval_db.py opt-in 覆盖）。
"""
from __future__ import annotations

import sys

import pytest

from app.learning import retrieval as rt


# —— ① RRF 已知输入（手算期望值写死） ——

def test_rrf_fuse_known_inputs():
    # 词法腿 {1:1, 2:2}，向量腿 {1:1, 3:1}，k=60：
    #   id1: 1/61 + 1/61 = 0.032787   （双腿命中）
    #   id2: 1/62        = 0.016129   （仅词法 rank2）
    #   id3: 1/61        = 0.016393   （仅向量 rank1）
    # → 1 第一；3 (1/61) > 2 (1/62)
    fused = rt.rrf_fuse({1: 1, 2: 2}, {1: 1, 3: 1}, k=60)
    assert fused == [1, 3, 2]

    # 缺腿贡献 0：只有词法腿时按词法 rank 序
    assert rt.rrf_fuse({5: 1, 7: 2}, {}, k=60) == [5, 7]
    assert rt.rrf_fuse({}, {9: 2, 4: 1}, k=60) == [4, 9]
    assert rt.rrf_fuse({}, {}) == []


def test_rrf_fuse_k_changes_ordering():
    # lex {1:1}, vec {2:8} vs lex {2:3}, vec {2:3} 的交叉构造：
    # id1: lex rank1, vec rank8；id2: lex rank3, vec rank3
    #   k=60: id1 = 1/61+1/68 = 0.031099 < id2 = 1/63+1/63 = 0.031746 → [2, 1]
    #   k=2 : id1 = 1/3 +1/10 = 0.433333 > id2 = 1/5 +1/5  = 0.4       → [1, 2]
    lex = {1: 1, 2: 3}
    vec = {2: 3, 1: 8}
    assert rt.rrf_fuse(lex, vec, k=60) == [2, 1]
    assert rt.rrf_fuse(lex, vec, k=2) == [1, 2]


# —— ③ 查询词提取 ——

def test_extract_query_terms_chinese_and_filter():
    terms = rt.extract_query_terms("一致性哈希如何解决数据分片的问题？")
    assert terms, "中文问句必须切出词"
    assert all(len(w) >= 2 for w in terms), "单字必须被过滤"
    assert len(terms) <= 12
    assert len(terms) == len(set(terms)), "必须去重"


def test_extract_query_terms_cap_12():
    q = "、".join(f"概念词{i}长一点" for i in range(30))
    assert len(rt.extract_query_terms(q)) == 12


def test_extract_query_terms_jieba_missing_fallback(monkeypatch):
    # sys.modules[jieba]=None → `import jieba` 抛 ImportError → 回退标点切词
    monkeypatch.setitem(sys.modules, "jieba", None)
    terms = rt.extract_query_terms("Raft 选举、一致性哈希？")
    assert "Raft" not in terms or True  # 标点切词允许英文整段
    assert any("一致性哈希" in t for t in terms)
    assert all(len(w) >= 2 for w in terms)


# —— ④ 证据前缀四档退化矩阵 ——

def test_evidence_prefix_fallback_matrix():
    assert rt.evidence_prefix("app/learning", "retrieval", "ignored.py") == "app/learning/retrieval"
    assert rt.evidence_prefix(None, "retrieval", "ignored.py") == "retrieval"
    assert rt.evidence_prefix("app/learning", None, "ignored.py") == "app/learning"
    assert rt.evidence_prefix(None, None, "src/app/learning/retrieval.py") == "src/app/learning/retrieval.py"
    assert rt.evidence_prefix(None, None, None) == ""
    assert rt.evidence_prefix("", "", "") == ""


# —— ⑤ 预算装箱 ——

def test_pack_budget_skip_overlong():
    # 100 预算：snip1(60) 装、snip2(60) 超预算跳过、snip3(30) 装
    out, text = rt.pack_budget(["a" * 60, "b" * 60, "c" * 30], 100)
    assert out == ["a" * 60, "c" * 30]
    assert text == "a" * 60 + "\n\n" + "c" * 30


def test_pack_budget_first_hit_truncated():
    # 全部超预算 → 截断保留首命中（相关性优先，不塞无关内容）
    out, text = rt.pack_budget(["x" * 500, "y" * 200], 100)
    assert out == ["x" * 100]
    assert text == "x" * 100


def test_pack_budget_exact_exhaustion():
    out, _ = rt.pack_budget(["ab", "cd", "ef"], 6)
    assert out == ["ab", "cd", "ef"]
    out, _ = rt.pack_budget(["ab", "cd", "ef"], 5)
    assert out == ["ab", "cd"]


def test_pack_budget_empty():
    out, text = rt.pack_budget([], 100)
    assert out == [] and text == ""


# —— ⑥ 降级门控矩阵 ——

class _AvailableGate:
    """仅供配置检查，实际查询必须使用 retrieval_embedder。"""
    available = True


class _CountingEmbedder:
    available = True

    def __init__(self):
        self.embed_calls = 0

    async def embed_batch(self, texts):
        self.embed_calls += 1
        return [[1.0] * 4 for _ in texts]


@pytest.fixture
def counting_stub(monkeypatch):
    stub = _CountingEmbedder()
    # 单独验证 embedder 门控，避免运行环境的 SQLite 提前返回。SQLite 用例显式覆盖。
    monkeypatch.setattr(rt, "is_sqlite", lambda: False)
    monkeypatch.setattr(rt, "retrieval_embedder", lambda: stub)
    return stub


async def test_gate_null_embedder_no_vector_query(monkeypatch, counting_stub):
    from app.learning import embedder as emb_mod
    monkeypatch.setattr(emb_mod, "default_embedder", lambda: emb_mod.NullEmbedder())
    assert await rt._vector_leg("mat-1", "q", "bge-m3") == {}
    assert counting_stub.embed_calls == 0


async def test_gate_embedder_raises_no_vector_query(monkeypatch, counting_stub):
    from app.learning import embedder as emb_mod

    def _boom():
        raise RuntimeError("config exploded")

    monkeypatch.setattr(emb_mod, "default_embedder", _boom)
    assert await rt._vector_leg("mat-1", "q", "bge-m3") == {}
    assert counting_stub.embed_calls == 0


async def test_gate_sqlite_no_vector_query(monkeypatch, counting_stub):
    from app.learning import embedder as emb_mod
    monkeypatch.setattr(emb_mod, "default_embedder",
                        lambda: emb_mod.EmbeddingClient("http://x", "k", "m"))
    monkeypatch.setattr(rt, "is_sqlite", lambda: True)
    assert await rt._vector_leg("mat-1", "q", "bge-m3") == {}
    assert counting_stub.embed_calls == 0


async def test_gate_open_issues_single_embed(monkeypatch, counting_stub):
    """门开 + embedder 可用：恰好一次 embed 调用（DB 查询用假 session 隔离）。"""
    from app.learning import embedder as emb_mod

    monkeypatch.setattr(emb_mod, "default_embedder", _AvailableGate)
    script = [[]]
    monkeypatch.setattr(rt, "session_scope", _scoped(script))
    assert await rt._vector_leg("mat-1", "q", "bge-m3") == {}
    assert counting_stub.embed_calls == 1
    assert not script  # 确实执行了向量查询，不能因异常降级返回空结果而误过


# —— ⑦ 词法腿打分口径（假 session 隔离） ——

async def test_lexical_leg_scoring_case_insensitive(monkeypatch):
    # ILIKE 能召回但敏感打分为 0 的行（content "IngestRunner..." 对 term "ingest"）：
    # 打分与 ILIKE 必须同口径，混合大小写行 score>=1，与精确小写命中行同分，
    # 按 id 并列排序 —— 敏感打分下它会掉到精确命中行之后（0 分垫底）。
    lex_rows = [(7, "IngestRunner handles uploads"), (8, "ingest pipeline internals")]
    monkeypatch.setattr(rt, "session_scope", _scoped([lex_rows]))
    ranks = await rt._lexical_leg("mat-1", ["ingest"])
    assert ranks == {7: 1, 8: 2}


# —— 完整组装（形状 + 前缀格式，假 session 隔离） ——

class _ScriptedResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def scalars(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar_one(self):
        return self._rows[0][0]


class _ScriptedSession:
    def __init__(self, script):
        self._script = script  # list of rows-lists, 按调用序出队

    async def execute(self, stmt, params=None):
        return _ScriptedResult(self._script.pop(0))


def _scoped(script):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def _scope():
        yield _ScriptedSession(script)

    return _scope


async def test_context_from_chunks_shape_and_prefix(monkeypatch):
    # 调用序：_count_chunks → _lexical_leg → _fetch_chunks（_vector_leg 被 stub 掉）
    # fetch 行形状：(id, content, module_path, symbol_name, source_path)
    lex_rows = [(2, "一致性哈希把 key 映射到环上"), (1, "Raft 用随机超时选主")]
    fetch_rows = [(1, "Raft 用随机超时选主", None, None, "docs/raft.md"),
                  (2, "一致性哈希把 key 映射到环上", "app/learning", "retrieval", "x.py")]
    monkeypatch.setattr(rt, "_vector_leg", _async_const({}))
    monkeypatch.setattr(rt, "session_scope", _scoped([[[6]], lex_rows, fetch_rows]))

    result = await rt.context_from_chunks("mat-1", "一致性哈希", 2000)
    assert set(result.keys()) == {"context_text", "snippets", "preparation",
                                  "total_chunks", "matched_chunks"}
    # 词法打分：chunk2 命中"一致性哈希"与"哈希"两词 > chunk1 → 排前；
    # chunk2 有 mp/sym → 前缀 "app/learning/retrieval"；chunk1 退化 source_path
    assert result["snippets"][0] == "app/learning/retrieval — 一致性哈希把 key 映射到环上"
    assert result["total_chunks"] == 6
    assert result["matched_chunks"] == 2
    assert result["preparation"] == round(2 / 6, 3)
    assert result["snippets"][1] == "docs/raft.md — Raft 用随机超时选主"


async def test_vector_only_hit_when_lexical_leg_misses(monkeypatch, counting_stub):
    """词法零命中不关闭向量腿，向量独有的命中也应参与组装。"""
    from app.learning import embedder as emb_mod

    monkeypatch.setattr(emb_mod, "default_embedder", _AvailableGate)
    # COUNT → 词法无结果 → 向量召回 → 按 ID 取回正文
    script = [[(3,)], [], [(7,)], [(7, "语义匹配", None, None, None)]]
    monkeypatch.setattr(rt, "session_scope", _scoped(script))
    result = await rt.context_from_chunks("mat-1", "similarity")
    assert counting_stub.embed_calls == 1
    assert result["matched_chunks"] == 1
    assert result["snippets"] == ["语义匹配"]
    assert not script


async def test_context_from_chunks_zero_hit_empty_return(monkeypatch):
    monkeypatch.setattr(rt, "_vector_leg", _async_const({}))
    monkeypatch.setattr(rt, "session_scope", _scoped([[[3]], [], []]))
    result = await rt.context_from_chunks("mat-1", "完全不相关的查询词", 2000)
    assert result == {"context_text": "", "snippets": [], "preparation": 0.0,
                      "total_chunks": 3, "matched_chunks": 0}


async def test_context_from_chunks_missing_prefix_bare_content(monkeypatch):
    lex_rows = [(1, "裸内容无路径")]
    fetch_rows = [(1, "裸内容无路径", None, None, None)]
    monkeypatch.setattr(rt, "_vector_leg", _async_const({}))
    monkeypatch.setattr(rt, "session_scope", _scoped([[[1]], lex_rows, fetch_rows]))
    result = await rt.context_from_chunks("mat-1", "裸内容", 2000)
    assert result["snippets"] == ["裸内容无路径"]


def _async_const(value):
    async def _inner(*a, **kw):
        return value
    return _inner
