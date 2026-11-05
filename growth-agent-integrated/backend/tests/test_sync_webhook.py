"""sync webhook 回归：三种 payload 形状 + 失败安全（零网络，httpx 打桩）。

回归点：
- generic/feishu/dingtalk payload 形状；未知 format 回退 generic
- post_webhook 成功 True / HTTP 错误 False / 网络异常 False，均不抛
- 空 URL 直接 False（未配置 webhook 是常态，不是错误）
"""
from __future__ import annotations

import app.sync.webhook as webhook_mod
from app.sync.webhook import build_payload, post_webhook

_DIGEST = {"date": "2026-11-05", "sessions_today": 2}


def test_payload_generic():
    p = build_payload("generic", "日报文本", _DIGEST, "2026-11-05T21:00:00")
    assert p["text"] == "日报文本"
    assert p["digest"] == _DIGEST
    assert p["pushed_at"] == "2026-11-05T21:00:00"


def test_payload_feishu():
    p = build_payload("feishu", "日报文本", _DIGEST, "x")
    assert p == {"msg_type": "text", "content": {"text": "日报文本"}}


def test_payload_dingtalk():
    p = build_payload("dingtalk", "日报文本", _DIGEST, "x")
    assert p == {"msgtype": "text", "text": {"content": "日报文本"}}


def test_payload_unknown_falls_back_generic():
    p = build_payload("wecom", "日报文本", _DIGEST, "x")
    assert p["text"] == "日报文本" and "digest" in p


class _FakeResp:
    def __init__(self, ok=True):
        self.ok = ok

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError("http 500")


class _FakeClient:
    """捕获 POST 的 httpx.AsyncClient 桩（打在模块引用的 httpx 属性上）。"""

    last_payload = None
    fail_post = False
    fail_status = False

    def __init__(self, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, json=None):
        if _FakeClient.fail_post:
            raise ConnectionError("network down")
        _FakeClient.last_payload = json
        return _FakeResp(ok=not _FakeClient.fail_status)


async def test_post_webhook_success(monkeypatch):
    monkeypatch.setattr(webhook_mod.httpx, "AsyncClient", _FakeClient)
    ok = await post_webhook(
        "https://hook.example/abc", "日报", _DIGEST, fmt="feishu", pushed_at="x")
    assert ok is True
    assert _FakeClient.last_payload == {"msg_type": "text", "content": {"text": "日报"}}


async def test_post_webhook_network_error(monkeypatch):
    _FakeClient.fail_post = True
    _FakeClient.fail_status = False
    monkeypatch.setattr(webhook_mod.httpx, "AsyncClient", _FakeClient)
    ok = await post_webhook("https://hook.example/abc", "日报", _DIGEST)
    assert ok is False  # 尽力而为旁路：失败不抛


async def test_post_webhook_http_status_error(monkeypatch):
    _FakeClient.fail_post = False
    _FakeClient.fail_status = True
    monkeypatch.setattr(webhook_mod.httpx, "AsyncClient", _FakeClient)
    ok = await post_webhook("https://hook.example/abc", "日报", _DIGEST)
    assert ok is False


async def test_post_webhook_empty_url_skips(monkeypatch):
    """未配置 webhook：不建 client 直接 False。"""
    called = []

    def _boom(**kw):
        called.append(kw)
        raise AssertionError("should not create client")

    monkeypatch.setattr(webhook_mod.httpx, "AsyncClient", _boom)
    ok = await post_webhook("", "日报", _DIGEST)
    assert ok is False and called == []
