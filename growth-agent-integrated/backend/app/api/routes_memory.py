"""学习记忆路由：历史会话 + 学习画像 + 推荐。

  GET    /memory/users/{user_id}/sessions           列出用户会话
  GET    /memory/sessions/{session_id}               会话详情(完整 QA 步骤树)
  GET    /memory/sessions/{session_id}/export       结构化导出(md 手账/json 备份)
  DELETE /memory/sessions/{session_id}               删除会话足迹(steps/edges 级联)
  GET    /memory/users/{user_id}/profile             读学习画像(stale 标志 + P6 route_mastery)
  POST   /memory/users/{user_id}/profile/refresh     触发 LLM 重新总结画像
"""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from typing import Optional

from app.memory import service
from app.memory.export import export_session
from app.schemas import SessionSummary, SessionDetail, ProfileResponse

log = logging.getLogger(__name__)

router = APIRouter(prefix="/memory", tags=["memory"])


class ProfileWithRouteResponse(ProfileResponse):
    """画像响应 + P6 工程路线掌握度（CLO-01 读侧合并，ORCH-6）。

    routes_memory 本地子类扩展 —— ProfileResponse 定义在 app/schemas（非 P6 声明
    编辑面），子类化把改动收在本文件；wire 契约等价（响应携带 route_mastery 字段），
    MCP learning_profile 免费受益。
    """

    route_mastery: Optional[dict] = None


@router.get("/users/{user_id}/sessions", response_model=list[SessionSummary])
async def list_sessions(user_id: str, limit: int = Query(50, ge=1, le=200)):
    return await service.list_sessions(user_id, limit=limit)


@router.get("/sessions/{session_id}", response_model=SessionDetail)
async def session_detail(session_id: str):
    out = await service.get_session_detail(session_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")
    return out


@router.get("/sessions/{session_id}/export")
async def session_export(
    session_id: str,
    format: str = Query("md", pattern="^(md|json)$"),
):
    """结构化导出一次学习：md=学习手账（可再导入开新探索），json=机器可读备份。"""
    out = await export_session(session_id, fmt=format)
    if out is None:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")
    # filename* 用 RFC 5987 百分号编码（中文标题 latin-1 头放不下）
    from urllib.parse import quote
    quoted = quote(out["filename"])
    return Response(
        content=out["content"],
        media_type=out["mime"] + "; charset=utf-8",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quoted}",
        },
    )


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str):
    """删除一次学习足迹（探索树步骤 + 概念图边）。材料与概念节点保留。"""
    out = await service.delete_session(session_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"session {session_id} not found")
    return {"deleted": out}


@router.get("/users/{user_id}/profile", response_model=ProfileWithRouteResponse)
async def get_profile(user_id: str):
    out = await service.get_profile(user_id)
    if out is None:
        raise HTTPException(status_code=404, detail=f"profile for {user_id} not found, refresh first")
    # ==== P6 学习闭环：route_mastery 读侧合并（ORCH-6）====
    # route_mastery 是 DB 派生的确定性状态（非 LLM 观点），读时现算永远新鲜，
    # 绕开 refresh 的 fresh/no_data 早退路径；勾子放本文件刻意避开并行工作
    # 正在改的 service.py。合并失败绝不阻塞画像读取。
    try:
        from app.learning.route_mastery import collect_user_route_mastery
        out["route_mastery"] = await collect_user_route_mastery(user_id)
    except Exception as e:
        log.warning("route_mastery merge failed for %s: %s", user_id, e)
    return out


@router.post("/users/{user_id}/profile/refresh")
async def refresh_profile(user_id: str, force: bool = Query(False)):
    return await service.refresh_profile(user_id, force=force)
