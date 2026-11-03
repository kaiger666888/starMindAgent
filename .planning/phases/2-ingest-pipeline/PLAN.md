---
phase: 2
name: 摄取管线与导入体验（零 LLM）
goal: 用户上传工程 zip（或指定本地目录）后，工程被安全遍历、过滤、redact 并切分为 knowledge_chunk 全集——全程零 LLM 调用，进度实时可查，可取消、失败可重试、sha1 断点续传
requirements: [ING-01, ING-02, ING-03, ING-04, ING-05, CHK-01, CHK-02, CHK-03, OPS-03]
parallel: after:1, with:3
---

# Phase 2 Plan: 摄取管线与导入体验（零 LLM）

## 前置断言（执行任何 Task 前先跑，不满足即停）

Phase 1 已完成（本阶段 `parallel: after:1`）。开工前逐条确认，任一失败 → halt 并报告，不要自行建表/建模型：

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated
# 1) P1 的 ORM 存在且可导入（按 .planning/phases/1-*/  *-SUMMARY.md 的实际交付为准）
cd backend && python -c "from app.models.tables import CodeProject, ProjectFile, KnowledgeChunk; print('orm ok')"
# 2) P1 的 INGEST_* 配置字段存在
grep -n "INGEST_" app/config.py
# 3) 010 迁移文件存在
ls ../backend/migrations/010_*.sql 2>/dev/null || ls migrations/010_*.sql
# 4) 读 P1 SUMMARY：确认 INGEST_* 字段确切名称与 code_project DDL 是否与
#    .planning/research/ARCHITECTURE.md §Data Model 一致（status CHECK 约束的 11 态枚举、
#    stage_progress/stats JSONB、project_file 的 sha1/chunk_count/is_summarized 列、
#    knowledge_chunk 的 module_path/symbol_name 列）。名称有出入 → 以 P1 实际为准适配本计划，
#    只许改 ingest 包内引用，不许改 P1 产物。
```

`learning_material`（006）已有：`content/content_plain NOT NULL` —— P2 导入时 material 行 `content=''` 占位（综合报告属 Phase 4 的 S5，P2 不写）。

## Must Haves

每条附确切验证命令。pytest 一律在 `growth-agent-integrated/backend/` 下运行（pytest.ini: `asyncio_mode=auto`, `testpaths=tests`）。

| # | Must Have（可观测事实） | 验证命令 |
|---|---|---|
| MH-1 | **真实 zip 夹具端到端导入，LLM 全关**：`mini_repo` 夹具 zip 上传 → status 终态 `done`，py/js/ts/md 全部落为 knowledge_chunk（`chunk_type='code'/'doc'`，含 source_path/language/module_path/symbol_name），函数/类体完整 | `python -m pytest tests/test_ingest_runner.py::test_full_ingest_zero_llm tests/test_ingest_chunker.py -q`（LLM 炸弹计数 == 0）；真栈：`bash dev_test_stack.sh` 后按 §Verification E2E-1 |
| MH-2 | **断点续传（sha1）**：导入中途失败/取消/重启后 retry，已分块文件不重复执行，最终完成 | `python -m pytest tests/test_ingest_runner.py::test_retry_resumes_by_sha1 tests/test_ingest_runner.py::test_cancel_then_retry -q`；真栈 E2E-3（kill 后端 → 重启 → retry → psql chunk 总数只增不重） |
| MH-3 | **取消**：运行中 POST cancel → 最多滞后一个文件后 status='cancelled'，已写行保留 | `python -m pytest tests/test_ingest_runner.py::test_cancel_mid_chunking -q`；真栈 E2E-2 |
| MH-4 | **零 LLM**：整个 ingest 包不引用推理后端，运行时计数器不动 | `python -m pytest tests/test_ingest_runner.py::test_full_ingest_zero_llm -q`（monkeypatch `app.inference.backend.default_backend` 为计数炸弹，断言计数 0）；`grep -rn "complete_text\|default_backend" app/ingest/ \| wc -l` → `0` |
| MH-5 | **过滤 + redact**：.git/node_modules/venv/dist/build、二进制、lock 文件被过滤；`.env` 等疑似密钥文件整文件跳过；正文命中密钥模式的行替换为 REDACTED 标记后才入 chunk | `python -m pytest tests/test_ingest_walker.py tests/test_ingest_redact.py -q`；真栈 E2E-4（导入本仓库自身 zip → psql 查夹具密钥片段 count=0） |
| MH-6 | **进度接口即时**：POST import 立即 202 + project_id；GET status 运行中 202、终态 200，只读 DB；GET /learning/projects 可列出 | `python -m pytest tests/test_ingest_api.py -q`；真栈 E2E-1 |
| MH-7 | **孤儿任务识别**：进程重启后 sweep 把非终态任务标 failed（error 注明 interrupted），retry 可续 | `python -m pytest tests/test_ingest_runner.py::test_sweep_orphans -q`；真栈 E2E-3 前半段 |
| MH-8 | **前端导入体验**：TreeView 导入区出现「导入工程(zip)」按钮；导入中显示当前阶段名 + 文件进度条 + 取消按钮；失败显示原因 + 重试按钮 | 手动：`bash dev_test_stack.sh` → http://localhost:5266 → 上传 mini_repo.zip 观察进度/取消/失败三态；`grep -c "importProjectZip\|getProjectStatus\|cancelProject\|retryProject" frontend/src/api/client.js` ≥ 5 |

## File Ownership Contract

**本阶段（P2）独占（可创建/修改）：**

| 路径 | 动作 |
|---|---|
| `backend/app/ingest/`（`__init__.py, walker.py, chunker.py, redact.py, jobs.py, runner.py`） | 全新包，P2 完全拥有 |
| `backend/app/api/routes_learning.py` | **只追加** project 路由（`/import-project`、`/import-project-local`、`/projects*`），不改动现有 import/upload/materials 端点 |
| `backend/app/main.py` | **只在 lifespan 里加一行孤儿回收调用**；learning_router 已注册（main.py:67），零其他改动 |
| `backend/app/config.py` | P1 拥有。仅当 P1 未交付 chunk/zip 参数字段时，**grep 确认缺失后**按 P1 的 `os.getenv` frozen-dataclass 模式追加 `INGEST_CHUNK_*` / `INGEST_MAX_ZIP_BYTES` / `INGEST_UPLOAD_DIR`，不动 P1 已有字段 |
| `backend/requirements.txt` | 追加 `tree-sitter-language-pack>=1.23`、`pathspec>=1.0`（两行，注明用途） |
| `backend/tests/conftest.py`、`backend/tests/test_ingest_*.py`、`backend/tests/fixtures/mini_repo/**` | 新增（conftest 只加 fixture，不改既有测试行为） |
| `backend/data/ingest_uploads/.gitignore` | 新增（内容 `*` + `!.gitignore`，上传 zip 落盘目录，自含 gitignore 不依赖根目录 P1 产物） |
| `frontend/src/api/client.js` | 追加 6 个 project 包装函数 |
| `frontend/src/components/TreeView.jsx` | 导入区加第二个按钮 + 内联进度面板组件（复用 layerProg 进度条视觉） |

**禁止修改（他人所有 —— 违反即返工）：**

| 路径 | 归属 | 原因 |
|---|---|---|
| `backend/app/learning/service.py` | P3（其检索段）/共用 | P3 升级 `get_material_context_detail`；P2 不碰 |
| `backend/app/learning/retrieval.py` | P3 新建 | hybrid 检索属 P3 |
| `backend/app/models/tables.py` | P1 | 6 个新 ORM 已由 P1 交付，P2 只 import |
| `backend/app/concept/**`、`backend/app/inference/**`、`backend/app/harness/**`、`backend/app/qastep/**`、`backend/app/memory/**` | 既有/后续阶段 | ARCHITECTURE.md「明确不动」清单 |
| `backend/migrations/**` | P1 | 010 归 P1 |
| `frontend/src/App.jsx`、`frontend/src/components/ConceptGraph.jsx`、`frontend/src/components/ReadingPane.jsx` | 既有 | ARCHITECTURE 前端零改动承诺 |
| `mcp-server/server.py` | P6 | MCP 收口在后 |
| P3 并行线的任何文件 | P3 | 两线唯一共享点是 knowledge_chunk 表本身（P2 写、P3 读+补 embedding），无文件交集 |

**P3 接口承诺（P2 欠 P3 的）：** chunk 行 `embedding IS NULL`、`embed_model` 不写（P3 负责补向量腿）；`chunk_type ∈ {'code','doc'}`（`'file_summary'/'readme'` 留给 P4）；同一 material 内 chunk_index 全局递增无空洞。

## Tasks

约定：所有相对路径基于 `growth-agent-integrated/`。pytest 在 `backend/` 目录运行。每 Task 一个 commit，消息格式 `feat(phase2): ...`。

---

### Task 1: 夹具 + walker + redact（过滤/解码/路径归一化的确定性层）

**Requirements:** ING-01（校验大小/类型的遍历侧）, ING-04（过滤 + 密钥文件名 denylist）, CHK-03（语言识别）

**Files:**
- 新增 `backend/tests/fixtures/mini_repo/`（下表全部文件，入库 git）
- 新增 `backend/tests/conftest.py`
- 新增 `backend/app/ingest/__init__.py`、`walker.py`、`redact.py`
- 新增 `backend/requirements.txt` 两行依赖、`backend/data/ingest_uploads/.gitignore`
- 新增 `backend/tests/test_ingest_walker.py`、`backend/tests/test_ingest_redact.py`

**夹具 `mini_repo`（全部为假数据，无真实密钥）：**

```
mini_repo/
├── .gitignore                  # 内容两行: secret_dir/ 与 *.tmp
├── .env                        # SECRET_TOKEN=fake-not-a-real-secret-123（文件名 denylist 命中）
├── .npmrc                      # _authToken=fake（denylist 命中）
├── package.json                # {"name":"mini-repo","version":"0.1.0"}
├── requirements.txt            # fastapi>=0.110 一行注释
├── README.md                   # # Mini Repo + 两个中文段落
├── src/core/engine.py          # 60 行：greet() / run_pipeline()（函数体内含独占标记行
│                               #   INNER_MAGIC_TOKEN_XYZ = 1）+ class Engine（docstring）
├── src/core/leaked.py          # 一行 API_KEY = "sk-fake123456789012345678"（内容 redact 目标）
│                               #   其余为正常代码
├── src/core/legacy_gbk.py      # GBK 编码字节、含中文注释（测解码链）
├── src/core/crlf_style.py      # CRLF 行尾（git 仓库用 .gitattributes -text 保字节）
├── src/util/helpers.js         # export function fmtName / export class Store
├── src/app.ts                  # interface Config + function boot()
├── docs/guide.md               # # 指南 > ## 安装 > ## 进阶 中文标题层级
├── data/notes.txt              # 普通文本
├── assets/logo.bin             # 前 8 字节含 \0 的伪二进制
├── node_modules/dep/index.js   # 目录过滤目标
├── build/out.js                # 目录过滤目标
└── secret_dir/key.py           # 命中夹具 .gitignore
```

夹具目录加 `.gitattributes`（`* -text`）锁字节，防 Windows autocrlf 破坏 CRLF/GBK 断言。

**conftest.py（新，只增不改既有行为）：**

```python
import os, zipfile, io
from pathlib import Path
import pytest
FIXTURES = Path(__file__).parent / "fixtures"

@pytest.fixture
def mini_repo_dir() -> Path: ...            # 返回 mini_repo 目录

@pytest.fixture
def mini_repo_zip_bytes(mini_repo_dir) -> bytes:
    """zipfile 现场打包（内存 BytesIO，不落盘）——测试自足、无网络。"""

@pytest.fixture
async def mem_db(monkeypatch, tmp_path):
    """aiosqlite 隔离库：直接 monkeypatch app.db 的 _engine/_SessionLocal/_IS_SQLITE 三个模块级
    全局（settings 是 frozen dataclass，不 reload 不改 env），create_all 后 yield，结束 dispose。
    ingest 包的 DB 代码必须走 ORM 语句（select/insert），禁止 PG 方言 text()，保证本 fixture 可用。"""
```

**walker.py（按 ARCHITECTURE §Ingestion 签名，适配点：decode 链与 pathspec 显式化）：**

```python
@dataclass
class FileEntry:
    rel_path: str        # posix 归一（'/' 分隔，PurePosixPath），仓库相对路径
    module_path: str     # rel_path 去文件名后的目录部分，'.' 兜底
    language: str | None # language-pack 键名：python/javascript/typescript/tsx/... ；未知 None
    size_bytes: int
    sha1: str            # hashlib.sha1(原始 bytes)
    content: str         # 解码后文本（二进制/被拒文件不产生 entry）
    encoding: str

EXCLUDE_DIRS = {"node_modules",".git","dist","build","__pycache__",".venv","venv",
                "vendor","target",".next","coverage",".idea",".vscode",".mypy_cache"}
EXT_DENYLIST = {".lock",".min.js",".min.css",".map",".svg",".png",".jpg",".jpeg",".gif",
                ".ico",".woff",".woff2",".ttf",".eot",".exe",".dll",".so",".dylib",".bin",
                ".pdf",".zip",".pyc",".class",".jar"}
LOCK_FILES = {"package-lock.json","pnpm-lock.yaml","yarn.lock","poetry.lock",
              "Cargo.lock","go.sum","uv.lock"}
SECRET_FILE_RE = re.compile(
    r"(^|/)\.env|\.pem$|\.key$|id_rsa|credential|secret|\.p12$|\.keystore$|\.npmrc$|\.netrc$", re.I)

async def walk_zip(data: bytes, *, base_spec: "GitIgnoreSpec | None" = None,
                   cfg: "IngestLimits") -> tuple[list[FileEntry], list[dict]]:
    # 返回 (entries, skipped[{path, reason}])；reason ∈ excluded_dir|denylist_ext|lock_file|
    #   secret_file|gitignore|binary|oversized|unsafe_name|oversize_total
    # 逐条目 zipfile.ZipFile(io.BytesIO(data)).open(member) 全内存读，绝不 extract 落盘（zip-slip 从根上不成立）
    # 防护（PITFALLS R13/STACK §5）：PK 魔数由调用方校验；这里做：
    #   成员名含 '..' 段 / 绝对路径 / '\0' → skip(reason=unsafe_name)（纵深防御）
    #   累计未压缩 file_size > cfg.max_total_bytes → raise ZipBombError
    #   成员数 > cfg.max_files → raise ZipBombError
    #   external_attr 符号链接位（>>16 & 0o170000 == 0o120000）→ skip
    #   flag_bits & 0x800 == 0 → 文件名按 cp437→gbk→utf-8 依次尝试修复（Windows GBK zip）
    #   单成员 file_size > cfg.max_file_bytes → skip(reason=oversized)
async def walk_local(root: str, *, cfg) -> tuple[list[FileEntry], list[dict]]:
    # os.walk(followlinks=False) + realpath visited set 防 junction 环（PITFALLS R6）
    # root 下若存在 .gitignore → GitIgnoreSpec.from_file 并入过滤；目录/后缀/lock/密钥规则与 zip 同一套
def decode_bytes(b: bytes) -> tuple[str, str]:
    # utf-8(strict) → utf-8-sig → gb18030 → errors="replace"（PITFALLS R6：禁 errors="ignore"）
def sniff_binary(path_bytes_head: bytes) -> bool:
    # 前 8KB 含 \0 即二进制（git 同款启发式）
def normalize_rel(name: str) -> str:
    # 反斜杠→'/'、剥前导 './'、PurePosixPath 清洗；Windows 路径统一存 posix
```

`IngestLimits` dataclass：从 `settings` 读取（字段名以 P1 SUMMARY 为准，缺省值 `max_files=2000, max_total_bytes=256MB, max_file_bytes=512KB`）；`getattr(settings, "INGEST_MAX_FILES", 2000)` 式兜底，避免硬依赖 P1 字段拼写。

**redact.py：**

```python
FILENAME denylist 复用 walker.SECRET_FILE_RE（单一事实源）
CONTENT_PATTERNS = [
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"AKIA[0-9A-Z]{16}",
    r"ghp_[A-Za-z0-9]{36}",
    r"sk-[A-Za-z0-9]{20,}",
    r"xox[baprs]-[A-Za-z0-9-]+",
    r"(?i)(api[_-]?key|token|password|secret)\s*[=:]\s*['\"][^'\"]{8,}['\"]",
]
REDACTED = "[REDACTED]"
def redact_content(text: str) -> tuple[str, int]:
    # 命中行整行替换为 REDACTED 前缀行，返回 (新文本, 命中行数)；不跳过整个文件
```

**What（顺序）：** 写夹具 → requirements.txt 两行 → `pip install -r backend/requirements.txt`（tree-sitter-language-pack 有 win_amd64 wheel）→ redact.py → walker.py（zip 防护先于 local 遍历）→ conftest → 两组测试。

**Test:**
```bash
cd backend
python -m pytest tests/test_ingest_walker.py tests/test_ingest_redact.py -q
```
断言覆盖：mini_repo zip → entry 集合恰含 10 个预期文件（.env/.npmrc/secret_dir/node_modules/build/logo.bin 均在 skipped 且 reason 正确）；legacy_gbk.py 中文注释可读、crlf_style.py 内容无 `\r`；engine.py sha1 稳定；GBK 文件名 zip（cp437 字节构造）修复为中文名；`..` 成员 skip；超总量抛 ZipBombError；符号链接成员 skip；本仓库真实 `.gitignore` 语义经 pathspec 生效；leaked.py 经 redact 后含 REDACTED 且不含 sk-fake 段、正常行保留；redact 命中计数正确。

**Commit:** `feat(phase2): ingest walker + redact + mini_repo fixture（过滤/解码/路径归一化）`

---

### Task 2: chunker（AST 感知分块 + 行级降级）

**Requirements:** CHK-01, CHK-02, CHK-03

**Files:** 新增 `backend/app/ingest/chunker.py`；新增 `backend/tests/test_ingest_chunker.py`；（条件）`backend/app/config.py` 追加 `INGEST_CHUNK_*`。

**What：**

```python
@dataclass
class ChunkDraft:
    content: str
    chunk_type: str          # 'code' | 'doc'
    symbol_name: str | None  # 代码块首个顶层 def/class/function 名
    heading_path: str | None # md: "# 指南 > ## 安装"（正则取标题，拼进内容前缀改善召回）

@dataclass(frozen=True)
class ChunkerConfig:
    max_chars: int = 1600    # STACK.md 定档（bge-m3 对齐，P3 消费方）
    min_chars: int = 200
    line_window: int = 80    # 行级降级窗口
    line_overlap: int = 10
    @classmethod
    def from_settings(cls):   # getattr(settings, ...) 逐字段兜底；P1 未交付 INGEST_CHUNK_* 时
        ...                   # 用上述默认值，并把缺的字段按 P1 模式补进 config.py（grep 先行）

def chunk_file(rel_path: str, content: str, language: str | None,
               cfg: ChunkerConfig) -> list[ChunkDraft]:
    """ARCHITECTURE.md 的 chunk_file(entry) 变体：显式传 content，纯函数无 IO，便于测试。
    content 先统一 \\r\\n → \\n（Windows CRLF 夹具）。
    language ∈ AST 集（python/javascript/typescript/tsx/java/go/rust/c/cpp/csharp）：
      tree_sitter_language_pack.get_parser(language) 容错解析（解析失败永不抛 → 退行级）；
      顶层节点按 TOP_LEVEL_TYPES（function/class/impl/struct 声明族）成块；
      顶层注释/docstring 跟随其后第一个节点（LlamaIndex CodeSplitter 同款逻辑，自写 ~120 行）；
      相邻小块 ≥min_chars 才独立成块，否则并入邻块；单 unit 超 max_chars → 行级二分再切（每片 ≤max_chars）。
    language None（.txt/.toml/.yaml 等）：
      md 按标题层级 + 空行切（heading_path 记录）；其余行级窗口（line_window/overlap，优先对齐
      ^(def |func |fn |class |function |export ) 正则边界）。
    文件总长 < max_chars → 单块直返。
    chunk_type 判定：.md/.txt/.rst → 'doc'；其余 → 'code'。"""
TOP_LEVEL_TYPES = {"function_definition","class_definition","decorated_definition",
                   "function_declaration","method_definition","function_item",
                   "impl_item","struct_item","type_declaration"}
EXT_LANG = {".py":"python",".ts":"typescript",".tsx":"tsx",".jsx":"javascript",
            ".js":"javascript",".mjs":"javascript",".java":"java",".go":"go",
            ".rs":"rust",".c":"c",".h":"c",".cpp":"cpp",".cc":"cpp",".hpp":"cpp",".cs":"csharp"}
```

config.py 追加前先 `grep -q INGEST_CHUNK_MAX_CHARS app/config.py ||`，缺失才用 Edit 按现有 `os.getenv` frozen-dataclass 风格补 4 个字段（CHUNK_MAX_CHARS/CHUNK_MIN_CHARS/CHUNK_LINE_WINDOW/CHUNK_LINE_OVERLAP）。

**Test:**
```bash
cd backend
python -m pytest tests/test_ingest_chunker.py -q
```
用夹具 + 程序化生成源码断言：engine.py → 每个函数/类各成块，symbol_name ∈ {greet, run_pipeline, Engine}；`INNER_MAGIC_TOKEN_XYZ` 整行与 run_pipeline 签名落在**同一块**（函数体不被切断）；helpers.js/app.ts 各块完整含 `export function fmtName`/`interface Config`；程序化生成 4000 字符单函数 → 切成 ≥3 块且每块 ≤ max_chars、按序拼回覆盖全部行；notes.txt 行级切块且每块 ≤ max_chars；guide.md 块内容带 `# 指南 > ## 安装` heading_path 前缀；未知语言（.toml）不抛异常；解析器不可用（monkeypatch get_parser 抛异常）→ 自动退行级。

**Commit:** `feat(phase2): AST-aware chunker（tree-sitter AST 分块 + 行级/md 降级）`

---

### Task 3: jobs + runner（DB 持久化阶段机 / 协作取消 / sha1 续传 / 孤儿回收）

**Requirements:** ING-02, ING-03, ING-05, OPS-03, CHK-01（chunk 行写入）

**Files:** 新增 `backend/app/ingest/jobs.py`、`backend/app/ingest/runner.py`；新增 `backend/tests/test_ingest_runner.py`。

**jobs.py（DB 持久化作业状态，全部 ORM 语句 + `session_scope`，方言中立）：**

```python
STAGES = ("walking","chunking","embedding","summarizing","synthesizing","extracting","planning")
TERMINAL = {"done","failed","cancelled"}   # 与 P1 的 code_project CHECK 约束 11 态对齐

async def create_project(user_id, name, source_type, source_ref) -> tuple[str, str]:
    # upsert app_user（select→无则 add，禁 pg_insert 保 sqlite 兼容）
    # 建 learning_material(content='', content_plain='', title=name) + code_project(status='pending')
    # 返回 (project_id, material_id)；session_id 留 NULL（P4 S5 落）
async def set_stage(project_id, stage) -> None          # status=stage；stage_progress["stage"]=stage
async def update_progress(project_id, **kv) -> None      # 合并 files_done/files_total/chunks/...
async def record_skips(project_id, skipped: list[dict])  # stage_progress["skipped"] 追加（有界 500 条）
async def finish(project_id, stats: dict) -> None        # status='done' + stats JSONB
async def set_failed(project_id, error: str) -> None
async def set_cancelled(project_id) -> None
async def sweep_orphans() -> int:
    # UPDATE code_project SET status='failed', error='interrupted by restart (orphan sweep)'
    #   WHERE status NOT IN 终态 —— main.py lifespan 启动时调用（单进程 asyncio：启动时必无活任务）
async def load_resume_state(project_id) -> dict[str, str]:
    # {rel_path: sha1} from project_file（续传判据）
def resume_plan(entries, resume_state) -> tuple[list[FileEntry], int]:
    # 纯函数：sha1 相同且已有行 → 跳过；返回 (待处理 entries, 跳过数) —— 可单测
```

**runner.py（ARCHITECTURE §运行时载体 的 IngestRunner 单例，强引用 + 协作取消）：**

```python
class IngestRunner:
    def __init__(self):
        self._jobs: dict[str, asyncio.Task] = {}   # 强引用（asyncio 官方：弱引用会被 GC）
        self._cancel: set[str] = set()
    def submit(self, project_id: str, source: "ZipSource | LocalSource") -> asyncio.Task
        # 已在跑（pid in _jobs）→ 返回现有 task 不重复提交（幂等护栏）
    async def cancel(self, project_id) -> bool      # True=有活任务已协作取消；False=无任务（调用方直接落 cancelled）
    async def _run(self, project_id, source):
        # for stage in STAGES: cancel_check → await set_stage → await fn(...)
        #   walking: walk_zip/walk_local（在 asyncio.to_thread 内）→ project_file upsert
        #            （同 rel_path 且 sha1 同 → 跳过；sha1 变 → 删旧 chunk 行再更新行）→ files_total
        #   chunking: 逐文件（每文件间查 _cancel）；sha1 命中 resume_state 且该文件已有 chunk → 跳过；
        #            redact → chunk_file（asyncio.to_thread，CPU 密集不卡事件循环，PITFALLS R2）
        #            → 批量 insert knowledge_chunk（500/批；embedding 不写，embed_model 不写 —— P3 补）
        #            → chunk_index 用项目内全局递增计数（resume 时从 max+1 续）→ update_progress
        #   embedding/summarizing/synthesizing/extracting/planning: no-op 桩 —— 仅 set_stage + 计数 0，
        #            stage_progress 标 "skipped_phase3"/"skipped_phase4"，零推理调用（Phase 3/4 接管）
        # 正常 → finish(stats)；CancelledError → set_cancelled；Exception → set_failed(str(e))
        # finally: self._jobs.pop(project_id)
@dataclass
class ZipSource: data: bytes        # 上传时已落盘 backend/data/ingest_uploads/{project_id}.zip，
@dataclass                          #   retry 跨重启从磁盘重读 —— 内存不持久，落盘才可续传（ING-03）
class LocalSource: root: str
_runner 单例 + get_ingest_runner()   # get_harness() 同款模式
```

失败语义照 ARCHITECTURE 失败表：单文件读/切异常 → skip + 记 skipped 不中止；只有 walker 级防护（ZipBombError 等）与 DB 错误才置 failed，`error` 列存「阶段名 + 原因」（ING-05 的"明确失败阶段与原因"）。

**Test（mem_db fixture + monkeypatch）：**
```bash
cd backend
python -m pytest tests/test_ingest_runner.py -q
```
- `test_full_ingest_zero_llm`（MH-1/4）：monkeypatch `app.inference.backend.default_backend` 为计数炸弹 → 跑完整导入 → status done、project_file=10、knowledge_chunk>0、stage_progress 七阶段全 done、炸弹计数 0。
- `test_retry_resumes_by_sha1`（MH-2）：monkeypatch chunker 在第 3 个文件抛异常 → failed；记录已写 chunk 主键集合；恢复 chunker 并套调用计数器 → retry → done；计数器只对未处理文件触发；旧 chunk 主键原样存在（不重复执行）。
- `test_cancel_mid_chunking` / `test_cancel_then_retry`（MH-3）：慢速 chunker monkeypatch → cancel → cancelled（滞后 ≤1 文件）；已写行保留；retry 后 done。
- `test_double_import_idempotent`：同 zip 导入两次 → 两个独立 project，各自 chunk 数一致，无交叉污染。
- `test_sweep_orphans`（MH-7）：手工插一行 status='chunking' → sweep_orphans() → failed + error 含 interrupted。
- `test_resume_plan_pure`：纯函数决策表（sha1 同跳 / 变更重处理 / 新文件处理）。
- `test_no_llm_imports`：静态扫描 `app/ingest/*.py` 源码无推理模块引用字面量（`grep -rn "complete_text\|default_backend" app/ingest/ | wc -l` 为 0 的等价断言）。

**Commit:** `feat(phase2): DB-persisted ingest runner（阶段机/协作取消/sha1 续传/孤儿回收，零 LLM）`

---

### Task 4: API 路由 + main.py 孤儿回收钩子

**Requirements:** ING-01, ING-02, ING-05, OPS-03

**Files:** 修改 `backend/app/api/routes_learning.py`（只追加）；修改 `backend/app/main.py`（lifespan +1 行）；新增 `backend/tests/test_ingest_api.py`。

**What（路由按 ARCHITECTURE §API Surface 的 P2 子集，全部挂进现有 `router = APIRouter(prefix="/learning")`）：**

```python
@router.post("/import-project")                     # multipart zip → 202
async def import_project_zip(user_id: str = Query(...), file: UploadFile = File(...)):
    # 流式读 1MB 块计数，> settings 上限 → 413；前 4 字节非 PK 魔数 → 400（PITFALLS R13）
    # 校验过 → 落盘 data/ingest_uploads/{project_id}.zip → jobs.create_project → runner.submit
    #   → JSONResponse(202, {"project_id", "material_id", "status": "pending"})
@router.post("/import-project-local")               # {user_id, path, name?} → 202（dev 便利，单租户可信）
async def import_project_local(req: LocalImportRequest):
    # os.path.isdir 校验 → 400；create_project(source_type='local_path', source_ref=path) → submit
@router.get("/projects")                            # ?user_id= → 列表（前端刷新后找回进行中项目）
@router.get("/projects/{project_id}/status")        # 只读 DB，不读内存（OPS-03）
    # 404 无此行；status ∈ 非终态 → JSONResponse(202, {...})；终态 → 200 {...}
    # body: {project_id, status, stage_progress, stats, error}
@router.post("/projects/{project_id}/cancel")       # runner.cancel；无活任务且非终态 → 直接 set_cancelled；
                                                    # 已终态 → 409；返回 {"status": "cancelled"}
@router.post("/projects/{project_id}/retry")        # 仅 failed/cancelled → 409 否则；
                                                    # ZipSource 从 ingest_uploads 落盘文件重读 / LocalSource 重walk
                                                    # → 202 {"status": <当前阶段>}
```

`main.py` lifespan 的 yield 前加：

```python
from app.ingest import jobs as ingest_jobs
n = await ingest_jobs.sweep_orphans()
if n: log.warning("orphan ingest jobs marked failed: %d", n)
```

**Test（直呼端点函数 + mem_db，绕开 TestClient/httpx 依赖——httpx 不在本阶段依赖清单）：**
```bash
cd backend
python -m pytest tests/test_ingest_api.py -q
```
- import zip happy path → 202 + project_id/material_id + 落盘文件存在（用 tmp 路径 monkeypatch 上传目录）。
- 伪 zip（无 PK 魔数）→ 400；超限字节 → 413。
- status：进行中（塞 status='chunking' 行）→ 202；done 行 → 200；不存在 → 404。
- cancel：终态行 → 409；pending 行（无活任务）→ 200 + status cancelled。
- retry：pending 行 → 409；failed 行 → 202；local 路径不存在 → 400。
- main.py 钩子：`test_sweep_orphans` 已覆盖 jobs 层，此处断言 lifespan 引用可 import（`python -c "import app.main"`）。

**Commit:** `feat(phase2): project import/cancel/retry/status API + startup orphan sweep`

---

### Task 5: 前端导入体验（TreeView zip 按钮 + 进度面板 + client.js 包装）

**Requirements:** ING-02, ING-05

**Files:** 修改 `frontend/src/api/client.js`（追加 ~55 行）、`frontend/src/components/TreeView.jsx`（导入区 + 内联面板 ~70 行）。

**What：**

`client.js` 追加（沿用现有 `uploadMarkdown` 的 FormData/fetch 风格，client.js:256）：

```js
export async function importProjectZip(userId, file) { /* FormData → POST /learning/import-project?user_id= */ }
export async function importProjectLocal(userId, path, name) { /* JSON → /learning/import-project-local */ }
export async function getProjectStatus(projectId)   { /* GET /learning/projects/{id}/status */ }
export async function cancelProject(projectId)      { /* POST .../cancel */ }
export async function retryProject(projectId)       { /* POST .../retry */ }
export async function listProjects(userId)          { /* GET /learning/projects?user_id= */ }
```

`TreeView.jsx`：
- 导入行（`styles.importRow` 处）加第二个隐藏 `<input type="file" accept=".zip">`（新 ref）+ 按钮「导入工程(zip)」，样式复用 `styles.importBtn`（虚线描边同款）。
- `onImportProjectZip`：`api.importProjectZip(uid, file)` → 202 拿 project_id → setState 触发内联 `ProjectImportPanel` 渲染。
- 内联组件 `ProjectImportPanel({ projectId })`（本文件内定义，~60 行）：
  - `useEffect` 里 `setInterval(1500)` 轮询 `getProjectStatus`；**卸载与终态时 clearInterval**（照 ARCHITECTURE 前端节要求）。
  - 运行中：当前阶段中文名映射（walking→遍历文件、chunking→代码分块、embedding→向量（P3）、summarizing→摘要（P4）、synthesizing→报告（P4）、extracting→概念（P4）、planning→路线（P4））+ `files_done/files_total` 进度条（复用 `styles.layerProgRow/layerProgBar/layerProgFill` 的进度条视觉，ReadingPane ContextBlock 同语言）+ 「取消」按钮。
  - failed：显示 `error` 文本（含失败阶段）+「重试」按钮 → `retryProject` 后恢复轮询。
  - cancelled：提示 +「重新导入」按钮。
  - done：显示 stats 摘要（`N 文件 → M 分块 · 跳过 K 个`）。P2 阶段不建 L0 根层（综合报告属 Phase 4），完成态止于统计展示——这是阶段边界，不是功能裁剪。
  - P4 阶段名显示「即将可用」副标（阶段存在但为桩，如实呈现）。

**Test（无前端测试基建，以可执行检查 + 手动验收）：**
```bash
cd growth-agent-integrated/frontend
grep -c "importProjectZip\|importProjectLocal\|getProjectStatus\|cancelProject\|retryProject\|listProjects" src/api/client.js   # ≥ 6
grep -c "ProjectImportPanel\|setInterval\|clearInterval" src/components/TreeView.jsx                                            # ≥ 3
npx vite build   # 构建无错
```
手动验收（dev_test_stack.sh 起栈后 http://localhost:5266）：上传 mini_repo.zip 看到阶段文案与进度条增长；点取消 → cancelled 态 + 重新导入；上传含 failed 注入的场景 → 失败文案 + 重试成功。轮询期间关页/切组件无报错（interval 已清理）。

**Commit:** `feat(phase2): 前端工程 zip 导入按钮 + 导入进度/取消/重试面板`

---

## Verification（全量验收，按序执行）

```bash
# ── 单元/集成（hermetic，无网络无 LLM 无 PG）──
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated/backend
python -m pytest tests/ -q                 # 既有 3 个测试文件 + 5 个 test_ingest_* 全绿
grep -rn "complete_text\|default_backend" app/ingest/ | wc -l    # 必须 0（MH-4 静态）

