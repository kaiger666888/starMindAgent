"""学习材料导入路由：

  POST /learning/import         导入 markdown 文件内容（json body）
  GET  /learning/materials       列出用户导入的材料
  GET  /learning/materials/{id}  获取材料详情（含 qa_id）
"""
from __future__ import annotations
from fastapi import APIRouter, HTTPException, Query, File, UploadFile
from pydantic import BaseModel
from typing import Optional

from app.learning import service

router = APIRouter(prefix="/learning", tags=["learning"])


class ImportRequest(BaseModel):
    user_id: str
    title: str
    content: str  # markdown 全文


@router.post("/import")
async def import_md(req: ImportRequest):
    """导入 markdown：存材料 + 建 L0 根 QAStep + 抽取概念。"""
    if not req.content.strip():
        raise HTTPException(status_code=400, detail="content is empty")
    return await service.import_markdown(req.user_id, req.title, req.content)


@router.post("/upload")
async def upload_md(user_id: str = Query(...), file: UploadFile = File(...)):
    """上传 .md 文件导入。"""
    if not file.filename or not file.filename.endswith((".md", ".markdown", ".txt")):
        raise HTTPException(status_code=400, detail="only .md/.markdown/.txt supported")
    content = (await file.read()).decode("utf-8", errors="ignore")
    title = file.filename.rsplit(".", 1)[0]
    return await service.import_markdown(user_id, title, content)


@router.get("/materials")
async def list_materials(user_id: str = Query(...)):
    from app.db import session_scope
    from sqlalchemy import select
    from app.models.tables import LearningMaterial
    async with session_scope() as s:
        rows = (
            await s.execute(
                select(LearningMaterial.material_id, LearningMaterial.title,
                       LearningMaterial.size_bytes, LearningMaterial.created_at)
                .where(LearningMaterial.user_id == user_id)
                .order_by(LearningMaterial.created_at.desc())
            )
        ).all()
    return [{
        "material_id": str(r[0]), "title": r[1],
        "size_bytes": r[2],
        "created_at": r[3].isoformat() if r[3] else None,
    } for r in rows]


@router.get("/materials/{material_id}")
async def get_material(material_id: str):
    from app.db import session_scope
    from sqlalchemy import select
    from app.models.tables import LearningMaterial
    async with session_scope() as s:
        mat = (
            await s.execute(select(LearningMaterial).where(LearningMaterial.material_id == material_id))
        ).scalar_one_or_none()
        if mat is None:
            raise HTTPException(status_code=404, detail="material not found")
        # 找关联的 L0 qa_id
        from app.models.tables import QAStep
        qa = (
            await s.execute(select(QAStep.qa_id).where(QAStep.material_id == mat.material_id).limit(1))
        ).scalar_one_or_none()
    return {
        "material_id": str(mat.material_id),
        "title": mat.title,
        "content": mat.content,
        "content_plain": mat.content_plain,
        "qa_id": str(qa) if qa else None,
    }


# ============================================================================
# 工程导入（Phase 2：zip/本地目录 → 安全遍历 → AST 分块，零 LLM；进度可查/可取消/失败可重试）
# 只追加段：不改动上方 import/upload/materials 端点（P2 文件所有权契约）
# ============================================================================

import os
from pathlib import Path

from fastapi.responses import JSONResponse

from app.config import settings


class LocalImportRequest(BaseModel):
    user_id: str
    path: str
    name: Optional[str] = None


def _upload_dir() -> Path:
    """上传 zip 落盘目录（INGEST_UPLOAD_DIR，缺省 backend/data/ingest_uploads）。
    函数形式便于测试 monkeypatch 重定向 tmp_path（settings 是 frozen dataclass）。"""
    return Path(settings.ingest_upload_dir).resolve()


def _max_upload_bytes() -> int:
    """上传 zip 大小帽（PITFALLS R13：传输帽）。测试 monkeypatch 用小值验证 413。"""
    return int(getattr(settings, "ingest_upload_max_bytes", 200 * 1024 * 1024))


def _upload_zip_path(project_id: str) -> Path:
    return _upload_dir() / f"{project_id}.zip"


def _zip_display_name(filename: Optional[str]) -> str:
    if filename:
        base = Path(filename).name
        if base.lower().endswith(".zip") and len(base) > 4:
            return base[:-4]
        return base
    return "zip-import"


