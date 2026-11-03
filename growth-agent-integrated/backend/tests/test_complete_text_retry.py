"""complete_text 网关加固测试：raise_for_status + 429/5xx 指数退避 + 显式 temperature。

全部 mock（FakeAsyncClient），零网络、零 LLM 调用。
"""
import asyncio
import inspect
import json

import httpx
import pytest

from app.inference.backend import (
    AnthropicBackend,
    OpenAICompatibleBackend,
    _gateway_retryable,
)


class FakeResponse:
    """模拟 httpx.Response：status_code / json() / raise_for_status() / text / headers。"""

    def __init__(self, status_code, payload=None, text=None, headers=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {
            "choices": [{"message": {"content": "ok"}}],
        }
        self.text = text if text is not None else json.dumps(self._payload)
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            resp = httpx.Response(self.status_code, request=httpx.Request("POST", "http://test"))
            raise httpx.HTTPStatusError(
                f"HTTP {self.status_code}", request=resp.request, response=resp)


class FakeAsyncClient:
    """按脚本逐次返回 FakeResponse（或直接抛异常）；记录每次 post 的参数。"""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    async def post(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def payload(self):
        return self.calls[0]["json"]


def _backend(script) -> tuple[OpenAICompatibleBackend, FakeAsyncClient]:
    b = OpenAICompatibleBackend(base_url="http://test", api_key="k", model="m")
    fake = FakeAsyncClient(script)
    b._http = fake  # 替换共享 client，零真实网络
    return b, fake


def test_gateway_retryable_helper():
    """共享判定：429/5xx/OOM-1210 可重试，401/404 不可重试。"""
    assert _gateway_retryable(429, "rate limited") is True
    assert _gateway_retryable(500, "<html>error</html>") is True
    assert _gateway_retryable(503, "unavailable") is True
    assert _gateway_retryable(400, "Out of Memory - Error code: 1210") is True
    assert _gateway_retryable(401, "unauthorized") is False
    assert _gateway_retryable(404, "not found") is False


async def test_retries_on_500_then_succeeds(monkeypatch):
    """脚本 [500, 500, 200] -> 返回正文，post 调用 3 次。"""
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    b, fake = _backend([
        FakeResponse(500, text="<html>Internal Server Error</html>"),
        FakeResponse(500, text="<html>Internal Server Error</html>"),
        FakeResponse(200),
    ])
    out = await b.complete_text("sys", "user", timeout=5.0)
    assert out == "ok"
    assert len(fake.calls) == 3


async def test_retries_on_429_with_backoff(monkeypatch):
    """脚本 [429, 200] -> 成功；无 Retry-After 头时退避序列 [2]（2s 指数起步）。"""
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    b, fake = _backend([
        FakeResponse(429, text="rate limited"),
        FakeResponse(200),
    ])
    out = await b.complete_text("sys", "user", timeout=5.0)
    assert out == "ok"
    assert sleeps == [2]
    assert len(fake.calls) == 2


async def test_retries_on_429_respects_retry_after(monkeypatch):
    """429 带 Retry-After 头时用其值（min(header, 10)）。"""
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    b, fake = _backend([
        FakeResponse(429, text="rate limited", headers={"Retry-After": "7"}),
        FakeResponse(200),
    ])
    await b.complete_text("sys", "user", timeout=5.0)
    assert sleeps == [7.0]


async def test_exhausted_retries_raise(monkeypatch):
    """脚本 [500, 500, 500] -> 重试耗尽抛 RuntimeError（文案含「重试」），post 3 次。"""
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    b, fake = _backend([
        FakeResponse(500, text="boom"),
        FakeResponse(500, text="boom"),
        FakeResponse(500, text="boom"),
    ])
    with pytest.raises(RuntimeError, match="重试"):
        await b.complete_text("sys", "user", timeout=5.0)
    assert len(fake.calls) == 3
    assert sleeps == [2, 4]  # 3 次尝试间退避 2 次


async def test_non_retryable_raises_immediately():
    """脚本 [401] -> 抛 httpx.HTTPStatusError（raise_for_status 语义），post 仅 1 次。"""
    b, fake = _backend([FakeResponse(401, text="unauthorized")])
    with pytest.raises(httpx.HTTPStatusError):
        await b.complete_text("sys", "user", timeout=5.0)
    assert len(fake.calls) == 1


async def test_temperature_and_max_tokens_in_payload():
    """payload 含显式 temperature=0.2；传 max_tokens 时并入 payload。"""
    b, fake = _backend([FakeResponse(200)])
    await b.complete_text("sys", "user", timeout=5.0, max_tokens=123)
    payload = fake.payload()
    assert payload["temperature"] == 0.2
    assert payload["max_tokens"] == 123


async def test_temperature_none_restores_gateway_default():
    """调用方显式传 temperature=None -> payload 不含 temperature（恢复网关默认）。"""
    b, fake = _backend([FakeResponse(200)])
    await b.complete_text("sys", "user", timeout=5.0, temperature=None)
    assert "temperature" not in fake.payload()


def test_signature_backward_compatible():
    """前三个位置参为 system/user/timeout（既有调用零改动保证）。"""
    sig = inspect.signature(OpenAICompatibleBackend.complete_text)
    assert list(sig.parameters)[:4] == ["self", "system", "user", "timeout"]
    sig_a = inspect.signature(AnthropicBackend.complete_text)
    assert list(sig_a.parameters)[:4] == ["self", "system", "user", "timeout"]


async def test_anthropic_complete_text_retries_symmetric(monkeypatch):
    """AnthropicBackend 对称：500 重试后成功、payload 带 temperature/max_tokens、退避 2s。"""
    sleeps = []

    async def fake_sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    b = AnthropicBackend(base_url="http://anttest", api_key="k", model="m")
    fake = FakeAsyncClient([
        FakeResponse(500, text="gateway overloaded"),
        FakeResponse(200, payload={"content": [{"type": "text", "text": "ok"}]}),
    ])

    class Ctx:
        async def __aenter__(self):
            return fake

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: Ctx())
    out = await b.complete_text("sys", "user", timeout=5.0, max_tokens=100)
    assert out == "ok"
    assert len(fake.calls) == 2
    assert fake.calls[0]["json"]["temperature"] == 0.2
    assert fake.calls[0]["json"]["max_tokens"] == 100
    assert sleeps == [2]
