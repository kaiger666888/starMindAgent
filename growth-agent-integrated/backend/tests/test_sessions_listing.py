"""list_sessions 会话档案列表回归：根层问题作标题 + 无根层脏数据兜底。

7e114a7 修过「last_q 未定义 NameError」（会话无根层步骤时必炸），该兜底
分支此前零测试覆盖。这里钉死两件事：
- 标题语义：根层 question 优先于 created_at 更新的子层 question（子层经
  drilldown 会拼材料上下文、随下钻漂移，不配做标题）；
- 兜底语义：会话没有任何 parent_qa_id IS NULL 的步骤时，回退取该会话
  created_at 最新的 question，且不抛错。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from app.db import session_scope
from app.memory.service import list_sessions
from app.models.tables import QAStep, QASession


async def _seed_session(steps: list[dict], user_id: str) -> str:
    """建一个会话与若干步骤，返回 session_id。

    steps 元素：{question, qa_id(可选，显式指定以便跨步骤连父子),
    parent(可选 qa_id), minute(created_at 相对偏移，保证排序确定性)}。
    """
    sid = str(uuid.uuid4())
    base = datetime.now(timezone.utc)
    async with session_scope() as s:
        s.add(QASession(session_id=sid, user_id=user_id))
        for st in steps:
            s.add(QAStep(
                qa_id=st.get("qa_id") or str(uuid.uuid4()),
                session_id=sid,
                question=st["question"],
                parent_qa_id=st.get("parent"),
                created_at=base + timedelta(minutes=st.get("minute", 0)),
            ))
    return sid


async def test_root_question_wins_over_newer_child(mem_db):
    """根层问题作标题：即使子层 created_at 更新，标题也取根层。"""
    root_qa = str(uuid.uuid4())
    uid = f"u_sess_{uuid.uuid4().hex[:8]}"
    sid = await _seed_session([
        {"qa_id": root_qa, "question": "根层：什么是消息队列？", "minute": 0},
        {"question": "子层：Kafka 分区与消费者组（上下文漂移版）", "parent": root_qa, "minute": 30},
    ], user_id=uid)
    out = await list_sessions(uid)
    mine = next(x for x in out if x["session_id"] == sid)
    assert mine["last_question"] == "根层：什么是消息队列？"


async def test_rootless_session_falls_back_to_latest_question(mem_db):
    """无根层脏数据（步骤的 parent 挂在别的会话根上）→ 兜底取最新 question，不炸。

    借另一会话的根步骤充当 parent，构出「本会话无任何根层」的脏数据；
    同一次 list_sessions 调用里混合有根/无根会话，把兜底分支与正常分支一起走通。
    回归 7e114a7：修复前 last_q 从未构建，此场景 NameError。
    """
    uid = f"u_sess_{uuid.uuid4().hex[:8]}"
    other_root = str(uuid.uuid4())
    foreign_sid = await _seed_session(
        [{"qa_id": other_root, "question": "别人的根", "minute": 0}], user_id=uid)
    sid = await _seed_session([
        {"question": "较早的子层问题", "parent": other_root, "minute": 0},
        {"question": "最新的子层问题", "parent": other_root, "minute": 10},
    ], user_id=uid)
    out = await list_sessions(uid)
    mine = next(x for x in out if x["session_id"] == sid)
    assert mine["last_question"] == "最新的子层问题"
    foreign = next(x for x in out if x["session_id"] == foreign_sid)
    assert foreign["last_question"] == "别人的根"
