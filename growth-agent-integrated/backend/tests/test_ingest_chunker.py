"""chunker 测试：AST 感知分块 + 行级/md 降级（CHK-01, CHK-02, CHK-03）。"""
from __future__ import annotations

import pytest

from app.ingest import chunker as chunker_mod
from app.ingest.chunker import ChunkerConfig, chunk_file

CFG = ChunkerConfig()


def _symbols(drafts):
    return {d.symbol_name for d in drafts if d.symbol_name}


def _find(drafts, needle):
    return [d for d in drafts if needle in d.content]


# —— 夹具：engine.py 顶层符号切分 ——

async def test_engine_py_symbol_blocks(mini_repo_dir):
    """engine.py：每个函数/类各成块，symbol_name ∈ {greet, run_pipeline, Engine}。"""
    content = (mini_repo_dir / "src/core/engine.py").read_text(encoding="utf-8")
    drafts = chunk_file("src/core/engine.py", content, "python", CFG)
    assert _symbols(drafts) == {"greet", "run_pipeline", "Engine"}


async def test_engine_py_function_body_intact(mini_repo_dir):
    """INNER_MAGIC_TOKEN_XYZ 整行与 run_pipeline 签名落在同一块（函数体不被切断）。"""
    content = (mini_repo_dir / "src/core/engine.py").read_text(encoding="utf-8")
    drafts = chunk_file("src/core/engine.py", content, "python", CFG)
    magic = _find(drafts, "INNER_MAGIC_TOKEN_XYZ")
    assert len(magic) == 1
    assert "def run_pipeline" in magic[0].content
    # 且不在 greet 块
    greet = next(d for d in drafts if d.symbol_name == "greet")
    assert "INNER_MAGIC_TOKEN_XYZ" not in greet.content


async def test_helpers_js_export_blocks(mini_repo_dir):
    """helpers.js：export function/class 完整成块，符号名正确。"""
    content = (mini_repo_dir / "src/util/helpers.js").read_text(encoding="utf-8")
    drafts = chunk_file("src/util/helpers.js", content, "javascript", CFG)
    assert _symbols(drafts) == {"fmtName", "Store"}
    fmt = next(d for d in drafts if d.symbol_name == "fmtName")
    assert "export function fmtName" in fmt.content  # export 包装完整保留
    store = next(d for d in drafts if d.symbol_name == "Store")
    assert "export class Store" in store.content


async def test_app_ts_interface_and_boot(mini_repo_dir):
    """app.ts：interface Config 所在块完整；boot 函数成块。"""
    content = (mini_repo_dir / "src/app.ts").read_text(encoding="utf-8")
    drafts = chunk_file("src/app.ts", content, "typescript", CFG)
    assert "boot" in _symbols(drafts)
    iface = _find(drafts, "interface Config")
    assert iface and "interface Config" in iface[0].content
    boot = next(d for d in drafts if d.symbol_name == "boot")
    assert "function boot" in boot.content


# —— 程序化生成源码 ——

def _gen_big_function(total_chars: int = 4000) -> str:
    """单个 4000 字符顶层函数（无其他顶层声明）。"""
    lines = ["def big_function(value):", '    """超长函数：验证行级二分。""", ']
    i = 0
    while sum(len(x) + 1 for x in lines) < total_chars:
        lines.append(f'    step_{i} = transform(value, {i})  # 第 {i} 步：确定性的假计算逻辑')
        i += 1
    lines.append("    return steps")
    return "\n".join(lines)


def test_programmatic_oversize_function_bisected():
    """4000 字符单函数 → ≥3 块、每块 ≤ max_chars、按序拼回覆盖全部行。"""
    src = _gen_big_function(4000)
    assert len(src) >= 4000
    drafts = chunk_file("src/core/big.py", src, "python", CFG)
    assert len(drafts) >= 3
    assert all(len(d.content) <= CFG.max_chars for d in drafts)
    rejoined = "\n".join(d.content for d in drafts)
    assert rejoined == src  # 无重叠精确划分：拼回逐字符还原
    assert all(d.symbol_name == "big_function" for d in drafts)


def test_programmatic_txt_line_level():
    """超长纯文本 → 行级切块且每块 ≤ max_chars。"""
    lines = [f"plain line {i:04d} with some filler text content" for i in range(120)]
    src = "\n".join(lines)  # ~5400 字符
    drafts = chunk_file("data/long.txt", src, None, CFG)
    assert len(drafts) >= 2
    assert all(len(d.content) <= CFG.max_chars for d in drafts)
    assert all(d.chunk_type == "doc" for d in drafts)


