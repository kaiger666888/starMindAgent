"""route_planner：S7 planning 阶段 —— 依 LEARNING-SCIENCE R1–R5 生成四层探索路线。

数据流（ARCHITECTURE §Exploration Route Design）：
  P4 产物（报告 md / project_module.summary+mechanisms / project_file / 项目概念图）
    → LLM 规划（1 次调用，重试 ≤2、2s 退避、空正文重试）→ validate_route_plan 钳制
    → LLM 不可达/解析失败 → build_template_route 静态兜底（ORCH-6：路线永远可生成）
    → explore_route(planner='llm'|'template') + explore_route_level ×4 落库（幂等门 ORCH-4）。

- 零推理模块级依赖：app.inference 仅在函数体内惰性 import（对齐 P2/P4 ingest 包约定，
  模块级 grep 不到 app.inference 导入）。
- 不写 stage_progress —— 那是 runner 的领地（对齐 _stage_embedding 模式）。
- 幂等：explore_route.project_id 唯一；已存在直接返回，并发双跑撞 uq_route_project
  捕 IntegrityError 视为已存在，绝不产生第二份路线（重跑不重复，MH-3）。
"""
from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select

from app.db import session_scope
from app.models.tables import (
    CodeProject, ConceptEdge, ConceptNode, ExploreRoute, ExploreRouteLevel,
    LearningMaterial, ProjectFile, ProjectModule,
)

log = logging.getLogger(__name__)

# R2/R3/R4：级名 / 问题类型矩阵 / 答案长度帽（LEARNING-SCIENCE 硬规范）
LEVEL_SPECS = {
    1: ("全景鸟瞰", frozenset({"what", "where", "why"}), 500),
    2: ("架构地图", frozenset({"what", "where", "how", "why"}), 500),
    3: ("关键机制", frozenset({"how", "why", "what-if"}), 800),
    4: ("细节精通", frozenset({"tradeoff", "why", "what-if", "learner"}), 800),
}
# 每级默认 q_type（LLM 给了矩阵外类型 / 纯字符串问题时归一到此）
_LEVEL_DEFAULT_TYPE = {1: "what", 2: "how", 3: "how", 4: "tradeoff"}
MIN_Q, MAX_Q, MAX_CONCEPTS = 3, 5, 4
_RETRY_BACKOFF_S = 2.0  # LLM 重试退避（测试 monkeypatch 为 0 提速）

# 缺层/缺题时从该级类型模板池补足（q_type 全部落在该级矩阵内）
_LEVEL_Q_TEMPLATES = {
    1: [("what", "这个系统解决什么问题？技术栈与架构风格是什么？"),
        ("where", "系统由哪些模块组成？边界在哪？"),
        ("why", "为什么要这样划分模块，而不是做成一整块？")],
    2: [("how", "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？"),
        ("where", "各模块的职责边界在哪里？"),
        ("how", "模块之间靠什么协议或数据结构衔接？")],
    3: [("how", "一次典型请求/调用从入口到落点经过哪些模块与环节？"),
        ("why", "核心机制为什么这样设计？"),
        ("what-if", "如果去掉这个机制，系统会发生什么？")],
    4: [("tradeoff", "这个工程里最值得权衡的设计取舍是什么？"),
        ("why", "为什么选择这个实现而非更简单的方案？"),
        ("what-if", "如果把某个模块的职责挪到别处会怎样？")],
}
# R5.4 级首 pretest 固定池（激活先验；UI 明示「猜错就是任务的一部分」）
_PRETEST_POOL = {
    1: "在开始前先猜猜：这个系统最核心的模块是哪一个？",
    2: "在开始前先猜猜：哪两个模块之间的依赖最重？",
    3: "在开始前先猜猜：一次典型请求会经过哪几个模块？",
    4: "在开始前先猜猜：这个设计最大的代价是什么？",
}
_L4_PRIMARY = {"text": "这个工程里你最想深挖的设计取舍是什么？（输入你自己的问题）",
               "q_type": "learner", "role": "primary"}

