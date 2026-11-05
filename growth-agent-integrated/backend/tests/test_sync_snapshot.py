"""sync 快照回归：全量聚合正确性 + 落盘滚动清理。

回归点：
- build_snapshot 覆盖核心学习表（会话/步骤/概念/边/卡片/材料），datetime → iso 字符串
- knowledge_chunk 默认不进快照；include_chunks=True 带文本但绝无 embedding 向量
- write_snapshot 写 snapshot-*.json 并按 keep 滚动清理最旧
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from app.db import session_scope
from app.models.tables import (
    AppUser, ConceptEdge, ConceptNode, KnowledgeChunk, LearningMaterial,
    MemoryCard, QASession, QAStep,
)
from app.sync.snapshot import build_snapshot, write_snapshot


async def _seed_basic():
    """一个最小但全貌的学习现场：会话+步骤+概念+边+卡片+材料。"""
    async with session_scope() as s:
        s.add(AppUser(user_id="u1"))
        await s.flush()
        sess = QASession(user_id="u1", domain_tag="code")
        s.add(sess)
        await s.flush()
        s.add(QAStep(
            session_id=sess.session_id, question="什么是快照备份",
            answer="全量 JSON 落盘", depth=1, status="waiting",
        ))
        node = ConceptNode(canonical_name="快照", source="llm_extracted")
        s.add(node)
        await s.flush()
        s.add(ConceptEdge(
            session_id=sess.session_id, source_id=node.concept_id,
            target_id=node.concept_id, origin="co_occurrence",
        ))
        mat = LearningMaterial(
            user_id="u1", title="学习材料", content="# m",
            content_plain="m", size_bytes=3)
        s.add(mat)
        await s.flush()
        s.add(MemoryCard(
            user_id="u1", concept_id=node.concept_id, concept_name="快照",
            question="q", answer="a", due_at=datetime.now().astimezone(),
        ))
        return sess, node, mat


async def test_snapshot_covers_core_tables(mem_db):
    """核心学习表全进快照，datetime 序列化为 iso 字符串。"""
    sess, node, mat = await _seed_basic()
    snap = await build_snapshot()
    assert snap["format_version"] == 1
    assert snap["counts"] == {
        "app_users": 1, "user_profiles": 0, "qa_sessions": 1, "qa_steps": 1,
        "concept_nodes": 1, "concept_edges": 1, "memory_cards": 1,
        "learning_materials": 1, "code_projects": 0, "project_files": 0,
        "project_modules": 0, "explore_routes": 0, "explore_route_levels": 0,
    }
    assert "knowledge_chunks" not in snap["data"]
    step = snap["data"]["qa_steps"][0]
    assert step["question"] == "什么是快照备份"
    assert isinstance(step["created_at"], str) and "T" in step["created_at"]
    card = snap["data"]["memory_cards"][0]
    assert card["concept_name"] == "快照"
    assert card["concept_id"] == str(node.concept_id)
    assert snap["data"]["learning_materials"][0]["content"] == "# m"
    assert snap["data"]["qa_sessions"][0]["session_id"] == str(sess.session_id)


async def test_snapshot_chunks_optin_and_never_embedding(mem_db):
    """分块文本仅显式开启时进快照，且 embedding 向量任何情况不带。"""
    _, _, mat = await _seed_basic()
    async with session_scope() as s:
        s.add(KnowledgeChunk(
            material_id=mat.material_id, chunk_index=0, content="chunk 正文",
            embedding=[0.1, 0.2],
        ))
    snap = await build_snapshot(include_chunks=False)
    assert "knowledge_chunks" not in snap["data"]
    snap = await build_snapshot(include_chunks=True)
    chunks = snap["data"]["knowledge_chunks"]
    assert len(chunks) == 1 and chunks[0]["content"] == "chunk 正文"
    assert "embedding" not in chunks[0]


def test_write_snapshot_prunes_oldest(tmp_path, monkeypatch):
    """写盘 + keep 滚动：超出保留数清最旧，文件内容可回读。"""

    class _Clock:
        """每调用 now() 前进 1s，保证秒级文件名不碰撞。"""

        def __init__(self):
            self.t = datetime(2026, 11, 5, 12, 0, 0)

        def now(self):
            self.t += timedelta(seconds=1)
            return self.t

    import app.sync.snapshot as snap_mod
    monkeypatch.setattr(snap_mod, "datetime", _Clock())

    p1 = write_snapshot({"n": 1}, tmp_path, keep=2)
    p2 = write_snapshot({"n": 2}, tmp_path, keep=2)
    p3 = write_snapshot({"n": 3}, tmp_path, keep=2)
    files = sorted(x.name for x in tmp_path.glob("snapshot-*.json"))
    assert files == [p2.name, p3.name]
    assert json.loads(p3.read_text(encoding="utf-8"))["n"] == 3
    assert not p1.exists()
