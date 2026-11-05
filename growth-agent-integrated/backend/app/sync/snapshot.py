"""全量学习数据快照：把 DB 里的学习数据序列化成一份自足的 JSON 备份文件。

范围（学习数据安全网）：
- qa_session / qa_step（探索树全文）、concept_node / concept_edge（概念图）、
  memory_card、app_user / user_profile、learning_material（含全文，可再导入）。
- code_project 及其文件/模块/路线元数据一并带走；knowledge_chunk 默认不进快照
  （体量大且可由 ingest_uploads 的 zip 原件重导入重建），include_chunks=True 时
  只带文本，embedding 向量任何情况下都不进快照（可再生的派生数据）。
- audit_log / backfill_task 是运行时过程数据，不是学习数据，不进快照。

落盘：push 目录下 snapshot-YYYYMMDD-HHMMSS.json，滚动保留最近 keep 份。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.db import session_scope
from app.models.tables import (
    AppUser, CodeProject, ConceptEdge, ConceptNode, ExploreRoute,
    ExploreRouteLevel, KnowledgeChunk, LearningMaterial, MemoryCard,
    ProjectFile, ProjectModule, QAStep, QASession, UserProfile,
)

log = logging.getLogger(__name__)

SNAPSHOT_FORMAT_VERSION = 1


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


async def _dump(s, model, cols, order_by=()) -> list[dict]:
    """拉一张表的指定列并序列化（datetime → iso 字符串）。"""
    stmt = select(*[getattr(model, c) for c in cols])
    if order_by:
        stmt = stmt.order_by(*[getattr(model, c) for c in order_by])
    out = []
    for row in (await s.execute(stmt)).mappings():
        d = {}
        for c in cols:
            v = row[c]
            d[c] = _iso(v) if isinstance(v, datetime) else v
        out.append(d)
    return out


async def build_snapshot(include_chunks: bool = False) -> dict:
    """聚合全量学习数据为 JSON 安全的 dict（含各表条数摘要）。"""
    async with session_scope() as s:
        data = {
            "app_users": await _dump(
                s, AppUser, ["user_id", "display_name", "created_at", "last_active_at"]),
            "user_profiles": await _dump(
                s, UserProfile,
                ["user_id", "profile", "qa_count", "concept_count",
                 "last_summary_at", "summary_model", "version"]),
            "qa_sessions": await _dump(
                s, QASession, ["session_id", "user_id", "domain_tag", "created_at"],
                order_by=["created_at"]),
            "qa_steps": await _dump(
                s, QAStep,
                ["qa_id", "session_id", "parent_qa_id", "question", "answer",
                 "answer_offset", "extracted_concept_ids", "status", "version",
                 "model", "prompt_hash", "raw_output", "parsed_concepts", "aliases",
                 "confidence", "depth", "layer_summary", "browsed_not_drilled",
                 "last_viewed_concept_id", "material_id", "checked", "created_at"],
                order_by=["created_at"]),
            "concept_nodes": await _dump(
                s, ConceptNode,
                ["concept_id", "canonical_name", "aliases", "domain_tag", "source",
                 "explore_count", "drill_down_count", "visit_count", "understood",
                 "last_explored_at", "created_at", "updated_at"],
                order_by=["created_at"]),
            "concept_edges": await _dump(
                s, ConceptEdge,
                ["edge_id", "session_id", "source_id", "target_id",
                 "relation_type", "origin", "created_at"]),
            "memory_cards": await _dump(
                s, MemoryCard,
                ["card_id", "user_id", "concept_id", "qa_id", "session_id",
                 "concept_name", "question", "answer", "source_answer", "status",
                 "streak", "review_count", "due_at", "last_reviewed_at", "last_grade",
                 "generator_model", "card_type", "source_level", "evidence_pointer",
                 "created_at"],
                order_by=["created_at"]),
            "learning_materials": await _dump(
                s, LearningMaterial,
                ["material_id", "user_id", "title", "content", "content_plain",
                 "size_bytes", "created_at"],
                order_by=["created_at"]),
            "code_projects": await _dump(
                s, CodeProject,
                ["project_id", "material_id", "user_id", "name", "source_type",
                 "source_ref", "status", "stage_progress", "stats", "error",
                 "session_id", "created_at"],
                order_by=["created_at"]),
            "project_files": await _dump(
                s, ProjectFile,
                ["file_id", "project_id", "rel_path", "module_path", "language",
                 "size_bytes", "sha1", "chunk_count", "summary", "is_summarized"]),
            "project_modules": await _dump(
                s, ProjectModule,
                ["module_id", "project_id", "module_path", "file_count",
                 "summary", "mechanisms"]),
            "explore_routes": await _dump(
                s, ExploreRoute,
                ["route_id", "project_id", "plan_version", "rationale",
                 "planner", "created_at"]),
            "explore_route_levels": await _dump(
                s, ExploreRouteLevel,
                ["id", "route_id", "level_index", "title", "guiding_question",
                 "target_concept_ids", "target_concept_names", "root_qa_id",
                 "started_at", "payload"]),
        }
        if include_chunks:
            # 只带文本不带 embedding：向量可由 embedder 对 content 重算
            data["knowledge_chunks"] = await _dump(
                s, KnowledgeChunk,
                ["id", "material_id", "chunk_index", "content", "chunk_type",
                 "source_path", "language", "module_path", "symbol_name",
                 "embed_model", "created_at"],
                order_by=["material_id", "chunk_index"])

    counts = {k: len(v) for k, v in data.items()}
    log.info("snapshot built: %s", counts)
    return {
        "format_version": SNAPSHOT_FORMAT_VERSION,
        "source": "growth-agent",
        "pushed_at": datetime.now().astimezone().isoformat(),
        "include_chunks": include_chunks,
        "counts": counts,
        "data": data,
    }


def write_snapshot(snapshot: dict, dir_path: str | Path, keep: int = 14) -> Path:
    """快照写盘（文件名带秒级时间戳）并滚动清理超出 keep 的最旧快照。返回文件路径。"""
    d = Path(dir_path)
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = d / f"snapshot-{stamp}.json"
    path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=1), encoding="utf-8")

    snaps = sorted(d.glob("snapshot-*.json"))
    excess = snaps[:-keep] if keep > 0 else snaps
    for old in excess:
        try:
            old.unlink()
        except OSError as e:
            log.warning("snapshot prune failed for %s: %s", old, e)
    log.info("snapshot written: %s (%d bytes, kept %d)",
             path, path.stat().st_size, len(snaps) - len(excess))
    return path
