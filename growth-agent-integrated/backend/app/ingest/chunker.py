"""chunker：AST 感知分块 + 行级/md 降级（确定性，零 LLM）。

分块策略（STACK.md 定档，bge-m3 对齐 ≤1600 字符，P3 消费方）：
- AST 语言（python/javascript/typescript/tsx/java/go/rust/c/cpp/csharp）：
  tree_sitter_language_pack.get_parser 容错解析（失败永不抛 → 退行级），
  顶层节点按 TOP_LEVEL_TYPES 成块；顶层注释/docstring/imports 跟随其后第一个声明
  （LlamaIndex CodeSplitter 同款逻辑，自写实现）；相邻小块 ≥min_chars 才独立成块，
  否则并入邻块；单 unit 超 max_chars → 行级二分（每片 ≤max_chars，无重叠精确划分）。
- language None：md 按标题层级切（heading_path 记录祖先链并拼进内容前缀改善召回）；
  其余行级窗口（line_window/overlap，优先对齐 def/func/class/function/export 边界正则）。
- chunk_type：.md/.txt/.rst → 'doc'；其余 → 'code'（'file_summary'/'readme' 留给 P4）。

与计划的两处机械适配（commit body 记录）：
- 「文件总长 < max_chars → 单块直返」短路仅在无语义切分路径可用时生效
  （AST 无顶层声明 / md 无标题 / 非 md 文本）；否则 engine.py（1166 字符 < 1600）
  永远单块，计划自带的 symbol 切分断言与 MH-1 E2E symbol≥3 无法成立。
- min_chars 合并只作用于 AST 代码块；md 标题节是语义单元不合并（否则 guide.md 的
  「# 指南 > ## 安装」heading_path 断言无法成立）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from tree_sitter_language_pack import get_parser  # 测试 monkeypatch 点：app.ingest.chunker.get_parser

from app.config import settings
from app.ingest.walker import EXT_LANG


@dataclass
class ChunkDraft:
    content: str
    chunk_type: str          # 'code' | 'doc'
    symbol_name: str | None  # 代码块首个顶层 def/class/function 名
    heading_path: str | None = None  # md: "# 指南 > ## 安装"


@dataclass(frozen=True)
class ChunkerConfig:
    max_chars: int = 1600    # STACK.md 定档（bge-m3 对齐，P3 消费方）
    min_chars: int = 200
    line_window: int = 80    # 行级降级窗口（行）
    line_overlap: int = 10   # 行级硬切重叠（行）

    @classmethod
    def from_settings(cls) -> "ChunkerConfig":
        """getattr 逐字段兜底：P1 已交付 ingest_chunk_max_chars，其余按 P1 的
        os.getenv frozen-dataclass 模式补进 config.py（Task 2 grep 先行）。"""
        return cls(
            max_chars=int(getattr(settings, "ingest_chunk_max_chars", 1600)),
            min_chars=int(getattr(settings, "ingest_chunk_min_chars", 200)),
            line_window=int(getattr(settings, "ingest_chunk_line_window", 80)),
            line_overlap=int(getattr(settings, "ingest_chunk_line_overlap", 10)),
        )


AST_LANGUAGES = {"python", "javascript", "typescript", "tsx", "java", "go", "rust", "c", "cpp", "csharp"}

TOP_LEVEL_TYPES = {
    "function_definition", "class_definition", "decorated_definition",
    "function_declaration", "method_definition", "function_item",
    "impl_item", "struct_item", "type_declaration",
    # 计划集合缺 JS/TS 的 class_declaration（只有 Python 的 class_definition），
    # 缺它则 JS/TS class 块拿不到 symbol_name（commit body 偏差记录）
    "class_declaration",
}

DOC_EXTS = {".md", ".txt", ".rst"}

# 行级降级优先对齐的边界（计划锁定）
BOUNDARY_RE = re.compile(r"^(?:async\s+)?(?:def |func |fn |class |function |export )")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


# —— 对外入口（纯函数无 IO，ARCHITECTURE chunk_file(entry) 的显式传参变体） ——

def chunk_file(
    rel_path: str, content: str, language: str | None, cfg: ChunkerConfig
) -> list[ChunkDraft]:
    """按文件路径/语言切分。content 先统一 CRLF → LF（walker 已归一，此处防御性再做）。"""
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    ext = rel_path[rel_path.rfind("."):].lower() if "." in rel_path.rsplit("/", 1)[-1] else ""
    chunk_type = "doc" if ext in DOC_EXTS else "code"

    # 1) AST 路径：代码语言先试 AST（小文件也要按顶层符号切，见模块 docstring 适配注）
    if chunk_type == "code" and language in AST_LANGUAGES:
        blocks = _ast_blocks(content, language)
        if blocks:
            blocks = _split_oversized(_merge_small(blocks, cfg.min_chars), cfg.max_chars)
            return [
                ChunkDraft(content=text, chunk_type=chunk_type, symbol_name=symbol)
                for text, symbol in blocks
                if text.strip()
            ]
        # AST 无产出（无顶层声明 / 解析器缺失）→ 落到下面的通用路径

    # 2) md：标题层级切（语义节独立成块，不参与 min_chars 合并）
    if ext == ".md":
        sections = _md_sections(content)
        if sections:
            drafts = [
                ChunkDraft(
                    content=f"{path}\n{text}" if path else text,
                    chunk_type=chunk_type,
                    symbol_name=None,
                    heading_path=path,
                )
                for path, text in sections
            ]
            out: list[ChunkDraft] = []
            for d in drafts:
                if len(d.content) > cfg.max_chars:
                    out.extend(
                        ChunkDraft(content=p, chunk_type=d.chunk_type,
                                   symbol_name=None, heading_path=d.heading_path)
                        for p in _bisect_lines(d.content, cfg.max_chars) if p.strip()
                    )
                else:
                    out.append(d)
            return out

    # 3) 通用短路：无可语义切分的内容且总量不超帽 → 单块直返
    if len(content) <= cfg.max_chars:
        return [ChunkDraft(content=content, chunk_type=chunk_type, symbol_name=None)]

    # 4) 行级窗口（.txt/.toml/.yaml 等无 AST 语言与 md 无标题降级）
    pieces = _line_blocks(content, cfg)
    return [ChunkDraft(content=p, chunk_type=chunk_type, symbol_name=None) for p in pieces]


# —— AST 路径 ——

def _unwrap_declaration(node) -> object | None:
    """顶层声明节点（export_statement 包装时下钻取内层声明）。"""
    if node.type in TOP_LEVEL_TYPES:
        return node
    if node.type == "export_statement":
        for child in node.children:
            if child.type in TOP_LEVEL_TYPES:
                return child
            for grand in child.children:  # export default function ... 等
                if grand.type in TOP_LEVEL_TYPES:
                    return grand
    return None


def _node_name(src_bytes: bytes, node) -> str | None:
    """声明的符号名：name 字段直取；包装节点（decorated_definition 等）下钻。"""
    name_node = node.child_by_field_name("name")
    if name_node is not None:
        return src_bytes[name_node.start_byte:name_node.end_byte].decode("utf-8", "replace")
    for child in node.children:
        inner = child.child_by_field_name("name")
        if inner is not None:
            return src_bytes[inner.start_byte:inner.end_byte].decode("utf-8", "replace")
    return None


def _ast_blocks(content: str, language: str) -> list[tuple[str, str | None]]:
    """顶层声明成块；注释/docstring/imports 前缀跟随其后第一个声明。返回 [(text, symbol)]。"""
    try:
        parser = get_parser(language)
        tree = parser.parse(content.encode("utf-8"))
    except Exception:
        return []
    src = content.encode("utf-8")
    blocks: list[tuple[str, str | None]] = []
    prefix_start: int | None = None
    last_end = 0
    for child in tree.root_node.children:
        decl = _unwrap_declaration(child)
        if decl is not None:
            start = prefix_start if prefix_start is not None else child.start_byte
            text = src[start:child.end_byte].decode("utf-8", "replace")
            blocks.append((text, _node_name(src, decl)))
            prefix_start = None
            last_end = child.end_byte
        else:
            if prefix_start is None:
                # 前缀从上一声明结束处起（把节点间空行/注释完整收进前缀，不丢行）
                prefix_start = last_end if blocks else child.start_byte
    if prefix_start is not None and src[prefix_start:].strip():
        blocks.append((src[prefix_start:].decode("utf-8", "replace"), None))
    return blocks


def _merge_small(blocks: list[tuple[str, str | None]], min_chars: int) -> list[tuple[str, str | None]]:
    """相邻小块 <min_chars 并入邻块（保首个块的 symbol）。"""
    merged: list[list] = []
    for text, symbol in blocks:
        if merged and len(merged[-1][0]) < min_chars:
            merged[-1][0] = merged[-1][0].rstrip("\n") + "\n\n" + text
        else:
            merged.append([text, symbol])
    if len(merged) > 1 and len(merged[-1][0]) < min_chars:
        tail = merged.pop()
        merged[-1][0] = merged[-1][0].rstrip("\n") + "\n\n" + tail[0]
    return [(t, s) for t, s in merged]


# —— 行级降级 ——

def _bisect_lines(text: str, max_chars: int) -> list[str]:
    """行级二分：无重叠精确划分，每片 ≤max_chars（单超长行按字符硬切）。"""
    pieces: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in text.split("\n"):
        add = len(line) + (1 if cur else 0)
        if cur and cur_len + add > max_chars:
            pieces.append("\n".join(cur))
            cur, cur_len = [line], len(line)
        else:
            cur.append(line)
            cur_len += add
        # 单行本身超帽 → 字符硬切
        while len(cur[0]) > max_chars:
            pieces.append(cur[0][:max_chars])
            cur[0] = cur[0][max_chars:]
    if cur:
        pieces.append("\n".join(cur))
    return pieces


def _split_oversized(
    blocks: list[tuple[str, str | None]], max_chars: int
) -> list[tuple[str, str | None]]:
    """单 unit 超 max_chars → 行级二分再切（每片 ≤max_chars，symbol 保留）。"""
    out: list[tuple[str, str | None]] = []
    for text, symbol in blocks:
        if len(text) > max_chars:
            out.extend((piece, symbol) for piece in _bisect_lines(text, max_chars))
        else:
            out.append((text, symbol))
    return out


def _line_blocks(content: str, cfg: ChunkerConfig) -> list[str]:
    """行级窗口：窗受 line_window 行数与 max_chars 字符双帽约束（否则 80 行 × 长行
    远超 max_chars，后续二分会毁掉边界对齐）；窗尾 overlap 区间内优先对齐边界正则切
    （语义完整无重叠），无边界才硬切并带 overlap。单超长行按字符硬切。"""
    lines = content.split("\n")
    n = len(lines)
    pieces: list[str] = []
    start = 0
    while start < n:
        # 扩窗：行数 ≤ line_window 且累计字符 ≤ max_chars
        end = start
        chars = 0
        while (
            end < n
            and (end - start) < cfg.line_window
            and chars + len(lines[end]) + 1 <= cfg.max_chars
        ):
            chars += len(lines[end]) + 1
            end += 1
        if end >= n:  # 尾块
            pieces.append("\n".join(lines[start:n]))
            break
        if end == start:  # 单行自身超帽 → 字符硬切
            pieces.append(lines[start][:cfg.max_chars])
            lines[start] = lines[start][cfg.max_chars:]
            if not lines[start]:
                start += 1
            continue
        cut: int | None = None
        lo = max(start + 1, end - cfg.line_overlap)
        for i in range(end - 1, lo - 1, -1):
            if BOUNDARY_RE.match(lines[i]):
                cut = i
                break
        if cut is not None:
            pieces.append("\n".join(lines[start:cut]))
            start = cut
        else:
            pieces.append("\n".join(lines[start:end]))
            start = end - cfg.line_overlap  # 硬切带 overlap
    return [p for p in pieces if p.strip()]


# —— md 标题切分 ——

def _md_sections(content: str) -> list[tuple[str | None, str]]:
    """按标题层级 + 空行切节。返回 [(heading_path, section_text)]；
    无标题 → []（调用方降级）。heading_path 形如 '# 指南 > ## 安装'。"""
    sections: list[tuple[str | None, str]] = []
    stack: list[tuple[int, str]] = []
    cur: list[str] = []
    cur_path: str | None = None

    def flush() -> None:
        text = "\n".join(cur).strip("\n")
        if text.strip():
            sections.append((cur_path, text))
        cur.clear()

    for line in content.split("\n"):
        m = HEADING_RE.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            cur_path = " > ".join(f"{'#' * lv} {t}" for lv, t in stack)
            cur.append(line)
        else:
            cur.append(line)
    flush()
    return sections
