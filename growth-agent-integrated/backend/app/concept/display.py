"""Reversible, session-local grouping on the concept map.

The projection belongs to a session. Never rewrite global concept identities,
memory cards, QA references or shared aliases when tidying a single notebook.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.concept.audit import audit_entry
from app.concept.graph import DISPLAY_SCOPE, session_graph, group_history
from app.db import is_sqlite, session_scope
from app.models.tables import AuditLog, QASession


def _id(key: str) -> str:
    return str(UUID(key))


async def _history(s: AsyncSession, sid: str, key: str):
    stmt = (select(AuditLog.log_id, AuditLog.merge_id, AuditLog.action, AuditLog.survivor_id,
                   AuditLog.absorbed_id, AuditLog.payload)
            .where(AuditLog.session_id == sid, AuditLog.merge_id == key,
                   AuditLog.absorbed_id.is_not(None), AuditLog.survivor_id.is_not(None)))
    return group_history(await s.execute(stmt))


@asynccontextmanager
async def _edit(sid: str):
    async with session_scope() as s:
        # Serialize the read-check-append sequence, including across workers.
        if is_sqlite():
            await s.execute(text("BEGIN IMMEDIATE"))
        stmt = select(QASession.session_id).where(QASession.session_id == sid).with_for_update()
        if (await s.execute(stmt)).scalar_one_or_none() is None:
            raise ValueError("Unknown session")
        yield s


async def group(sid: str, first: str, second: str) -> dict:
    sid, first, second = map(_id, (sid, first, second))
    if first == second:
        raise ValueError("Choose two different concepts")
    async with _edit(sid) as s:
        graph = await session_graph(s, sid)
        selected = {first, second}
        if not selected.issubset({n["concept_id"] for n in graph["nodes"]}):
            raise ValueError("Both concepts must belong to the session")
        for pair in graph["display_merges"]:
            a, b = pair["survivor_id"], pair["absorbed_id"]
            if a == first and b == second:
                return pair  # retry after a dropped response
            if selected.intersection((a, b)):
                raise ValueError("Undo the existing group before regrouping")
        event = audit_entry(session_id=sid, action="merge", survivor_id=first,
                            absorbed_id=second, payload={"scope": DISPLAY_SCOPE})
        s.add(event)
        await s.flush()
        return {"merge_id": event.merge_id, "survivor_id": first, "absorbed_id": second}


async def ungroup(sid: str, merge_id: str) -> dict:
    sid, key = _id(sid), _id(merge_id)
    async with _edit(sid) as s:
        groups, reverted = await _history(s, sid, key)
        if key not in groups:
            raise ValueError("Unknown group in this session")
        if key not in reverted:
            s.add(audit_entry(session_id=sid, action="undo", payload={"scope": DISPLAY_SCOPE}, **groups[key]))
        return {"ok": True, "merge_id": key}
