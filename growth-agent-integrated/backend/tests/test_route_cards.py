"""路线记忆卡片测试（P6 Task 2，MH-2）：12–17 配额 / 唯一索引幂等 / 证据指针 / 兜底卡。

直呼端点函数 + mem_db + 自建罐头 route-card 后端（monkeypatch default_backend，
conftest fake_llm 思路）；route/qa 夹具复用 test_route_api 的 seed 模式。
LLM 全 hermetic（零网络零成本）。
"""
from __future__ import annotations

import json
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api import routes_learning, routes_cards
from app.db import session_scope
from app.learning import route_cards
from app.models.tables import (
    AppUser, CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel,
    KnowledgeChunk, LearningMaterial, QASession, QAStep,
)


def appdb_session():
    from app.db import session_scope
    return session_scope()


def _q(i: int, text: str, q_type: str = "what", role: str = "primary") -> dict:
    return {"index": i, "text": text, "q_type": q_type, "role": role}


def _level_payload(questions: list[dict], started_qa: dict | None = None,
                   fading: bool = False) -> dict:
    p = {
        "questions": questions,
        "teaser_question": {"text": "级尾预告"},
        "pretest_question": {"text": "级首自测", "q_type": "what"},
        "answer_len_cap": 500,
        "started_qa": dict(started_qa or {}),
    }
    if fading:
        p["fading"] = {"active": True, "based_on": [1, 2]}
    return p


async def _seed_project(user_id: str = "__p6_cards__") -> tuple[str, str, str]:
    """seed app_user + material + code_project + qa_session + L0 根 + 证据 chunk。"""
    async with appdb_session() as s:
        s.add(AppUser(user_id=user_id))
        await s.flush()
        mat = LearningMaterial(user_id=user_id, title="mini-repo 全景报告",
                               content="# 报告", content_plain="报告", size_bytes=16)
        s.add(mat)
        await s.flush()
        material_id = str(mat.material_id)
        # 证据候选：3 个 path#symbol chunk（R7 证据池确定性来源）
        for i, (path, sym) in enumerate([
                ("src/core/engine.py", "run_pipeline"),
                ("src/app.ts", "fmtName"),
                ("docs/report.md", "README")]):
            s.add(KnowledgeChunk(material_id=material_id, chunk_index=i,
                                 content=f"chunk {i}", source_path=path, symbol_name=sym))
        proj = CodeProject(material_id=material_id, user_id=user_id, name="mini-repo",
                           source_type="zip", source_ref="mini_repo.zip", status="done",
                           stage_progress={}, stats={}, session_id=None)
        s.add(proj)
        await s.flush()
        pid = str(proj.project_id)
        sess = QASession(user_id=user_id, domain_tag="project:mini-repo")
        s.add(sess)
        await s.flush()
        session_id = str(sess.session_id)
        qa = QAStep(session_id=sess.session_id, question="mini-repo", answer="# 报告",
                    status="waiting", depth=0, material_id=material_id)
        s.add(qa)
    return pid, material_id, session_id


async def _seed_full_route(pid: str, session_id: str, material_id: str,
                           *, questions_per_level: int = 5, checked: int = 2,
                           concepts_per_level: int = 3, suffix: bool = False,
                           user_id: str = "__p6_cards__") -> list[list[str]]:
    """seed 4 层路线：每层 questions_per_level 题全启动、前 checked 题勾选
    （≥2 → passed）、concepts_per_level 个 UUID 概念。返回每层 started qa_id 列表。"""
    level_qa_ids: list[list[str]] = []
    specs = []
    for lv_idx in range(1, 5):
        started: dict[str, str] = {}
        qa_ids: list[str] = []
        for i in range(questions_per_level):
            q_text = f"L{lv_idx} 题{i}"
            if suffix and lv_idx == 3:
                q_text += route_service_fading_suffix()
            async with appdb_session() as s:
                qa = QAStep(session_id=session_id, question=q_text,
                            answer=f"这是 L{lv_idx} 题{i} 的回答。要点一。要点二。要点三。",
                            status="waiting", depth=1, checked=(i < checked),
                            material_id=material_id)
                s.add(qa)
                await s.flush()
            started[str(i)] = str(qa.qa_id)
            qa_ids.append(str(qa.qa_id))
        level_qa_ids.append(qa_ids)
        cids = [str(uuid.uuid4()) for _ in range(concepts_per_level)]
        async with appdb_session() as s:
            for j, cid in enumerate(cids):
                s.add(ConceptNode(concept_id=cid, canonical_name=f"L{lv_idx}概念{j}",
                                  understood=False))
        specs.append({
            "level_index": lv_idx, "root_qa_id": qa_ids[0],
            "concepts": cids,
            "concept_names": [f"L{lv_idx}概念{j}" for j in range(concepts_per_level)],
            "payload": _level_payload(
                [_q(i, f"L{lv_idx} 题{i}", "what", "primary" if i == 0 else "fork")
                 for i in range(questions_per_level)],
                started_qa=started, fading=(lv_idx == 3 and suffix)),
        })
    await _seed_route(pid, specs)
    return level_qa_ids


