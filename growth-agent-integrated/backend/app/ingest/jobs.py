"""jobs：code_project 作业状态持久化（PITFALLS R3：进度全落 DB，--reload 重启可恢复）。

约定：
- 全部 ORM 语句 + session_scope，方言中立（mem_db sqlite 测试路径可用，禁 PG 方言 text()）；
- schema 触点集中本文件：ingest 包其余部分不直接 import tables（Risk 2 缓解：名称漂移只改这里）；
- status 枚举与 010 迁移 ck_project_status 的 11 态对齐。
"""
from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import session_scope
from app.models.tables import AppUser, CodeProject, KnowledgeChunk, LearningMaterial, ProjectFile
from app.ingest.walker import FileEntry

STAGES = ("walking", "chunking", "embedding", "summarizing", "synthesizing", "extracting", "planning")
TERMINAL = {"done", "failed", "cancelled"}

# 010 CHECK 11 态（P1 实际交付，名称核对一致）
PROJECT_STATUSES = (
    "pending", "walking", "chunking", "embedding", "summarizing",
    "synthesizing", "extracting", "planning", "done", "failed", "cancelled",
)

# stage_progress["skipped"] 上限（防止巨型仓库把 JSONB 撑爆）
MAX_SKIPPED_RECORDS = 500


async def create_project(user_id: str, name: str, source_type: str, source_ref: str | None) -> tuple[str, str]:
    """建 project = learning_material（content='' 占位，综合报告属 Phase 4 的 S5）+ code_project 行。

    返回 (project_id, material_id)；session_id 留 NULL（P4 S5 落）。
    """
    async with session_scope() as s:
        # upsert app_user（select → 无则 add；禁 pg_insert 保 sqlite 兼容）
        user = (await s.execute(select(AppUser).where(AppUser.user_id == user_id))).scalar_one_or_none()
        if user is None:
            s.add(AppUser(user_id=user_id))
        mat = LearningMaterial(user_id=user_id, title=name, content="", content_plain="", size_bytes=0)
        s.add(mat)
        await s.flush()
        project = CodeProject(
            material_id=mat.material_id, user_id=user_id, name=name,
            source_type=source_type, source_ref=source_ref, status="pending",
        )
        s.add(project)
        await s.flush()
        return str(project.project_id), str(mat.material_id)


async def _load_project(s: AsyncSession, project_id: str) -> CodeProject:
    row = (await s.execute(
        select(CodeProject).where(CodeProject.project_id == project_id)
    )).scalar_one_or_none()
    if row is None:
        raise ValueError(f"code_project not found: {project_id}")
    return row


async def set_stage(project_id: str, stage: str) -> None:
    """status=stage；stage_progress["stage"]=stage。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        row.status = stage
        progress = dict(row.stage_progress or {})
        progress["stage"] = stage
        row.stage_progress = progress


async def update_progress(project_id: str, **kv) -> None:
    """合并进度键。files_total 为绝对值覆盖写；其余 int 键累加（files_done 每文件 +1）。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        progress = dict(row.stage_progress or {})
        for k, v in kv.items():
            if k == "files_total" or not isinstance(v, int):
                progress[k] = v
            else:
                progress[k] = (progress.get(k, 0) or 0) + v
        row.stage_progress = progress


async def set_progress(project_id: str, **kv) -> None:
    """绝对值覆盖写进度键（walking 重算 / chunk 计数以 DB 为准的校正）。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        progress = dict(row.stage_progress or {})
        progress.update(kv)
        row.stage_progress = progress


async def count_chunks(material_id: str) -> int:
    """该 material 的 chunk 行总数（进度/统计以 DB 为准，避免续传累加错账）。"""
    async with session_scope() as s:
        return int((await s.execute(
            select(func.count()).select_from(KnowledgeChunk)
            .where(KnowledgeChunk.material_id == material_id)
        )).scalar_one())


async def record_skips(project_id: str, skipped: list[dict]) -> None:
    """stage_progress["skipped"] 追加（有界 MAX_SKIPPED_RECORDS 条，超出丢弃并记 truncated）。"""
    if not skipped:
        return
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        progress = dict(row.stage_progress or {})
        existing = list(progress.get("skipped") or [])
        existing.extend(skipped)
        overflow = max(0, len(existing) - MAX_SKIPPED_RECORDS)
        progress["skipped"] = existing[:MAX_SKIPPED_RECORDS]
        if overflow:
            progress["skipped_truncated"] = (progress.get("skipped_truncated", 0) or 0) + overflow
        row.stage_progress = progress


async def finish(project_id: str, stats: dict) -> None:
    """status='done' + stats JSONB。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        row.status = "done"
        row.stats = dict(stats or {})
        row.error = None


