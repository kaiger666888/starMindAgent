"""Suggestions must originate from an actual session term. No provider traffic."""
import json
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
import pytest

from app.concept import concept_service
from app.concept.extensions import suggest
from app.db import session_scope
from app.inference import backend
from app.main import app
from app.models.tables import QASession, QAStep, ConceptNode


class Provider:
    def __init__(self, reply):
        self.prompts = []
        self.reply = reply

    async def complete_text(self, system, user, timeout):
        self.prompts.append(user)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


async def test_lone_visible_seed_and_rejection_before_generating(mem_db, monkeypatch):
    async with session_scope() as db:
        session = QASession(user_id="reader")
        lone = ConceptNode(canonical_name="点积", aliases=["dot"])
        other = ConceptNode(canonical_name="矩阵")
        db.add_all([session, lone, other])
        await db.flush()
        db.add(QAStep(session_id=session.session_id, question="读材料",
                      extracted_concept_ids=[lone.concept_id]))
    model = Provider(json.dumps([
        None, {"seed": "矩阵", "related": [{"name": "不能连接"}]},
        {"seed": "点积", "seed_id": "fake", "related": [
            {"name": "夹角", "reason": " 可以用来度量夹角。 "},
            {"name": "夹角"}, {"name": "ＤＯＴ"}, {"name": None}, 123, None]},
    ], ensure_ascii=False))
    monkeypatch.setattr(backend, "default_backend", lambda: model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        params = {"session_id": session.session_id}
        for missing in (other.concept_id, str(uuid4()), "local_x"):
            res = await client.post("/concept/extend", params={**params, "seed_id": missing})
            assert res.status_code == 404
        assert not model.prompts
        res = await client.post("/concept/extend", params={**params, "seed_id": lone.concept_id})
        assert res.status_code == 200
        assert res.json()["extensions"] == [{
            "seed": "点积", "seed_id": lone.concept_id, "related": [
                {"name": "夹角", "reason": "可以用来度量夹角。", "is_explored": False},
                {"name": "ＤＯＴ", "reason": "", "is_explored": True},
            ],
        }]
        assert len(model.prompts) == 1
        assert "矩阵" not in model.prompts[0] and "点积" in model.prompts[0]
        assert not (await concept_service.get_graph(session.session_id))["edges"]


def make_graph():
    return {"session_id": "s", "nodes": [
        {"concept_id": str(i), "canonical_name": f"概念{i}", "explore_count": i}
        for i in range(16)
    ], "display_merges": [{"survivor_id": "1", "absorbed_id": "14"}]}


async def test_explicit_seed_bypasses_cap_and_batch_honors_display_groups(monkeypatch):
    model = Provider("[]")
    monkeypatch.setattr(backend, "default_backend", lambda: model)
    graph = make_graph()
    graph["nodes"][3]["canonical_name"] = "概念15"
    batch = await suggest(graph, 2, None)
    assert len(batch["seeds"]) == 12 and not batch["extensions"]
    assert not {"概念0", "概念14", "概念15"}.intersection(batch["seeds"])
    single = await suggest(graph, 1, "0")
    assert single["seeds"] == ["概念0"]
    assert "概念13" in model.prompts[0] and "概念13" not in model.prompts[1]
    assert "扩展 2 跳" in model.prompts[0]


@pytest.mark.parametrize("reply", [
    "[null, 12]", "no data", None, '[{"seed":"unknown","related":[{}]}]',
    TimeoutError("private provider information"),
])
async def test_malformed_or_unavailable_results_do_not_crash_or_expose_raw_errors(monkeypatch, reply):
    model = Provider(reply)
    monkeypatch.setattr(backend, "default_backend", lambda: model)
    res = await suggest(make_graph(), 1, "1")
    assert res["error"] and not res["extensions"]
    assert "private" not in str(res)
    assert len(model.prompts) == 1


async def test_stub_returns_explanation(monkeypatch):
    monkeypatch.setattr(backend, "default_backend", object)
    res = await suggest(make_graph(), 1, "1")
    assert res["note"] and not res["extensions"]
