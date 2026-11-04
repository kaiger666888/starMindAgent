"""synthesizer：S5 全景报告 + material/session/L0 落库链（SYN-02 + SYN-04 报告兜底）。

落库形状逐形状复刻 learning/service.import_markdown 的下游（material 行 + 项目 session
domain_tag='project:<slug>' + L0 QAStep depth=0 answer=报告原文 material_id），
但不调用 import_markdown 本身 —— 它会另建 material 行，而 P2 已建 content='' 的行。
report_ok 校验失败 retry-once，仍败 → build_template_report（永非空 —— SYN-04 兜底产物）。
"""
from __future__ import annotations

import logging
import re

from app.ingest import jobs
from app.ingest import llm_gateway as gw
from app.learning.service import _strip_markdown  # REUSED import 复用不复制

log = logging.getLogger(__name__)

REPORT_TITLE = "# 全景报告"
SECTION_TECH = "## 技术栈"
SECTION_ARCH = "## 架构地图"
SECTION_MECH = "## 关键机制"
SECTION_MODULES = "## 模块清单"
SECTION_READING = "## 阅读建议"
REPORT_SECTIONS = (SECTION_TECH, SECTION_ARCH, SECTION_MECH, SECTION_MODULES, SECTION_READING)

REPORT_SYSTEM = (
    "你是代码工程分析专家。请基于输入的模块清单/技术栈/规模统计，输出一份工程全景报告。"
    "输出 markdown 正文，固定五节二级标题（顺序固定）："
    "## 技术栈、## 架构地图、## 关键机制、## 模块清单、## 阅读建议。"
    "中文正文，不要用代码块包裹整份报告，模块清单用 markdown 表格呈现。"
)


def slugify(name: str) -> str:
    """name → domain slug：非 [a-z0-9] 折叠为 '-'，两端去 '-'；空/纯中文 → 'project'。"""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "project"


def project_domain_tag(name: str) -> str:
    return f"project:{slugify(name)}"


def detect_tech_stack(contents: dict[str, str]) -> dict:
    """纯函数确定性清单探测。

    package.json（deps+devDeps 键名）/ requirements.txt（行去版本）/
    pyproject.toml（dependencies 行）/ go.mod / Cargo.toml / pom.xml 存在即记录。
    返回 {"stacks": sorted 去重清单名, "languages": {ext: count}}（languages 按文件名
    扩展名计数；stage 层会用 project_file 行的 language 字段覆盖为语言计数）。
    """
    stacks: set[str] = set()
    langs: dict[str, int] = {}
    for rel, content in (contents or {}).items():
        base = rel.rsplit("/", 1)[-1].lower()
        ext = ("." + base.rsplit(".", 1)[1].lower()) if "." in base else "(noext)"
        langs[ext] = langs.get(ext, 0) + 1
        if base == "package.json":
            try:
                data = __import__("json").loads(re.sub(r"^\s*//.*$", "", content or "", flags=re.M) or "{}")
                for key in ("dependencies", "devDependencies"):
                    deps = data.get(key)
                    if isinstance(deps, dict):
                        stacks.update(str(k) for k in deps)
            except Exception:
                stacks.add("package.json")
        elif base == "requirements.txt":
            for line in (content or "").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                name = re.split(r"[<>=!~;\[\s]", line, 1)[0].strip()
                if name:
                    stacks.add(name)
        elif base == "pyproject.toml":
            stacks.add("pyproject")
            m = re.search(r"dependencies\s*=\s*\[([\s\S]*?)\]", content or "")
            if m:
                for item in re.findall(r'"([^"]+)"', m.group(1)):
                    name = re.split(r"[<>=!~;\[\s]", item, 1)[0].strip()
                    if name:
                        stacks.add(name)
        elif base == "go.mod":
            stacks.add("go")
        elif base == "cargo.toml":
            stacks.add("cargo")
        elif base == "pom.xml":
            stacks.add("maven")
    return {"stacks": sorted(stacks), "languages": dict(sorted(langs.items()))}