async def _seed_route(pid: str, level_specs: list[dict]) -> str:
    async with appdb_session() as s:
        route = ExploreRoute(project_id=pid, plan_version=1, rationale="test", planner="llm")
        s.add(route)
        await s.flush()
        rid = str(route.route_id)
        for spec in level_specs:
            s.add(ExploreRouteLevel(
                route_id=route.route_id, level_index=spec["level_index"],
                title=spec.get("title") or f"L{spec['level_index']} 层",
                guiding_question=spec["payload"]["questions"][0]["text"],
                target_concept_ids=spec.get("concepts") or [],
                target_concept_names=spec.get("concept_names") or [],
                root_qa_id=spec.get("root_qa_id"),
                payload=spec["payload"],
            ))
    return rid


def route_service_fading_suffix() -> str:
    from app.learning.route_service import _FADING_SKELETON_SUFFIX
    return _FADING_SKELETON_SUFFIX


class FakeRouteCardBackend:
    """罐头 route-card 后端：返回单 JSON {question, answer, evidence_pointer?}。

    give_pointer=False 时不给 evidence_pointer（测首候选兜底）；
    fail=True 时 complete_text 抛错（测 LLM 全灭兜底卡）。
    """

    endpoint = "fake-route-card"
    model = "fake-route-card-llm"

    def __init__(self, give_pointer: bool = True, fail: bool = False):
        self.calls = 0
        self.records: list[tuple[str, str]] = []
        self.give_pointer = give_pointer
        self.fail = fail

    async def complete_text(self, system, user, timeout=30.0, max_tokens=None,
                            temperature=None):
        self.calls += 1
        self.records.append((system, user))
        if self.fail:
            raise RuntimeError("fake route-card llm bomb")
        body: dict = {"question": "卡面测试性问题：这个模块负责什么？",
                      "answer": "要点一\n要点二\n要点三"}
        if self.give_pointer:
            body["evidence_pointer"] = "src/core/engine.py#run_pipeline"
        return json.dumps(body, ensure_ascii=False)


@pytest.fixture
def card_llm(monkeypatch):
    """罐头 route-card 后端 + 退避归零（重试测试提速）。"""
    import app.inference.backend as infb

    backend = FakeRouteCardBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    monkeypatch.setattr(route_cards, "_RETRY_BACKOFF_S", 0)
    return backend


@pytest.fixture
def card_llm_noptr(monkeypatch):
    import app.inference.backend as infb

    backend = FakeRouteCardBackend(give_pointer=False)
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    monkeypatch.setattr(route_cards, "_RETRY_BACKOFF_S", 0)
    return backend


