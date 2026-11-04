"""探索路线（Phase 5）测试：route_planner / 模板兜底 / validator 钳制。

- Task 1：ORM payload 往返（JSONB→sqlite JSON with_variant 无损）。
- Task 2：LLM 规划（mock backend，绝不真调网关，MH-1）、模板兜底（MH-2）、
  validator 钳制、幂等门（ORCH-4）、取消路径。

全部 hermetic（mem_db + monkeypatch LLM），照 test_ingest_api.py / conftest.py 约定。
"""
from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select

from app.models.tables import (
    AppUser, CodeProject, ConceptEdge, ConceptNode, ExploreRoute,
    ExploreRouteLevel, LearningMaterial, ProjectFile, ProjectModule,
)

# ---------------------------------------------------------------------------
# seed helpers
# ---------------------------------------------------------------------------

FULL_PAYLOAD = {
    "questions": [
        {"index": 0, "text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？",
         "q_type": "how", "role": "primary"},
        {"index": 1, "text": "模块 A 的职责边界在哪里？",
         "q_type": "where", "role": "fork"},
    ],
    "teaser_question": {"text": "你已知道A负责X；但它是如何与B协作的？", "anchored_on": ["A", "B"]},
    "pretest_question": {"text": "在开始前先猜猜：…", "q_type": "what"},
    "answer_len_cap": 500,
    "started_qa": {},
}

REPORT_MD = (
    "# mini-repo 全景报告\n\n概述一句话。\n\n"
    "## 技术栈\n\n- fastapi / sqlite\n\n"
    "## 架构地图\n\nsrc 为核心。\n\n"
    "## 关键机制\n\n引擎调度与重试。\n"
)

SEED_CONCEPTS = [
    ("IngestRunner", ["runner"]),
    ("KnowledgeChunk", ["chunk"]),
    ("BudgetLedger", []),
]


def appdb_session():
    from app.db import session_scope
    return session_scope()


async def _seed_full(user_id: str = "__p5_planner__") -> tuple[str, str, dict[str, str]]:
    """seed 报告 md + 2 模块（mechanisms 双形状混放）+ 文件（部分未摘要）+ 3 概念/边。

    返回 (project_id, material_id, {概念名: concept_id})。
    """
    async with appdb_session() as s:
        s.add(AppUser(user_id=user_id))
        await s.flush()
        mat = LearningMaterial(
            user_id=user_id, title="mini-repo 全景报告",
            content=REPORT_MD, content_plain="mini-repo 全景报告 概述一句话",
            size_bytes=len(REPORT_MD.encode()),
        )
        s.add(mat)
        await s.flush()
        material_id = str(mat.material_id)
        session_id = str(uuid.uuid4())
        proj = CodeProject(
            material_id=material_id, user_id=user_id, name="mini-repo",
            source_type="zip", source_ref="mini_repo.zip", status="done",
            stage_progress={}, stats={}, session_id=session_id,
        )
        s.add(proj)
        await s.flush()
        pid = str(proj.project_id)
        # 2 模块：mechanisms 元素 dict 形状与纯 str 形状混放（A3 双形状容错）
        s.add(ProjectModule(project_id=pid, module_path="app/ingest", file_count=6,
                            summary="七阶段导入管线", mechanisms=[{"name": "预算账本"}, "断点续传"]))
        s.add(ProjectModule(project_id=pid, module_path="app/learning", file_count=3,
                            summary="混合检索", mechanisms=[]))
        # 文件：2 个未摘要（弱覆盖优先）、1 个已摘要
        s.add(ProjectFile(project_id=pid, rel_path="app/ingest/runner.py", module_path="app/ingest",
                          size_bytes=9000, sha1="a" * 40, chunk_count=4,
                          summary=None, is_summarized=False))
        s.add(ProjectFile(project_id=pid, rel_path="app/ingest/walker.py", module_path="app/ingest",
                          size_bytes=4000, sha1="b" * 40, chunk_count=2,
                          summary=None, is_summarized=False))
        s.add(ProjectFile(project_id=pid, rel_path="app/learning/retrieval.py", module_path="app/learning",
                          size_bytes=2000, sha1="c" * 40, chunk_count=1,
                          summary="检索", is_summarized=True))
        # 概念 + 项目 session 的 domain_graph 边（A4）
        name_to_id: dict[str, str] = {}
        for name, aliases in SEED_CONCEPTS:
            node = ConceptNode(canonical_name=name, aliases=list(aliases), source="llm_extracted")
            s.add(node)
            await s.flush()
            name_to_id[name] = str(node.concept_id)
            s.add(ConceptEdge(session_id=session_id, source_id=node.concept_id,
                              target_id=node.concept_id, origin="domain_graph"))
        await s.flush()
    return pid, material_id, name_to_id