@router.post("/import-project")
async def import_project_zip(user_id: str = Query(...), file: UploadFile = File(...)):
    """上传工程 zip → 校验（大小帽/PK 魔数）→ 落盘（retry 跨重启重读）→ 建项目 → 提交 → 202。"""
    from app.ingest import jobs
    from app.ingest.runner import ZipSource, get_ingest_runner

    max_bytes = _max_upload_bytes()
    buf = bytearray()
    while True:
        chunk = await file.read(1024 * 1024)  # 1MB 块流式计数，超帽即断（不全量读入）
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"zip exceeds ingest upload limit ({max_bytes} bytes)",
            )
    data = bytes(buf)
    if data[:4] not in (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"):
        raise HTTPException(status_code=400, detail="not a zip file (missing PK magic)")

    pid, mid = await jobs.create_project(
        user_id, _zip_display_name(file.filename), "zip", file.filename or ""
    )
    try:
        updir = _upload_dir()
        updir.mkdir(parents=True, exist_ok=True)
        _upload_zip_path(pid).write_bytes(data)
    except OSError as e:
        await jobs.set_failed(pid, f"walking: persist upload failed: {type(e).__name__}: {e}")
        raise HTTPException(status_code=500, detail="failed to persist uploaded zip") from e

    get_ingest_runner().submit(pid, ZipSource(data=data))
    return JSONResponse(
        status_code=202,
        content={"project_id": pid, "material_id": mid, "status": "pending"},
    )


@router.post("/import-project-local")
async def import_project_local(req: LocalImportRequest):
    """本地目录导入（dev 便利，单租户可信）→ 202。"""
    from app.ingest import jobs
    from app.ingest.runner import LocalSource, get_ingest_runner

    if not os.path.isdir(req.path):
        raise HTTPException(status_code=400, detail=f"not a directory: {req.path}")
    name = req.name or Path(req.path).name or "local-import"
    pid, mid = await jobs.create_project(req.user_id, name, "local_path", req.path)
    get_ingest_runner().submit(pid, LocalSource(root=req.path))
    return JSONResponse(
        status_code=202,
        content={"project_id": pid, "material_id": mid, "status": "pending"},
    )


@router.get("/projects")
async def list_projects(user_id: str = Query(...)):
    """用户工程列表（前端刷新后找回进行中项目）。"""
    from app.ingest import jobs

    return await jobs.list_projects(user_id)


@router.get("/projects/{project_id}/status")
async def project_status(project_id: str):
    """进度查询：只读 DB 不读内存（OPS-03）。非终态 202，终态 200，无此行 404。"""
    from app.ingest import jobs

    row = await jobs.get_project(project_id)
    if row is None:
        raise HTTPException(status_code=404, detail="project not found")
    body = {
        "project_id": str(row.project_id),
        "material_id": str(row.material_id),
        "status": row.status,
        "stage_progress": dict(row.stage_progress or {}),
        "stats": dict(row.stats or {}),
        "error": row.error,
    }
    if row.status in jobs.TERMINAL:
        return JSONResponse(status_code=200, content=body)
    return JSONResponse(status_code=202, content=body)


@router.post("/projects/{project_id}/cancel")
async def cancel_project(project_id: str):
    """协作取消：活任务置标记（滞后≤1 文件）；无活任务且非终态 → 直接落 cancelled；已终态 → 409。"""
    from app.ingest import jobs
    from app.ingest.runner import get_ingest_runner

    row = await jobs.get_project(project_id)
    if row is None:
        raise HTTPException(status_code=404, detail="project not found")
    if row.status in jobs.TERMINAL:
        raise HTTPException(status_code=409, detail=f"project already terminal: {row.status}")
    live = await get_ingest_runner().cancel(project_id)
    if not live:
        # 无活任务（进程重启丢任务/尚未调度）：直接落 cancelled（不依赖内存态，OPS-03）
        await jobs.set_cancelled(project_id)
    return {"project_id": project_id, "status": "cancelled"}


@router.post("/projects/{project_id}/retry")
async def retry_project(project_id: str):
    """重试：仅 failed/cancelled → 409 否则。zip 从落盘文件重读（跨重启续传），local 重 walk。"""
    from app.ingest import jobs
    from app.ingest.runner import LocalSource, ZipSource, get_ingest_runner

    row = await jobs.get_project(project_id)
    if row is None:
        raise HTTPException(status_code=404, detail="project not found")
    if row.status not in ("failed", "cancelled"):
        raise HTTPException(
            status_code=409,
            detail=f"retry only allowed from failed/cancelled, got: {row.status}",
        )
    if row.source_type == "zip":
        zp = _upload_zip_path(str(row.project_id))
        if not zp.exists():
            raise HTTPException(
                status_code=409, detail="uploaded zip missing on disk; re-import required"
            )
        source: "ZipSource | LocalSource" = ZipSource(data=zp.read_bytes())
    elif row.source_type == "local_path":
        if not os.path.isdir(row.source_ref or ""):
            raise HTTPException(status_code=400, detail=f"source directory not found: {row.source_ref}")
        source = LocalSource(root=row.source_ref)
    else:
        raise HTTPException(status_code=409, detail=f"unknown source_type: {row.source_type}")

    get_ingest_runner().submit(str(row.project_id), source)
    return JSONResponse(
        status_code=202, content={"project_id": str(row.project_id), "status": "pending"}
    )


# ==== 探索路线（Phase 5）只追加段 ====（P5 文件所有权契约：不动上方 import/upload/
# materials 与 P2 project 段，main.py 零改动 —— router 已注册）====

from app.qastep import DepthLimitReached  # noqa: E402 —— start 端点 422 换算用


class RouteLevelStartRequest(BaseModel):
    question_index: int = 0
    question_text: Optional[str] = None


@router.get("/projects/{project_id}/route")
async def get_route(project_id: str):
    """路线 GET 契约：未规划 404（前端「路线规划中…」合法态）；已规划 200 全量。"""
    from app.learning.route_service import get_project_route

    result = await get_project_route(project_id)
    if result is None:
        raise HTTPException(status_code=404, detail="route not ready")
    return result


@router.post("/projects/{project_id}/route/levels/{level_index}/start")
async def start_route(project_id: str, level_index: int, req: RouteLevelStartRequest):
    """start=drilldown：对父锚 fork 子层，qa_id 写入 payload.started_qa。

    409（前置未满足/报告根缺失）与 422（超探索深度）由 service/DepthLimitReached 换算。
    """
    from app.learning.route_service import start_route_level

    try:
        return await start_route_level(project_id, level_index,
                                       req.question_index, req.question_text)
    except DepthLimitReached as e:
        raise HTTPException(status_code=422, detail=str(e))


# ==== 学习闭环（Phase 6）只追加段 ====（P6 文件所有权契约：不动上方 P2/P5 段）====

@router.post("/projects/{project_id}/route/levels/{level_index}/remediate")
async def remediate_route_level(project_id: str, level_index: int):
    """补救下钻（RTE-04 建议而非闸门，从不锁死路线）：对层根 fork 1 个补救子层。

    幂等（payload.remediation 已存在 → already_created=true 原样返回）；
    409（层未启动）与 422（超探索深度）换算同 start 端点。
    """
    from app.learning.route_service import remediate_level

    try:
        return await remediate_level(project_id, level_index)
    except DepthLimitReached as e:
        raise HTTPException(status_code=422, detail=str(e))


class RouteCardsRequest(BaseModel):
    level_index: Optional[int] = None


@router.post("/projects/{project_id}/route/cards")
async def generate_route_cards(project_id: str, req: RouteCardsRequest):
    """按需生成路线记忆卡片（RTE-05，12–17 配额；默认只处理已 passed 层）。

    幂等：唯一索引 (user_id, qa_id, concept_id) 去重，二次调用 created=0。
    404 = 路线未生成；层未 passed 记 skipped_reason 不硬失败（R7 语义）。
    """
    from app.learning.route_cards import generate_route_cards as _generate

    return await _generate(project_id, req.level_index)


@router.get("/projects/{project_id}/route/cards")
async def list_route_cards(project_id: str):
    """路线卡汇总（source_level 非空）：新列出口（card_type/source_level/evidence_pointer）。"""
    from app.learning.route_cards import list_route_cards as _list

    return await _list(project_id)


@router.get("/projects/{project_id}/route/graph")
async def get_project_route_graph(project_id: str, level: Optional[int] = Query(None)):
    """概念图路线视图（CLO-02 / R9）：节点三态 + ≤30 护栏 + L4 cross-links。

    404 = 路线未生成；422 = level 越界（service ValueError 换算）。
    """
    from app.learning.route_graph import get_route_graph

    try:
        out = await get_route_graph(project_id, level)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if out is None:
        raise HTTPException(status_code=404, detail="route not ready")
    return out