# ── E2E-1：真栈 zip 导入全链路（PG16 + 后端 :8100）──
bash dev_test_stack.sh                     # P1 修复迁移门控后 010 自动应用
cd backend && python -c "
import zipfile, os, pathlib
root = pathlib.Path('tests/fixtures/mini_repo')
with zipfile.ZipFile('/tmp/mini_repo.zip','w') as z:
    for p in root.rglob('*'):
        if p.is_file(): z.write(p, p.relative_to(root).as_posix())
print('zip ready')"
curl -s -X POST "http://localhost:8100/learning/import-project?user_id=default" -F "file=@/tmp/mini_repo.zip"
# → 202 {"project_id": "...", ...}；存 PID=<project_id>
curl -s -o /dev/null -w "%{http_code}" http://localhost:8100/learning/projects/$PID/status   # 运行中 → 202
sleep 3 && curl -s http://localhost:8100/learning/projects/$PID/status                        # done → 200
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -c "
  SELECT chunk_type, count(*) FROM knowledge_chunk WHERE material_id =
    (SELECT material_id FROM code_project WHERE project_id='$PID') GROUP BY 1;"
# 期望：code 若干 + doc 若干；再验 symbol 可定位：
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -tAc "
  SELECT count(*) FROM knowledge_chunk WHERE symbol_name IN ('greet','run_pipeline','Engine');"