_SYSTEM = (
    "你是认知心理学导向的探索路线规划师。依据以下硬规范（R1–R5），为刚导入的代码工程"
    "生成一条由浅入深的四层探索路线。只输出 JSON 数组，不要解释、不要 markdown 围栏。\n\n"
    "R1 恰好 4 级：L1 全景鸟瞰 → L2 架构地图 → L3 关键机制 → L4 细节精通。\n"
    "R2 每级 3–5 个问题：1 个主线（数组第一个）+ 2–4 个支线；层内 dependency-first："
    "先主流程 entry→core，后周边支撑。\n"
    "R4 问题类型矩阵（q_type 只能取）：L1: what/where/why；L2: what/where/how/why；"
    "L3: how/why/what-if；L4: tradeoff/why/what-if/learner。"
    "L4 主线固定为「这个工程里你最想深挖的设计取舍是什么？（输入你自己的问题）」q_type=learner。\n"
    "R3 每级 target_concept_names ≤4 个，只能从给定概念清单里选（名字与清单一致）。\n"
    "R5.3 每级 teaser_question（级尾好奇缺口，锚定上一级概念）：「你已知道A负责X；但它是如何与B协作的？」\n"
    "R5.4 每级 pretest_question（级首自测，激活先验）：「在开始前先猜猜：…」\n\n"
    "每层输出形状：{\"level_index\": 1到4, \"title\": 层名, "
    "\"questions\": [{\"text\": 问句, \"q_type\": 类型}（3-5 个，第一个是主线）], "
    "\"target_concept_names\": [\"概念名\"], "
    "\"teaser_question\": {\"text\": …}, \"pretest_question\": {\"text\": …}}"
)


# ---------------------------------------------------------------------------
# 纯函数：形状归一 / 钳制
# ---------------------------------------------------------------------------

def _mechanism_names(mechanisms) -> list[str]:
    """A3 双形状容错：元素为 dict 取 name，为 str 直用；去空去重保序。"""
    names: list[str] = []
    for m in mechanisms or []:
        name = m.get("name") if isinstance(m, dict) else m
        if isinstance(name, str) and name.strip() and name not in names:
            names.append(name.strip())
    return names


def _concept_index(concepts: list[dict]) -> dict[str, str]:
    """{lower(canonical_name/alias): concept_id} 大小写不敏感匹配索引。"""
    idx: dict[str, str] = {}
    for c in concepts or []:
        cid = str(c.get("concept_id") or "")
        if not cid:
            continue
        for n in [c.get("canonical_name") or "", *(c.get("aliases") or [])]:
            k = str(n).strip().lower()
            if k and k not in idx:
                idx[k] = cid
    return idx


def _resolve_concepts(names, concepts) -> tuple[list[str], list[str]]:
    """LLM 概念名 → (target_concept_ids, target_concept_names)。

    按 canonical_name/aliases 大小写不敏感匹配；未匹配的 LLM 名照收进 names
    （target_concept_names 冗余列保证前端永不空白）；>MAX_CONCEPTS 裁到 4。
    """
    idx = _concept_index(concepts)
    ids: list[str] = []
    names_out: list[str] = []
    for n in names or []:
        if not isinstance(n, str) or not n.strip():
            continue
        clean = n.strip()
        cid = idx.get(clean.lower())
        if cid and cid not in ids:
            ids.append(cid)
        if clean not in names_out:
            names_out.append(clean)
    return ids[:MAX_CONCEPTS], names_out[:MAX_CONCEPTS]


def _clamp_questions(raw_qs, level_index: int) -> list[dict]:
    """每层问题钳制（R2）：dict 归一 / index0 强制 primary / 裁 5 保主线 / 缺 3 补模板。"""
    allowed = LEVEL_SPECS[level_index][1]
    dflt = _LEVEL_DEFAULT_TYPE[level_index]
    qs: list[dict] = []
    for q in raw_qs or []:
        if isinstance(q, str):
            q = {"text": q}
        if not isinstance(q, dict):
            continue
        text = str(q.get("text") or "").strip()
        if not text:
            continue
        q_type = q.get("q_type")
        qs.append({"text": text,
                   "q_type": q_type if q_type in allowed else dflt,
                   "role": q.get("role") if q.get("role") in ("primary", "fork") else None})
    if not qs:
        return []
    # index 0 强制 primary；其余未标注 → fork
    qs[0]["role"] = "primary"
    for q in qs[1:]:
        if q["role"] is None:
            q["role"] = "fork"
    # >MAX_Q 裁到 5（保 primary：主线必留）
    if len(qs) > MAX_Q:
        primary = qs[0]
        kept = [primary]
        for q in qs:
            if len(kept) >= MAX_Q:
                break
            if q is not primary:
                kept.append(q)
        qs = kept
    # <MIN_Q 从该级类型模板池补足到 3（不与既有问句重复）
    existing = {q["text"] for q in qs}
    for qt, text in _LEVEL_Q_TEMPLATES[level_index]:
        if len(qs) >= MIN_Q:
            break
        if text not in existing:
            qs.append({"text": text, "q_type": qt, "role": "fork"})
            existing.add(text)
    for i, q in enumerate(qs):
        q["index"] = i
    return qs