# ---------------------------------------------------------------------------
# mock LLM backend（绝不真调网关）
# ---------------------------------------------------------------------------

class FakeRouteBackend:
    """plan_route 专用的罐头后端：complete_text 返回 payload 或抛错。"""

    endpoint = "fake-route"
    model = "fake-route-llm"

    def __init__(self, payload: str | Exception):
        self.payload = payload
        self.calls: list[tuple[str, str]] = []

    async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
        self.calls.append((system, user))
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def _llm_route_json() -> str:
    """合法 4 层 LLM 输出（概念名含 alias 形态，考匹配）。"""
    return json.dumps([
        {"level_index": 1, "title": "L1 全景鸟瞰",
         "questions": [
             {"text": "这个系统解决什么问题？整体架构风格是什么？", "q_type": "what"},
             {"text": "系统由哪些主要部分组成？", "q_type": "where"},
             {"text": "为什么要分成导入与检索两大块？", "q_type": "why"}],
         "target_concept_names": ["IngestRunner", "runner"],
         "teaser_question": {"text": "你已知道导入负责建档；但它是如何与检索协作的？"},
         "pretest_question": {"text": "在开始前先猜猜：最核心的模块是哪个？"}},
        {"level_index": 2, "title": "L2 架构地图",
         "questions": [
             {"text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？", "q_type": "how"},
             {"text": "app/ingest 与 app/learning 的边界在哪？", "q_type": "where"},
             {"text": "为什么检索不直接复用导入的分块？", "q_type": "why"}],
         "target_concept_names": ["KnowledgeChunk"],
         "teaser_question": {"text": "你已知道分块负责存档；但它是如何与账本协作的？"}},
        {"level_index": 3, "title": "L3 关键机制",
         "questions": [
             {"text": "一次导入请求从上传到落库经过哪些环节？", "q_type": "how"},
             {"text": "预算账本为什么要在阶段间共享？", "q_type": "why"},
             {"text": "如果没有断点续传会怎样？", "q_type": "what-if"}],
         "target_concept_names": ["BudgetLedger", "KnowledgeChunk", "IngestRunner",
                                  " runner ", "未知概念", "多余概念A", "多余概念B"]},
        {"level_index": 4, "title": "L4 细节精通",
         "questions": [
             {"text": "这个工程里你最想深挖的设计取舍是什么？（输入你自己的问题）", "q_type": "learner"},
             {"text": "为什么选 sqlite with_variant 而非独立 schema？", "q_type": "why"},
             {"text": "把 summarizer 的批大小改成 16 会怎样？", "q_type": "what-if"},
             {"text": "预算与质量的取舍点在哪里？", "q_type": "tradeoff"},
             {"text": "第六题应被裁掉", "q_type": "why"},
             {"text": "第七题应被裁掉", "q_type": "why"}]},
    ], ensure_ascii=False)


@pytest.fixture
def route_llm(monkeypatch):
    """monkeypatch app.inference.backend.default_backend + 退避 0（提速）。"""
    import app.inference.backend as infb
    import app.ingest.route_planner as rp

    backend = FakeRouteBackend(_llm_route_json())
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    monkeypatch.setattr(rp, "_RETRY_BACKOFF_S", 0.0)
    return backend