# ---------------------------------------------------------------------------
# 配额 / 幂等 / 跳过
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_quota_full_route_12_to_17(mem_db, card_llm):
    """4 层全 passed（5 题全启动、3 概念）→ created ∈ [12,17] 且逐层 ≤ quota max。"""
    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id)

    req = routes_learning.RouteCardsRequest()
    out = await routes_learning.generate_route_cards(pid, req)
    assert 12 <= out["created"] <= 17
    assert out["created"] == out["total_route_cards"]
    per = {p["level_index"]: p for p in out["per_level"]}
    assert set(per) == {1, 2, 3, 4}
    for n, (qmin, qmax) in route_cards.CARD_QUOTAS.items():
        assert per[n]["created"] <= qmax
        assert per[n]["created"] >= qmin          # 素材充足 → 达 min（不 shortfall）
        assert per[n]["shortfall"] == 0
        assert per[n]["quota"] == {"min": qmin, "max": qmax}
    # 卡型映射（R7）：逐层卡型都在合法集合
    rows = await routes_learning.list_route_cards(pid)
    types_by_level: dict[int, set] = {}
    for r in rows:
        types_by_level.setdefault(r["source_level"], set()).add(r["card_type"])
    assert types_by_level[1] == {"locate"}
    assert types_by_level[2] == {"module"}
    assert types_by_level[3] <= {"why", "trace"}
    assert sum(1 for r in rows if r["source_level"] == 3
               and r["card_type"] == "trace") <= 2      # L3 trace ≤2 张
    assert types_by_level[4] <= {"tradeoff", "what_if"}


@pytest.mark.asyncio
async def test_generation_idempotent(mem_db, card_llm):
    """二次生成 created==0、skipped_existing>0（唯一索引幂等）。"""
    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id)

    req = routes_learning.RouteCardsRequest()
    first = await routes_learning.generate_route_cards(pid, req)
    assert first["created"] >= 12

    second = await routes_learning.generate_route_cards(pid, req)
    assert second["created"] == 0
    assert any(p["skipped_existing"] > 0 for p in second["per_level"])
    assert second["total_route_cards"] == first["total_route_cards"]


@pytest.mark.asyncio
async def test_skips_unpassed_level(mem_db, card_llm):
    """指定层未 passed → skipped_reason=level_not_passed，零建卡。"""
    pid, material_id, session_id = await _seed_project()
    # 只 seed L1（2 勾 passed）与 L2（0 勾未 passed）
    await _seed_full_route(pid, session_id, material_id, questions_per_level=3,
                           checked=0)
    # 上面 checked=0 → 全部未 passed；单指定 L1 也应跳过
    req = routes_learning.RouteCardsRequest(level_index=1)
    out = await routes_learning.generate_route_cards(pid, req)
    assert out["created"] == 0
    assert out["per_level"][0]["skipped_reason"] == "level_not_passed"

    # 全路线模式：未 passed 层全部跳过、无卡
    req2 = routes_learning.RouteCardsRequest()
    out2 = await routes_learning.generate_route_cards(pid, req2)
    assert out2["created"] == 0
    assert all(p.get("skipped_reason") == "level_not_passed" for p in out2["per_level"])


# ---------------------------------------------------------------------------
# 证据指针 / 兜底卡 / 骨架后缀剥离
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_evidence_fallback_and_fields(mem_db, card_llm_noptr):
    """LLM 不给 evidence_pointer → 落首个候选；卡行含 source_level/card_type；GET 汇总全字段。"""
    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id)

    req = routes_learning.RouteCardsRequest()
    out = await routes_learning.generate_route_cards(pid, req)
    assert out["created"] >= 12

    rows = await routes_learning.list_route_cards(pid)
    assert len(rows) == out["total_route_cards"]
    for r in rows:
        assert r["evidence_pointer"] == "src/core/engine.py#run_pipeline"  # 首候选
        assert r["source_level"] in (1, 2, 3, 4)
        assert r["card_type"] in ("locate", "module", "why", "trace", "tradeoff", "what_if")
        assert r["card_id"] and r["question"] and r["answer"]


@pytest.mark.asyncio
async def test_llm_down_fallback_card(mem_db, monkeypatch):
    """complete_text 抛错 → 兜底卡：卡面=引导问句（去后缀）、证据行落卡背、证据=首候选。"""
    import app.inference.backend as infb

    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id, questions_per_level=3,
                           checked=2, concepts_per_level=3)

    backend = FakeRouteCardBackend(fail=True)
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    monkeypatch.setattr(route_cards, "_RETRY_BACKOFF_S", 0)

    req = routes_learning.RouteCardsRequest(level_index=1)
    out = await routes_learning.generate_route_cards(pid, req)
    assert out["created"] == 2          # L1 (2,2)：锚充足，兜底卡也吃满配额

    rows = await routes_learning.list_route_cards(pid)
    assert len(rows) == 2
    for r in rows:
        assert r["question"] == "L1 题0" or r["question"] == "L1 题1"  # 引导问句截断
        assert "证据：src/core/engine.py#run_pipeline" in r["answer"]   # 证据行
        assert r["evidence_pointer"] == "src/core/engine.py#run_pipeline"
    assert backend.calls == 4           # 2 锚 × 重试 ≤1


