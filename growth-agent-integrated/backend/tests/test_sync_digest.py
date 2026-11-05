"""sync 日报回归：当日统计口径 + 中文渲染。

回归点：
- 今日边界 = 本地零点；昨日数据不计入今日（种子用 aware 时间戳，不依赖测试日期）
- cards_due 只数 active 且到期的卡；archived 不占到期名额
- render_digest_text 输出人类可读中文
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.db import session_scope
from app.models.tables import AppUser, MemoryCard, QASession, QAStep, ConceptNode
from app.sync.digest import build_digest, render_digest_text


async def _seed():
    # 生产写入惯例（routes_cards.grade_card）是 aware UTC：sqlite 落 naive 后按 UTC
    # 读回（digest._as_local 口径），PG 保持 aware —— 种子必须同帧才可比
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)
    async with session_scope() as s:
        s.add(AppUser(user_id="u1"))
        await s.flush()
        # 今日会话（created_at 默认 now）+ 昨日会话
        s_today = QASession(user_id="u1")
        s_yest = QASession(user_id="u1", created_at=yesterday)
        s.add_all([s_today, s_yest])
        await s.flush()
        s.add(QAStep(session_id=s_today.session_id, question="今天的会话", depth=1))
        s.add(QAStep(
            session_id=s_yest.session_id, question="昨天的会话", depth=1,
            created_at=yesterday))
        s.add(QAStep(
            session_id=s_yest.session_id, question="昨天的追问", depth=2,
            created_at=yesterday))
        # 概念：今日探索过 1 个 + 从未探索 1 个
        s.add(ConceptNode(canonical_name="今日概念", last_explored_at=now))
        s.add(ConceptNode(canonical_name="沉睡概念"))
        await s.flush()
        # 卡片：到期 1（active+过期）、今日复习过 1（明天到期）、归档 1（也过期但不计到期）
        s.add(MemoryCard(
            user_id="u1", concept_name="c1", question="q", answer="a",
            status="active", due_at=now - timedelta(hours=1)))
        s.add(MemoryCard(
            user_id="u1", concept_name="c2", question="q", answer="a",
            status="active", due_at=now + timedelta(days=1), last_reviewed_at=now))
        s.add(MemoryCard(
            user_id="u1", concept_name="c3", question="q", answer="a",
            status="archived", due_at=now - timedelta(hours=2)))


async def test_digest_counts(mem_db):
    """当日口径：昨日不计今日，归档卡不计到期。"""
    await _seed()
    d = await build_digest()
    assert d["sessions_today"] == 1
    assert d["session_titles"] == ["今天的会话"]
    assert d["steps_today"] == 1
    assert d["concepts_today"] == 1
    assert d["cards_due"] == 1
    assert d["cards_reviewed_today"] == 1
    assert d["cards_active"] == 2
    assert d["cards_archived"] == 1


async def test_digest_empty_db(mem_db):
    """空库不出错，全零。"""
    d = await build_digest()
    assert d["sessions_today"] == 0
    assert d["session_titles"] == []
    assert d["cards_due"] == 0


async def test_digest_render(mem_db):
    """渲染文本含关键统计与今日会话标题。"""
    await _seed()
    text = render_digest_text(await build_digest())
    assert "学习日报" in text
    assert "新开 1 次探索" in text
    assert "到期待复习 1 张" in text
    assert "今天的会话" in text