def build_template_report(name: str, modules: list[dict], tech: dict, stats: dict) -> str:
    """确定性模板报告：五节齐备，永非空 —— SYN-04 报告兜底产物。

    modules: [{module_path, file_count, summary, mechanisms}]（内部按 module_path sorted）。
    """
    mods = sorted(modules or [], key=lambda m: str(m.get("module_path", "")))
    tech = tech or {}
    stats = stats or {}
    lines: list[str] = [f"# {name} 全景报告（模板兜底）", ""]
    lines += [SECTION_TECH, ""]
    stacks = list(tech.get("stacks") or [])
    lines.append("、".join(stacks) if stacks
                 else "未探测到依赖清单（无 package.json/requirements.txt/pyproject.toml 等）。")
    langs = tech.get("languages") or {}
    if langs:
        lines.append("")
        lines.append("语言分布：" + "、".join(f"{k}×{v}" for k, v in langs.items()))
    lines += ["", SECTION_ARCH, ""]
    lines.append(
        f"工程共 {len(mods)} 个顶层模块、{int(stats.get('files', 0))} 个文件、"
        f"{int(stats.get('chunks', 0))} 个知识块；源码模块承载核心逻辑，docs 类目录承载文档。")
    lines += ["", SECTION_MECH, ""]
    mech_lines = [
        f"- {mech.get('name')}（{m.get('module_path')}）"
        for m in mods for mech in (m.get("mechanisms") or [])
        if isinstance(mech, dict) and mech.get("name")
    ]
    lines.extend(mech_lines if mech_lines
                 else ["- 模块机制清单为空（LLM 模块聚合不可用时的兜底状态）。"])
    lines += ["", SECTION_MODULES, ""]
    lines += ["| 模块 | 文件数 | 职责 |", "| --- | --- | --- |"]
    for m in mods:
        lines.append(
            f"| {m.get('module_path')} | {int(m.get('file_count', 0))} | "
            f"{(m.get('summary') or '').strip() or '-'} |")
    lines += ["", SECTION_READING, ""]
    lines += [
        "1. 先读 README 建立全局认知；",
        "2. 按上方模块清单逐模块浏览文件职责；",
        "3. 挑关键机制章节列出的机制下钻源码实现。",
        "",
    ]
    return "\n".join(lines)


def report_ok(md: str) -> bool:
    """LLM 报告质量门：≥3/5 节标题命中 且 len(md) ≥ 200。"""
    if not md or len(md) < 200:
        return False
    hits = sum(1 for sec in REPORT_SECTIONS if sec in md)
    return hits >= 3


async def ensure_project_session(project_id: str) -> str:
    """get-or-create 项目 QA session（domain_tag='project:<slug>'）+ 回填 code_project.session_id。

    幂等（S5/S6 共用）；code_project.session_id 非 NULL 直接返回。
    """
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import CodeProject, QASession

    async with session_scope() as s:
        row = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == project_id)
        )).scalar_one()
        if row.session_id:
            return str(row.session_id)
        sess = QASession(user_id=row.user_id, domain_tag=project_domain_tag(row.name))
        s.add(sess)
        await s.flush()
        row.session_id = sess.session_id
        return str(sess.session_id)


async def _module_rollups(project_id: str) -> list[dict]:
    """project_module rollups（sorted by module_path）。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import ProjectModule

    async with session_scope() as s:
        rows = (await s.execute(
            select(ProjectModule)
            .where(ProjectModule.project_id == project_id)
            .order_by(ProjectModule.module_path)
        )).scalars().all()
        return [
            {
                "module_path": r.module_path, "file_count": r.file_count,
                "summary": r.summary, "mechanisms": list(r.mechanisms or []),
            }
            for r in rows
        ]


def _build_report_user(name: str, modules: list[dict], tech: dict,
                       file_rows: list[dict], stats: dict) -> str:
    """LLM 报告输入（数据置于行内清单，供围栏约束）。"""
    lines = [f"工程名：{name}"]
    lines.append(f"技术栈探测：stacks={tech.get('stacks')}, languages={tech.get('languages')}")
    lines.append(f"规模：{int(stats.get('files', 0))} 文件 / {int(stats.get('chunks', 0))} 知识块")
    top20 = sorted(f["rel_path"] for f in file_rows)[:20]
    lines.append("top-20 文件：" + "、".join(top20))
    lines.append("模块清单（module_path | 文件数 | 职责 | 机制）：")
    for m in sorted(modules, key=lambda x: str(x.get("module_path", ""))):
        mechs = "、".join(
            str(mm.get("name")) for mm in (m.get("mechanisms") or []) if isinstance(mm, dict)
        ) or "-"
        lines.append(
            f"- {m.get('module_path')} | {int(m.get('file_count', 0))} | "
            f"{(m.get('summary') or '-').strip() or '-'} | {mechs}")
    return "\n".join(lines)


async def _ensure_l0(material_id: str, session_id: str, report: str, question: str) -> str | None:
    """L0 QAStep（depth=0 answer=报告原文 material_id）。幂等：同 session 已有 depth=0 行则跳过。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import QAStep

    async with session_scope() as s:
        existing = (await s.execute(
            select(QAStep).where(QAStep.session_id == session_id, QAStep.depth == 0)
        )).scalars().first()
        if existing is not None:
            return str(existing.qa_id)
        qa = QAStep(
            session_id=session_id, question=question, answer=report,
            status="waiting", depth=0, material_id=material_id,
        )
        s.add(qa)
        await s.flush()
        return str(qa.qa_id)