@pytest.mark.asyncio
async def test_skeleton_suffix_stripped(mem_db, card_llm):
    """fading 层启动后的卡素材剥离骨架后缀：LLM user 段与兜底卡面都不含后缀。"""
    pid, material_id, session_id = await _seed_project()
    suffix = route_service_fading_suffix()
    await _seed_full_route(pid, session_id, material_id, questions_per_level=3,
                           checked=2, concepts_per_level=1, suffix=True)

    req = routes_learning.RouteCardsRequest()
    out = await routes_learning.generate_route_cards(pid, req)
    assert out["created"] >= 1

    # LLM user 段（建卡素材）不含后缀
    for _system, user in card_llm.records:
        assert suffix not in user
    rows = await routes_learning.list_route_cards(pid)
    for r in rows:
        assert suffix not in r["question"]
        assert suffix not in r["answer"]


# ---------------------------------------------------------------------------
# 进既有复习系统（跨模块只读复用证明）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_cards_enter_due_queue(mem_db, card_llm):
    """生成的路线卡经 routes_cards.due_cards 端点可见（进既有复习系统）。"""
    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id)

    req = routes_learning.RouteCardsRequest()
    await routes_learning.generate_route_cards(pid, req)

    due = await routes_cards.due_cards("__p6_cards__", 50)
    assert len(due) >= 12
    # 路线卡在 due 队列里带 qa 锚与概念名（证据指针随 answer 文本行可见——卡背末行）
    assert all(c["qa_id"] for c in due)
    assert any("证据：" in c["answer"] for c in due)


# ---------------------------------------------------------------------------
# 404 链
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_route_cards_404_chain(mem_db, card_llm):
    """route 缺失 → 404 "route not ready"；GET 汇总 project/route 缺失 → 空列表。"""
    pid, material_id, session_id = await _seed_project()
    req = routes_learning.RouteCardsRequest()
    with pytest.raises(HTTPException) as ei:
        await routes_learning.generate_route_cards(pid, req)
    assert ei.value.status_code == 404
    assert ei.value.detail == "route not ready"

    assert await routes_learning.list_route_cards(pid) == []
    assert await routes_learning.list_route_cards(str(uuid.uuid4())) == []


@pytest.mark.asyncio
async def test_no_concept_anchor_null_insert_fk_safe(mem_db, card_llm):
    """无概念兜底锚（模板路线无 UUID 目标概念）→ 直插 concept_id=NULL（FK 安全）。

    P6 E2E 修正（Rule 1）：原「None -> 零值哨兵」写法在 FK 开启的库必然
    IntegrityError → rollback 静默丢卡（PG 实证 created=0）；幂等改由读侧
    null_done 去重承担 —— 二次生成 created==0。
    """
    pid, material_id, session_id = await _seed_project()
    await _seed_full_route(pid, session_id, material_id, questions_per_level=3,
                           checked=2, concepts_per_level=0)   # 模板路线：无 UUID 概念

    req = routes_learning.RouteCardsRequest(level_index=1)
    out = await routes_learning.generate_route_cards(pid, req)
    assert out["created"] == 1          # 唯一无概念兜底锚（首启动题 × NULL）
    assert out["per_level"][0]["shortfall"] == 1   # min=2 - created=1 → 素材不足记 shortfall

    rows = await routes_learning.list_route_cards(pid)
    assert len(rows) == 1
    async with session_scope() as s:
        row = (await s.execute(
            select(route_cards.MemoryCard).where(
                route_cards.MemoryCard.card_id == rows[0]["card_id"]))).scalar_one()
        assert row.concept_id is None               # FK 安全（哨兵不落库）
        assert row.source_level == 1

    # 二次生成：null-concept 去重键命中 → created==0（幂等语义保持）
    out2 = await routes_learning.generate_route_cards(pid, req)
    assert out2["created"] == 0
    assert out2["per_level"][0]["skipped_existing"] == 1