# ---------------------------------------------------------------------------
# Task 1：ORM 往返
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_orm_payload_roundtrip(mem_db):
    """explore_route.planner + explore_route_level.payload 落库重读无损（sqlite JSON 变体）。"""
    pid, _mid, _ids = await _seed_full()
    async with appdb_session() as s:
        route = ExploreRoute(project_id=pid, plan_version=1,
                             rationale="模板路线", planner="template")
        s.add(route)
        await s.flush()
        s.add(ExploreRouteLevel(
            route_id=route.route_id, level_index=1, title="L1 全景鸟瞰",
            guiding_question=FULL_PAYLOAD["questions"][0]["text"],
            target_concept_ids=["11111111-1111-1111-1111-111111111111"],
            target_concept_names=["模块A"],
            payload=dict(FULL_PAYLOAD),
        ))

    async with appdb_session() as s:
        r = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one()
        assert r.planner == "template"
        lv = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == r.route_id)
        )).scalar_one()
        assert lv.payload == FULL_PAYLOAD          # dict 逐键相等（往返无损）
        assert lv.payload["started_qa"] == {}
        assert lv.target_concept_ids[0] == "11111111-1111-1111-1111-111111111111"


# ---------------------------------------------------------------------------
# Task 2：MH-1 LLM 路线合规生成
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_llm_route_generated_respects_caps(mem_db, route_llm):
    """mock LLM 返回合法 JSON → 恰 4 层、3–5 题 1 主线、类型在矩阵内、概念 ≤4 且 id 解析、
    teaser+pretest 齐、帽 500/500/800/800、guiding==questions[0]、planner='llm'。"""
    from app.ingest.route_planner import LEVEL_SPECS, plan_route

    pid, _mid, name_to_id = await _seed_full()
    planner = await plan_route(pid)
    assert planner == "llm"
    assert route_llm.calls, "LLM 应被调用恰好一轮（重试另计）"

    async with appdb_session() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one()
        assert route.planner == "llm"
        rows = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == route.route_id)
                .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()

    assert [r.level_index for r in rows] == [1, 2, 3, 4]          # R1 恰 4 级
    caps = {1: 500, 2: 500, 3: 800, 4: 800}
    for row in rows:
        payload = row.payload
        qs = payload["questions"]
        assert 3 <= len(qs) <= 5                                   # R2 每级 3–5 题
        assert qs[0]["role"] == "primary"                          # 1 主线
        assert sum(1 for q in qs if q["role"] == "primary") == 1
        assert all(q["q_type"] in LEVEL_SPECS[row.level_index][1] for q in qs)  # R4 矩阵
        assert all(q["index"] == i for i, q in enumerate(qs))
        assert len(payload["teaser_question"]["text"]) > 0         # R5.3
        assert len(payload["pretest_question"]["text"]) > 0        # R5.4
        assert payload["answer_len_cap"] == caps[row.level_index]  # R3 答案帽
        assert row.guiding_question == qs[0]["text"]               # 旧契约同步
        assert payload["started_qa"] == {}
        assert len(row.target_concept_ids) <= 4                    # R3 概念 ≤4
        assert len(row.target_concept_names) <= 4
    # 概念 id 按 canonical_name/aliases 解析（L1 给了 IngestRunner + alias runner）
    l1 = rows[0]
    assert l1.target_concept_ids == [name_to_id["IngestRunner"]]
    assert l1.target_concept_names == ["IngestRunner", "runner"]
    # L3 给了 7 个名字（含 1 个 alias 重复、3 个未匹配）→ names 裁 4、id 去重后 3 个
    l3 = rows[2]
    assert len(l3.target_concept_ids) == 3
    assert len(l3.target_concept_names) == 4
    assert name_to_id["BudgetLedger"] in l3.target_concept_ids
    assert name_to_id["KnowledgeChunk"] in l3.target_concept_ids
    assert name_to_id["IngestRunner"] in l3.target_concept_ids
    # L4 六题裁到 5 且主线保留（第 5 题留下、第 6 题裁掉）
    l4 = rows[3]
    assert len(l4.payload["questions"]) == 5
    assert l4.payload["questions"][0]["q_type"] == "learner"
    assert all(q["text"] != "第七题应被裁掉" for q in l4.payload["questions"])


