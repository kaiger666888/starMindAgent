"""route_mastery：checkpoint 判分 / fading 降档 / 补救建议 纯函数（P6 Task 1，RTE-04）。

权威规格：.planning/research/LEARNING-SCIENCE.md §Route Design Specification R6
（3题≥2对通过、remediation 建议不锁死、fading 连续 2 层首轮过降档）。

- checkpoint 集 = 每层前 3 道引导问题（question index 0/1/2，P5 validator 保证每层
  3–5 题、index 恒定）。「对」= 该题 qa_step.checked == true（ReadingPane 手动勾选
  信号，零新写路径）【ORCH-1】——understood 是概念级信号，归 CLO-02 mastered 节点态，
  不参与判分（双信号会让「3题≥2对」不可解释）。
- fading 判据：first_pass = passed 且 payload.remediation 缺失（补救 fork 是「首轮
  未过」的唯一持久信号，代理裁定——用户未经 remediate 直接补勾会计首轮，语义见 PLAN
  「数据模型与规格裁定」节 Risk 5）。
- 本模块全部为纯函数（无 IO），DB 聚合见 get_route_mastery / collect_user_route_mastery
  （Task 3 追加）。
"""
from __future__ import annotations

CHECKPOINT_SLOTS = 3   # 每层前 3 道引导问题为 checkpoint 集（question index 0/1/2）
PASS_THRESHOLD = 2     # 「3题≥2对」（R6）

_FADING_INACTIVE = {"active": False, "based_on": []}


def checkpoint_score(started_qa: dict, qa_checked: dict,
                     slots: int = CHECKPOINT_SLOTS) -> int:
    """checkpoint 得分：|{i ∈ {0..slots-1} : started_qa[str(i)] 存在且 checked}|。

    started_qa: {question_index_str: qa_uuid}（P5 payload.started_qa 显式映射）；
    qa_checked: {qa_id_str: bool}（qa_step.checked 读侧批量映射）。
    >3 题只计前 3 槽（index 0/1/2 与启动顺序无关）。
    """
    started = started_qa or {}
    checked = qa_checked or {}
    score = 0
    for i in range(slots):
        qa_id = started.get(str(i))
        if qa_id and checked.get(str(qa_id)):
            score += 1
    return score


def compute_fading(levels_ctx: list[dict]) -> dict[int, dict]:
    """fading 降档表（RTE-04 / ROADMAP SC2）。

    入参按 level_index 升序（或乱序亦可，内部按键索引）：
      [{level_index, status, has_remediation}, ...]
    first_pass = status == "passed" 且 has_remediation 缺失。
    连续 2 个 first-pass 层（n-2、n-1）→ 第 n 层 {"active": True, "based_on": [n-2, n-1]}；
    否则 {"active": False, "based_on": []}。L1/L2 恒无 fading（前驱不足）。
    """
    by_idx = {ctx["level_index"]: ctx for ctx in (levels_ctx or [])}

    def _first_pass(idx: int) -> bool:
        ctx = by_idx.get(idx)
        return bool(ctx) and ctx.get("status") == "passed" and not ctx.get("has_remediation")

    out: dict[int, dict] = {}
    for n in by_idx:
        if n - 2 in by_idx and n - 1 in by_idx and _first_pass(n - 2) and _first_pass(n - 1):
            out[n] = {"active": True, "based_on": [n - 2, n - 1]}
        else:
            out[n] = dict(_FADING_INACTIVE)
    return out


def suggest_remediation(started_slot_count: int, score: int,
                        threshold: int = PASS_THRESHOLD) -> bool:
    """补救建议判定：前 3 槽已启动 ≥2 且 score < 2（建议而非闸门，从不锁死路线）。

    只启动 1 题说明学习者还在层内探索，不打扰；启动 ≥2 但未达线才提示「建议先修复」。
    """
    return started_slot_count >= 2 and score < threshold


