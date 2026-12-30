"""Endpoint and service coverage with real SQLite foreign keys and audit writes."""
from uuid import uuid4

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.concept import concept_service
from app.db import session_scope
from app.main import app
from app.models.tables import AuditLog, ConceptNode, ConceptEdge, QASession, QAStep


async def test_markdown_real_session_keeps_singleton(mem_db, monkeypatch):
    from app.learning import service, keyword_candidates

    async def keywords(md, candidates):
        return [{"name": "缩放点积", "confidence": 0.95}]

    monkeypatch.setattr(keyword_candidates, "generate_candidates", lambda text: ["缩放点积"])
    monkeypatch.setattr(service, "_llm_refine_concepts", keywords)
    async with session_scope() as s:
        term = ConceptNode(canonical_name="缩放点积", aliases=["dot"], understood=True, explore_count=0)
        s.add(term)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as client:
        for _ in range(2):
            response = await client.post("/learning/upload?user_id=graph-reader",
                                         files={"file": ("note.md", "缩放点积与分数", "text/markdown")})
            assert response.status_code == 200, response.text
            data = response.json()
            assert data["qa_id"] != data["session_id"]
            assert data["concepts"][0]["concept_id"] == term.concept_id
            graph = (await client.post("/concept/graph", json={"session_id": data["session_id"]})).json()
            assert not graph["edges"]
            assert len(graph["nodes"]) == 1
            node = graph["nodes"][0]
            assert node["understood"] and node["aliases"] == ["dot"]
            async with session_scope() as s:
                qa = await s.get(QAStep, data["qa_id"])
                assert qa.session_id == data["session_id"] and qa.material_id == data["material_id"]
                assert qa.extracted_concept_ids == [term.concept_id]
            restored = await client.get("/memory/sessions/" + data["session_id"])
            assert restored.status_code == 200
            root, = restored.json()["steps"]
            assert root["material_id"] == data["material_id"] and root["depth"] == 0
            assert root["extracted_concept_ids"] == [term.concept_id]
    async with session_scope() as s:
        logs = (await s.execute(select(AuditLog.log_id))).scalars().all()
        assert len(set(logs)) == 2


async def test_no_cross_session_leaks_or_count_as_mastery(mem_db):
    async with session_scope() as s:
        a, b = QASession(user_id="a"), QASession(user_id="b")
        t = [ConceptNode(canonical_name=str(i), explore_count=10) for i in range(4)]
        s.add_all([a, b, *t])
        await s.flush()
        ids = [n.concept_id for n in t]
        s.add_all([
            QAStep(session_id=a.session_id, question="A", extracted_concept_ids=[
                ids[0], ids[0], ids[2], None, str(uuid4()), {"bad": True}, "local_tmp"
            ]),
            QAStep(session_id=a.session_id, question="legacy", extracted_concept_ids=0),
            QAStep(session_id=b.session_id, question="B", extracted_concept_ids=[ids[3]]),
            ConceptEdge(session_id=a.session_id, source_id=ids[0], target_id=ids[1], origin="domain_graph",
                        relation_type="uses"),
        ])
    graph = await concept_service.get_graph(a.session_id)
    assert {n["concept_id"] for n in graph["nodes"]} == set(ids[:3])
    assert not any(n["understood"] for n in graph["nodes"])
    assert graph["edges"] == graph["views"]["domain_graph"]
    assert graph["edges"][0]["relation_type"] == "uses"
    filtered = await concept_service.get_graph(a.session_id, ["user_click"])
    assert filtered["nodes"] == graph["nodes"]
    assert filtered["edges"] == []
    user = await concept_service.get_global_graph("a")
    assert user["edges"][0]["session_id"] == a.session_id
    assert {n["concept_id"] for n in user["nodes"]} == set(ids[:3])
    assert all("dominant_signal" in n for n in user["nodes"])
    other = await concept_service.get_global_graph("b")
    assert [n["concept_id"] for n in other["nodes"]] == [ids[3]]
    assert not other["edges"]
    empty = await concept_service.get_global_graph("unrelated")
    assert not empty["nodes"] and not empty["edges"]


async def test_more_than_one_batch_of_mentions(mem_db):
    async with session_scope() as s:
        session = QASession(user_id="owner")
        nodes = [ConceptNode(canonical_name=str(i)) for i in range(802)]
        s.add_all([session, *nodes])
        await s.flush()
        ids = [n.concept_id for n in nodes]
        s.add(QAStep(session_id=session.session_id, question="manual", extracted_concept_ids=ids))
    graph = await concept_service.get_graph(session.session_id)
    assert {n["concept_id"] for n in graph["nodes"]} == set(ids)
    assert graph["edges"] == []


async def test_session_graph_uses_two_round_trips(mem_db):
    from sqlalchemy import event
    from app.db import get_engine

    async with session_scope() as s:
        session, node = QASession(user_id="count"), ConceptNode(canonical_name="single")
        s.add_all([session, node])
        await s.flush()
        s.add(QAStep(session_id=session.session_id, question="one", extracted_concept_ids=[node.concept_id]))
    queries = []
    engine = get_engine().sync_engine

    def capture(conn, cursor, sql, *args):
        queries.append(sql)

    event.listen(engine, "before_cursor_execute", capture)
    try:
        graph = await concept_service.get_graph(session.session_id)
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(graph["nodes"]) == 1
    assert len(queries) == 2


def test_session_union_has_typed_sequence_for_postgresql():
    from app.concept.graph import SESSION_ENTRIES
    from sqlalchemy.dialects.postgresql.asyncpg import dialect

    # The first two branches have no sequence. Two untyped NULL fields resolve
    # as text in PostgreSQL, which cannot then union with the BIGINT log_id.
    sql = str(SESSION_ENTRIES.compile(dialect=dialect()))
    assert "CAST(NULL AS BIGINT)" in sql.split("UNION ALL")[0]
    assert sql.count("::UUID") == 3


async def test_memory_graph_discards_scalar_imports_and_preserves_summary(mem_db):
    async with session_scope() as s:
        session = QASession(user_id="notes")
        s.add(session)
        await s.flush()
        sid = session.session_id
        s.add(QAStep(session_id=sid, question="旧笔记", layer_summary="此前阅读",
                     extracted_concept_ids=1))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://local") as client:
        response = await client.get("/memory/sessions/" + sid)
        assert response.status_code == 200
        root, = response.json()["steps"]
        assert root["material_id"] is None and root["layer_summary"] == "此前阅读"
        assert root["extracted_concept_ids"] == []
