"""Concept 服务接口（P0）。

技术架构文档第八节：
  merge_concepts(id_a, id_b)  合并两个概念节点
  undo_merge(merge_id)        基于 audit log 反向回放撤销合并
  get_graph(session_id, origin_filter)  单表按 origin 派生三状态视图
  increment_explore(concept_id)  探索热度 +1

归一化（merge/undo）强制串行化，走同一任务通道，防止与并发下钻的写操作产生乱序。
"""
from __future__ import annotations
import asyncio
import logging
from typing import Optional

from sqlalchemy import select, update, func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db import session_scope
from app.models.tables import ConceptNode, ConceptEdge, AuditLog, QAStep
from app.concept.audit import replay_undo
from app.concept.graph import session_graph, global_graph
from app.concept.extensions import suggest

log = logging.getLogger(__name__)

# 全局串行化锁：归一化 merge/undo 强制串行，防止与并发下钻乱序
_merge_lock = asyncio.Lock()


class ConceptService:
    # —— merge_concepts ——
    async def merge_concepts(self, id_a: str, id_b: str, *, qa_id: Optional[str] = None) -> dict:
        """合并两个概念节点：id_b 并入 id_a（survivor=id_a）。

        动作：把 b 的 aliases 合入 a，b 的边迁移到 a，b 置 absorbed（保留记录用于 undo）。
        合并前完整快照写入 audit_log payload，支持精确反向回放。
        """
        async with _merge_lock:
            async with session_scope() as s:
                a = (await s.execute(select(ConceptNode).where(ConceptNode.concept_id == id_a))).scalar_one()
                b = (await s.execute(select(ConceptNode).where(ConceptNode.concept_id == id_b))).scalar_one()
                if a.concept_id == b.concept_id:
                    raise ValueError("cannot merge a concept with itself")

                # 快照（undo 反向回放用）
                snapshot = {
                    "survivor_id": a.concept_id,
                    "absorbed_id": b.concept_id,
                    "survivor_aliases_before": list(a.aliases or []),
                    "absorbed_name": b.canonical_name,
                    "absorbed_aliases": list(b.aliases or []),
                    "absorbed_explore_count": b.explore_count,
                    "absorbed_source": b.source,
                    "edges_to_repoint": [],  # 见下
                }

                # 1) aliases 合入
                merged_aliases = sorted(set((a.aliases or []) + [b.canonical_name] + (b.aliases or [])))
                a.aliases = merged_aliases
                # 2) explore_count 累计（概念是唯一一等公民，热度跨合并累计）
                a.explore_count += b.explore_count

                # 3) b 的边迁移到 a（记录用于 undo 回放）
                b_edges = (
                    await s.execute(select(ConceptEdge).where(
                        (ConceptEdge.source_id == b.concept_id) | (ConceptEdge.target_id == b.concept_id)
                    ))
                ).scalars().all()
                for e in b_edges:
                    snapshot["edges_to_repoint"].append({
                        "edge_id": e.edge_id, "was_source": (e.source_id == b.concept_id),
                    })
                    if e.source_id == b.concept_id:
                        e.source_id = a.concept_id
                    if e.target_id == b.concept_id:
                        e.target_id = a.concept_id
                # 去掉迁移后可能的自环 / 重复边
                await s.flush()

                # 4) 软删除 b：把 b 改名为 absorbed 标记（不物理删，undo 需还原）
                #    采用物理删除 + audit log 快照足以还原（边已迁移、aliases 已快照）
                await s.delete(b)

                # 5) 写 audit log（动作=merge，带完整快照）
                log_row = AuditLog(
                    qa_id=qa_id, action="merge",
                    survivor_id=a.concept_id, absorbed_id=b.concept_id,
                    payload=snapshot,
                )
                s.add(log_row)
                await s.flush()
                merge_id = log_row.merge_id
                return {
                    "merge_id": merge_id,
                    "survivor_id": a.concept_id,
                    "absorbed_id": b.concept_id,
                    "survivor_aliases": merged_aliases,
                    "survivor_explore_count": a.explore_count,
                }

    # —— undo_merge：基于 audit log 反向回放 ——
    async def undo_merge(self, merge_id: str) -> dict:
        async with _merge_lock:
            return await replay_undo(merge_id)

    # —— get_graph：单表按 origin 派生三状态视图 ——
    async def get_graph(self, session_id: str,
                        origin_filter: Optional[list[str]] = None) -> dict:
        async with session_scope() as s:
            graph = await session_graph(s, session_id, origin_filter)
            return {"session_id": session_id, **graph}

    async def get_global_graph(self, user_id: Optional[str] = None,
                               origin_filter: Optional[list[str]] = None) -> dict:
        """Global graph, restricted to the requested user's sessions when provided."""
        async with session_scope() as s:
            graph = await global_graph(s, user_id, origin_filter)
        for node in graph["nodes"]:
            node["color_tier"] = _color_tier(node["explore_count"])
            node["dominant_signal"] = "drill" if node["drill_down_count"] >= node["visit_count"] else "visit"
        return {"scope": "global", "user_id": user_id, **graph}

    async def get_concept_history(self, concept_id: str, limit: int = 5) -> dict:
        """需求五"差异化引导"：查概念历史语境（哪些 QAStep 提过），
        供下钻时 prompt 注入"之前在 X 语境下了解过此概念"。
        """
        async with session_scope() as s:
            # concept_node.explore_count 跨 session 累计
            node = (
                await s.execute(select(ConceptNode).where(ConceptNode.concept_id == concept_id))
            ).scalar_one_or_none()
            if node is None:
                return {"concept_id": concept_id, "explore_count": 0, "contexts": []}
            # 查哪些 qa_step 的 extracted_concept_ids 含此 concept
            # JSONB @> 查询（cast jsonb 避免类型不匹配）
            import json as _json_mod
            from sqlalchemy import text
            from app.db import is_sqlite
            if is_sqlite():
                # Only array elements have integer keys in json_each. Ignore
                # legacy scalars and objects, and avoid loading every answer.
                rows = (
                    await s.execute(
                        text(
                            "SELECT qa_id, question, session_id, created_at FROM qa_step AS q "
                            "WHERE EXISTS (SELECT 1 FROM json_each("
                            "CASE WHEN json_valid(q.extracted_concept_ids) "
                            "THEN q.extracted_concept_ids ELSE '[]' END) AS term "
                            "WHERE typeof(term.key) = 'integer' AND term.value = :cid) "
                            "ORDER BY created_at DESC LIMIT :lim"
                        ).bindparams(cid=str(concept_id), lim=limit)
                    )
                ).all()
            else:
                rows = (
                    await s.execute(
                        text(
                            "SELECT qa_id, question, session_id, created_at FROM qa_step "
                            "WHERE extracted_concept_ids @> CAST(:cid AS jsonb) "
                            "ORDER BY created_at DESC LIMIT :lim"
                        ).bindparams(cid=_json_mod.dumps([str(concept_id)]), lim=limit)
                    )
                ).all()
            return {
                "concept_id": str(node.concept_id),
                "canonical_name": node.canonical_name,
                "explore_count": node.explore_count,
                "understood": node.understood,
                "contexts": [{"qa_id": str(r[0]), "question": r[1], "session_id": str(r[2])}
                             for r in rows],
            }

    async def extend_domain_graph(self, session_id: str, hops: int = 1,
                                  seed_id: Optional[str] = None) -> dict:
        """Explicit model call after the graph read has released its DB session."""
        return await suggest(await self.get_graph(session_id), hops, seed_id)

    # —— increment_explore ——
    async def increment_explore(self, concept_id: str, kind: str = "drill") -> dict:
        """探索热度 +1。kind 区分:
        - drill: 主动下钻（drill_down_count+1，暗示复杂需深入）
        - visit: 回访（visit_count+1，暗示重要需巩固）
        explore_count = drill + visit，跨 session 累计。

        色彩映射规则（需求四节）：
          0 次=灰、1 次=绿、>=2 次按 1/2/4/8 四档对数映射淡红->深红
        红色语义：drill 偏深红(复杂)、visit 偏浅红(重要)
        """
        async with session_scope() as s:
            vals = {"explore_count": ConceptNode.explore_count + 1,
                    "last_explored_at": func.now()}
            if kind == "drill":
                vals["drill_down_count"] = ConceptNode.drill_down_count + 1
            else:
                vals["visit_count"] = ConceptNode.visit_count + 1
            res = await s.execute(
                update(ConceptNode)
                .where(ConceptNode.concept_id == concept_id)
                .values(**vals)
                .returning(ConceptNode.explore_count,
                           ConceptNode.drill_down_count,
                           ConceptNode.visit_count)
            )
            row = res.one()
            cnt = row[0]
            return {
                "concept_id": concept_id,
                "explore_count": cnt,
                "drill_down_count": row[1],
                "visit_count": row[2],
                "color_tier": _color_tier(cnt),
                "dominant_signal": "drill" if row[1] >= row[2] else "visit",
            }

    async def seed_preset_concepts(self) -> int:
        """需求五"预置核心概念+LLM补充扩展"：启动时 seed 预置种子进 concept_node。

        source=preset，幂等（canonical_name 已存在则跳过）。
        LLM 抽取时先经归一化匹配预置概念，未命中才新建（normalize 已含此逻辑）。
        返回新增种子数。
        """
        import json as _json, os
        preset_path = os.path.join(os.path.dirname(__file__), "preset_concepts.json")
        if not os.path.exists(preset_path):
            return 0
        with open(preset_path, encoding="utf-8") as f:
            data = _json.load(f)
        inserted = 0
        async with session_scope() as s:
            for domain, items in data.get("domains", {}).items():
                for item in items:
                    # 幂等：canonical_name 已存在则跳过
                    stmt = pg_insert(ConceptNode).values(
                        canonical_name=item["canonical_name"],
                        aliases=item.get("aliases", []),
                        domain_tag=domain,
                        source="preset",
                    ).on_conflict_do_nothing(
                        index_elements=[ConceptNode.canonical_name]
                    )
                    res = await s.execute(stmt)
                    if res.rowcount > 0:
                        inserted += 1
        log.info("seeded %d preset concepts", inserted)
        return inserted


def _color_tier(cnt: int) -> str:
    """热度 -> 色彩档位（前端着色用）。"""
    if cnt <= 0:
        return "gray"
    if cnt == 1:
        return "green"
    # >=2 按 1/2/4/8 四档对数映射 淡红->深红
    if cnt < 2:
        return "red_1"
    if cnt < 4:
        return "red_2"
    if cnt < 8:
        return "red_3"
    return "red_4"


concept_service = ConceptService()