# ---------------------------------------------------------------------------
# DB 聚合（P6 Task 3，CLO-01 / R8）——读侧派生确定性状态，读时现算永远新鲜
# ---------------------------------------------------------------------------

async def get_route_mastery(project_id: str) -> dict | None:
    """单项目路线掌握度画像（route 缺失 → None）。

    每层 {status: "open"|"mastered", checkpoint_score, fading, remediation, started}
    （open=derive 的 pending/active、mastered=passed；started 为 UI「有启动」● 态判据）；
    顶层 {project_id, name, planner, levels, levels_passed, route_complete,
    first_pass_streak}。
    """
    from sqlalchemy import select

    from app.db import session_scope
    from app.learning.route_service import derive_level_status
    from app.models.tables import CodeProject, ExploreRoute, ExploreRouteLevel, QAStep

    async with session_scope() as s:
        route = (await s.execute(
            select(ExploreRoute).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
        if route is None:
            return None
        proj = (await s.execute(
            select(CodeProject.name).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        levels = (await s.execute(
            select(ExploreRouteLevel)
            .where(ExploreRouteLevel.route_id == route.route_id)
            .order_by(ExploreRouteLevel.level_index)
        )).scalars().all()

        all_qa_ids = {str(v) for lv in levels
                      for v in ((lv.payload or {}).get("started_qa") or {}).values()}
        qa_checked: dict[str, bool] = {}
        if all_qa_ids:
            rows = (await s.execute(
                select(QAStep.qa_id, QAStep.checked).where(QAStep.qa_id.in_(all_qa_ids))
            )).all()
            qa_checked = {str(r.qa_id): bool(r.checked) for r in rows}

        levels_out: dict[str, dict] = {}
        ctx: list[dict] = []
        levels_passed = 0
        for lv in levels:
            payload = dict(lv.payload or {})
            started = {str(k): str(v)
                       for k, v in (payload.get("started_qa") or {}).items()}
            derived = derive_level_status(started, qa_checked)
            if derived == "passed":
                levels_passed += 1
            has_remediation = bool(payload.get("remediation"))
            ctx.append({"level_index": lv.level_index, "status": derived,
                        "has_remediation": has_remediation})
            levels_out[str(lv.level_index)] = {
                "status": "mastered" if derived == "passed" else "open",
                "checkpoint_score": checkpoint_score(started, qa_checked),
                "fading": None,        # fading_map 第二遍填充
                "remediation": payload.get("remediation"),
                "started": bool(started),
            }

    fading_map = compute_fading(ctx)
    for n, out in levels_out.items():
        out["fading"] = fading_map.get(int(n), {"active": False, "based_on": []})
    # first_pass_streak：从头数连续首轮过层数（与 compute_fading 的前缀语义一致）
    streak = 0
    for c in ctx:
        if c["status"] == "passed" and not c["has_remediation"]:
            streak += 1
        else:
            break
    return {
        "project_id": project_id,
        "name": proj or "",
        "planner": route.planner,
        "levels": levels_out,
        "levels_passed": levels_passed,
        "route_complete": levels_passed == 4,
        "first_pass_streak": streak,
    }


async def collect_user_route_mastery(user_id: str) -> dict:
    """用户全项目路线掌握度聚合：{project_id: get_route_mastery 形状 | {name, route: false}}。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import CodeProject, ExploreRoute

    async with session_scope() as s:
        projects = (await s.execute(
            select(CodeProject)
            .where(CodeProject.user_id == user_id)
            .order_by(CodeProject.created_at)
        )).scalars().all()
        with_route = {str(r.project_id) for r in (
            await s.execute(select(ExploreRoute.project_id))).all()}

    out: dict = {}
    for p in projects:
        pid = str(p.project_id)
        if pid in with_route:
            mastery = await get_route_mastery(pid)
            if mastery is not None:
                out[pid] = mastery
                continue
        out[pid] = {"name": p.name or "", "route": False}
    return out