# ---------------------------------------------------------------------------
# Task 2：MH-2 LLM 挂 → 模板兜底
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_llm_down_template_fallback(mem_db, monkeypatch):
    """complete_text 抛 RuntimeError → planner='template'、4 层、帽满足、
    L3 支线含机制名、L4 主线 learner、L1 引用报告标题。"""
    import app.inference.backend as infb
    import app.ingest.route_planner as rp
    from app.ingest.route_planner import LEVEL_SPECS, plan_route

    monkeypatch.setattr(infb, "default_backend",
                        lambda: FakeRouteBackend(RuntimeError("gateway down")))
    monkeypatch.setattr(rp, "_RETRY_BACKOFF_S", 0.0)
    pid, _mid, _ids = await _seed_full()

    planner = await plan_route(pid)
    assert planner == "template"

    async with appdb_session() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalar_one()
        assert route.planner == "template"
        rows = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == route.route_id)
                .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()

    assert [r.level_index for r in rows] == [1, 2, 3, 4]
    caps = {1: 500, 2: 500, 3: 800, 4: 800}
    for row in rows:
        qs = row.payload["questions"]
        assert 3 <= len(qs) <= 5
        assert qs[0]["role"] == "primary"
        assert all(q["q_type"] in LEVEL_SPECS[row.level_index][1] for q in qs)
        assert row.payload["answer_len_cap"] == caps[row.level_index]
        assert row.payload["teaser_question"]["text"]
        assert row.payload["pretest_question"]["text"]
        assert row.guiding_question == qs[0]["text"]
    # L1 支线引用报告标题（## 小节）
    l1_texts = [q["text"] for q in rows[0].payload["questions"]]
    assert any("技术栈" in t for t in l1_texts)
    assert any("架构地图" in t for t in l1_texts)
    # L2 支线含模块名
    l2_texts = [q["text"] for q in rows[1].payload["questions"]]
    assert any("app/ingest" in t for t in l2_texts)
    # L3 支线含机制名（dict 形状与 str 形状都该出现）
    l3_texts = [q["text"] for q in rows[2].payload["questions"]]
    assert any("预算账本" in t for t in l3_texts)
    assert any("断点续传" in t for t in l3_texts)
    # L4 主线 learner 固定句 + 弱覆盖文件支线
    l4 = rows[3].payload["questions"]
    assert l4[0]["q_type"] == "learner"
    assert any("runner.py" in q["text"] for q in l4)


@pytest.mark.asyncio
async def test_template_route_empty_input_safe(mem_db):
    """全空输入（无报告/无模块/无文件）→ 模板仍产出 4 层非空问题（MH-2 空输入安全）。"""
    from app.ingest.route_planner import LEVEL_SPECS, build_template_route

    levels = build_template_route("", [], [], [])
    assert [lv["level_index"] for lv in levels] == [1, 2, 3, 4]
    for lv in levels:
        assert 3 <= len(lv["questions"]) <= 5
        assert lv["questions"][0]["role"] == "primary"
        assert all(q["q_type"] in LEVEL_SPECS[lv["level_index"]][1] for q in lv["questions"])
        assert lv["teaser_question"]["text"] and lv["pretest_question"]["text"]
        assert lv["guiding_question"] == lv["questions"][0]["text"]


# ---------------------------------------------------------------------------
# Task 2：validator 钳制（纯函数）
# ---------------------------------------------------------------------------