async def set_failed(project_id: str, error: str) -> None:
    """status='failed'，error 列存「阶段名 + 原因」（ING-05）。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        row.status = "failed"
        row.error = error[:2000]


async def set_cancelled(project_id: str) -> None:
    """status='cancelled'，已写行保留（sha1 续传按文件粒度跳过，语义一致）。"""
    async with session_scope() as s:
        row = await _load_project(s, project_id)
        row.status = "cancelled"


async def get_project(project_id: str) -> CodeProject | None:
    """只读查询（状态接口用，OPS-03：进度读 DB 不读内存）。"""
    async with session_scope() as s:
        row = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if row is not None:
            await s.refresh(row)  # expire_on_commit=False 下确保属性已加载
        return row


async def list_projects(user_id: str) -> list[dict]:
    """用户的工程列表（前端刷新后找回进行中项目）。"""
    async with session_scope() as s:
        rows = (await s.execute(
            select(CodeProject)
            .where(CodeProject.user_id == user_id)
            .order_by(CodeProject.created_at.desc())
        )).scalars().all()
        return [
            {
                "project_id": r.project_id,
                "material_id": r.material_id,
                "name": r.name,
                "source_type": r.source_type,
                "source_ref": r.source_ref,
                "status": r.status,
                "stage_progress": dict(r.stage_progress or {}),
                "stats": dict(r.stats or {}),
                "error": r.error,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]


async def sweep_orphans() -> int:
    """启动回收：非终态任务标 failed（error 注明 interrupted）。

    单进程 asyncio：lifespan 启动时必无活任务，非终态一律是 --reload/崩溃孤儿。
    """
    async with session_scope() as s:
        rows = (await s.execute(
            select(CodeProject).where(CodeProject.status.not_in(sorted(TERMINAL)))
        )).scalars().all()
        n = 0
        for row in rows:
            last_stage = row.status  # 先取原状态再覆盖（否则 error 里恒为 failed）
            row.status = "failed"
            row.error = f"interrupted by restart (orphan sweep), last stage={last_stage}"
            n += 1
        return n


async def load_resume_state(project_id: str) -> dict[str, str]:
    """{rel_path: sha1} from project_file —— sha1 续传判据。"""
    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectFile.rel_path, ProjectFile.sha1)
            .where(ProjectFile.project_id == project_id)
        )).all()
        return {rel: sha for rel, sha in rows}


async def load_file_rows(project_id: str) -> dict[str, dict]:
    """完整文件行（walking upsert / chunking 续传判据用）：{rel_path: {sha1, chunk_count}}。"""
    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectFile).where(ProjectFile.project_id == project_id)
        )).scalars().all()
        return {
            r.rel_path: {"sha1": r.sha1, "chunk_count": r.chunk_count}
            for r in rows
        }


async def load_file_rows_full(project_id: str) -> list[dict]:
    """全部列投影（P4 S4 摘要阶段输入）：sorted by rel_path 的文件行 dict 列表。

    返回 [{rel_path, module_path, language, size_bytes, sha1, chunk_count,
           summary, is_summarized}]（is_summarized 恒 bool）。
    """
    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectFile)
            .where(ProjectFile.project_id == project_id)
            .order_by(ProjectFile.rel_path)
        )).scalars().all()
        return [
            {
                "rel_path": r.rel_path, "module_path": r.module_path,
                "language": r.language, "size_bytes": r.size_bytes, "sha1": r.sha1,
                "chunk_count": r.chunk_count, "summary": r.summary,
                "is_summarized": bool(r.is_summarized),
            }
            for r in rows
        ]


async def load_file_head_chunks(material_id: str, rel_path: str, limit: int = 2) -> list[str]:
    """某文件已落库的 chunk 内容（P4 摘要防御兜底：ctx entries 缺失时取这里）。

    chunk_index 升序取前 limit 条（文件头部），空列表 = 该文件无 chunk。
    """
    async with session_scope() as s:
        rows = (await s.execute(
            select(KnowledgeChunk.content)
            .where(KnowledgeChunk.material_id == material_id,
                   KnowledgeChunk.source_path == rel_path)
            .order_by(KnowledgeChunk.chunk_index)
            .limit(limit)
        )).scalars().all()
        return list(rows)


async def delete_file_chunks(material_id: str, rel_path: str) -> int:
    """删某文件已写的 chunk 行（重切幂等：sha1 变更 / 部分写入重试前调用）。"""
    async with session_scope() as s:
        result = await s.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.material_id == material_id,
                KnowledgeChunk.source_path == rel_path,
            )
        )
        return result.rowcount or 0


async def next_chunk_index(material_id: str) -> int:
    """项目内全局递增 chunk_index 的起点：max+1（无行则 0）。resume 续号不与已有行撞唯一约束。"""
    async with session_scope() as s:
        current = (await s.execute(
            select(func.max(KnowledgeChunk.chunk_index)).where(KnowledgeChunk.material_id == material_id)
        )).scalar_one()
        return (current or -1) + 1


async def bump_file_chunk_count(project_id: str, rel_path: str, count: int) -> None:
    """文件切完回写 chunk_count（resume 的「该文件已有 chunk」判据）。"""
    async with session_scope() as s:
        row = (await s.execute(
            select(ProjectFile).where(
                ProjectFile.project_id == project_id, ProjectFile.rel_path == rel_path
            )
        )).scalar_one_or_none()
        if row is not None:
            row.chunk_count = count


def resume_plan(entries: list[FileEntry], resume_state: dict[str, str]) -> tuple[list[FileEntry], int]:
    """纯函数：sha1 相同且已有行 → 跳过；sha1 变更 / 新文件 → 待处理。

    返回 (待处理 entries, 跳过数) —— 可单测。
    """
    todo = [e for e in entries if resume_state.get(e.rel_path) != e.sha1]
    skipped = len(entries) - len(todo)
    return todo, skipped
