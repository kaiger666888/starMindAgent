"""walker 测试：过滤 / 解码 / 路径归一化 / zip 防护（ING-01, ING-04, CHK-03）。

断言覆盖（计划锁定）：
- mini_repo zip → entry 集合恰含预期文件（.env/.npmrc/secret_dir/node_modules/build/logo.bin
  均在 skipped 且 reason 正确）。计划写「10 个」，实际夹具清单过滤后为 13 个
  （计划算术误差，见 SUMMARY 偏差记录）—— 断言用显式集合精确比对。
- legacy_gbk.py 中文注释可读；crlf_style.py 内容无 '\\r'
- engine.py sha1 稳定（与 hashlib 对原始字节一致）
- GBK 文件名 zip（cp437 字节构造）修复为中文名
- '..' 成员 skip；超总量抛 ZipBombError；符号链接成员 skip
- 本仓库真实 .gitignore 语义经 pathspec 生效（base_spec）
"""
from __future__ import annotations

import hashlib
import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.ingest.walker import (
    IngestLimits,
    ZipBombError,
    decode_bytes,
    gitignore_spec_from_file,
    normalize_rel,
    sniff_binary,
    walk_local,
    walk_zip,
)

# mini_repo 夹具经全部过滤规则后的精确期望集（13 项，见模块 docstring 偏差说明）
EXPECTED_ENTRIES = {
    ".gitattributes",
    ".gitignore",
    "README.md",
    "package.json",
    "requirements.txt",
    "src/core/engine.py",
    "src/core/leaked.py",
    "src/core/legacy_gbk.py",
    "src/core/crlf_style.py",
    "src/util/helpers.js",
    "src/app.ts",
    "docs/guide.md",
    "data/notes.txt",
}


@pytest.fixture(name="mini_repo_dir")
def _walker_repo(mini_repo_dir: Path, tmp_path: Path) -> Path:
    """为本模块的本地遍历和 conftest 的 ZIP 夹具提供同一棵完整文件树。"""
    # 两条过滤样本本身会被 Git 忽略，干净检出时不存在。只在临时副本中生成。
    work = shutil.copytree(
        mini_repo_dir, tmp_path / "repo",
        ignore=shutil.ignore_patterns("secret_dir", "node_modules"),
    )
    for rel, content in (
        ("secret_dir/key.py", b"# ignored example\n"),
        ("node_modules/dep/index.js", b"// excluded dependency\n"),
    ):
        path = work / rel
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
    return work


def _entries_by_path(entries):
    return {e.rel_path: e for e in entries}


async def test_mini_repo_zip_entry_set(mini_repo_zip_bytes):
    """夹具 zip：entry 集合精确匹配 + 每类 skip reason 正确。"""
    entries, skipped = walk_zip(mini_repo_zip_bytes)
    got = _entries_by_path(entries)
    assert set(got) == EXPECTED_ENTRIES

    skip_map = {s["path"]: s["reason"] for s in skipped}
    assert skip_map[".env"] == "secret_file"
    assert skip_map[".npmrc"] == "secret_file"
    assert skip_map["secret_dir/key.py"] == "gitignore"
    assert skip_map["node_modules/dep/index.js"] == "excluded_dir"
    assert skip_map["build/out.js"] == "excluded_dir"
    assert skip_map["assets/logo.bin"] == "denylist_ext"
    # skipped 只增不漏：13 entries + 6 skipped = 19 夹具文件
    assert len(entries) + len(skipped) == 19


async def test_entry_metadata(mini_repo_zip_bytes):
    """module_path/language/size 逐项正确（CHK-03 语言识别）。"""
    entries, _ = walk_zip(mini_repo_zip_bytes)
    got = _entries_by_path(entries)

    eng = got["src/core/engine.py"]
    assert eng.module_path == "src/core"
    assert eng.language == "python"
    assert eng.sha1 == hashlib.sha1(
        (Path(__file__).parent / "fixtures/mini_repo/src/core/engine.py").read_bytes()
    ).hexdigest()

    readme = got["README.md"]
    assert readme.module_path == "."
    assert readme.language is None  # md 不进 AST 集

    ts = got["src/app.ts"]
    assert ts.language == "typescript"
    js = got["src/util/helpers.js"]
    assert js.language == "javascript"
    notes = got["data/notes.txt"]
    assert notes.language is None
    assert notes.encoding == "utf-8"


async def test_decode_chain_gb18030(mini_repo_zip_bytes):
    """legacy_gbk.py：GBK 字节经 gb18030 解码，中文注释可读。"""
    entries, _ = walk_zip(mini_repo_zip_bytes)
    got = _entries_by_path(entries)
    gbk = got["src/core/legacy_gbk.py"]
    assert gbk.encoding == "gb18030"
    assert "订单处理" in gbk.content
    assert "已完成" in gbk.content