def _teaser_text(prev: dict | None, cur_names: list[str], cur_title: str) -> str:
    """R5.3 级尾 curiosity gap 兜底模板（锚定上级概念；缺名回退级标题）。"""
    if prev is None:
        prev_anchor, prev_title = "这份报告", "系统全景"
    else:
        names = prev.get("target_concept_names") or []
        prev_title = prev.get("title") or "上一层"
        prev_anchor = names[0] if names else prev_title
    cur_anchor = (cur_names[0] if cur_names else "") or cur_title or "下一层"
    return f"你已知道{prev_anchor}负责{prev_title}；但它是如何与{cur_anchor}协作的？"


def _template_level_skeletons(missing: list[int]) -> dict[int, dict]:
    """缺层骨架（从级类型模板池补，validate 的 3 层→4 层路径）。"""
    out: dict[int, dict] = {}
    for n in missing:
        out[n] = {"level_index": n,
                  "title": f"L{n} {LEVEL_SPECS[n][0]}",
                  "questions": [{"text": t, "q_type": qt} for qt, t in _LEVEL_Q_TEMPLATES[n]]}
    return out


def validate_route_plan(raw: list[dict], concepts: list[dict]) -> list[dict]:
    """LLM 路线钳制器（钳制而非拒收）——R1–R5 帽的单点实现。

    - 重排 level_index 为 1..4：恰 4 层直用；<4 层缺层从模板池补；>4 层的问题并入 L4 后丢弃。
    - 每层问题经 _clamp_questions（形状归一/裁 5/补 3/类型钳制）。
    - 概念经 _resolve_concepts（匹配 id + names 冗余，裁 4）。
    - teaser/pretest 缺失 → 模板补齐；guiding_question 恒等 questions[0].text。
    """
    levels: dict[int, dict] = {}
    extras: list[dict] = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        try:
            idx = int(item.get("level_index"))
        except (TypeError, ValueError):
            continue
        if idx in levels:  # 重复层号先到先得
            continue
        if 1 <= idx <= 4:
            levels[idx] = item
        else:
            extras.append(item)
    if extras:  # 超出层的问题并入 L4 后丢弃
        l4 = levels.setdefault(4, {"level_index": 4})
        merged = list(l4.get("questions") or [])
        for item in extras:
            merged.extend(item.get("questions") or [])
        l4["questions"] = merged
    if len(levels) < 4:
        levels.update(_template_level_skeletons([n for n in (1, 2, 3, 4) if n not in levels]))

    out: list[dict] = []
    prev: dict | None = None
    for n in (1, 2, 3, 4):
        item = levels[n]
        spec_name = LEVEL_SPECS[n][0]
        title = str(item.get("title") or "").strip() or f"L{n} {spec_name}"
        qs = _clamp_questions(item.get("questions"), n)
        if not qs:  # 防御：全空问题也必须产出非空问题（MH-2 空输入安全）
            qs = _clamp_questions([t for _qt, t in _LEVEL_Q_TEMPLATES[n]], n)
        ids, names = _resolve_concepts(item.get("target_concept_names"), concepts)
        teaser = item.get("teaser_question")
        if not (isinstance(teaser, dict) and str(teaser.get("text") or "").strip()):
            teaser = {"text": _teaser_text(prev, names, title)}
        pretest = item.get("pretest_question")
        if not (isinstance(pretest, dict) and str(pretest.get("text") or "").strip()):
            pretest = {"text": _PRETEST_POOL[n], "q_type": "what"}
        out.append({
            "level_index": n, "title": title,
            "guiding_question": qs[0]["text"],
            "questions": qs,
            "target_concept_ids": ids, "target_concept_names": names,
            "teaser_question": teaser, "pretest_question": pretest,
            "answer_len_cap": LEVEL_SPECS[n][2],
        })
        prev = out[-1]
    return out


