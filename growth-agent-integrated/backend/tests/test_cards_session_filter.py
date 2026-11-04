"""复习范围过滤测试：due / progress / all 三读端点按问答档案（session_id）筛选。

复习页「复习范围」切换（全部卡片 / 单个问答档案）的后端语义：
- session_id 给定 → 只返回该档案的卡（due 只排该档案到期的，progress 只统计该档案）
- session_id 缺省 → 全部卡片（含无档案卡：路线卡 / 历史会话已删的卡）
- _card_out 出库带 session_id（前端卡片库标注档案归属）

直呼端点函数 + conftest mem_db sqlite 夹具，种子直接插 MemoryCard
（session_id 无 FK，与 concept_edge 同约定，不需要真建 QA 会话）。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app.api import routes_cards
from app.db import session_scope
from app.models.tables import AppUser, MemoryCard


async def _seed_user_and_cards() -> tuple[str, str, str]:
    """建 1 用户 + 3 张到期卡：A 档案 2 张、B 档案 1 张、无档案 1 张。

    返回 (user_id, session_a, session_b)。
    """
    user_id = f"u_scope_{uuid.uuid4().hex[:8]}"
    session_a = str(uuid.uuid4())
    session_b = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    async with session_scope() as s:
        s.add(AppUser(user_id=user_id))
        for i, (sid, q) in enumerate([
                (session_a, "档案A 卡1"), (session_a, "档案A 卡2"),
                (session_b, "档案B 卡1"), (None, "无档案卡")]):
            s.add(MemoryCard(
                user_id=user_id,
                concept_name=f"概念{i}",
                question=q,
                answer="范围过滤",
                status="active",
                streak=0,
                due_at=now,
                session_id=sid,
            ))
    return user_id, session_a, session_b


async def test_due_filtered_by_session(mem_db):
    """due 带 session_id → 只排该档案的到期卡；缺省 → 全部（含无档案卡）。"""
    user_id, session_a, session_b = await _seed_user_and_cards()

    all_due = await routes_cards.due_cards(user_id, 50)
    assert len(all_due) == 4

    due_a = await routes_cards.due_cards(user_id, 50, session_id=session_a)
    assert {c["question"] for c in due_a} == {"档案A 卡1", "档案A 卡2"}
    assert all(c["session_id"] == session_a for c in due_a)

    due_b = await routes_cards.due_cards(user_id, 50, session_id=session_b)
    assert {c["question"] for c in due_b} == {"档案B 卡1"}

    # 不存在的档案 → 空（不出别人的卡）
    assert await routes_cards.due_cards(user_id, 50, session_id=str(uuid.uuid4())) == []


async def test_all_and_progress_filtered_by_session(mem_db):
    """all / progress 同款过滤：档案内计数独立，无档案卡只进"全部"。"""
    user_id, session_a, session_b = await _seed_user_and_cards()

    all_cards = await routes_cards.all_cards(user_id, 200)
    assert len(all_cards) == 4
    # 出库带 session_id（无档案卡还原为 null）
    by_q = {c["question"]: c for c in all_cards}
    assert by_q["无档案卡"]["session_id"] is None
    assert by_q["档案A 卡1"]["session_id"] == session_a

    cards_a = await routes_cards.all_cards(user_id, 200, session_id=session_a)
    assert {c["question"] for c in cards_a} == {"档案A 卡1", "档案A 卡2"}

    # progress：全局 vs 档案内
    p_all = await routes_cards.review_progress(user_id)
    assert p_all["active"] == 4 and p_all["due_now"] == 4
    p_a = await routes_cards.review_progress(user_id, session_id=session_a)
    assert p_a["active"] == 2 and p_a["due_now"] == 2
    p_b = await routes_cards.review_progress(user_id, session_id=session_b)
    assert p_b["active"] == 1 and p_b["due_now"] == 1


async def test_session_filter_excludes_archived_and_future_due(mem_db):
    """过滤语义与全局一致：归档卡 / 未到期卡不进 due；all 里归档可见。"""
    user_id = f"u_scope2_{uuid.uuid4().hex[:8]}"
    session_a = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    async with session_scope() as s:
        s.add(AppUser(user_id=user_id))
        s.add(MemoryCard(user_id=user_id, concept_name="已到期", question="到期卡",
                         answer="x", status="active", streak=0, due_at=now,
                         session_id=session_a))
        s.add(MemoryCard(user_id=user_id, concept_name="在途", question="未到期卡",
                         answer="x", status="active", streak=1,
                         due_at=now + timedelta(days=2),
                         session_id=session_a))
        s.add(MemoryCard(user_id=user_id, concept_name="归档", question="归档卡",
                         answer="x", status="archived", streak=3, due_at=now,
                         session_id=session_a))

    due_a = await routes_cards.due_cards(user_id, 50, session_id=session_a)
    assert {c["question"] for c in due_a} == {"到期卡"}

    all_a = await routes_cards.all_cards(user_id, 200, session_id=session_a)
    assert len(all_a) == 3

    p_a = await routes_cards.review_progress(user_id, session_id=session_a)
    assert p_a["total"] == 3 and p_a["archived"] == 1
    assert p_a["active"] == 2 and p_a["due_now"] == 1


async def test_http_layer_session_query_param(mem_db):
    """HTTP 层装配验证：?session_id= 查询参数真正进过滤（前端/MCP 依赖的线上契约）。

    直呼函数的测试绕过了 FastAPI 的查询参数解析，这里用 ASGITransport
    走一遍真实请求 → 挂 router 的最小 app（不拉 main 的 lifespan worker）。
    """
    from fastapi import FastAPI
    import httpx

    from app.api.routes_cards import router

    app = FastAPI()
    app.include_router(router)
    user_id, session_a, session_b = await _seed_user_and_cards()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get(f"/memory/cards/users/{user_id}/due",
                        params={"session_id": session_a})
        assert r.status_code == 200
        body = r.json()
        assert {x["question"] for x in body} == {"档案A 卡1", "档案A 卡2"}
        assert all(x["session_id"] == session_a for x in body)

        r2 = await c.get(f"/memory/cards/users/{user_id}/all",
                         params={"session_id": session_b})
        assert r2.status_code == 200
        assert {x["question"] for x in r2.json()} == {"档案B 卡1"}

        r3 = await c.get(f"/memory/cards/users/{user_id}/progress",
                         params={"session_id": session_a})
        assert r3.status_code == 200
        assert r3.json()["active"] == 2 and r3.json()["due_now"] == 2

        # 缺省 session_id = 全部卡片（不过滤）
        r4 = await c.get(f"/memory/cards/users/{user_id}/due")
        assert r4.status_code == 200 and len(r4.json()) == 4
