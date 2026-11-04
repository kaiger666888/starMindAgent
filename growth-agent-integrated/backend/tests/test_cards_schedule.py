"""记忆卡片评分调度测试：understood 扩展间隔 D1→D2→D4 + forgot/retry 次日。

走 routes_cards.grade_card 路由函数本体（不拉 TestClient/HTTP），复用 conftest
的 mem_db sqlite 夹具建表。归档语义（streak 达 3 当场归档、归档后 409）与
改动前一致，这里一并回归锁死。日期断言用 ±120s 容差避免脆弱。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.api.routes_cards import GradeRequest, grade_card
from app.db import session_scope
from app.models.tables import AppUser, MemoryCard


TOLERANCE = timedelta(seconds=120)


async def _seed_card(streak: int = 0, status: str = "active") -> str:
    """mem_db 里建一张测试卡（独立 user 防 FK/唯一键互相干扰），返回 card_id。"""
    async with session_scope() as s:
        user_id = f"u_sched_{uuid.uuid4().hex[:8]}"
        s.add(AppUser(user_id=user_id))
        card = MemoryCard(
            user_id=user_id,
            concept_name="测试概念",
            question="这张卡在测什么？",
            answer="评分调度",
            status=status,
            streak=streak,
            due_at=datetime.now(timezone.utc),
        )
        s.add(card)
        await s.flush()
        return str(card.card_id)


def _due_within(out: dict, expect_days: int):
    """due_at 解析后与 now+N 天做秒级容差比较。"""
    due = datetime.fromisoformat(out["due_at"])
    expected = datetime.now(timezone.utc) + timedelta(days=expect_days)
    assert abs(due - expected) <= TOLERANCE, f"due={due}, expect~{expected}"


async def test_first_understood_due_plus1(mem_db):
    """新卡第一次 understood：streak=1、due=now+1 天（D1 档）。"""
    card_id = await _seed_card()
    out = await grade_card(card_id, GradeRequest(grade="understood"))
    assert out["streak"] == 1
    assert out["status"] == "active"
    assert out["last_grade"] == "understood"
    assert out["just_archived"] is False
    _due_within(out, expect_days=1)


async def test_second_understood_due_plus2(mem_db):
    """streak=1 时 understood：streak=2、due=now+2 天（D2 档）。"""
    card_id = await _seed_card(streak=1)
    out = await grade_card(card_id, GradeRequest(grade="understood"))
    assert out["streak"] == 2
    assert out["status"] == "active"
    _due_within(out, expect_days=2)


async def test_forgot_resets_streak_due_tomorrow(mem_db):
    """forgot：streak 归零、due=now+1 天、状态保持 active。"""
    card_id = await _seed_card(streak=2)
    out = await grade_card(card_id, GradeRequest(grade="forgot"))
    assert out["streak"] == 0
    assert out["status"] == "active"
    assert out["last_grade"] == "forgot"
    _due_within(out, expect_days=1)


async def test_retry_resets_streak_due_tomorrow(mem_db):
    """retry（明天再试）：与 forgot 同款清零 + 次日到期。"""
    card_id = await _seed_card(streak=1)
    out = await grade_card(card_id, GradeRequest(grade="retry"))
    assert out["streak"] == 0
    assert out["status"] == "active"
    assert out["last_grade"] == "retry"
    _due_within(out, expect_days=1)


async def test_three_understood_archives_with_d4(mem_db):
    """连续 3 次 understood：streak 1→2→3，第 3 次当场归档（语义与改动前一致）；
    第 3 次按映射取 +4 档（与归档同刻，due 已无意义但保持映射完整）。"""
    card_id = await _seed_card()
    out1 = await grade_card(card_id, GradeRequest(grade="understood"))
    assert out1["streak"] == 1 and out1["status"] == "active"
    _due_within(out1, expect_days=1)

    out2 = await grade_card(card_id, GradeRequest(grade="understood"))
    assert out2["streak"] == 2 and out2["status"] == "active"
    _due_within(out2, expect_days=2)

    out3 = await grade_card(card_id, GradeRequest(grade="understood"))
    assert out3["streak"] == 3
    assert out3["status"] == "archived"
    assert out3["just_archived"] is True
    _due_within(out3, expect_days=4)

    # 归档落库确认 + 归档后再评分 409（行为不变）
    async with session_scope() as s:
        row = (await s.execute(
            select(MemoryCard).where(MemoryCard.card_id == card_id)
        )).scalar_one()
        assert row.status == "archived"

    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        await grade_card(card_id, GradeRequest(grade="forgot"))
    assert exc.value.status_code == 409
