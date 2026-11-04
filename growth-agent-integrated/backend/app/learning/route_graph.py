"""route_graph：概念图路线视图（P6 Task 4，CLO-02 / R9）。

- 种子 = 指定层（缺省全层）target_concept_ids；1-hop 邻居经该 session 全部边双向扩展。
- ≤30 节点护栏（R3 硬规范）：候选按 (explore_count desc, canonical_name) 排序截断，
  filtered/total_before_cap 记录。
- 节点态：mastered（属 passed 层目标 或 understood==true）/ route_touched（属任一层
  目标）/ untouched（仅 1-hop 上下文）；level_tags = 触达它的层号列表。
- cross-links 仅 L4：level_index==4 边集含 co_occurrence，其余仅 user_click（R9）。
- 实现只读复用 concept_service.get_graph（concept 包零编辑）；understood 素材
  get_graph 不携带，另做一次只读 ConceptNode 批查（零写路径）。
"""
from __future__ import annotations

from sqlalchemy import select

from app.db import session_scope
from app.models.tables import (
    CodeProject, ConceptNode, ExploreRoute, ExploreRouteLevel, QAStep,
)
from app.learning.route_mastery import checkpoint_score
from app.learning.route_service import derive_level_status

VIEW_CAP = 30   # 单视图节点上限（R3 硬规范）


async def get_route_graph(project_id: str, level_index: int | None = None) -> dict | None:
    """概念图路线视图（route 缺失 → None，端点转 404；level 越界 → ValueError，端点转 422）。

    返回 {project_id, level_index, cross_links, levels, nodes, edges, filtered,
    total_before_cap}；project 无 session（导入未完成探索挂接）→ 空图 + levels 进度
    （合法早退态）。
    """
    if level_index is not None and not (1 <= level_index <= 4):
        raise ValueError(f"level_index must be in 1..4, got {level_index}")

    # —— 读块 1：route + levels + derive 状态（复用 route_service 纯函数，勿重实现）——
    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            return None
        levels = (await s.execute(
            select(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == route.route_id)
            .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()
        proj_sid = (await s.execute(
            select(CodeProject.session_id).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()

        # 批量派生各层状态 + checkpoint 得分（与 get_project_route 同款零新写路径）
        all_qa_ids: set[str] = set()
        for lv in levels:
            for v in ((lv.payload or {}).get("started_qa") or {}).values():
                if v:
                    all_qa_ids.add(str(v))
        qa_checked: dict[str, bool] = {}
        if all_qa_ids:
            rows = (await s.execute(
                select(QAStep.qa_id, QAStep.checked).where(QAStep.qa_id.in_(all_qa_ids))
            )).all()
            qa_checked = {str(r.qa_id): bool(r.checked) for r in rows}

        levels_out: list[dict] = []
        seeds_by_level: dict[int, set[str]] = {}
        passed_levels: set[int] = set()
        for lv in levels:
            payload = dict(lv.payload or {})
            started = {str(k): str(v)
                       for k, v in (payload.get("started_qa") or {}).items()}
            status = derive_level_status(started, qa_checked)
            if status == "passed":
                passed_levels.add(lv.level_index)
            levels_out.append({
                "level_index": lv.level_index, "status": status,
                "checkpoint_score": checkpoint_score(started, qa_checked),
            })
            seeds_by_level[lv.level_index] = {
                str(c) for c in (lv.target_concept_ids or []) if c
            }

    # 种子：指定层 ? 该层目标 : 全层并集
    if level_index is not None:
        seed_ids = seeds_by_level.get(level_index, set())
    else:
        seed_ids = set().union(*seeds_by_level.values()) if seeds_by_level else set()

    # —— 合法早退：项目还没有挂接探索会话 → 空图 + levels 进度 ——
    if not proj_sid:
        return {
            "project_id": project_id, "level_index": level_index,
            "cross_links": level_index == 4, "levels": levels_out,
            "nodes": [], "edges": [], "filtered": False, "total_before_cap": 0,
        }

    # —— 只读复用 concept_service.get_graph：边素材 + 1-hop 扩展 ——
    from app.concept.service import concept_service
    g = await concept_service.get_graph(str(proj_sid))

    neighbors: set[str] = set()
    for e in g.get("edges") or []:
        if e["source_id"] in seed_ids:
            neighbors.add(e["target_id"])
        if e["target_id"] in seed_ids:
            neighbors.add(e["source_id"])
    candidate_ids = seed_ids | neighbors

    # —— 只读批查候选节点富化素材（understood/explore_count，get_graph 不带 understood）——
    node_info: dict[str, dict] = {}
    if candidate_ids:
        async with session_scope() as s:
            rows = (await s.execute(
                select(ConceptNode).where(ConceptNode.concept_id.in_(candidate_ids))
            )).scalars().all()
            for n in rows:
                node_info[str(n.concept_id)] = {
                    "concept_id": str(n.concept_id),
                    "canonical_name": n.canonical_name,
                    "explore_count": n.explore_count,
                    "understood": bool(n.understood),
                }

    # ≤30 护栏：(explore_count desc, canonical_name) 排序截断（R3）
    total_before_cap = len(candidate_ids)
    ordered = sorted(
        candidate_ids,
        key=lambda cid: (-node_info.get(cid, {}).get("explore_count", 0),
                         node_info.get(cid, {}).get("canonical_name") or cid),
    )
    displayed = ordered[:VIEW_CAP]
    filtered = total_before_cap > VIEW_CAP
    displayed_set = set(displayed)

    # 节点富化：route_state + level_tags
    nodes_out = []
    for cid in displayed:
        info = node_info.get(cid) or {
            "concept_id": cid, "canonical_name": cid,
            "explore_count": 0, "understood": False,
        }
        level_tags = sorted(n for n, seeds in seeds_by_level.items() if cid in seeds)
        if cid in _passed_targets(seeds_by_level, passed_levels) or info["understood"]:
            route_state = "mastered"
        elif level_tags:
            route_state = "route_touched"
        else:
            route_state = "untouched"
        nodes_out.append({
            "concept_id": cid,
            "canonical_name": info["canonical_name"],
            "explore_count": info["explore_count"],
            "understood": info["understood"],
            "route_state": route_state,
            "level_tags": level_tags,
        })

    # 边：展示节点间 user_click；cross-links（co_occurrence）仅 L4（R9）
    cross_links = level_index == 4
    allowed_origins = {"user_click", "co_occurrence"} if cross_links else {"user_click"}
    edges_out = [
        {"edge_id": e["edge_id"], "source_id": e["source_id"],
         "target_id": e["target_id"], "relation_type": e["relation_type"],
         "origin": e["origin"]}
        for e in (g.get("edges") or [])
        if e["origin"] in allowed_origins
        and e["source_id"] in displayed_set and e["target_id"] in displayed_set
    ]

    return {
        "project_id": project_id, "level_index": level_index,
        "cross_links": cross_links, "levels": levels_out,
        "nodes": nodes_out, "edges": edges_out,
        "filtered": filtered, "total_before_cap": total_before_cap,
    }


def _passed_targets(seeds_by_level: dict[int, set[str]],
                    passed_levels: set[int]) -> set[str]:
    """passed 层目标概念全集（mastered 判据之一）。"""
    out: set[str] = set()
    for n in passed_levels:
        out |= seeds_by_level.get(n, set())
    return out