# ---------------------------------------------------------------------------
# 静态模板兜底（ORCH-6：LLM 全灭时路线仍可生成，空输入安全）
# ---------------------------------------------------------------------------

def _md_headings(report_md: str) -> list[str]:
    """报告 md 的 ##/# 标题（跳过首个 h1 总标题），保序。"""
    out: list[str] = []
    for line in (report_md or "").splitlines():
        s = line.strip()
        if s.startswith("##"):
            h = s.lstrip("#").strip()
            if h:
                out.append(h)
        elif s.startswith("#") and not out:
            continue  # 首个 h1 是报告总标题，不当小节
    return out


def build_template_route(report_md: str, modules: list[dict], files: list[dict],
                         concepts: list[dict]) -> list[dict]:
    """静态模板路线（MH-2）：L1 源报告章节 / L2 源模块清单 / L3 源 mechanisms /
    L4 源最弱覆盖文件 + learner 主线。空输入也必须产出 4 层非空问题。

    输出直接过 validate_route_plan 的补齐分支（teaser/pretest/帽单点实现）。
    """
    headings = _md_headings(report_md)[:2]
    l1_qs: list[dict] = [
        {"text": "这个系统解决什么问题？技术栈与架构风格是什么？", "q_type": "what", "role": "primary"},
    ]
    l1_qs += [{"text": f"报告「{h}」一节讲了什么？", "q_type": "what", "role": "fork"}
              for h in headings]
    l1_qs.append({"text": "系统由哪些模块组成？边界在哪？", "q_type": "where", "role": "fork"})

    mods = sorted(modules or [], key=lambda m: -(int(m.get("file_count") or 0)))
    top_mods = mods[:3]
    l2_qs: list[dict] = [
        {"text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？", "q_type": "how", "role": "primary"},
    ]
    if top_mods:
        l2_qs += [{"text": f"{m.get('module_path')} 模块的职责是什么？它与哪些模块有依赖？",
                   "q_type": "where", "role": "fork"} for m in top_mods]
    else:
        l2_qs += [{"text": "核心模块的职责是什么？它与哪些模块有依赖？（模块清单尚未就绪，先从报告找线索）",
                   "q_type": "where", "role": "fork"},
                  {"text": "这份工程大致可以划分成哪几个模块？", "q_type": "what", "role": "fork"}]

    mech_names: list[str] = []
    for m in modules or []:
        for name in _mechanism_names(m.get("mechanisms")):
            if name not in mech_names:
                mech_names.append(name)
    l3_qs: list[dict] = [
        {"text": "一次典型请求/调用从入口到落点经过哪些模块与环节？", "q_type": "how", "role": "primary"},
    ]
    l3_qs += [{"text": f"{mech} 机制是如何实现的？为什么需要它？", "q_type": "how", "role": "fork"}
              for mech in mech_names[:3]]

    l4_qs: list[dict] = [dict(_L4_PRIMARY)]
    weak = [f for f in (files or [])
            if (not f.get("is_summarized")) or not str(f.get("summary") or "").strip()]
    pool = weak if weak else list(files or [])
    top_weak = sorted(pool, key=lambda f: -(int(f.get("size_bytes") or 0)))[:2]
    if top_weak:
        l4_qs += [{"text": f"如果把 {f.get('rel_path')} 的职责挪到别处会怎样？这个设计的代价是什么？",
                   "q_type": "what-if", "role": "fork"} for f in top_weak]
    else:
        l4_qs.append({"text": "如果把系统里最核心的模块拆成两个会怎样？代价与收益是什么？",
                      "q_type": "what-if", "role": "fork"})

    raw = [
        {"level_index": 1, "title": f"L1 {LEVEL_SPECS[1][0]}", "questions": l1_qs},
        {"level_index": 2, "title": f"L2 {LEVEL_SPECS[2][0]}", "questions": l2_qs},
        {"level_index": 3, "title": f"L3 {LEVEL_SPECS[3][0]}", "questions": l3_qs},
        {"level_index": 4, "title": f"L4 {LEVEL_SPECS[4][0]}", "questions": l4_qs},
    ]
    return validate_route_plan(raw, concepts)