async def synth_stage(project_id: str, ctx: dict, *, cancel_check,
                      ledger, sem, progress_cb) -> dict:
    """S5 全景报告。永不抛 LLM 异常（retry-once → 模板兜底）；DB 异常仍向上抛。"""
    from sqlalchemy import select

    from app.db import session_scope
    from app.models.tables import LearningMaterial

    project = await jobs.get_project(project_id)
    if project is None:
        raise ValueError(f"code_project not found: {project_id}")
    material_id = project.material_id

    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == material_id)
        )).scalar_one()
        existing_content = mat.content or ""

    if existing_content.strip():
        # resume：报告已在 → 幂等补挂 session/L0（崩溃中断断点）→ 返回
        session_id = await ensure_project_session(project_id)
        await _ensure_l0(material_id, session_id, existing_content, project.name)
        return {"report_fallback": False, "report_chars": len(existing_content), "resumed": True}

    # —— 输入装配 ——
    file_rows = await jobs.load_file_rows_full(project_id)
    modules = await _module_rollups(project_id)
    entries = {getattr(e, "rel_path", None): e for e in (ctx.get("entries") or [])}
    contents: dict[str, str] = {}
    for r in file_rows:
        entry = entries.get(r["rel_path"])
        content = getattr(entry, "content", None) if entry is not None else None
        if not content:
            chunks = await jobs.load_file_head_chunks(material_id, r["rel_path"])
            content = "\n".join(chunks)
        contents[r["rel_path"]] = content or ""
    tech = detect_tech_stack(contents)
    # language 计数自 project_file 行（计划锁定口径）
    lang_count: dict[str, int] = {}
    for r in file_rows:
        key = r.get("language") or "(unknown)"
        lang_count[key] = lang_count.get(key, 0) + 1
    tech["languages"] = dict(sorted(lang_count.items()))
    stats = {"files": len(file_rows), "chunks": int(ctx.get("chunks", 0) or 0)}

    # —— LLM 报告（1 次逻辑调用，retry-once）——
    user = _build_report_user(project.name, modules, tech, file_rows, stats)
    report: str | None = None
    for _attempt in range(2):  # 首次 + retry-once（每次记账照扣）
        if cancel_check():
            return {"report_fallback": True, "report_chars": 0, "cancelled": True}
        raw = await gw.call_llm(ledger, REPORT_SYSTEM, user, sem=sem, max_tokens=8000)
        if raw and report_ok(raw):
            report = gw.strip_sentinels(raw).strip()
            break
    report_fallback = False
    if report is None:
        report = build_template_report(project.name, modules, tech, stats)
        report_fallback = True

    # —— 落库（复刻 import_markdown 下游形状，learning/service.py:60-84）——
    session_id = await ensure_project_session(project_id)
    content_plain = _strip_markdown(report)
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == material_id)
        )).scalar_one()
        mat.content = report
        mat.content_plain = content_plain
        mat.size_bytes = len(report.encode("utf-8"))
    await _ensure_l0(material_id, session_id, report, project.name)

    if progress_cb is not None:
        await progress_cb(report_fallback=report_fallback, llm_calls_used=ledger.used)
    return {"report_fallback": report_fallback, "report_chars": len(report)}