async def test_crlf_normalized_to_lf(mini_repo_zip_bytes):
    """crlf_style.py：FileEntry.content 无 \\r（行尾统一 LF）。"""
    entries, _ = walk_zip(mini_repo_zip_bytes)
    got = _entries_by_path(entries)
    crlf = got["src/core/crlf_style.py"]
    assert "\r" not in crlf.content
    assert "windows_only" in crlf.content


async def test_sha1_stable_across_walks(mini_repo_zip_bytes):
    """engine.py sha1 稳定：两次 walk 一致。"""
    e1, _ = walk_zip(mini_repo_zip_bytes)
    e2, _ = walk_zip(mini_repo_zip_bytes)
    s1 = {e.rel_path: e.sha1 for e in e1}
    s2 = {e.rel_path: e.sha1 for e in e2}
    assert s1 == s2 and len(s1) == len(EXPECTED_ENTRIES)


async def test_gbk_zip_filename_repaired(monkeypatch):
    """GBK 文件名 zip（flag 0x800 未置位）→ 修复为中文名。

    构造：monkeypatch ZipInfo._encodeFilenameFlags 返回 GBK 字节 + flag 0，
    完全复刻 Windows 资源管理器（GBK 代码页）压出的 zip。
    """
    orig = zipfile.ZipInfo._encodeFilenameFlags

    def _gbk_encode(self):
        return self.filename.encode("gbk"), 0

    monkeypatch.setattr(zipfile.ZipInfo, "_encodeFilenameFlags", _gbk_encode)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("配置说明.py"), "# 配置模块\nVALUE = 1\n")
    monkeypatch.setattr(zipfile.ZipInfo, "_encodeFilenameFlags", orig)

    entries, skipped = walk_zip(buf.getvalue())
    assert [e.rel_path for e in entries] == ["配置说明.py"]
    assert entries[0].language == "python"
    assert "配置模块" in entries[0].content
    assert skipped == []


def _make_zip(members: dict[str, bytes]) -> bytes:

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


async def test_unsafe_members_skipped():
    """'..' 段 / 绝对路径成员 → skip(unsafe_name)，纵深防御。"""
    data = _make_zip({
        "../evil.py": b"x = 1\n",
        "/etc/passwd_like.txt": b"root\n",
        "safe.py": b"y = 2\n",
        "sub/../ok.py": b"z = 3\n",  # 子目录级 .. 同样拒绝（清洗后含 .. 段）
    })
    entries, skipped = walk_zip(data)
    assert {e.rel_path for e in entries} == {"safe.py"}
    reasons = {s["path"]: s["reason"] for s in skipped}
    assert reasons["../evil.py"] == "unsafe_name"
    assert reasons["/etc/passwd_like.txt"] == "unsafe_name"
    assert reasons["sub/../ok.py"] == "unsafe_name"