# ---------------------------------------------------------------------------
# LLM 规划（惰性导入，重试范本照抄 learning/service._llm_refine_concepts）
# ---------------------------------------------------------------------------

def _llm_user_prompt(report_md: str, modules: list[dict], files: list[dict],
                     concepts: list[dict]) -> str:
    """user 段：报告标题结构（≤2000 字符）+ 模块清单（≤20）+ 概念名（≤30）+ 未摘要文件 top10。"""
    heads = _md_headings(report_md)
    head_lines = [f"- {h}" for h in heads] or ["- （无小节标题）"]
    first_para = next((ln.strip() for ln in (report_md or "").splitlines() if ln.strip()), "")
    report_section = (
        "# 报告标题结构\n" + "\n".join(head_lines)
        + f"\n首行摘要：{first_para[:200]}"
    )[:2000]  # 报告标题结构段 ≤2000 字符（R 输入预算）

    lines: list[str] = ["\n# 模块清单（module_path | 文件数 | 职责摘要 | 机制名）"]

    lines.append("\n# 模块清单（module_path | 文件数 | 职责摘要 | 机制名）")
    for m in (modules or [])[:20]:
        mech = "、".join(_mechanism_names(m.get("mechanisms"))[:5])
        lines.append(f"- {m.get('module_path')} | {m.get('file_count', 0)} | "
                     f"{str(m.get('summary') or '')[:160]} | {mech}")
    if not modules:
        lines.append("- （无模块行）")

    lines.append("\n# 概念清单（target_concept_names 只能从中选）")
    cnames = [str(c.get("canonical_name") or "").strip() for c in (concepts or [])]
    cnames = [c for c in cnames if c][:30]
    lines.append("、".join(cnames) if cnames else "（项目概念尚未入图，可留空）")

    unsummarized = [f.get("rel_path") for f in (files or [])
                    if not f.get("is_summarized")][:10]
    lines.append("\n# 未摘要文件（L4 可选下钻对象）")
    lines += [f"- {p}" for p in unsummarized] or ["- （无）"]
    return report_section + "\n" + "\n".join(lines)


async def _llm_plan(report_md: str, modules: list[dict], files: list[dict],
                    concepts: list[dict]) -> str | None:
    """1 次 complete_text（重试 ≤2、2s 退避、空正文重试）→ 原始文本；全败 None。"""
    from app.inference.backend import default_backend  # 惰性：ingest 模块级零推理依赖

    backend = default_backend()
    user = _llm_user_prompt(report_md, modules, files, concepts)
    for attempt in range(3):
        try:
            raw = await backend.complete_text(_SYSTEM, user, timeout=240.0, max_tokens=8000)
            if not raw or not raw.strip():
                # 网关偶发 thinking leak：思考吃光 max_tokens、正文 0 字，重试通常恢复
                log.warning("route plan got empty body (attempt %d)", attempt + 1)
                continue
            return raw
        except Exception as e:  # noqa: BLE001 —— 任何 LLM 异常都降级模板兜底（ORCH-6）
            log.warning("route plan attempt %d failed: %s: %s", attempt + 1, type(e).__name__, e)
            if attempt < 2:
                await asyncio.sleep(_RETRY_BACKOFF_S)
    return None


# ---------------------------------------------------------------------------
# 编排入口（runner S7 调用；不写 stage_progress）
# ---------------------------------------------------------------------------

