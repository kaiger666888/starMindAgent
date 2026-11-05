"""sync worker 回归：run_push 端到端编排 + 定时解析。

回归点：
- PUSH_ENABLED=0 时周期调用短路，手动 force=True 不受限
- run_push 全链路：快照落盘 + last_push.json 状态持久化（重启不丢）+
  未配置 webhook 时 webhook_sent=False
- HH:MM 解析与 _seconds_until_next 恒为正
"""
from __future__ import annotations

from dataclasses import replace

import app.sync.worker as worker_mod
from app.sync.worker import (
    _parse_hhmm, _seconds_until_next, list_snapshots, load_last_push, run_push,
)


def _patch_settings(monkeypatch, tmp_path, **over):
    """settings 是 frozen dataclass：按仓库惯例用 dataclasses.replace 换新实例。"""
    base = dict(
        push_enabled=True, push_time="21:00",
        push_snapshot_dir=str(tmp_path), push_snapshot_keep=3,
        push_snapshot_chunks=False, push_webhook_url="", push_webhook_format="generic",
    )
    base.update(over)
    monkeypatch.setattr(worker_mod, "settings", replace(worker_mod.settings, **base))


def test_parse_hhmm():
    assert _parse_hhmm("09:30") == (9, 30)
    assert _parse_hhmm("21:00") == (21, 0)
    assert _parse_hhmm("bad") == (21, 0)   # 非法回退 21:00
    assert _parse_hhmm("25:00") == (21, 0)
    assert _parse_hhmm("") == (21, 0)


def test_seconds_until_next_positive():
    assert _seconds_until_next("23:59") > 0
    assert _seconds_until_next("00:00") > 0
    # 下限 60s：推完恰好卡点不连发
    assert _seconds_until_next("bad") >= 60


async def test_run_push_disabled_short_circuit(mem_db, tmp_path, monkeypatch):
    """周期调用：开关关闭直接短路，不落任何文件。"""
    _patch_settings(monkeypatch, tmp_path, push_enabled=False)
    r = await run_push()
    assert r == {"pushed": False, "reason": "push disabled (PUSH_ENABLED=0)"}
    assert list(tmp_path.glob("snapshot-*.json")) == []


async def test_run_push_end_to_end(mem_db, tmp_path, monkeypatch):
    """手动 force：空库也能推 —— 快照文件 + last_push.json 状态都落盘。"""
    _patch_settings(monkeypatch, tmp_path, push_enabled=False, push_webhook_url="")
    r = await run_push(force=True)
    assert r["pushed"] is True
    assert r["webhook_sent"] is False
    assert r["webhook_configured"] is False
    assert r["counts"]["qa_sessions"] == 0
    assert (tmp_path / r["snapshot_file"]).exists()
    assert r["snapshot_bytes"] > 0

    # last_push.json 持久化，可经 load_last_push 回读（/sync/status 的数据源）
    assert load_last_push() == r
    snaps = list_snapshots()
    assert len(snaps) == 1 and snaps[0]["file"] == r["snapshot_file"]
    assert snaps[0]["size_bytes"] == r["snapshot_bytes"]


async def test_run_push_status_persist_survives_reload(mem_db, tmp_path, monkeypatch):
    """load_last_push 读的是盘上文件：换一批 settings 对象也能读到（模拟重启）。"""
    _patch_settings(monkeypatch, tmp_path)
    r = await run_push()
    assert r["pushed"] is True
    monkeypatch.setattr(worker_mod, "settings", replace(worker_mod.settings, push_snapshot_dir=str(tmp_path)))
    assert load_last_push()["pushed_at"] == r["pushed_at"]
