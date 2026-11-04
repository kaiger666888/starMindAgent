"""synthesizer 测试（Task 3，全 hermetic）：slugify/清单探测/模板报告/质量门边界 /
LLM 报告路径 / retry-once / 全炸兜底 / 落库链形状 / 幂等。

直接调 synth_stage 或其纯函数，不经 runner（mem_db + fake_llm 夹具）。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import func, select

from tests.conftest import FAKE_REPORT_MD

GOOD_REPORT = FAKE_REPORT_MD.strip()  # synth_stage 落库前 strip
from app.db import session_scope
from app.ingest import jobs, synthesizer as syn
from app.ingest.llm_gateway import BudgetLedger
from app.ingest.walker import FileEntry
from app.models.tables import (
    CodeProject,
    LearningMaterial,
    ProjectFile,
    ProjectModule,
    QASession,
    QAStep,
)


# —— 夹具辅助 ——

def _entry(rel: str, content: str, module: str = "src", lang: str | None = "python") -> FileEntry:
    return FileEntry(rel_path=rel, module_path=module, language=lang,
                     size_bytes=len(content.encode("utf-8")), sha1="b" * 40,
                     content=content, encoding="utf-8")


async def _seed_project(mem_db, *, with_modules=True):
    """建 project + 文件行 + 模块 rollup。返回 (pid, mid, entries)。"""
    pid, mid = await jobs.create_project("default", "mini-repo", "zip", "memory")
    files = [
        _entry("package.json", '{"dependencies": {"fastapi": "^0.110"}}', module=".", lang=None),
        _entry("requirements.txt", "# 注释\nfastapi>=0.110\nuvicorn\n", module=".", lang=None),
        _entry("src/core/engine.py", '"""引擎。"""\n' + "\n".join(f"v{i}=1" for i in range(40))),
        _entry("src/util/helpers.js", "// helpers\n" + "\n".join(f"var v{i}=1;" for i in range(40)),
               module="src/util", lang="javascript"),
    ]
    async with session_scope() as s:
        for e in files:
            s.add(ProjectFile(project_id=pid, rel_path=e.rel_path, module_path=e.module_path,
                              language=e.language, size_bytes=e.size_bytes, sha1=e.sha1,
                              chunk_count=1, summary=f"摘要 {e.rel_path}", is_summarized=True))
        if with_modules:
            s.add(ProjectModule(project_id=pid, module_path=".", file_count=2,
                                summary="根目录：清单文件", mechanisms=[]))
            s.add(ProjectModule(project_id=pid, module_path="src", file_count=2,
                                summary="源码模块", mechanisms=[{"name": "引擎调度", "files": ["src/core/engine.py"]}]))
        await s.flush()
    return pid, mid, files


class _Progress:
    def __init__(self):
        self.calls: list[dict] = []

    async def __call__(self, **kv):
        self.calls.append(kv)


async def _run_stage(pid, ctx, *, ledger=None, cancel=None):
    cb = _Progress()
    out = await syn.synth_stage(
        pid, ctx, cancel_check=cancel or (lambda: False),
        ledger=ledger or BudgetLedger(total=50),
        sem=None, progress_cb=cb)
    return out, cb


async def _material(pid):
    project = await jobs.get_project(pid)
    async with session_scope() as s:
        mat = (await s.execute(
            select(LearningMaterial).where(LearningMaterial.material_id == project.material_id)
        )).scalar_one()
        return dict(content=mat.content, content_plain=mat.content_plain,
                    size_bytes=mat.size_bytes)


# —— slugify 决策表 ——

def test_slugify_decision_table():
    assert syn.slugify("My App!") == "my-app"
    assert syn.slugify("") == "project"
    assert syn.slugify("纯中文工程") == "project"      # 中文名兜底
    assert syn.slugify("Mini Repo v2.0") == "mini-repo-v2-0"
    assert syn.slugify("---***---") == "project"
    assert syn.project_domain_tag("mini-repo") == "project:mini-repo"


# —— detect_tech_stack ——

def test_detect_tech_stack_manifests_sorted():
    contents = {
        "package.json": json.dumps({
            "dependencies": {"react": "^18", "axios": "^1"},
            "devDependencies": {"vitest": "^1"},
        }),
        "requirements.txt": "# 注释\nfastapi>=0.110\nuvicorn[standard]==0.30\n\n",
        "src/app.py": "print('no manifest here')",
    }
    tech = syn.detect_tech_stack(contents)
    assert tech["stacks"] == sorted(tech["stacks"]), "stacks 必须 sorted"
    assert set(tech["stacks"]) == {"react", "axios", "vitest", "fastapi", "uvicorn"}
    assert tech["languages"] == {".json": 1, ".py": 1, ".txt": 1}


def test_detect_tech_stack_go_cargo_pom_presence():
    tech = syn.detect_tech_stack({"go.mod": "module x", "Cargo.toml": "[package]",
                                  "pom.xml": "<project/>"})
    assert set(tech["stacks"]) == {"go", "cargo", "maven"}
    assert syn.detect_tech_stack({}) == {"stacks": [], "languages": {}}


# —— build_template_report / report_ok ——

def test_build_template_report_five_sections():
    modules = [
        {"module_path": "src", "file_count": 2, "summary": "源码模块",
         "mechanisms": [{"name": "引擎调度", "files": ["src/core/engine.py"]}]},
        {"module_path": ".", "file_count": 2, "summary": "根清单", "mechanisms": []},
    ]
    tech = {"stacks": ["fastapi"], "languages": {"python": 3}}
    report = syn.build_template_report("mini-repo", modules, tech, {"files": 4, "chunks": 9})
    assert syn.report_ok(report), "模板报告必须过质量门（五节齐 + ≥200 字）"
    for sec in syn.REPORT_SECTIONS:
        assert sec in report
    assert "| src | 2 | 源码模块 |" in report, "模块清单行含 file_count+summary"
    assert "- 引擎调度（src）" in report


def test_report_ok_boundaries():
    good = syn.build_template_report("p", [], {"stacks": [], "languages": {}}, {})
    assert syn.report_ok(good) is True
    # 缺节（仅 2 节命中）→ False
    two_secs = (good.replace(syn.SECTION_MECH, "## 其他")
                    .replace(syn.SECTION_READING, "## 其他2")
                    .replace(syn.SECTION_ARCH, "## 其他3"))
    assert syn.report_ok(two_secs) is False
    # 过短 → False
    assert syn.report_ok("## 技术栈\n## 架构地图\n## 关键机制\n短") is False
    assert syn.report_ok("") is False


# —— LLM 报告路径 ——

async def test_llm_report_path(mem_db, fake_llm):
    pid, mid, files = await _seed_project(mem_db)
    out, _cb = await _run_stage(pid, {"entries": files, "chunks": 12})

    assert out["report_fallback"] is False
    mat = await _material(pid)
    assert mat["content"] == GOOD_REPORT
    for sec in syn.REPORT_SECTIONS:
        assert sec in mat["content"]
    assert "##" not in mat["content_plain"], "content_plain 无 markdown 标记"
    assert "技术栈" in mat["content_plain"]
    assert mat["size_bytes"] == len(GOOD_REPORT.encode("utf-8")), "size_bytes 一致"
    assert fake_llm.calls == 1, "报告恰好 1 次 LLM 调用"


async def test_retry_once_takes_second_good_report(mem_db, fake_llm):
    pid, _mid, files = await _seed_project(mem_db)
    fake_llm.report_payload = "这不是一份合格的报告"
    orig_complete = fake_llm.complete_text
    state = {"n": 0}

    async def swap_after_first(system, user, **kw):
        res = await orig_complete(system, user, **kw)
        if "全景报告" in system:
            state["n"] += 1
            if state["n"] == 1:
                fake_llm.report_payload = FAKE_REPORT_MD  # 第二次给好报告
        return res

    fake_llm.complete_text = swap_after_first
    out, _cb = await _run_stage(pid, {"entries": files})

    assert state["n"] == 2, "恰 2 次「全景报告」调用（retry-once）"
    assert out["report_fallback"] is False
    mat = await _material(pid)
    assert mat["content"] == GOOD_REPORT, "采纳第二次"


async def test_all_bomb_template_report_fallback(mem_db, fake_llm):
    pid, _mid, files = await _seed_project(mem_db)
    fake_llm.fail_next = 9
    out, _cb = await _run_stage(pid, {"entries": files})

    assert out["report_fallback"] is True
    assert out["report_chars"] > 0
    mat = await _material(pid)
    assert syn.report_ok(mat["content"]), "模板报告非空且五节齐"
    assert "模板兜底" in mat["content"], "兜底产物可识别"
    assert fake_llm.calls >= 2, "两次调用均被真实尝试"


# —— 落库链（复刻 import_markdown 下游形状） ——

async def test_db_chain_session_l0_backfill(mem_db, fake_llm):
    pid, mid, files = await _seed_project(mem_db)
    out, _cb = await _run_stage(pid, {"entries": files})

    mat = await _material(pid)
    async with session_scope() as s:
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        assert proj.session_id is not None, "code_project.session_id 回填"
        session_id = str(proj.session_id)
        sess = (await s.execute(
            select(QASession).where(QASession.session_id == proj.session_id)
        )).scalar_one()
        assert sess.domain_tag == "project:mini-repo", "项目 session domain_tag"
        assert sess.user_id == proj.user_id
        qa = (await s.execute(
            select(QAStep).where(QAStep.session_id == proj.session_id)
        )).scalars().all()
    assert len(qa) == 1
    l0 = qa[0]
    assert l0.depth == 0 and l0.status == "waiting"
    assert l0.answer == mat["content"], "L0 answer=报告原文"
    assert str(l0.material_id) == str(mid), "L0 material_id 正确"
    assert l0.question == "mini-repo"
    assert session_id  # sanity


# —— 幂等（resume） ——

async def test_synth_idempotent_rerun(mem_db, fake_llm):
    pid, _mid, files = await _seed_project(mem_db)
    out1, _cb1 = await _run_stage(pid, {"entries": files})
    calls_after_first = fake_llm.calls
    out2, _cb2 = await _run_stage(pid, {"entries": []})  # 重复调：content 非空走 resume

    assert out2.get("resumed") is True
    assert fake_llm.calls == calls_after_first, "resume 不再消耗 LLM 调用"
    async with session_scope() as s:
        n_sess = int((await s.execute(
            select(func.count()).select_from(QASession)
            .where(QASession.domain_tag == "project:mini-repo")
        )).scalar_one())
        proj = (await s.execute(
            select(CodeProject).where(CodeProject.project_id == pid))).scalar_one()
        n_l0 = int((await s.execute(
            select(func.count()).select_from(QAStep)
            .where(QAStep.session_id == proj.session_id)
        )).scalar_one())
    assert n_sess == 1, "session 不重复建"
    assert n_l0 == 1, "L0 qa_step 不重复建"
    mat = await _material(pid)
    assert mat["content"] == GOOD_REPORT  # 报告不被第二次覆盖