# 期望 ≥ 3

# ── E2E-2：取消 ──
curl -s -X POST "http://localhost:8100/learning/import-project?user_id=default" \
  -F "file=@<(zip -qr - C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated)" 2>/dev/null \
  || (cd ../.. && zip -qr /tmp/sma_repo.zip growth-agent-integrated && \
      curl -s -X POST "http://localhost:8100/learning/import-project?user_id=default" -F "file=@/tmp/sma_repo.zip")
# 立即取消（大仓库 chunking 需数秒，窗口足够）：
curl -s -X POST "http://localhost:8100/learning/projects/$PID2/cancel"
curl -s http://localhost:8100/learning/projects/$PID2/status | grep -o '"status": *"[a-z]*"'   # cancelled

# ── E2E-3：kill 重启 → 孤儿回收 → retry 续传 ──
curl -s -X POST ".../import-project?user_id=default" -F "file=@/tmp/sma_repo.zip"   # PID3
sleep 2 && taskkill //F //PID $(netstat -ano | grep ":8100" | grep LISTENING | awk '{print $5}' | head -1)
bash dev_test_stack.sh                                                              # 重启（触发孤儿 sweep）
curl -s http://localhost:8100/learning/projects/$PID3/status
# → 200，status=failed，error 含 interrupted（MH-7）
curl -s -X POST "http://localhost:8100/learning/projects/$PID3/retry"
# 轮询至 done；对比 chunk 总数：续传期间已有 chunk 未重建（计数只增、无重复 source_path+chunk_index 组合）
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -tAc "
  SELECT count(*), count(DISTINCT (source_path, chunk_index)) FROM knowledge_chunk
  WHERE material_id=(SELECT material_id FROM code_project WHERE project_id='$PID3');"