async def plan_route(project_id: str, cancel_check=lambda: False) -> str:
    """规划并落库四层路线，返回 'llm' | 'template' | 'cancelled'。

    - 幂等门（ORCH-4）：已有 explore_route 直接 return（调用方无法区分来源也无妨，
      重跑不许产生第二份）。
    - LLM 失败/解析空 → 静态模板兜底，planner='template'（MH-2）。
    - 并发双跑撞 uq_route_project → 捕 IntegrityError 视为已存在，不抛。
    """
    from sqlalchemy.exc import IntegrityError

    async with session_scope() as s:
        existing = (await s.execute(
            select(ExploreRoute.route_id).where(ExploreRoute.project_id == project_id)
        )).scalar_one_or_none()
    if existing is not None:
        return "llm"

    # —— 取数（一次 session）——
    report_md = ""
    session_id: str | None = None
    modules: list[dict] = []
    files: list[dict] = []
    concepts: list[dict] = []
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one_or_none()
        if proj is None:
            raise ValueError(f"code_project not found: {project_id}")
        session_id = str(proj.session_id) if proj.session_id else None
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == proj.material_id)
        )).scalar_one_or_none()
        report_md = mat.content if mat is not None else ""
        mod_rows = (await s.execute(
            select(ProjectModule).where(ProjectModule.project_id == project_id)
                .order_by(ProjectModule.module_path)
        )).scalars().all()
        modules = [{"module_path": m.module_path, "file_count": m.file_count,
                    "summary": m.summary or "", "mechanisms": list(m.mechanisms or [])}
                   for m in mod_rows]
        file_rows = (await s.execute(
            select(ProjectFile.rel_path, ProjectFile.is_summarized, ProjectFile.size_bytes,
                   ProjectFile.chunk_count, ProjectFile.summary)
            .where(ProjectFile.project_id == project_id)
        )).all()
        files = [{"rel_path": r.rel_path, "is_summarized": r.is_summarized,
                  "size_bytes": r.size_bytes, "chunk_count": r.chunk_count,
                  "summary": r.summary} for r in file_rows]
        if session_id:
            # A4：项目概念 = 项目 session 概念边触达的节点（concept_node 无 session_id 列）
            from sqlalchemy import or_
            rows = (await s.execute(
                select(ConceptNode.concept_id, ConceptNode.canonical_name, ConceptNode.aliases)
                .join(ConceptEdge,
                      or_(ConceptEdge.source_id == ConceptNode.concept_id,
                          ConceptEdge.target_id == ConceptNode.concept_id))
                .where(ConceptEdge.session_id == session_id)
                .distinct().limit(30)
            )).all()
            concepts = [{"concept_id": str(r.concept_id), "canonical_name": r.canonical_name,
                         "aliases": list(r.aliases or [])} for r in rows]

    if cancel_check():
        return "cancelled"

    # —— LLM 尝试 → 钳制；全灭 → 模板兜底（ORCH-6）——
    levels: list[dict] | None = None
    try:
        raw_text = await _llm_plan(report_md, modules, files, concepts)
        if cancel_check():
            return "cancelled"
        if raw_text:
            from app.ingest.llm_gateway import parse_json_array  # ingest 包内通用容错解析
            raw = parse_json_array(raw_text)
            if raw:
                levels = validate_route_plan(raw, concepts)
    except Exception as e:  # noqa: BLE001 —— 解析/钳制任何异常都降级模板
        log.warning("route llm planning degraded to template: %s: %s", type(e).__name__, e)
        levels = None
    if not levels:
        levels = build_template_route(report_md, modules, files, concepts)
        planner, rationale = "template", "静态模板路线（LLM 不可达时的兜底，仍满足 R1–R5 帽）"
    else:
        planner, rationale = "llm", "LLM 依 LEARNING-SCIENCE R1–R5 规划的四层探索路线"

    # —— 落库（一个 session；唯一约束兜底并发双跑）——
    try:
        async with session_scope() as s:
            route = ExploreRoute(project_id=project_id, plan_version=1,
                                 rationale=rationale, planner=planner)
            s.add(route)
            await s.flush()
            for lv in levels:
                n = lv["level_index"]
                s.add(ExploreRouteLevel(
                    route_id=route.route_id, level_index=n,
                    title=lv.get("title") or f"L{n} {LEVEL_SPECS[n][0]}",
                    guiding_question=lv["guiding_question"],
                    target_concept_ids=list(lv["target_concept_ids"]),
                    target_concept_names=list(lv["target_concept_names"]),
                    payload={
                        "questions": lv["questions"],
                        "teaser_question": lv["teaser_question"],
                        "pretest_question": lv["pretest_question"],
                        "answer_len_cap": lv["answer_len_cap"],
                        "started_qa": {},
                    },
                ))
        return planner
    except IntegrityError:
        # 并发双跑撞 uq_route_project：另一事务已落路线 → 视为已存在（幂等，不抛）
        log.info("route already exists for project %s (concurrent plan)", project_id)
        return "llm"
