"""学习数据推送路由：手动触发 + 状态查看。

  POST /sync/push    立即执行一次推送（快照落盘 + webhook 日报；
                     手动触发不受 PUSH_ENABLED 限制）
  GET  /sync/status  推送配置、最近一次推送结果（last_push.json）、快照清单
"""
from __future__ import annotations

from fastapi import APIRouter

from app.config import settings
from app.sync.worker import list_snapshots, load_last_push, run_push

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("/push")
async def push_now():
    """手动立即推送一次（与每日 worker 共用 run_push 入口）。"""
    return await run_push(force=True)


@router.get("/status")
async def status():
    return {
        "enabled": settings.push_enabled,
        "push_time": settings.push_time,
        "webhook_configured": bool(settings.push_webhook_url),
        "webhook_format": settings.push_webhook_format,
        "last_push": load_last_push(),
        "snapshots": list_snapshots(),
    }
