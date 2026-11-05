"""学习日报：当日学习统计的聚合与中文渲染。

统计口径（全部 Python 侧计数，规避 sqlite/PG 时间戳比较差异）：
- 今日边界 = 本地时区零点；DB 读回的 naive 时间戳按 UTC 解释
  （sqlite CURRENT_TIMESTAMP 存 UTC naive），aware 直接转本地。
- 今日新会话/新步骤：created_at 落今日。
- 今日触达概念：last_explored_at 落今日。
- 到期待复习：active 卡且 due_at <= 现在；今日已复习：last_reviewed_at 落今日。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from app.db import session_scope
from app.models.tables import ConceptNode, MemoryCard, QAStep, QASession


def _as_local(dt: datetime | None) -> datetime | None:
    """DB 时间戳统一转本地时区；naive 视为 UTC（sqlite 惯例）。"""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone()


def _today_start() -> datetime:
    return datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)


async def build_digest() -> dict:
    """聚合当日学习统计（只拉需要的列，单用户量级 Python 侧计数足够快）。"""
    start = _today_start()
    now = datetime.now().astimezone()

    async with session_scope() as s:
        sessions = (await s.execute(
            select(QASession.session_id, QASession.created_at)
        )).all()
        root_questions = dict((await s.execute(
            select(QAStep.session_id, QAStep.question)
            .where(QAStep.parent_qa_id.is_(None))
        )).all())
        step_created = (await s.execute(select(QAStep.created_at))).scalars().all()
        concept_explored = (
            await s.execute(select(ConceptNode.last_explored_at))
        ).scalars().all()
        cards = (await s.execute(
            select(MemoryCard.status, MemoryCard.due_at, MemoryCard.last_reviewed_at)
        )).all()

    today_ids = [sid for sid, c in sessions if (x := _as_local(c)) and x >= start]
    return {
        "date": now.strftime("%Y-%m-%d"),
        "sessions_today": len(today_ids),
        "session_titles": [
            (root_questions.get(sid) or "（无根层问题）")[:40] for sid in today_ids
        ],
        "steps_today": sum(
            1 for c in step_created if (x := _as_local(c)) and x >= start),
        "concepts_today": sum(
            1 for c in concept_explored if (x := _as_local(c)) and x >= start),
        "cards_due": sum(
            1 for st, due, _ in cards
            if st == "active" and (x := _as_local(due)) and x <= now),
        "cards_reviewed_today": sum(
            1 for _, _, rv in cards if (x := _as_local(rv)) and x >= start),
        "cards_active": sum(1 for st, _, _ in cards if st == "active"),
        "cards_archived": sum(1 for st, _, _ in cards if st == "archived"),
    }


def render_digest_text(d: dict) -> str:
    """统计 dict → 中文日报文本（IM webhook 用）。"""
    lines = [f"📚 sMA 学习日报 · {d['date']}"]
    lines.append(
        f"今日新开 {d['sessions_today']} 次探索 · 新增 {d['steps_today']} 层问答"
        f" · 触达 {d['concepts_today']} 个概念")
    lines.append(
        f"复习：今日已过 {d['cards_reviewed_today']} 张"
        f" · 到期待复习 {d['cards_due']} 张"
        f"（活跃 {d['cards_active']} / 已归档 {d['cards_archived']}）")
    if d["session_titles"]:
        lines.append("今日新会话：" + "、".join(d["session_titles"]))
    return "\n".join(lines)
