import asyncio
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import select

from app.concept import concept_service, display
from app.db import session_scope
from app.main import app
from app.models.tables import AppUser, AuditLog, ConceptEdge, ConceptNode, MemoryCard, QASession, QAStep


@pytest.fixture
async def case(mem_db):
    async with session_scope() as s:
        a, b = QASession(user_id="owner"), QASession(user_id="owner")
        terms = [ConceptNode(canonical_name=f"word{i}", aliases=[str(i)]) for i in range(4)]
        s.add_all([AppUser(user_id="owner"), a, b, *terms])
        await s.flush()
        ids = [t.concept_id for t in terms]
        qa = QAStep(session_id=a.session_id, question="note", answer="word0 word1", extracted_concept_ids=ids[:3])
        s.add(qa)
        s.add(QAStep(session_id=b.session_id, question="other", extracted_concept_ids=ids[1:]))
        s.add_all([ConceptEdge(session_id=a.session_id, source_id=ids[i], target_id=ids[2])
                   for i in [0, 1]])
        await s.flush()
        s.add(MemoryCard(qa_id=qa.qa_id, user_id="owner", question="q", answer="a",
                         concept_id=ids[1], concept_name="word1", session_id=a.session_id))
    return a.session_id, b.session_id, ids


async def test_persist_then_undo_leaves_evidence_unchanged(case):
    sid, other, ids = case
    before = await concept_service.get_graph(sid)
    assert not before["display_merges"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as client:
        body = {"id_a": ids[0], "id_b": ids[1]}
        assert (await client.put("/concept/merge", json=body)).status_code == 422
        result = await client.put("/concept/merge", params={"session_id": sid}, json=body)
        assert result.status_code == 200, result.text
        pair = result.json()
        assert (pair["survivor_id"], pair["absorbed_id"]) == tuple(ids[:2])
        view = (await client.post("/concept/graph", json={"session_id": sid})).json()
        assert view == {**before, "display_merges":[pair]}
        assert not (await concept_service.get_graph(other))["display_merges"]
        assert len((await concept_service.get_global_graph("owner"))["nodes"]) == 4
        undo = {"merge_id": pair["merge_id"]}
        assert (await client.post("/concept/undo", json=undo)).status_code == 404
        assert (await client.put("/concept/undo", params={"session_id": other}, json=undo)).status_code == 409
        for _ in range(2):
            result = await client.put("/concept/undo", params={"session_id": sid}, json=undo)
            assert result.status_code == 200 and result.json()["ok"]
    assert await concept_service.get_graph(sid) == before
    async with session_scope() as s:
        card = (await s.execute(select(MemoryCard))).scalar_one()
        assert card.concept_id == ids[1] and card.answer == "a"
        assert (await s.get(QAStep, card.qa_id)).extracted_concept_ids == ids[:3]
        assert (await s.execute(select(AuditLog.action).order_by(AuditLog.log_id))).scalars().all() == ["merge","undo"]


async def test_repeated_parallel_edits_are_idempotent(case):
    sid, _, (a, b, c, _) = case
    first, retry = await asyncio.gather(display.group(sid,a,b), display.group(sid,a,b))
    assert first == retry
    with pytest.raises(ValueError):
        await display.group(sid,b,c)
    with pytest.raises(ValueError):
        await display.group(sid,b,a)
    await display.ungroup(sid,first["merge_id"])
    second = await display.group(sid,b,a)
    assert second["merge_id"] != first["merge_id"]
    assert (await concept_service.get_graph(sid))["display_merges"] == [second]


async def test_invalid_or_unrelated_concepts_cannot_be_grouped(case):
    sid, _, (a, b, c, foreign) = case
    for other in [a, foreign, "idea:a", str(uuid4())]:
        with pytest.raises(ValueError):
            await display.group(sid,a,other)
    with pytest.raises(ValueError):
        await display.group(str(uuid4()),a,b)
    with pytest.raises(ValueError):
        await display.ungroup(sid,str(uuid4()))
    assert not (await concept_service.get_graph(sid))["display_merges"]