def test_line_boundary_alignment():
    """行级窗口优先在 def 边界切：边界块首行命中边界正则。

    def 每 10 行出现一次 = overlap 区间宽度，保证任意窗尾 10 行内必有边界（确定性）。"""
    lines = []
    for i in range(60):
        lines.append(f"# filler comment row {i:03d} padding padding")
        if i % 10 == 0:
            lines.append(f"def fn_{i}(x):")
            lines.append("    return x")
    src = "\n".join(lines)
    drafts = chunk_file("src/gen/boundary.py", src, None, CFG)  # None → 行级
    assert len(drafts) >= 2
    assert all(len(d.content) <= CFG.max_chars for d in drafts)
    # 至少有一个块从 def 边界开始（不是全靠硬切）
    starts = [d.content.split("\n")[0] for d in drafts]
    assert any(s.startswith("def ") for s in starts)


# —— md 标题层级 ——

async def test_guide_md_heading_path(mini_repo_dir):
    """guide.md：块内容带 '# 指南 > ## 安装' heading_path 前缀。"""
    content = (mini_repo_dir / "docs/guide.md").read_text(encoding="utf-8")
    drafts = chunk_file("docs/guide.md", content, None, CFG)
    assert all(d.chunk_type == "doc" for d in drafts)
    install = [d for d in drafts if d.heading_path == "# 指南 > ## 安装"]
    assert len(install) == 1
    assert install[0].content.startswith("# 指南 > ## 安装\n")
    assert "## 安装" in install[0].content  # 原标题行保留
    advanced = [d for d in drafts if d.heading_path == "# 指南 > ## 进阶"]
    assert len(advanced) == 1
    intro = [d for d in drafts if d.heading_path == "# 指南"]
    assert len(intro) == 1


# —— 降级与容错 ——

def test_unknown_language_toml_no_raise():
    """未知语言（.toml）不抛异常，chunk_type='code'（非 doc 后缀）。"""
    src = "[package]\nname = \"x\"\nversion = \"0.1.0\"\n\n[dependencies]\nfastapi = \"0.110\"\n"
    drafts = chunk_file("config.toml", src, None, CFG)
    assert len(drafts) >= 1
    assert all(d.chunk_type == "code" for d in drafts)


def test_parser_unavailable_falls_back_to_lines(monkeypatch, mini_repo_dir):
    """get_parser 抛异常 → 自动退行级，不抛不吞。"""
    def _boom(_lang):
        raise RuntimeError("parser unavailable")

    monkeypatch.setattr(chunker_mod, "get_parser", _boom)
    content = (mini_repo_dir / "src/core/engine.py").read_text(encoding="utf-8")
    drafts = chunk_file("src/core/engine.py", content, "python", CFG)
    assert drafts  # 退行级仍有产出
    assert all(d.symbol_name is None for d in drafts)  # 行级无符号名
    # 全部行覆盖：拼回（含换行）还原原文
    assert "\n".join(d.content for d in drafts) == content


def test_crlf_input_normalized(mini_repo_dir):
    """CRLF 内容防御性归一：块内无 \\r。"""
    content = (mini_repo_dir / "src/core/engine.py").read_text(encoding="utf-8").replace("\n", "\r\n")
    drafts = chunk_file("src/core/engine.py", content, "python", CFG)
    assert drafts
    assert all("\r" not in d.content for d in drafts)


def test_chunk_type_doc_vs_code():
    """chunk_type 判定：.md/.txt/.rst → 'doc'；其余 → 'code'。"""
    assert chunk_file("a.md", "# t\ntext", None, CFG)[0].chunk_type == "doc"
    assert chunk_file("b.txt", "text", None, CFG)[0].chunk_type == "doc"
    assert chunk_file("c.rst", "text", None, CFG)[0].chunk_type == "doc"
    assert chunk_file("d.py", "x = 1", "python", CFG)[0].chunk_type == "code"
    assert chunk_file("e.toml", "[a]", None, CFG)[0].chunk_type == "code"


def test_small_file_single_block():
    """无语义切分路径的小文件 → 单块直返。"""
    src = "just a tiny text"
    drafts = chunk_file("tiny.txt", src, None, CFG)
    assert len(drafts) == 1 and drafts[0].content == src


def test_from_settings_defaults(monkeypatch):
    """from_settings：P1 字段 + P2 补字段逐项读取。"""
    cfg = ChunkerConfig.from_settings()
    assert cfg.max_chars == 1600
    assert cfg.min_chars == 200
    assert cfg.line_window == 80
    assert cfg.line_overlap == 10
