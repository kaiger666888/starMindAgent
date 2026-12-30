"""Read the graph by session or user. Fetch only the columns used by the reader."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import BigInteger, bindparam, cast, literal, null, select, type_coerce, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tables import AuditLog, ConceptNode, ConceptEdge, QASession, QAStep

ORIGINS = ("user_click", "co_occurrence", "domain_graph")
DISPLAY_SCOPE = "session_graph"

# Each of the three sources is indexed by session. UNION ALL keeps the number of
# rows linear, even when one step has many edges. Aliases and state are fetched
# once per concept in the next query. Nulls inherit column types on both DBs.
_sid = bindparam("graph_session")
SESSION_ENTRIES = union_all(
    select(ConceptEdge.origin, ConceptEdge.edge_id, ConceptEdge.source_id, ConceptEdge.target_id,
           ConceptEdge.relation_type, type_coerce(null(), QAStep.extracted_concept_ids.type),
           cast(null(), BigInteger)).where(ConceptEdge.session_id == _sid),
    select(literal("mention"), QAStep.qa_id, null(), null(), null(),
           QAStep.extracted_concept_ids, null()).where(QAStep.session_id == _sid),
    select(AuditLog.action, AuditLog.merge_id, AuditLog.survivor_id, AuditLog.absorbed_id,
           null(), AuditLog.payload, AuditLog.log_id)
    .where(AuditLog.session_id == _sid, AuditLog.survivor_id.is_not(None),
           AuditLog.absorbed_id.is_not(None)),
)
NODE_COLUMNS = (ConceptNode.concept_id, ConceptNode.canonical_name, ConceptNode.aliases,
                ConceptNode.domain_tag, ConceptNode.source, ConceptNode.explore_count,
                ConceptNode.understood)
NODES = select(*NODE_COLUMNS).where(ConceptNode.concept_id.in_(bindparam("ids", expanding=True)))
GLOBAL_NODES = NODES.add_columns(ConceptNode.drill_down_count, ConceptNode.visit_count)


def _mentions(raw):
    # Some older SQLite imports wrote 0 or temporary local IDs into this field.
    # Do not iterate a scalar, or bind an invalid identifier to a PG UUID column.
    if not isinstance(raw, list):
        return
    for item in raw:
        if isinstance(item, str):
            try:
                yield str(UUID(item))
            except ValueError:
                continue


def group_history(events):
    groups = {}
    reverted = set()
    for _, key, action, a, b, payload in sorted(events):
        if (payload or {}).get("scope") != DISPLAY_SCOPE:
            continue
        if action == "merge":
            groups[key] = {"merge_id": key, "survivor_id": a, "absorbed_id": b}
        elif action == "undo":
            reverted.add(key)
    return groups, reverted


async def _nodes(s, ids, stmt=NODES):
    # Stay below driver bind limits even for a user's entire notebook.
    ordered = sorted(ids)
    nodes = []
    for i in range(0, len(ordered), 800):
        rows = await s.execute(stmt, {"ids": ordered[i:i+800]})
        nodes.extend(row._asdict() for row in rows)
    return nodes


async def session_graph(s: AsyncSession, session_id: str, origins=None) -> dict:
    selected = set(origins or ORIGINS)
    ids = set()
    edges, events = [], []
    views = {origin: [] for origin in ORIGINS}
    rows = await s.execute(SESSION_ENTRIES, {"graph_session": session_id})
    for kind, key, source, target, relation, payload, seq in rows:
        if kind == "mention":
            ids.update(_mentions(payload))
        elif kind in ORIGINS:
            # As before, session filters select the links only.
            ids.update((source, target))
            if kind in selected:
                edge = {"edge_id": key, "source_id": source, "target_id": target,
                        "relation_type": relation, "origin": kind}
                edges.append(edge)
                views[kind].append(edge)
        else:
            events.append((seq, key, kind, source, target, payload))
    groups, undone = group_history(events)
    return {"nodes": await _nodes(s, ids), "edges": edges, "views": views,
            "display_merges": [pair for key, pair in groups.items() if key not in undone]}


async def session_contains(s: AsyncSession, parent: QAStep, pair: set[str]) -> bool:
    """Only store a connection between two distinct terms in the same session.

    Usually both terms are in the parent answer. A term selected from the
    graph can also come from an earlier answer or the project's structure.
    """
    if pair.issubset(set(_mentions(parent.extracted_concept_ids))):
        stmt = select(ConceptNode.concept_id).where(ConceptNode.concept_id.in_(pair))
        return pair == set((await s.execute(stmt)).scalars())
    graph = await session_graph(s, parent.session_id)
    return pair.issubset(n["concept_id"] for n in graph["nodes"])


async def global_graph(s: AsyncSession, user_id: str | None, origins=None) -> dict:
    # Global reads keep original concept IDs and never load session groupings.
    edge_stmt = select(ConceptEdge.edge_id, ConceptEdge.source_id, ConceptEdge.target_id,
                       ConceptEdge.origin, ConceptEdge.relation_type, ConceptEdge.session_id
                       ).where(ConceptEdge.origin.in_(origins or ORIGINS))
    step_stmt = select(QAStep.extracted_concept_ids)
    if user_id:
        sessions = select(QASession.session_id).where(QASession.user_id == user_id)
        edge_stmt = edge_stmt.where(ConceptEdge.session_id.in_(sessions))
        step_stmt = step_stmt.where(QAStep.session_id.in_(sessions))
    ids = set()
    edges = []
    views = {origin: [] for origin in ORIGINS}
    for row in await s.execute(edge_stmt):
        ids.update((row.source_id, row.target_id))
        edge = row._asdict()
        edges.append(edge)
        views[row.origin].append(edge)
    for raw in (await s.execute(step_stmt)).scalars():
        ids.update(_mentions(raw))
    return {"nodes": await _nodes(s, ids, GLOBAL_NODES), "edges": edges, "views": views}
