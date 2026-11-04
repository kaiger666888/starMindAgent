"""llm_gateway 测试：预算账本决策表 / sentinel 剔除 / 容错调用 / 并发门（Task 1，全 hermetic）。

monkeypatch 点：app.inference.backend.default_backend（call_llm 函数内惰性 import，
模块属性替换可见）。零网络零成本。
"""
from __future__ import annotations

import asyncio
import json

import pytest

from app.ingest import llm_gateway as gw
from app.ingest.llm_gateway import BudgetLedger, call_llm, parse_json_array, strip_sentinels


# —— BudgetLedger 决策表 ——

def test_ledger_remaining_and_consume():
    led = BudgetLedger(total=3)
    assert led.remaining() == 3
    assert led.used == 0
    assert led.try_consume(1) is True
    assert led.try_consume(2) is True
    assert led.used == 3
    assert led.remaining() == 0
    # 超帽：不扣账返回 False
    assert led.try_consume(1) is False
    assert led.used == 3  # 账不变
    assert led.try_consume(2) is False


def test_ledger_allowance_reserves():
    led = BudgetLedger(total=10)
    led.try_consume(4)
    assert led.remaining() == 6
    assert led.allowance(3) == 3      # remaining - reserve
    assert led.allowance(0) == 6
    assert led.allowance(99) == 0     # reserve 大于 remaining → 0（负数钳到 0）


def test_ledger_total_zero_allowance_zero():
    led = BudgetLedger(total=0)
    assert led.remaining() == 0
    assert led.try_consume(1) is False
    assert led.allowance(0) == 0
    assert led.allowance(1) == 0


def test_ledger_from_settings_uses_budget():
    from app.config import settings
    led = BudgetLedger.from_settings()
    assert led.total == settings.ingest_max_llm_calls
    assert led.used == 0


# —— strip_sentinels ——

def test_strip_sentinels_replaces_marker():
    from app.config import settings
    s = settings.concept_sentinel  # ≡≡CONCEPT_BLOCK≡≡
    text = f"正常段落\n{s}\n后续内容"
    out = strip_sentinels(text)
    assert s not in out
    assert "[SENTINEL-REMOVED]" in out
    assert "正常段落" in out and "后续内容" in out


def test_strip_sentinels_replaces_fake_fence_sentinel():
    text = "```python\nx = 1\n≡≡FAKE_BLOCK≡≡\n```"
    out = strip_sentinels(text)
    assert "≡≡FAKE_BLOCK≡≡" not in out
    assert "[SENTINEL-REMOVED]" in out


def test_strip_sentinels_normal_text_untouched():
    text = "def f():\n    return 42\n# 无任何标记"
    assert strip_sentinels(text) == text
    assert strip_sentinels("") == ""


# —— call_llm（monkeypatch 假后端） ——

class _OkBackend:
    endpoint = "fake"
    model = "fake"

    def __init__(self):
        self.calls = 0

    async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
        self.calls += 1
        return f"正文({user[:10]})"


class _BombBackend:
    endpoint = "fake"
    model = "fake"

    def __init__(self):
        self.calls = 0

    async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
        self.calls += 1
        raise AssertionError("bomb: llm exploded")


class _NoCompleteTextBackend:
    """StubLLMBackend 形状：无 complete_text 属性。"""
    endpoint = "fake"
    model = "fake"


async def test_call_llm_success_accounts_one(monkeypatch):
    import app.inference.backend as infb
    be = _OkBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: be)
    led = BudgetLedger(total=5)
    out = await call_llm(led, "系统提示", "用户输入")
    assert out == "正文(用户输入)"
    assert be.calls == 1
    assert led.used == 1


async def test_call_llm_data_fence_appended(monkeypatch):
    import app.inference.backend as infb

    seen = {}

    class _Cap(_OkBackend):
        async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
            seen["system"] = system
            return "ok"

    monkeypatch.setattr(infb, "default_backend", lambda: _Cap())
    await call_llm(BudgetLedger(total=1), "任务", "数据")
    assert "数据围栏" in seen["system"]


async def test_call_llm_bomb_returns_none_not_raised(monkeypatch):
    import app.inference.backend as infb
    be = _BombBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: be)
    led = BudgetLedger(total=5)
    out = await call_llm(led, "s", "u")
    assert out is None
    assert be.calls == 1          # 后端被真实尝试
    assert led.used == 1          # 尝试扣账（保守口径）


async def test_call_llm_no_complete_text_attr(monkeypatch):
    import app.inference.backend as infb
    be = _NoCompleteTextBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: be)
    led = BudgetLedger(total=5)
    assert await call_llm(led, "s", "u") is None
    assert led.used == 0          # 未发起真实调用不扣账


async def test_call_llm_over_cap_backend_not_called(monkeypatch):
    import app.inference.backend as infb
    be = _OkBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: be)
    led = BudgetLedger(total=1)
    led.try_consume(1)            # 预算先耗尽
    out = await call_llm(led, "s", "u")
    assert out is None
    assert be.calls == 0          # 超帽：后端 spy 计数 0
    assert led.used == 1


async def test_call_llm_semaphore_caps_concurrency(monkeypatch):
    import app.inference.backend as infb

    state = {"cur": 0, "peak": 0}

    class _Slow(_OkBackend):
        async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
            state["cur"] += 1
            state["peak"] = max(state["peak"], state["cur"])
            await asyncio.sleep(0.03)
            state["cur"] -= 1
            return "ok"

    monkeypatch.setattr(infb, "default_backend", lambda: _Slow())
    sem = asyncio.Semaphore(2)
    led = BudgetLedger(total=6)
    results = await asyncio.gather(*[
        call_llm(led, "s", f"u{i}", sem=sem) for i in range(6)
    ])
    assert all(r == "ok" for r in results)
    assert state["peak"] <= 2     # 并发峰值 ≤ 2（PITFALLS R16.1）
    assert led.used == 6


async def test_call_llm_timeout_default_from_settings(monkeypatch):
    import app.inference.backend as infb
    from app.config import settings

    seen = {}

    class _Cap(_OkBackend):
        async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
            seen["timeout"] = timeout
            return "ok"

    monkeypatch.setattr(infb, "default_backend", lambda: _Cap())
    await call_llm(BudgetLedger(total=1), "s", "u")
    assert seen["timeout"] == settings.ingest_summary_timeout_s


# —— parse_json_array / parse_json_object ——

def test_parse_json_array_delegates_lenient():
    raw = '```json\n[{"name": "概念A", "aliases": ["a"]}, {"name": "概念B"}]\n```'
    items = parse_json_array(raw)
    assert items is not None and len(items) == 2
    assert items[0]["name"] == "概念A"


def test_parse_json_array_bad_input_none():
    assert parse_json_array("完全不是 JSON") is None
    assert parse_json_array("") is None
    assert parse_json_array('{"name": "对象不是数组"}') is None


def test_parse_json_object_roundtrip():
    raw = '前缀{"summary": "模块职责", "mechanisms": [{"name": "m", "files": ["a.py"]}]}后缀'
    obj = gw.parse_json_object(raw)
    assert obj == {"summary": "模块职责", "mechanisms": [{"name": "m", "files": ["a.py"]}]}


def test_parse_json_object_fenced_and_bad():
    assert gw.parse_json_object('```json\n{"summary": "s"}\n```') == {"summary": "s"}
    assert gw.parse_json_object("垃圾") is None
    assert gw.parse_json_object("") is None
    assert gw.parse_json_object('[{"name": "数组不是对象"}]') is None
