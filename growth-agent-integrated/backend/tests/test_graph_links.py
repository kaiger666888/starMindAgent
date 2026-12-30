"""A user_click records an explicit pair, independent of extraction order."""
from uuid import uuid4
from sqlalchemy import select

from app.db import session_scope
from app.models.tables import ConceptNode, ConceptEdge, QASession, QAStep
from app.qastep.repository import QAStepRepository
from app.qastep.state_machine import QAStepPipeline


async def test_drill_links_the_actual_pair_only_and_keeps_questions(mem_db):
    async with session_scope() as db:
        session = QASession(user_id="a")
        terms = [ConceptNode(canonical_name=f"名称{i}") for i in range(5)]
        db.add_all([session, *terms])
        await db.flush()
        ids = [n.concept_id for n in terms]
        parent = QAStep(session_id=session.session_id, question="问题", extracted_concept_ids=ids[:3])
        db.add_all([parent, QAStep(session_id=session.session_id, question="相关层",
                                  extracted_concept_ids=[ids[3]])])

    repo = QAStepRepository()
    pipeline = QAStepPipeline(parent.qa_id, session.session_id, "问题", None, None, repo)
    actions = [
        (ids[1], ids[2]), (ids[3], ids[0]),  # both in scope, one from another answer
        (ids[0], ids[0]), (None, ids[1]), ("local_x", ids[2]), (ids[4], ids[0]),
        (ids[1], ids[4]), (ids[0], str(uuid4())), (ids[0], "local_y"),
    ]
    for src, target in actions:
        child = await pipeline.drill_down(parent.qa_id, target, "继续", from_concept_id=src)
        assert child.session_id == session.session_id
    async with session_scope() as db:
        links = (await db.execute(select(ConceptEdge))).scalars().all()
        assert len(links) == 2
        assert {(e.source_id, e.target_id) for e in links} == set(actions[:2])
        assert all(e.origin == "user_click" and e.relation_type == "follow_up" for e in links)
        children = (await db.execute(select(QAStep).where(QAStep.parent_qa_id == parent.qa_id))).scalars().all()
        assert len(children) == len(actions)
        assert all(child.question == "继续" for child in children)


async def test_ask_keeps_submitted_title_and_does_not_query_prior_questions(mem_db, monkeypatch):
    from httpx import AsyncClient, ASGITransport
    from app.main import app
    from app.api import routes_qa
    from app.concept import concept_service

    async def offline(qid, sid, question):
        return QAStepPipeline(qid, sid, question, None, None, routes_qa.repo)

    async def unexpected_history(*args):
        raise AssertionError("An authored question needs no automatic history prompt")

    monkeypatch.setattr(routes_qa, "_pipeline_for", offline)
    monkeypatch.setattr(concept_service, "get_concept_history", unexpected_history)
    async with session_scope() as db:
        session = QASession(user_id="reader")
        pair = [ConceptNode(canonical_name=word, explore_count=4) for word in ["注意力", "词向量"]]
        db.add_all([session, *pair])
        await db.flush()
        ids = [n.concept_id for n in pair]
        parent = QAStep(session_id=session.session_id, question="上次的题目", extracted_concept_ids=ids)
        db.add(parent)

    title = "词向量维度怎么选？"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as client:
        res = await client.post("/qa/" + parent.qa_id + "/drilldown", json={
            "mode": "ask", "question": title, "selection": "相关原文",
            "concept_id": ids[1], "from_concept_id": ids[0],
        })
        assert res.status_code == 200 and res.json()["question"] == title
    async with session_scope() as db:
        child = await db.get(QAStep, res.json()["qa_id"])
        assert child.question == title


async def test_sqlite_history_only_keeps_actual_array_mentions(mem_db):
    from app.concept import concept_service

    async with session_scope() as db:
        session = QASession(user_id="reader")
        term = ConceptNode(canonical_name="词向量")
        db.add_all([session, term])
        await db.flush()
        cid = term.concept_id
        for i, ids in enumerate([1, {"0": cid}, cid, [], [cid, cid], [str(uuid4()), cid]]):
            db.add(QAStep(session_id=session.session_id, question=str(i), extracted_concept_ids=ids))

    history = await concept_service.get_concept_history(cid)
    assert {r["question"] for r in history["contexts"]} == {"4", "5"}
    assert len(history["contexts"]) == 2
    short = await concept_service.get_concept_history(cid, limit=1)
    assert len(short["contexts"]) == 1
