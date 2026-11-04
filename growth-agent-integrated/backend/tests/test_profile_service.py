"""学习画像服务测试（全 hermetic：mem_db sqlite 隔离库 + 罐头 _chat_text）。

覆盖三件事：
- prompt 注入概念名而非裸 UUID（含库中不存在的概念 id 被跳过）
- LLM 输出逐条回查：真实概念保留（别名归一 canonical_name），编造名丢弃不抛错
- LLM 失败/坏 JSON 时规则兜底与历史 parse 语义不回归
"""
from __future__ import annotations

import json
import logging

import pytest
from sqlalchemy import select

from app.db import session_scope
from app.memory import service
from app.models.tables import AppUser, ConceptNode, QASession, QAStep, UserProfile

FAKE_UUID = "9f0c2e5a-1111-4222-8333-444455556666"  # 格式合法但库里不存在


# —— 夹具辅助 ——

async def _seed_session(mem_db, user_id: str = "prof-u1") -> tuple[str, str, str]:
    """建 1 用户 + 1 会话 + 2 概念 + 2 步 QA（第二步引用一个不存在的概念 id）。

    返回 (user_id, c1_id, c2_id)。c1 出现 1 次、c2 出现 2 次，
    供规则兜底的 mastered/weak 频次断言复用。
    """
    async with session_scope() as s:
        s.add(AppUser(user_id=user_id))
        sess = QASession(user_id=user_id, domain_tag="profile-test")
        s.add(sess)
        await s.flush()
        c1 = ConceptNode(canonical_name="检索增强生成", aliases=["RAG"])
        c2 = ConceptNode(canonical_name="向量数据库", aliases=[])
        s.add_all([c1, c2])
        await s.flush()
        s.add(QAStep(
            session_id=sess.session_id, question="RAG 是什么?",
            answer="检索增强生成，先检索后生成。", depth=1,
            extracted_concept_ids=[c1.concept_id, c2.concept_id],
        ))
        s.add(QAStep(
            session_id=sess.session_id, question="怎么选向量库?",
            answer="看过滤能力与扩展性。", depth=1,
            extracted_concept_ids=[c2.concept_id, FAKE_UUID],
        ))
        await s.flush()
        return user_id, str(c1.concept_id), str(c2.concept_id)


class _FakeChatText:
    """罐头 _chat_text 替身：记录 prompt，返回预置画像文本，可引爆。"""

    def __init__(self):
        self.prompts: list[str] = []
        self.reply = json.dumps({
            "mastered": [], "weak": [], "interests": [],
            "recommendation": "罐头建议", "summary": "罐头总结",
        }, ensure_ascii=False)
        self.bomb = False

    async def __call__(self, backend, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.bomb:
            raise RuntimeError("fake llm bomb")
        return self.reply


@pytest.fixture
def profile_llm(monkeypatch):
    """OpenAI 兼容后端 + 罐头 _chat_text：走 isinstance 分支，不发真实 HTTP。

    default_backend 按 conftest fake_llm 同款 monkeypatch（_llm_summarize
    惰性 import，调用时才解析模块属性）。
    """
    import app.inference.backend as infb
    import app.memory.service as svc

    backend = infb.OpenAICompatibleBackend(
        base_url="http://fake.local", api_key="fake", model="fake-model")
    fake = _FakeChatText()
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    monkeypatch.setattr(svc, "_chat_text", fake)
    return fake


async def _stored_profile(user_id: str) -> dict:
    async with session_scope() as s:
        row = (
            await s.execute(select(UserProfile).where(UserProfile.user_id == user_id))
        ).scalar_one()
        return row.profile


# —— prompt 概念名解析 ——

async def test_prompt_carries_concept_names_not_uuids(mem_db, profile_llm):
    user_id, c1, c2 = await _seed_session(mem_db)
    out = await service.refresh_profile(user_id)

    assert out["status"] == "refreshed"
    assert len(profile_llm.prompts) == 1
    prompt = profile_llm.prompts[0]
    assert "检索增强生成" in prompt, "真概念以概念名进 prompt"
    assert "向量数据库" in prompt
    assert c1 not in prompt and c2 not in prompt, "裸 UUID 不得出现在 prompt"
    assert FAKE_UUID not in prompt, "不存在的概念 id 解析不到即跳过"
    assert out["concept_count"] == 2, "去重计数基于解析后的概念"
    # 二次刷新（无新 QA）短路不重烧 LLM：对外行为不回归
    again = await service.refresh_profile(user_id)
    assert again["status"] == "fresh"
    assert len(profile_llm.prompts) == 1


# —— LLM 输出逐条回查 ——

async def test_llm_output_keeps_only_real_concepts(mem_db, profile_llm, caplog):
    user_id, _c1, _c2 = await _seed_session(mem_db)
    profile_llm.reply = json.dumps({
        "mastered": ["检索增强生成", "凭空捏造的概念"],
        "weak": ["向量数据库"],
        "interests": ["RAG", "编造方向"],  # RAG 是 c1 的别名
        "recommendation": "下一步学混合检索",
        "summary": "在学检索方向。",
    }, ensure_ascii=False)
    with caplog.at_level(logging.WARNING, logger="app.memory.service"):
        out = await service.refresh_profile(user_id)

    assert out["status"] == "refreshed", "编造概念名只丢条目，不整包失败不抛错"
    prof = await _stored_profile(user_id)
    assert prof["mastered"] == ["检索增强生成"], "真实概念保留，统一 canonical_name"
    assert prof["weak"] == ["向量数据库"]
    assert prof["interests"] == ["检索增强生成"], "别名 RAG 回查归一为 canonical_name"
    assert prof["recommendation"] == "下一步学混合检索", "自由文本原样保留"
    assert prof["summary"] == "在学检索方向。"
    assert any("凭空捏造的概念" in r.getMessage() for r in caplog.records), \
        "编造项丢弃要有日志"


async def test_llm_bomb_falls_back_to_rule_profile(mem_db, profile_llm):
    user_id, c1, c2 = await _seed_session(mem_db)
    profile_llm.bomb = True
    out = await service.refresh_profile(user_id)

    assert out["status"] == "refreshed", "LLM 失败不抛错，走规则兜底"
    prof = await _stored_profile(user_id)
    assert prof["mastered"] == ["向量数据库"], "出现2次的概念进 mastered，且为概念名"
    assert prof["weak"] == ["检索增强生成"], "出现1次的概念进 weak"
    assert all(c1 not in x and c2 not in x
               for x in prof["mastered"] + prof["weak"]), "兜底不再输出裸 UUID"
    assert "LLM总结不可用" in prof["summary"]


async def test_llm_bad_json_keeps_empty_arrays_no_raise(mem_db, profile_llm):
    user_id, _c1, _c2 = await _seed_session(mem_db)
    profile_llm.reply = "模型抽风了，这不是JSON"
    out = await service.refresh_profile(user_id)

    assert out["status"] == "refreshed"
    prof = await _stored_profile(user_id)
    assert prof["mastered"] == [] and prof["weak"] == [] and prof["interests"] == []
    assert "这不是JSON" in prof["summary"], "无花括号文本沿用历史 parse 兜底语义"


async def test_no_qa_user_returns_no_data_without_llm(mem_db, profile_llm):
    out = await service.refresh_profile("nobody")
    assert out == {"user_id": "nobody", "status": "no_data", "qa_count": 0}
    assert profile_llm.prompts == [], "无数据不调 LLM"
