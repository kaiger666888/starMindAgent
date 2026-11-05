"""日报 webhook 推送：把学习日报 POST 到外部 IM 机器人。

三种 payload 适配：
- generic   {"text","digest","pushed_at"} —— 通用 JSON，可接 n8n/自建服务
- feishu    {"msg_type":"text","content":{"text":...}} —— 飞书自定义机器人
- dingtalk  {"msgtype":"text","text":{"content":...}} —— 钉钉机器人

单次尝试，失败只告警不重试 —— 推送是尽力而为的旁路，绝不阻塞学习主链路。
"""
from __future__ import annotations

import logging

import httpx

log = logging.getLogger(__name__)

_TIMEOUT_S = 10.0
_VALID_FORMATS = ("generic", "feishu", "dingtalk")


def build_payload(fmt: str, text: str, digest: dict, pushed_at: str) -> dict:
    """按目标平台包装 payload；未知 format 回退 generic。"""
    if fmt == "feishu":
        return {"msg_type": "text", "content": {"text": text}}
    if fmt == "dingtalk":
        return {"msgtype": "text", "text": {"content": text}}
    if fmt != "generic":
        log.warning("未知 PUSH_WEBHOOK_FORMAT %r，回退 generic", fmt)
    return {"text": text, "digest": digest, "pushed_at": pushed_at}


async def post_webhook(
    url: str, text: str, digest: dict, fmt: str = "generic", pushed_at: str = "",
) -> bool:
    """POST 日报到 webhook；成功 True，任何失败告警后返回 False。"""
    if not url:
        return False
    payload = build_payload(fmt, text, digest, pushed_at)
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
        return True
    except Exception as e:
        log.warning("webhook push failed (%s): %s", fmt, e)
        return False
