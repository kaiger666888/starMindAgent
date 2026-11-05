"""推送编排与每日定时 worker。

run_push() 是唯一入口：建全量快照 → 滚动落盘 → 写 last_push.json 状态 →
（配置了 PUSH_WEBHOOK_URL 时）POST 学习日报。PushWorker 在 main.py lifespan
启动，每日 settings.push_time 触发一次；POST /sync/push 手动触发走同一入口
（force=True，不受 PUSH_ENABLED 限制）。
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

from app.config import settings
from app.sync.digest import build_digest, render_digest_text
from app.sync.snapshot import build_snapshot, write_snapshot
from app.sync.webhook import post_webhook

log = logging.getLogger(__name__)

_LAST_PUSH_FILE = "last_push.json"
_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def _parse_hhmm(hhmm: str) -> tuple[int, int]:
    """HH:MM 解析；非法配置回退 21:00（配置错误不能让推送静默失联）。"""
    m = _HHMM_RE.match(hhmm or "")
    if not m:
        log.warning("PUSH_TIME %r 非法（应为 HH:MM），回退 21:00", hhmm)
        return 21, 0
    return int(m.group(1)), int(m.group(2))


def _seconds_until_next(hhmm: str) -> float:
    """距下一次推送时刻的秒数；下限 60s 防止推完恰好卡点导致连发。"""
    h, m = _parse_hhmm(hhmm)
    now = datetime.now().astimezone()
    target = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return max((target - now).total_seconds(), 60.0)


async def run_push(force: bool = False) -> dict:
    """执行一次推送。worker 周期调用遵循 PUSH_ENABLED；手动 force=True 不受限。"""
    if not settings.push_enabled and not force:
        return {"pushed": False, "reason": "push disabled (PUSH_ENABLED=0)"}
    snapshot = await build_snapshot(include_chunks=settings.push_snapshot_chunks)
    path = write_snapshot(
        snapshot, settings.push_snapshot_dir, settings.push_snapshot_keep)
    digest = await build_digest()
    webhook_sent = False
    if settings.push_webhook_url:
        webhook_sent = await post_webhook(
            settings.push_webhook_url, render_digest_text(digest), digest,
            fmt=settings.push_webhook_format, pushed_at=snapshot["pushed_at"])
    result = {
        "pushed": True,
        "pushed_at": snapshot["pushed_at"],
        "snapshot_file": path.name,
        "snapshot_bytes": path.stat().st_size,
        "counts": snapshot["counts"],
        "digest": digest,
        "webhook_sent": webhook_sent,
        "webhook_configured": bool(settings.push_webhook_url),
    }
    _save_last_push(result)
    log.info("push done: %s (%d bytes), webhook=%s",
             path.name, result["snapshot_bytes"], webhook_sent)
    return result


# ---------------------------------------------------------------------------
# 推送状态（last_push.json 持久化在快照目录，重启不丢；/sync/status 读侧）
# ---------------------------------------------------------------------------
def _save_last_push(result: dict) -> None:
    try:
        d = Path(settings.push_snapshot_dir)
        d.mkdir(parents=True, exist_ok=True)
        (d / _LAST_PUSH_FILE).write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as e:
        log.warning("last_push.json write failed: %s", e)


def load_last_push() -> dict | None:
    try:
        p = Path(settings.push_snapshot_dir) / _LAST_PUSH_FILE
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def list_snapshots() -> list[dict]:
    """现有快照文件清单（新 → 旧）。"""
    d = Path(settings.push_snapshot_dir)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("snapshot-*.json"), reverse=True):
        try:
            st = p.stat()
            out.append({
                "file": p.name,
                "size_bytes": st.st_size,
                "modified": datetime.fromtimestamp(
                    st.st_mtime).astimezone().isoformat(),
            })
        except OSError:
            continue
    return out


# ---------------------------------------------------------------------------
# 每日定时 worker（main.py lifespan 启动；范式同 memory/cards.CardGenerationWorker）
# ---------------------------------------------------------------------------
class PushWorker:
    """每日 PUSH_TIME 触发一次 run_push() 的进程内 worker。"""

    def __init__(self):
        self._task = None
        self._stop = None

    def start(self):
        import asyncio
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._run())

    async def stop(self):
        if self._stop:
            self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except Exception:
                pass
            self._task = None

    async def _run(self):
        import asyncio
        # 启动先歇 30s：让主链路（DB/LLM）先就绪，推送是旁路不抢跑
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            return
        while not (self._stop and self._stop.is_set()):
            wait_s = _seconds_until_next(settings.push_time)
            try:
                # 睡到点或停机：Event.wait 命中即退出，超时即到点
                await asyncio.wait_for(self._stop.wait(), timeout=wait_s)
                return
            except asyncio.TimeoutError:
                pass
            try:
                await run_push()
            except asyncio.CancelledError:
                return
            except Exception as e:
                log.warning("push worker cycle failed: %s", e)


push_worker = PushWorker()
