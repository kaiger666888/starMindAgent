"""extractor 测试（Task 4，全 hermetic）：预去重 / 配额前置 / domain_tag 域 guard /
跨项目隔离 / 同域复用 / 双 origin 边 / fallback_top 兜底 / L0 回填。

直接调 extract_stage（mem_db + fake_llm 夹具），不经 runner。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from app.db import session_scope
from app.ingest import extractor as ex
from app.ingest import jobs
from app.learning.keyword_candidates import Candidate
from app.ingest.llm_gateway import BudgetLedger
from app.models.tables import (
    CodeProject,
    ConceptEdge,
    ConceptNode,
    LearningMaterial,
    ProjectFile,
    ProjectModule,
    QAStep,
)


@pytest.fixture(autouse=True)
def _no_audit_on_sqlite(no_audit):
    """normalize 的审计写入在 sqlite mem_db 路径 no-op（见 conftest.no_audit 说明）。"""


# —— 夹具辅助 ——

async def _seed_project(mem_db, *, name="mini-repo", with_report=True):
    """建 project + 文件摘要行 + 模块 rollup（+ 可选报告 content）。返回 (pid, mid)。"""
    pid, mid = await jobs.create_project("default", name, "zip", "memory")
    async with session_scope() as s:
        s.add(ProjectFile(project_id=pid, rel_path="src/core/engine.py", module_path="src/core",
                          language="python", size_bytes=100, sha1="c" * 40, chunk_count=1,
                          summary="引擎调度模块：run_pipeline 串联步骤并调用 Engine 类"))
        s.add(ProjectFile(project_id=pid, rel_path="src/util/helpers.js", module_path="src/util",
                          language="javascript", size_bytes=80, sha1="d" * 40, chunk_count=1,
                          summary="工具函数：fmtName 拼接展示名与 Store 状态容器"))
        s.add(ProjectModule(project_id=pid, module_path="src", file_count=2,
                            summary="源码模块：引擎与工具函数",
                            mechanisms=[{"name": "引擎调度", "files": ["src/core/engine.py"]}]))
        if with_report:
            mat = (await s.execute(
                select(LearningMaterial).where(LearningMaterial.material_id == mid))).scalar_one()
            mat.content = ("# mini-repo 报告\n\n## 技术栈\nfastapi\n\n## 架构地图\nsrc 核心\n\n"
                           "## 关键机制\n引擎调度与状态容器\n\n## 模块清单\n| src | 2 |\n\n"
                           "## 阅读建议\n先读 README。\n")
            mat.content_plain = "mini-repo 报告 技术栈 fastapi 架构地图 src 核心 关键机制 引擎调度"
            mat.size_bytes = len(mat.content.encode())
        await s.flush()
    return pid, mid


class _Progress:
    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, **kv):
        self.calls.append(kv)


async def _run_stage(pid, ctx=None, *, ledger=None, cancel=None):
    cb = _Progress()
    out = await ex.extract_stage(
        pid, ctx or {}, cancel_check=cancel or (lambda: False),
        ledger=ledger or BudgetLedger(total=50),
        sem=None, progress_cb=cb)
    return out, cb


async def _domain_nodes(tag: str):
    async with session_scope() as s:
        rows = (await s.execute(
            select(ConceptNode).where(ConceptNode.domain_tag == tag))).scalars().all()
        return rows


async def _session_of(pid) -> str:
    async with session_scope() as s:
        proj = (await s.execute(select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        return str(proj.session_id)


# —— pre_dedup ——

def test_pre_dedup_variants_merged():
    cands = [
        Candidate(name="FastAPI", score=0.9, sections=["A"], freq=3),
        Candidate(name="fastapi ", score=0.5, sections=["B"], freq=2),
        Candidate(name="fast-api", score=0.7, sections=["A", "C"], freq=1),
        Candidate(name="Engine", score=0.8, sections=["B"], freq=5),
    ]
    out = ex.pre_dedup(cands)
    names = [c.name for c in out]
    assert len(out) == 2, "三变体合并为一个"
    assert any(c.name == "Engine" for c in out)
    merged = next(c for c in out if ex._dedup_key(c.name) == "fastapi")
    assert merged.freq == 6, "频次累计 3+2+1"
    assert merged.score == 0.9, "score 取 max"
    assert set(merged.sections) == {"A", "B", "C"}, "sections 并集"
    # 排序稳定：(-score, name)
    assert names == [c.name for c in sorted(out, key=lambda c: (-c.score, c.name))]


def test_pre_dedup_stable_order():
    cands = [Candidate(name=f"N{i}", score=0.5, freq=1) for i in range(5)]
    out1 = [c.name for c in ex.pre_dedup(cands)]
    out2 = [c.name for c in ex.pre_dedup(list(reversed(cands)))]
    assert out1 == out2, "输入顺序无关（(-score, name) 稳定序）"


# —— 配额前置（建节点前强制）——

TEN_ITEMS = [{"name": f"概念{i}", "aliases": [f"alias{i}"], "confidence": 0.9, "related": []}
             for i in range(10)]


async def test_quota_enforced_before_node_creation(mem_db, fake_llm, monkeypatch):
    pid, _mid = await _seed_project(mem_db)
    fake_llm.concept_payload = json.loads(json.dumps(TEN_ITEMS))
    monkeypatch.setattr(ex, "_quota", lambda: 3)  # frozen settings 的可测 seam

    spy = {"n": 0}
    from app.concept import normalization as norm_mod

    orig_create = norm_mod.ConceptNormalizer._create_node

    async def counting_create(self, item, session_id, domain_tag=None):
        spy["n"] += 1
        return await orig_create(self, item, session_id, domain_tag)

    monkeypatch.setattr(norm_mod.ConceptNormalizer, "_create_node", counting_create)

    out, cb = await _run_stage(pid)

    assert spy["n"] <= 3, "建第 4 个节点前停止（spy _create_node ≤3）"
    nodes = await _domain_nodes("project:mini-repo")
    assert len(nodes) == 3, "恰 3 个本域节点"
    assert out["concepts_created"] == 3
    assert out["concepts_dropped_quota"] == 7
    assert any(c.get("concepts_dropped_quota") == 7 for c in cb.calls)


# —— domain_tag 落库 + 跨项目隔离 + 同域复用 ——

async def test_domain_tag_persisted(mem_db, fake_llm):
    pid, _mid = await _seed_project(mem_db)
    out, _cb = await _run_stage(pid)
    nodes = await _domain_nodes("project:mini-repo")
    assert len(nodes) >= 1
    for n in nodes:
        assert n.domain_tag == "project:mini-repo"
        assert n.source == "llm_extracted"
    assert out["concepts_created"] >= 1


async def test_cross_project_isolation(mem_db, fake_llm):
    """项目 A 建完概念后项目 B 抽同名概念 → 两个不同节点、domain_tag 互异。"""
    pid_a, _ = await _seed_project(mem_db, name="proj-a")
    pid_b, _ = await _seed_project(mem_db, name="proj-b")
    fake_llm.concept_payload = [{"name": "Engine", "aliases": [], "confidence": 0.9, "related": []}]

    await _run_stage(pid_a)
    await _run_stage(pid_b)

    nodes_a = await _domain_nodes("project:proj-a")
    nodes_b = await _domain_nodes("project:proj-b")
    assert len(nodes_a) == 1 and len(nodes_b) == 1
    a, b = nodes_a[0], nodes_b[0]
    assert str(a.concept_id) != str(b.concept_id), "同名概念不互并（域 guard）"
    assert a.domain_tag == "project:proj-a" and b.domain_tag == "project:proj-b"


async def test_same_domain_reuse_no_recreate(mem_db, fake_llm):
    """同项目第二次抽取同名 → 复用已有节点不新建。"""
    pid, _ = await _seed_project(mem_db)
    fake_llm.concept_payload = [{"name": "Engine", "aliases": ["engine core"], "confidence": 0.9, "related": []}]

    out1, _ = await _run_stage(pid)
    n_first = len(await _domain_nodes("project:mini-repo"))
    out2, _ = await _run_stage(pid)  # 第二次（stage_progress 未标 done，直接重入）
    nodes = await _domain_nodes("project:mini-repo")

    assert n_first == 1 and len(nodes) == 1, "复用已有节点不新建"
    assert out2["concepts_created"] == 0


# —— 边（双 origin） ——

async def test_domain_graph_edges_from_related(mem_db, fake_llm):
    pid, _mid = await _seed_project(mem_db)
    fake_llm.concept_payload = [
        {"name": "IngestRunner", "aliases": ["runner"], "confidence": 0.9,
         "related": [{"name": "KnowledgeChunk", "relation": "uses"}]},
        {"name": "KnowledgeChunk", "aliases": [], "confidence": 0.85, "related": []},
    ]
    out, _cb = await _run_stage(pid)

    session_id = await _session_of(pid)
    async with session_scope() as s:
        edges = (await s.execute(
            select(ConceptEdge).where(ConceptEdge.origin == "domain_graph"))).scalars().all()
    assert len(edges) >= 1, "origin=domain_graph 边存在"
    e = edges[0]
    assert str(e.session_id) == session_id, "边 session_id=项目 session"
    assert e.relation_type == "uses", "relation_type 透传"
    ids = {str(n.concept_id) for n in await _domain_nodes("project:mini-repo")}
    assert str(e.source_id) in ids and str(e.target_id) in ids, "边两端 id 有效"
    assert out["edges_domain"] == len(edges)


async def test_co_occurrence_edges(mem_db, fake_llm):
    pid, _mid = await _seed_project(mem_db)
    # 两个概念名都出现在同一文件摘要文本中（engine.py 的 summary 含「引擎调度」；
    # 模块 summary 也含）——用概念名 = 文本子串保证共现命中
    fake_llm.concept_payload = [
        {"name": "引擎调度", "aliases": [], "confidence": 0.9, "related": []},
        {"name": "run_pipeline", "aliases": [], "confidence": 0.85, "related": []},
    ]
    out, _cb = await _run_stage(pid)

    session_id = await _session_of(pid)
    async with session_scope() as s:
        edges = (await s.execute(
            select(ConceptEdge).where(ConceptEdge.origin == "co_occurrence"))).scalars().all()
    assert len(edges) >= 1, "同文件共现 → co_occurrence 边"
    assert all(str(e.session_id) == session_id for e in edges)
    assert all(e.relation_type == "co_occurs" for e in edges)
    ids = {str(n.concept_id) for n in await _domain_nodes("project:mini-repo")}
    assert all(str(e.source_id) in ids and str(e.target_id) in ids for e in edges)
    assert out["edges_cooccur"] == len(edges)


async def test_fallback_top_path_no_domain_edges_but_concepts(mem_db, fake_llm):
    """LLM 炸 → fallback_top 概念仍 ≥1 入图（related 缺失 → domain_graph 边可为空）。"""
    pid, _mid = await _seed_project(mem_db)
    fake_llm.fail_next = 9
    out, _cb = await _run_stage(pid)

    nodes = await _domain_nodes("project:mini-repo")
    assert len(nodes) >= 1, "兜底路径概念非空"
    assert out["edges_domain"] == 0, "fallback 无 related → 不产 domain_graph 边（如实）"
    async with session_scope() as s:
        n_dg = int((await s.execute(
            select(func.count()).select_from(ConceptEdge)
            .where(ConceptEdge.origin == "domain_graph"))).scalar_one())
    assert n_dg == 0


# —— resume / L0 回填 ——

async def test_resume_done_returns_early(mem_db, fake_llm):
    pid, _mid = await _seed_project(mem_db)
    async with session_scope() as s:
        proj = (await s.execute(select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        proj.stage_progress = {"extracting": "done"}
    calls_before = fake_llm.calls
    out, _cb = await _run_stage(pid)
    assert out.get("resumed") is True
    assert fake_llm.calls == calls_before


async def test_l0_extracted_concept_ids_backfilled(mem_db, fake_llm):
    """真实链序：S5 synth 先建 session+L0，S6 extract 回填 extracted_concept_ids（sqlite 路径）。"""
    from app.ingest import synthesizer as syn

    pid, _mid = await _seed_project(mem_db)
    # S5：建 session + L0（与 runner 链序一致）
    await syn.synth_stage(pid, {}, cancel_check=lambda: False,
                          ledger=BudgetLedger(total=50), sem=None, progress_cb=None)
    await _run_stage(pid)

    session_id = await _session_of(pid)
    async with session_scope() as s:
        qa = (await s.execute(
            select(QAStep).where(QAStep.session_id == session_id, QAStep.depth == 0))).scalar_one()
        nodes = (await s.execute(
            select(ConceptNode).where(ConceptNode.domain_tag == "project:mini-repo"))).scalars().all()
    assert qa.extracted_concept_ids, "L0 extracted_concept_ids 回填非空（sqlite 路径）"
    assert {str(c) for c in qa.extracted_concept_ids} <= {str(n.concept_id) for n in nodes}