# 两个数字必须相等（无重复行，MH-2）

# ── E2E-4：本仓库自举导入零密钥泄漏（ING-04 验收门）──
# 用 E2E-3 完成后的本仓库项目：
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -tAc "
  SELECT count(*) FROM knowledge_chunk WHERE content LIKE '%sk-fake123456789012345678%'
     OR content LIKE '%BEGIN%PRIVATE KEY%';"
# 期望 0（夹具/本仓库密钥均被 redact 或整文件跳过）；同时确认 skipped 清单可见：
curl -s http://localhost:8100/learning/projects/$PID3/status | python -c "import json,sys; d=json.load(sys.stdin); print(len(d['stage_progress'].get('skipped',[])))"

# ── E2E-5：前端（Task 5 手动验收）──
# http://localhost:5266 → 「导入工程(zip)」→ mini_repo.zip → 阶段文案/进度条/取消/失败三态
```

## Risks & Rollback

| # | 风险 | 缓解 | 回滚 |
|---|---|---|---|
| 1 | `tree-sitter-language-pack` 安装失败/ABI 不符（Windows） | STACK.md 已核实 1.23.1 有 win_amd64 wheel；chunker 对 get_parser 全部 try/except，任何解析失败自动退行级——功能不因依赖缺席而断 | requirements 删两行，chunker 行级路径独立可用 |
| 2 | P1 交付与 ARCHITECTURE.md 名称漂移（字段名/CHECK 枚举/ORM 列） | 前置断言步骤强制对 P1 SUMMARY 核对；ingest 包集中引用（jobs.py 单文件触碰 schema），适配面最小 | 只改 jobs.py 常量映射 |
| 3 | uvicorn --reload（dev_test_stack.sh 默认）频繁重启杀任务 | 设计内行为：启动 sweep 标 failed + retry 续传就是验收项（E2E-3）；上传 zip 落盘保证跨重启可续 | — |
| 4 | 大 zip 内存占用（BytesIO 全内存解压） | 单租户本地部署 + 200MB 压缩/256MB 未压缩双帽；超帽 413 明确报错 | 上限字段可调低 |
| 5 | 信任边界：上传 zip 是唯一不可信输入（STRIDE：Tampering/Elevation via zip-slip/bomb、符号链接成员、非 zip 魔数） | 三层防护齐备：魔数 + 大小帽（传输/单文件/总量/条目数）+ 成员名清洗 + 符号链接拒绝 + 全内存不落盘解压（无写穿面）；密钥 redact 先于任何持久化 | — |
| 6 | mem_db(sqlite) 测试与 PG 行为漂移（方言 SQL 混入） | ingest 层强制 ORM 语句（Task 3 明令禁 PG 方言 text()）；E2E 全部打真 PG16 兜底 | — |
| 7 | 与 P3 并行写同表（P2 写 chunk、P3 补 embedding） | 无文件交集；chunk_index 全局递增 + sha1 续传是双方共同契约，P3 只 UPDATE embedding 列不碰索引键 | — |
| 8 | 前端轮询风暴（多项目/关页残留 interval） | 面板卸载/终态双清理；轮询 1.5s 单项目单实例 | — |

**总体回滚**：ingest 包为纯增量新代码，`git revert` 各 commit 即可整体摘除；routes_learning.py 的追加段与 main.py 单行钩子独立可逆；无数据迁移反噬（010 归 P1，chunk 行可整表清）。
