"""walker：zip / 本地目录的安全遍历与过滤层（确定性，零 LLM）。

职责（ARCHITECTURE §Ingestion S1）：
- 过滤：排除目录 / 扩展名 denylist / lock 文件 / 密钥文件名 / 自带 .gitignore / 二进制嗅探
- 解码：utf-8 → utf-8-sig → gb18030 → replace（PITFALLS R6：禁 errors="ignore"）
- 归一化：Windows 反斜杠 → posix '/'，module_path 取目录部分
- zip 防护（PITFALLS R13/STACK §5）：成员名清洗（'..' / 绝对路径 / \\0）、
  符号链接拒绝、zip-bomb 累计未压缩帽、条目数帽、单文件帽；
  全内存读（zipfile.open），绝不 extract 落盘 —— zip-slip 从根上不成立。
- GBK 文件名修复：无 UTF-8 标志位（flag_bits & 0x800 == 0）时按 cp437→gbk→utf-8 尝试

与计划签名的两处机械适配（commit body 记录）：
- walk_zip/walk_local 为同步函数：runner 以 asyncio.to_thread 调用（PITFALLS R2，
  计划 runner 节明确要求 walker 在 to_thread 内，async def 无法满足）。
- CRLF→LF 归一化放在 decode_bytes（walker 测试断言 FileEntry.content 无 '\\r'）；
  chunker 侧保留防御性再归一。
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from pathspec import GitIgnoreSpec

from app.config import settings


class ZipBombError(Exception):
    """zip 防护触发：条目数 / 累计未压缩字节超上限。"""


# —— 过滤规则（计划锁定） ——

EXCLUDE_DIRS = {
    "node_modules", ".git", "dist", "build", "__pycache__", ".venv", "venv",
    "vendor", "target", ".next", "coverage", ".idea", ".vscode", ".mypy_cache",
}

# .min.js/.min.css 是「双后缀」，单独用后缀集合表达不了 → 走 endswith 判定
EXT_DENYLIST = {
    ".lock", ".min.js", ".min.css", ".map", ".svg", ".png", ".jpg", ".jpeg", ".gif",
    ".ico", ".woff", ".woff2", ".ttf", ".eot", ".exe", ".dll", ".so", ".dylib", ".bin",
    ".pdf", ".zip", ".pyc", ".class", ".jar",
}

LOCK_FILES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock",
    "Cargo.lock", "go.sum", "uv.lock",
}

# 密钥文件名 denylist（单一事实源：redact.py 复用）
SECRET_FILE_RE = re.compile(
    r"(^|/)\.env|\.pem$|\.key$|id_rsa|credential|secret|\.p12$|\.keystore$|\.npmrc$|\.netrc$",
    re.I,
)

# 语言识别：language-pack 键名；未知为 None（walker 产出 FileEntry.language，
# chunker 复用同一映射保持单一事实源）
EXT_LANG = {
    ".py": "python", ".ts": "typescript", ".tsx": "tsx", ".jsx": "javascript",
    ".js": "javascript", ".mjs": "javascript", ".java": "java", ".go": "go",
    ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp",
    ".hpp": "cpp", ".cs": "csharp",
}

# 理由词表（skipped[{path, reason}]；oversize_total 预留给「总量超帽后拒绝」的
# 调用方侧记录，walker 内总量超帽直接 raise ZipBombError）
SKIP_REASONS = (
    "excluded_dir", "denylist_ext", "lock_file", "secret_file",
    "gitignore", "binary", "oversized", "unsafe_name", "oversize_total",
)


@dataclass
class IngestLimits:
    """遍历预算帽。from_settings 从 P1 配置兜底读取（getattr 式，不硬依赖字段拼写）。"""

    max_files: int = 2000
    max_total_bytes: int = 256 * 1024 * 1024
    max_file_bytes: int = 512 * 1024

    @classmethod
    def from_settings(cls) -> "IngestLimits":
        return cls(
            max_files=int(getattr(settings, "ingest_max_files", 2000)),
            max_total_bytes=int(getattr(settings, "ingest_max_total_bytes", 256 * 1024 * 1024)),
            max_file_bytes=int(getattr(settings, "ingest_max_file_bytes", 512 * 1024)),
        )


@dataclass
class FileEntry:
    """一个通过过滤的可分块文件（二进制/被拒文件不产生 entry）。"""

    rel_path: str          # posix 归一（'/' 分隔），仓库相对路径
    module_path: str       # rel_path 去文件名后的目录部分，'.' 兜底
    language: str | None   # language-pack 键名：python/javascript/... ；未知 None
    size_bytes: int
    sha1: str              # hashlib.sha1(原始 bytes)
    content: str           # 解码后文本（CRLF 已归一为 LF）
    encoding: str


# —— 工具函数（计划锁定签名） ——

def normalize_rel(name: str) -> str:
    """反斜杠 → '/'、剥前导 './'、PurePosixPath 清洗；Windows 路径统一存 posix。"""
    s = name.replace("\\", "/")
    s = re.sub(r"^(?:\./)+", "", s)
    s = str(PurePosixPath(s))
    return s


def _is_unsafe_name(raw: str, rel: str) -> bool:
    """成员名防护（纵深防御；zip-slip 主防线是全内存不落盘）。"""
    if "\x00" in raw or "\x00" in rel:
        return True
    if raw.startswith("/") or raw.startswith("\\"):
        return True
    if re.match(r"^[A-Za-z]:", raw):  # Windows 盘符绝对路径
        return True
    parts = rel.split("/")
    return ".." in parts or (len(parts) > 0 and parts[0] == "")


def _is_symlink_member(info: zipfile.ZipInfo) -> bool:
    """external_attr 高 16 位是 unix mode；0o120000 = S_IFLNK。"""
    return ((info.external_attr >> 16) & 0o170000) == 0o120000


def _fix_zip_name(name: str) -> str:
    """无 UTF-8 标志的 zip 文件名修复：CPython 以 cp437 解出 mojibake，
    先还原原始字节再按 gbk → utf-8 尝试（Windows GBK zip 场景）。"""
    if name.isascii():
        return name
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        raw = name.encode("cp437", errors="surrogateescape")
    for enc in ("gbk", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def sniff_binary(head: bytes) -> bool:
    """前 8KB 含 \\0 即二进制（git 同款启发式）。"""
    return b"\x00" in head[:8192]


def decode_bytes(b: bytes) -> tuple[str, str]:
    """解码链 utf-8 → utf-8-sig → gb18030 → replace（PITFALLS R6 禁 ignore）。
    返回的文本行尾统一为 LF（walker 测试断言 content 无 '\\r'）。"""
    text: str
    encoding: str
    if b.startswith(b"\xef\xbb\xbf"):
        try:
            text, encoding = b.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError:
            text, encoding = b.decode("utf-8", errors="replace"), "replace"
    else:
        try:
            text, encoding = b.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            try:
                text, encoding = b.decode("gb18030"), "gb18030"
            except UnicodeDecodeError:
                text, encoding = b.decode("utf-8", errors="replace"), "replace"
    return text.replace("\r\n", "\n").replace("\r", "\n"), encoding


def _denylist_ext(rel_path: str) -> str | None:
    """命中 EXT_DENYLIST 的后缀（支持 .min.js 双后缀），未命中返回 None。"""
    lower = rel_path.lower()
    for ext in (".min.js", ".min.css"):  # 双后缀优先判定
        if lower.endswith(ext):
            return ext
    dot = lower.rfind(".")
    if dot == -1:
        return None
    ext = lower[dot:]
    return ext if ext in EXT_DENYLIST else None


def _detect_language(rel_path: str) -> str | None:
    dot = rel_path.rfind(".")
    if dot == -1:
        return None
    return EXT_LANG.get(rel_path[dot:].lower())


def _module_path(rel_path: str) -> str:
    parent = str(PurePosixPath(rel_path).parent)
    return parent if parent and parent != "." else "."


def _classify_path(rel_path: str, spec: GitIgnoreSpec | None) -> str | None:
    """路径级过滤，命中返回 reason，未命中 None。
    顺序：目录 → 后缀 → lock → gitignore（夹具 secret_dir/ 期望此语义）→ 密钥文件名。"""
    parts = rel_path.split("/")
    if any(p in EXCLUDE_DIRS for p in parts[:-1]):
        return "excluded_dir"
    if _denylist_ext(rel_path):
        return "denylist_ext"
    if PurePosixPath(rel_path).name.lower() in LOCK_FILES:
        return "lock_file"
    if spec is not None and spec.match_file(rel_path):
        return "gitignore"
    if SECRET_FILE_RE.search(rel_path):
        return "secret_file"
    return None


def _load_gitignore(content: str) -> GitIgnoreSpec:
    return GitIgnoreSpec.from_lines(
        line for line in content.splitlines() if line.strip() and not line.lstrip().startswith("#")
    )


def gitignore_spec_from_file(path: str | Path) -> GitIgnoreSpec | None:
    """从文件加载 .gitignore（pathspec 1.x 移除了 from_file，机械适配：读文本 + from_lines）。"""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    return _load_gitignore(text)


def _merge_spec(base: GitIgnoreSpec | None, add: GitIgnoreSpec | None) -> GitIgnoreSpec | None:
    if base and add:
        return base + add
    return base or add


# —— zip 遍历（防护先于 local 遍历实现） ——

def walk_zip(
    data: bytes,
    *,
    base_spec: GitIgnoreSpec | None = None,
    cfg: IngestLimits | None = None,
) -> tuple[list[FileEntry], list[dict]]:
    """全内存遍历 zip：返回 (entries, skipped[{path, reason}])。

    防护：成员名清洗 / 符号链接拒绝 / 累计未压缩帽 / 条目数帽 / 单文件帽。
    zip 内根目录 .gitignore 自动并入过滤（夹具 secret_dir/ 依赖此语义）。
    """
    cfg = cfg or IngestLimits.from_settings()
    entries: list[FileEntry] = []
    skipped: list[dict] = []
    spec = base_spec

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(infos) > cfg.max_files:
            raise ZipBombError(f"member count {len(infos)} exceeds max_files={cfg.max_files}")

        # 先收集 zip 内 .gitignore（两遍：模式须作用于全部成员，与成员顺序无关）
        for info in infos:
            name = _fix_zip_name(info.filename) if (info.flag_bits & 0x800) == 0 else info.filename
            rel = normalize_rel(name)
            if rel == ".gitignore":
                spec = _merge_spec(spec, _load_gitignore(zf.read(info).decode("utf-8", errors="replace")))

        total = 0
        for info in infos:
            raw_name = info.filename
            if (info.flag_bits & 0x800) == 0:
                raw_name = _fix_zip_name(raw_name)
            rel = normalize_rel(raw_name)

            if _is_unsafe_name(raw_name, rel) or _is_symlink_member(info):
                skipped.append({"path": raw_name, "reason": "unsafe_name"})
                continue

            reason = _classify_path(rel, spec)
            if reason is not None:
                skipped.append({"path": rel, "reason": reason})
                continue

            if info.file_size > cfg.max_file_bytes:
                skipped.append({"path": rel, "reason": "oversized"})
                continue
            total += info.file_size
            if total > cfg.max_total_bytes:
                raise ZipBombError(
                    f"cumulative uncompressed {total} exceeds max_total_bytes={cfg.max_total_bytes}"
                )

            blob = zf.read(info)
            if sniff_binary(blob):
                skipped.append({"path": rel, "reason": "binary"})
                continue
            text, encoding = decode_bytes(blob)
            entries.append(
                FileEntry(
                    rel_path=rel,
                    module_path=_module_path(rel),
                    language=_detect_language(rel),
                    size_bytes=info.file_size,
                    sha1=hashlib.sha1(blob).hexdigest(),
                    content=text,
                    encoding=encoding,
                )
            )
    return entries, skipped


# —— 本地目录遍历（同一套过滤规则） ——

def walk_local(
    root: str,
    *,
    cfg: IngestLimits | None = None,
) -> tuple[list[FileEntry], list[dict]]:
    """os.walk(followlinks=False) 遍历；realpath visited set 防 junction 环（PITFALLS R6）。

    root 下若存在 .gitignore → GitIgnoreSpec 并入过滤；目录/后缀/lock/密钥规则与 zip 同一套。
    """
    cfg = cfg or IngestLimits.from_settings()
    root_path = Path(root).resolve()
    if not root_path.is_dir():
        raise NotADirectoryError(f"not a directory: {root}")

    entries: list[FileEntry] = []
    skipped: list[dict] = []
    spec: GitIgnoreSpec | None = None
    root_gitignore = root_path / ".gitignore"
    if root_gitignore.is_file():
        spec = gitignore_spec_from_file(root_gitignore)

    visited: set[str] = set()
    total = 0
    file_count = 0
    for dirpath, dirnames, filenames in os_walk_pruned(root_path, EXCLUDE_DIRS, visited):
        rel_dir = dirpath.relative_to(root_path).as_posix()
        # .gitignore 生效目录：gitwildmatch 目录前缀（root 级已并入 spec）
        if dirpath != root_path:
            dir_prefix = rel_dir + "/"
        else:
            dir_prefix = ""
        for fn in sorted(filenames):
            abs_file = dirpath / fn
            if abs_file.is_symlink():  # 符号链接一律跳过（本地与 zip 同防护）
                skipped.append({"path": dir_prefix + fn, "reason": "unsafe_name"})
                continue
            rel = normalize_rel(dir_prefix + fn)
            if _is_unsafe_name(fn, rel):
                skipped.append({"path": rel, "reason": "unsafe_name"})
                continue
            file_count += 1
            if file_count > cfg.max_files:
                raise ZipBombError(f"file count exceeds max_files={cfg.max_files}")
            reason = _classify_path(rel, spec)
            if reason is not None:
                skipped.append({"path": rel, "reason": reason})
                continue
            size = abs_file.stat().st_size
            if size > cfg.max_file_bytes:
                skipped.append({"path": rel, "reason": "oversized"})
                continue
            total += size
            if total > cfg.max_total_bytes:
                raise ZipBombError(
                    f"cumulative bytes {total} exceeds max_total_bytes={cfg.max_total_bytes}"
                )
            blob = abs_file.read_bytes()
            if sniff_binary(blob):
                skipped.append({"path": rel, "reason": "binary"})
                continue
            text, encoding = decode_bytes(blob)
            entries.append(
                FileEntry(
                    rel_path=rel,
                    module_path=_module_path(rel),
                    language=_detect_language(rel),
                    size_bytes=size,
                    sha1=hashlib.sha1(blob).hexdigest(),
                    content=text,
                    encoding=encoding,
                )
            )
    entries.sort(key=lambda e: e.rel_path)
    return entries, skipped


def os_walk_pruned(root: Path, exclude: set[str], visited: set[str]):
    """os.walk 的剪枝包装：跳过排除目录 + realpath 环检测（junction/软链防环）。"""
    for dirpath, dirnames, filenames in root.walk(follow_symlinks=False):
        real = str(Path(dirpath).resolve())
        if real in visited:
            dirnames[:] = []
            continue
        visited.add(real)
        # 剪枝：排除目录不入栈（含 root 级，如 root 本身叫 build 的场景由调用方保证）
        dirnames[:] = [d for d in dirnames if d not in exclude]
        yield Path(dirpath), dirnames, filenames