def test_validate_route_plan_clamps():
    """6 题→裁 5（保主线）；2 题→补 3；'what' 入 L3 → 置默认 how；6 概念→4；3 层→补 4 层。"""
    from app.ingest.route_planner import validate_route_plan

    concepts = [{"concept_id": f"id-{i}", "canonical_name": f"c{i}", "aliases": []}
                for i in range(6)]
    raw = [
        {"level_index": 1, "questions": [
            {"text": "主线", "q_type": "what"},
            *[{"text": f"支线{i}", "q_type": "where"} for i in range(5)]  # 6 题
        ]},
        {"level_index": 2, "questions": [
            {"text": "主线2", "q_type": "how"},
            {"text": "支线2", "q_type": "where"},
        ]},  # 2 题 → 补到 3
        {"level_index": 3, "questions": [
            {"text": "主线3", "q_type": "how"},
            {"text": "越界类型", "q_type": "what"},          # what ∉ L3 → how
            "纯字符串问题",                                   # str 归一 → how
        ], "target_concept_names": [f"c{i}" for i in range(6)]},  # 6 → 4
        # 缺 L4 → 模板池补
    ]
    out = validate_route_plan(raw, concepts)
    assert [lv["level_index"] for lv in out] == [1, 2, 3, 4]
    assert len(out[0]["questions"]) == 5
    assert out[0]["questions"][0]["role"] == "primary"
    assert len(out[1]["questions"]) == 3
    l3 = out[2]
    assert l3["questions"][1]["q_type"] == "how"            # 越界钳到默认
    assert l3["questions"][2]["q_type"] == "how"            # 纯字符串归一
    assert l3["questions"][2]["role"] == "fork"
    assert len(l3["target_concept_ids"]) == 4
    assert len(l3["target_concept_names"]) == 4
    # 缺层补齐 + teaser/pretest 兜底
    assert out[3]["questions"]
    assert all(lv["teaser_question"]["text"] for lv in out)
    assert all(lv["pretest_question"]["text"] for lv in out)
    assert all(lv["guiding_question"] == lv["questions"][0]["text"] for lv in out)


def test_validate_route_plan_extra_levels_merged():
    """>4 层：超出层的问题并入 L4 后丢弃。"""
    from app.ingest.route_planner import validate_route_plan

    raw = [
        {"level_index": n, "questions": [{"text": f"q{n}", "q_type": "what"}]}
        for n in range(1, 6)
    ]
    out = validate_route_plan(raw, [])
    assert [lv["level_index"] for lv in out] == [1, 2, 3, 4]
    l4_texts = [q["text"] for q in out[3]["questions"]]
    assert "q5" in l4_texts          # 第 5 层问题并入 L4
    assert len(l4_texts) <= 5


# ---------------------------------------------------------------------------
# Task 2：幂等（ORCH-4）与取消
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_plan_route_idempotent(mem_db, route_llm):
    """连跑两遍 → route 1 行、level 4 行、问题文本不变（MH-3 的 planner 层）。"""
    from app.ingest.route_planner import plan_route

    pid, _mid, _ids = await _seed_full()
    assert await plan_route(pid) == "llm"
    assert await plan_route(pid) == "llm"

    async with appdb_session() as s:
        routes = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalars().all()
        assert len(routes) == 1
        levels = (await s.execute(
            select(ExploreRouteLevel).where(ExploreRouteLevel.route_id == routes[0].route_id)
                .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()
        assert len(levels) == 4
        qtexts = {tuple(q["text"] for q in lv.payload["questions"]) for lv in levels}
        assert len(qtexts) == 4  # 4 层各自的问题集（重复跑未改写）


@pytest.mark.asyncio
async def test_plan_route_cancelled(mem_db, route_llm):
    """cancel_check 恒真 → 'cancelled' 且零落库。"""
    from app.ingest.route_planner import plan_route

    pid, _mid, _ids = await _seed_full()
    assert await plan_route(pid, cancel_check=lambda: True) == "cancelled"
    async with appdb_session() as s:
        routes = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == pid)
        )).scalars().all()
        assert routes == []