async def test_symlink_member_skipped():
    """external_attr 符号链接位（unix mode 高 16 位）→ skip(unsafe_name)。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        zi = zipfile.ZipInfo("link.py")
        zi.external_attr = 0o120777 << 16  # S_IFLNK
        z.writestr(zi, "../outside.py")
        z.writestr("normal.py", "a = 1\n")
    entries, skipped = walk_zip(buf.getvalue())
    assert {e.rel_path for e in entries} == {"normal.py"}
    assert skipped == [{"path": "link.py", "reason": "unsafe_name"}]


async def test_zipbomb_total_bytes_raises():
    """累计未压缩字节超帽 → ZipBombError。"""
    data = _make_zip({f"f{i}.txt": b"A" * 80 for i in range(3)})
    cfg = IngestLimits(max_files=100, max_total_bytes=200, max_file_bytes=1024)
    with pytest.raises(ZipBombError):
        walk_zip(data, cfg=cfg)


async def test_zipbomb_member_count_raises():
    """成员数超帽 → ZipBombError。"""
    data = _make_zip({f"f{i}.txt": b"x" for i in range(5)})
    cfg = IngestLimits(max_files=3, max_total_bytes=1024 * 1024, max_file_bytes=1024)
    with pytest.raises(ZipBombError):
        walk_zip(data, cfg=cfg)


async def test_oversized_member_skipped():
    """单成员超 max_file_bytes → skip(oversized)，其余照常。"""
    data = _make_zip({"big.txt": b"B" * 100, "small.txt": b"s"})
    cfg = IngestLimits(max_files=10, max_total_bytes=1024 * 1024, max_file_bytes=50)
    entries, skipped = walk_zip(data, cfg=cfg)
    assert [e.rel_path for e in entries] == ["small.txt"]
    assert skipped == [{"path": "big.txt", "reason": "oversized"}]


async def test_binary_sniffed_member_skipped():
    """未知后缀但含 \\0 → skip(binary)（嗅探兜底 denylist 之外的二进制）。"""
    data = _make_zip({"data/weird.dat": b"PK\x00\x03payload", "ok.txt": b"hello"})
    entries, skipped = walk_zip(data)
    assert [e.rel_path for e in entries] == ["ok.txt"]
    assert skipped == [{"path": "data/weird.dat", "reason": "binary"}]


async def test_base_spec_real_gitignore_semantics():
    """本仓库真实 .gitignore 语义经 pathspec 生效（base_spec 参数）。"""
    repo_gitignore = Path(__file__).resolve().parents[3] / ".gitignore"
    assert repo_gitignore.is_file()
    spec = gitignore_spec_from_file(repo_gitignore)
    data = _make_zip({
        "crash.log": b"log data\n",       # 根 .gitignore: *.log
        ".env.local": b"K=v\n",           # 根 .gitignore: .env.local
        "src/keep.py": b"k = 1\n",
    })
    entries, skipped = walk_zip(data, base_spec=spec)
    assert {e.rel_path for e in entries} == {"src/keep.py"}
    reasons = {s["path"]: s["reason"] for s in skipped}
    assert reasons["crash.log"] == "gitignore"
    assert reasons[".env.local"] == "gitignore"


async def test_walk_local_matches_zip(mini_repo_dir, mini_repo_zip_bytes):
    """本地目录遍历与 zip 同一套规则：同一批文件得到同一 entry 集。"""
    entries, skipped = walk_local(str(mini_repo_dir))
    got = _entries_by_path(entries)
    assert set(got) == EXPECTED_ENTRIES
    skip_map = {s["path"]: s["reason"] for s in skipped}
    assert skip_map["secret_dir/key.py"] == "gitignore"
    assert skip_map[".env"] == "secret_file"
    # 排除目录被剪枝（os.walk 不入栈）：其内部文件不进 entries 也不进 skipped
    assert not any(p.startswith(("node_modules/", "build/")) for p in got)
    assert not any(p.startswith(("node_modules/", "build/")) for p in skip_map)
    # 与 zip 结果完全同构（sha1 是路径无关的字节哈希 → 一致）
    zentries, _ = walk_zip(mini_repo_zip_bytes)
    assert {e.rel_path: e.sha1 for e in entries} == {e.rel_path: e.sha1 for e in zentries}


async def test_nested_gitignore_and_secret_reasons_match(tmp_path):
    """同名敏感文件在忽略目录内外都不能进入 entries，跳过原因按规则优先级区分。"""
    members = {
        "ignored/nested/.env": b"EXAMPLE=ignored\n",
        "src/.env": b"EXAMPLE=private\n",
        ".gitignore": b"ignored/\n",
    }
    for name, data in members.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    for entries, skipped in (walk_zip(_make_zip(members)), walk_local(str(tmp_path))):
        assert [e.rel_path for e in entries] == [".gitignore"]
        assert {s["path"]: s["reason"] for s in skipped} == {
            "ignored/nested/.env": "gitignore",
            "src/.env": "secret_file",
        }


async def test_walk_local_missing_dir():
    with pytest.raises(NotADirectoryError):
        walk_local("Z:/definitely/not/here")


# —— 纯函数单测 ——

def test_normalize_rel():
    assert normalize_rel("a\\b\\c.py") == "a/b/c.py"
    assert normalize_rel("./x/y.py") == "x/y.py"
    assert normalize_rel("plain.md") == "plain.md"


def test_sniff_binary():
    assert sniff_binary(b"abc\x00def") is True
    assert sniff_binary(b"\x00" * 10) is True
    assert sniff_binary(b"plain text no nulls") is False
    assert sniff_binary(b"x" * 9000 + b"\x00") is False  # 8KB 窗口外


def test_decode_bytes_chain():
    assert decode_bytes(b"hello")[0] == "hello"
    bom = b"\xef\xbb\xbfbom-content"
    text, enc = decode_bytes(bom)
    assert text == "bom-content" and enc == "utf-8-sig"
    text, enc = decode_bytes("中文注释".encode("gbk"))
    assert text == "中文注释" and enc == "gb18030"
    # 破解不了的坏字节 → replace 不抛不吞（禁 errors="ignore"；0xFF 对 utf-8/gb18030 均非法）
    bad = b"\xff\x80"
    text, enc = decode_bytes(bad)
    assert enc == "replace" and "\ufffd" in text
    # CRLF 归一
    assert decode_bytes(b"a\r\nb\r\n")[0] == "a\nb\n"
