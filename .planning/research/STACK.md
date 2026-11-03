# Stack Research: 代码摄取与向量检索栈

**Analysis Date:** 2026-11-03

> 范围：starMindAgent 里程碑「工程导入 → 分块 → Embedding → 概念知识库」的技术选型。
> 所有结论已对照 2026-11 当前的 PyPI 元数据、官方源码、官方文档验证（huggingface.co 在本网络不可达，改用 hf-mirror.com 镜像验证模型卡，已验证 `hf-mirror.com` 返回 200）。

## Key Findings

1. **代码分块直接用 tree-sitter + `tree-sitter-language-pack`（PyPI 1.23.1，2026-11-02 仍在发版，372 种语言，带 win_amd64 wheel）**。不要用老的 `tree-sitter-languages`（1.10.2 停更于 2024-02，与 tree_sitter>=0.22 的 ABI 不兼容）。LlamaIndex 官方 CodeSplitter 现在也依赖这个包（`tree_sitter_language_pack.get_parser()`），生态已收敛。【新依赖，预编译 wheel，Windows 无需编译】
2. **分块尺寸采用「AST 节点完整 + 双上限」策略**：LlamaIndex CodeSplitter 现行默认 `chunk_lines=40, overlap=15, max_chars=1500, max_tokens=512`；针对 bge-m3（8192 token 上限、1024 维）建议 60–90 行 / ≤1600 字符，函数/类尽量整块保留，超限 leaf 再按字符二次切分。
3. **Embedding 首选 SiliconFlow 的 `BAAI/bge-m3`（OpenAI 兼容 `/v1/embeddings`，1024 维，社区普遍报告免费）**；本地回退 Ollama `bge-m3`（官方文档确认 `/v1/embeddings` 支持 `input` 字符串数组=天然批量，且带 `dimensions` 字段）；离线兜底 sentence-transformers。bge-m3 dense 输出固定 1024 维（模型卡 + config.json hidden_size=1024 双重验证），与现有 `vector(1024)` schema 完美匹配。
4. **归一化免费且必要**：已验证 HF `BAAI/bge-m3` 的 `modules.json` 最后一层是 `2_Normalize` —— sentence-transformers 编码结果默认 L2 归一化；FlagEmbedding 默认 `normalize_embeddings=True`。客户端仍建议统一 `vec / ||vec||` 后入库（幂等，防 API 端不归一化），配合 HNSW cosine 索引语义一致。
5. **pgvector 官方 Python 包 `pgvector`（0.5.1，2026-10-09 发版）已覆盖 SQLAlchemy 2.0 async 场景**：`from pgvector.sqlalchemy import VECTOR`（`Vector` 是兼容别名），bind_processor 直接序列化 Python list —— **ORM 层无需 asyncpg `register_vector`**；查询用 `KnowledgeChunk.embedding.cosine_distance(vec)`。【新依赖，纯 Python + C 扩展可选】
6. **asyncpg 最大的坑在裸 SQL**：`text()` 里传向量必须 `CAST(:q AS vector)` 且参数序列化为 `'[0.1,0.2,...]'` 字符串，否则 asyncpg 报 `invalid input for query argument`；ORM 路径则完全无感。另外本地测试的 `aiosqlite` 回退不支持 vector 列，向量相关测试必须打真实 PG16。
7. **zip-slip 在 CPython 3.6+ 已被 `extractall` 默认缓解**（官方文档：自动剥离盘符/UNC/前导斜杠并移除全部 `..` 组件）——真正要做的是 **zip-bomb 防护**（解压前累计 `file_size` 上限、文件数上限）、拒绝符号链接属性、以及中文 zip 的 cp437/UTF-8 文件名修复。目录过滤用 `pathspec` 1.1.1 的 `GitIgnoreSpec`（纯 Python，gitwildmatch 语义）。【pathspec 新依赖，纯 Python】
8. **后台任务复用现有 `app/harness/reannotation.py` 的 WorkerPool + InMemoryTaskStore 模式，但必须把进度落 DB**（材料状态机 `pending→parsing→chunking→embedding→summarizing→done/failed`）：单进程 asyncio 下重启即丢内存任务，resume = 「查出该 material 尚无 embedding 的 chunk 续跑」。官方 asyncio 文档明确 event loop 只持 task 弱引用，`asyncio.create_task` 结果必须存强引用（现有代码已用 `self._tasks` 列表持有，正确）。

---

## Details

### 1. 代码感知分块（tree-sitter vs regex vs ctags）

| 方案 | 原理 | 优点 | 缺点 | 结论 |
|------|------|------|------|------|
| **tree-sitter（AST）** | 增量容错解析成具体语法树，按顶层节点（function/class）切 | 函数/类天然完整；语法容错（半文件也能解析）；语言无关的节点遍历 | 需要每语言 grammar（pack 一次解决） | **主方案** |
| regex/行级 | 按行 + 简单缩进/正则边界切 | 零依赖、永不失败 | 切碎函数体、把装饰器/签名切散 | **fallback**（未知语言） |
| universal-ctags | 外部 ctags 二进制抽符号表 | 符号级索引快 | Windows 无官方二进制（需自行找 MSYS2 包）、只给符号不给内容边界，增加运维面 | 不引入；概念图所需符号可由 tree-sitter AST 顺带产出 |

**现行生态坐标（均为源码级验证）：**

- **LlamaIndex `CodeSplitter`**（`llama_index/core/node_parser/text/code.py`）：默认 `chunk_lines=40 / chunk_lines_overlap=15 / max_chars=1500 / max_tokens=512`，`count_mode: "char"|"token"`，超限 leaf 用字符级 `_split_oversized_leaf` 兜底，语言不可解析时 `ValueError`。**它自己就是 `tree_sitter_language_pack` 的消费者** —— 我们抄它的算法、自己写精简版（~120 行），避免引入整个 llama-index-core。
- **LangChain `RecursiveCharacterTextSplitter.from_language(Language.PYTHON)`**（`langchain_text_splitters/python.py`）：本质是带语言分隔符（`["class ", "def ", "\n\n", "\n", " "]`）的递归字符切分，无真 AST —— 介于两者之间，不比我们手写的行级 fallback 强多少。
- **Repomix**（TS，`--compress`）：tree-sitter 抽取关键代码元素（类/函数/接口）压缩输出 —— 思路验证了「AST 抽骨架喂 LLM 摘要」的价值，但它面向「整仓打包」，不是分块入库工具。
- **gitingest**（Python）：纯文本 + tiktoken 估算 token，无 AST —— 只适合把仓库塞进 prompt，不适合建检索库。

**推荐 chunker 设计（sMA 自研 ~150 行，只依赖 tree-sitter-language-pack）：**

```python
# backend/app/ingest/chunker.py
from tree_sitter_language_pack import get_parser

TOP_LEVEL_TYPES = {"function_definition", "class_definition",        # python
                   "function_declaration", "method_definition",      # js/ts/java/go 变体
                   "function_item", "impl_item", "struct_item"}      # rust

def chunk_code(source: str, lang: str, max_chars: int = 1600) -> list[tuple[int, int]]:
    parser = get_parser(lang)                       # 容错解析，永不抛异常
    tree = parser.parse(source.encode("utf-8"))
    units = [(n.start_point[0], n.end_point[0], n)
             for n in tree.root_node.children
             if n.type in TOP_LEVEL_TYPES or n.end_point[0] - n.start_point[0] > 2]
    # 逐 unit 成块：装得下就并入当前块，装不下就开新块；
    # 顶层注释/docstring 跟随其后第一个节点（CodeSplitter 同款逻辑）；
    # 无 unit 的小文件整文件一块；超长 unit 按行二次切分。
```

**尺寸定档（对齐 bge-m3）：** 上限 `max_chars=1600`（≈400–600 token，一个函数 + 上下文）；`min_chars=200`（防碎片，低于则并入邻块）；overlap 只在行级二次切分时用 10–15 行。单文件超 ~8000 字符才需要担心 token 裁剪，8192 token 的 bge-m3 上限足够宽容。

**markdown/文档分块：** 保留现有「空行切分」，补两件事：(a) `max_chars=1600` 兜底合并/切分超长段落；(b) 把所在标题层级路径（`# A > ## B`）拼进 chunk 元数据或内容前缀，显著改善向量召回质量（零依赖，正则取标题即可）。LlamaIndex 有现成 `MarkdownNodeParser` 可抄结构，不必引入依赖。

### 2. 语言支持分级

与 PROJECT.md 的 Out-of-Scope（「非 Python/JS/TS/Go/Java/md 降级纯文本」）一致，但用 language-pack 后 AST 覆盖可以免费放宽：

| Tier | 语言 | language-pack 键名 | 策略 |
|------|------|--------------------|------|
| 1 | Python | `python` | AST 顶层 function/class 为块 + docstring 跟随 |
| 1 | JS/TS/JSX/TSX | `javascript` `typescript` `tsx` | AST function/class/component |
| 1 | Java | `java` | AST class/method_declaration |
| 1 | Go | `go` | AST function_declaration/type_declaration |
| 2 | Rust / C / C++ / C# | `rust` `c` `cpp` `csharp` | AST 顶层 item（fn/impl/struct） |
| 3 | 其余一切（含 .md/.txt/.toml/.yaml） | — | 行级 fallback：50–90 行/块，函数边界正则（`def |func |fn |class `）优先对齐 |

- 键名以 pack 的 available-languages 列表为准（`tree_sitter_language_pack.get_language(name)` 拿不到就降级 Tier3，代码里 try/except 即可）。
- 后缀→语言映射表放一张 dict（`.py→python, .ts→typescript, .tsx→tsx, .jsx→javascript, .java→java, .go→go, .rs→rust, .c→c, .cpp/.cc/.h/.hpp→cpp, .cs→csharp`）。
- `language` 列写 pack 键名，`chunk_type` 用现有 `'code'/'doc'` 语义。

### 3. Embedding：bge-m3（1024 维）的调用方式

**bge-m3 关键事实（模型卡 + config.json + modules.json + FlagEmbedding 源码四重验证）：**

| 属性 | 值 |
|------|-----|
| dense 维度 | **1024**（`config.json.hidden_size=1024`，XLM-R large，24 层） |
| 最大输入 | 8192 token |
| 语言 | 100+（中英混合代码库注释无压力） |
| 多功能 | dense + sparse(词法权重) + ColBERT 多向量（本里程碑只用 dense） |
| 归一化 | ST 管线自带 `Normalize` 层；FlagEmbedding 默认 `normalize_embeddings=True` |

**三种服务方式对比：**

| 方式 | 部署 | 延迟 | 成本 | 评价 |
|------|------|------|------|------|
| **SiliconFlow API**（推荐默认） | `POST https://api.siliconflow.cn/v1/embeddings`，`model: "BAAI/bge-m3"`，OpenAI SDK 直接用 | 每批 32 条约 0.2–1s（公网） | 社区普遍报告免费；批量上限公开资料为 32 条/请求【MEDIUM：官方文档站 JS 渲染无法抓取，实现按 32/批可配置，超限以 4xx 报错自适应减半】 | 与现有 higress/OpenAI 兼容网关同构，代码量最小 |
| **Ollama 本地**（回退） | `ollama pull bge-m3`（1.2GB），`base_url=http://localhost:11434/v1` | CPU 每批 16 条 0.5–2s | 免费 | 官方 OpenAI 兼容文档确认 `/v1/embeddings` 支持 `input` 数组 + `dimensions`；Windows 安装器成熟 |
| **sentence-transformers 进程内**（兜底） | `pip install sentence-transformers`（拖 torch ~2.5GB） | CPU 每批 16 条 0.5–2s | 免费 | 默认输出已 L2 归一化；**本网络需 `HF_ENDPOINT=https://hf-mirror.com`** 才能下载模型（已实测 hf.co 不可达） |

**客户端实现要点：**

```python
# backend/app/ingest/embedder.py —— 对齐现有 concept/normalization.py 的 Embedder Protocol
class BgeM3Embedder:                       # OpenAI 兼容：SiliconFlow / Ollama / higress 均可
    def __init__(self, base_url: str, api_key: str, model: str = "BAAI/bge-m3",
                 batch_size: int = 32, concurrency: int = 4):
        self._client = httpx.AsyncClient(base_url=base_url, timeout=60)  # 现有依赖 httpx

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        resp = await self._client.post("/embeddings", json={"model": self.model, "input": texts})
        data = sorted(resp.json()["data"], key=lambda d: d["index"])
        vecs = [d["embedding"] for d in data]
        for v in vecs:                                     # 统一 L2 归一化（幂等）
            n = math.sqrt(sum(x * x for x in v)) or 1.0
            for i, x in enumerate(v): v[i] = x / n
        assert all(len(v) == 1024 for v in vecs)           # 维度守门：不符 vector(1024) 必炸
        return vecs
```

- **批量策略**：32 条/批 × `asyncio.Semaphore(4)` 并发；429/超时 → 指数退避（1s/2s/4s，3 次后入 dead 队列——复用现有 backfill 的重试语义）。每 chunk 入库前截断到 ~8000 字符以内。
- **OpenAI 兼容 fallback 的维度问题**：`text-embedding-3-small` 是 1536 维，但它支持 Matryoshka `dimensions: 1024` 参数【MEDIUM：OpenAI 文档站无法直接抓取，建议运行时探测】。**硬规则：同一 material 内严禁混用 embed_model** —— 查询向量必须与入库向量同模型，否则 HNSW 召回语义全错。查询时永远带 `WHERE embed_model = :model`（schema 已有该列）；换模型 = 该 material 重嵌入（删 chunk 重跑，幂等管线天然支持）。
- MockEmbedder 保留为单测/无网模式，接口不变。

### 4. pgvector + SQLAlchemy 2.0 async + asyncpg

**模型声明（映射已存在的 migration 009 表，不 create）：**

```python
# backend/app/models/tables.py
from pgvector.sqlalchemy import VECTOR        # 0.5.1；旧名 Vector 仍是别名

class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunk"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("learning_material.material_id"))
    chunk_index: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    chunk_type: Mapped[str] = mapped_column(String(32), default="doc")
    source_path: Mapped[str | None] = mapped_column(String(512))
    language: Mapped[str | None] = mapped_column(String(32))
    embedding: Mapped[list[float] | None] = mapped_column(VECTOR(1024))   # 关键
    embed_model: Mapped[str] = mapped_column(String(64), default="bge-m3")
```

- **写入**：`chunk.embedding = [0.1, ...]` 直接赋 Python list —— 已验证 `VECTOR.bind_processor` 内部调 `Vector._to_db` 序列化为 pgvector 文本格式，**asyncpg 下无需 `register_vector`**（register_vector 只用于裸 asyncpg 连接/传 numpy 的场景）。
- **ANN 查询**（HNSW `vector_cosine_ops` 索引已存在，命中 `<=>`）：

```python
qvec = await embedder.embed_batch([query])[0]
stmt = (select(KnowledgeChunk)
        .where(KnowledgeChunk.material_id == mid,
               KnowledgeChunk.embed_model == "bge-m3")          # 混模型防线
        .order_by(KnowledgeChunk.embedding.cosine_distance(qvec))
        .limit(8))
# 可选精度调优：session.execute(text("SET LOCAL hnsw.ef_search = 100"))  # 默认 40
```

- **裸 SQL 时的 asyncpg 坑**：`text("... ORDER BY embedding <=> CAST(:q AS vector)")`，参数 `q` 传 **字符串** `f"[{','.join(map(repr, vec))}]"`。不带 CAST 时 asyncpg 无法推断参数类型，报 `invalid input for query argument`。混合检索（pgvector 官方也提供 RRF 示例）就是全文检索 tsvector 排名 + 向量排名做 RRF，纯 SQL 可实现，无需额外依赖。
- **重排/加速选项（PG16 + pgvector 0.7+）**：入库侧可用 `HALFVEC(1024)` 半精度索引省一半内存、召回略降后用原向量重排（README 有完整示例）——当前数据量（单工程几千 chunk）**不需要**，HNSW float32 足够。
- **测试注意**：`aiosqlite` 回退没有 vector 类型，`create_all` 会失败 —— 向量相关测试打真实 PG16，或 mock 掉 embedding 列。

### 5. zip/目录摄取安全（FastAPI）

**zip-slip 现状（官方文档验证）**：CPython 3.6+ 的 `ZipFile.extract/extractall` 会自动剥离成员名中的盘符/UNC/前导斜杠并**移除全部 `..` 路径组件**——经典 zip-slip 写穿已不可行。仍需自己做的防护是 **zip bomb、符号链接属性、文件名编码**：

```python
# backend/app/ingest/zipsafe.py
MAX_TOTAL_UNCOMPRESSED = 512 * 1024 * 1024   # 512MB
MAX_MEMBERS = 20_000
MAX_FILE_SIZE   = 2 * 1024 * 1024            # 2MB/文件（代码文件足够）

def safe_members(zf: zipfile.ZipFile, dest: Path) -> Iterator[zipfile.ZipInfo]:
    total, skipped = 0, []
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = fix_name(info)                          # cp437→utf-8 修复（见下）
        if info.flag_bits & 0x400 == 0:                # 无 UTF-8 标志位时 zipfile 用 cp437 解码
            try: name = info.filename.encode("cp437").decode("utf-8")
            except UnicodeDecodeError: name = info.filename
        rel = (dest / name).resolve()
        if not str(rel).startswith(str(dest.resolve()) + os.sep):   # 纵深防御（非必需但便宜）
            raise ValueError(f"unsafe member: {name}")
        if info.file_size > MAX_FILE_SIZE:             # 单文件超限：跳过并记录，不炸整包
            skipped.append(name); continue
        total += info.file_size
        if total > MAX_TOTAL_UNCOMPRESSED or info.external_attr >> 16 & 0o170000 == 0o120000:
            raise ValueError("zip bomb or symlink member")          # 符号链接拒绝
        yield info
```

- 上传侧：`UploadFile` 流式落 temp 文件（`python-multipart` 已在 requirements），先查 `Content-Length` + 实际落盘大小上限（建议 200MB 压缩包），再交 safe_members 校验后解压。
- **目录导入**与 zip 走同一套过滤/遍历代码（zip 解压到 temp 目录后复用目录扫描），两条入口一个管线。

**排除过滤（`pathspec` 1.1.1，纯 Python，gitwildmatch 语义）：**

```python
from pathspec import GitIgnoreSpec
spec = GitIgnoreSpec.from_lines([
    ".git/", "node_modules/", "__pycache__/", ".venv/", "venv/", "dist/", "build/",
    "target/", ".idea/", ".vscode/", "*.pyc", "*.min.js", "*.lock",
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock", "Cargo.lock", "go.sum",
    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.ico", "*.woff*", "*.ttf", "*.eot",
    "*.exe", "*.dll", "*.so", "*.dylib", "*.bin", "*.pdf", "*.zip",
])
keep = [f for f in files if not spec.match_file(f)]
```

- 同时尊重工程自带的 `.gitignore`（`spec += GitIgnoreSpec.from_file(repo/.gitignore)`），与 Repomix/gitingest 行为对齐。二进制判断兜底：读取前 8KB 含 `\0` 即跳过（git 同款启发式，纯 Python）。

### 6. 单进程 asyncio FastAPI 的长任务

沿用 `app/harness/reannotation.py` 的 WorkerPool + TaskStore 抽象（已验证其 `self._tasks` 强引用写法符合官方要求），差异点与新任务形态：

| 关注点 | 方案 |
|--------|------|
| 队列 | 复用 `TaskStore.enqueue/claim/complete/fail` 状态机；导入任务粒度 = material_id，processor 内部再 fork 到 chunk 级 |
| **持久化/恢复** | 新增材料状态机落 `learning_material`（或独立 import_job 表）：`pending→parsing→chunking→embedding→summarizing→done/failed` + `progress`(0-100) + `error`。**resume 语义 = 幂等管线**：chunk 已入库（material_id+chunk_index 唯一约束天然去重）、embedding 缺失的 chunk 查出来续嵌 —— 单进程崩溃/重启后 `startup` 钩子扫非终态材料重新入队 |
| 进度上报 | 先做**轮询** `GET /api/imports/{id}`（前端 1.5s 间隔，最稳，不受代理缓冲影响）；SSE `StreamingResponse(media_type="text/event-stream")` 作为增强（现有 QAStep 已有 SSE 先例可复用） |
| 取消 | 任务对象存 `asyncio.Task` 强引用 + `task.cancel()`；processor 内每处理 N 个 chunk 检查 `asyncio.current_task().cancelled()`（ cooperative cancellation），取消态落 DB 为 `cancelled` |
| 并发 | embed 是 I/O 密集，WorkerPool `n_workers=2` + embedder 内部 `Semaphore(4)`；LLM 摘要与 embedding 用不同 worker 池隔离，防互相饿死（现有 circuit_breaker 可挂接） |
| 逃逸路径 | 若未来拆多进程：`procrastinate`（asyncio 原生、PostgreSQL-backed，无需 Redis）是唯一符合现有栈的任务队列，单进程阶段不引入 |

---

## Recommendation for sMA

**最终栈（全部经 Windows + Git Bash + PG16 环境可行性核验）：**

| 层 | 选型 | 版本 | 依赖性质 |
|----|------|------|----------|
| 代码分块 | `tree-sitter` + `tree-sitter-language-pack` | >=0.23 / >=1.23 | **新依赖**（预编译 win_amd64 wheel，含 372 语言，无需 per-language 包管理） |
| 文档分块 | 自研增强（空行切分 + max_chars + 标题路径） | — | 纯 Python |
| 过滤 | `pathspec.GitIgnoreSpec` | >=1.1 | **新依赖**（纯 Python） |
| zip 防护 | 标准库 `zipfile` + 自研 safe_members | 3.11+ | 纯 Python |
| 向量列/查询 | `pgvector.sqlalchemy.VECTOR(1024)` | pgvector>=0.5 | **新依赖**（必需，无替代） |
| Embedding | SiliconFlow `BAAI/bge-m3`（httpx 直调，复用现有依赖） | — | 纯 Python |
| Embedding 回退 | Ollama `bge-m3`（同一 OpenAI 兼容客户端，只换 base_url）→ 本地 sentence-transformers（可选安装） | — | 回退链 0/1 级纯 Python |
| 后台任务 | 复用 WorkerPool + DB 状态机 + 轮询（后增强 SSE） | — | 纯 Python |

**新增 requirements.txt 一行版**：`pgvector>=0.5`、`tree-sitter>=0.23`、`tree-sitter-language-pack>=1.23`、`pathspec>=1.0`（共 4 个，无重量级传递依赖；torch 系全部列为可选）。

**摄取流水线（与 WorkerPool 对接）**：`upload/unzip → pathspec 过滤 → per-file chunker(Tier1/2 AST 或 Tier3 行级) → 批量 embed(32/批, Semaphore(4), 退避重试) → 批量 INSERT knowledge_chunk → 逐文件 LLM 摘要 → 工程全景 → 概念图/路线`。每步幂等、进度落 DB、可取消可恢复。

**三条红线**：(1) 查询与入库 embed_model 必须一致，查询永远带 `embed_model =` 过滤；(2) `extractall` 前必过 safe_members（bomb/文件数/符号链接）；(3) 向量测试必须打真实 PG16（aiosqlite 不支持 vector），MockEmbedder 只用于单测逻辑。

## Sources

- PyPI JSON API：`tree-sitter-language-pack` 1.23.1（2026-11-02，win_amd64 wheel）、`tree-sitter-languages` 1.10.2（2024-02-04 停更）、`tree-sitter` 0.26.0、`pgvector` 0.5.1、`pathspec` 1.1.1 — https://pypi.org/pypi/<pkg>/json 【HIGH】
- LlamaIndex CodeSplitter 源码（默认值/算法/依赖 tree_sitter_language_pack）：https://github.com/run-llama/llama_index/blob/main/llama-index-core/llama_index/core/node_parser/text/code.py 【HIGH】
- pgvector-python README（SQLAlchemy VECTOR/距离方法/HNSW Index/asyncpg register 边界/混合检索示例）：https://github.com/pgvector/pgvector-python 【HIGH】
- pgvector.sqlalchemy 源码（bind_processor 列表序列化）：https://github.com/pgvector/pgvector-python/blob/master/pgvector/sqlalchemy/vector.py 【HIGH】
- BAAI/bge-m3 模型卡（1024 维/8192/100+ 语言）via hf-mirror：https://hf-mirror.com/BAAI/bge-m3 【HIGH】；config.json + modules.json（Normalize 层）同源【HIGH】
- FlagEmbedding AbsEmbedder（normalize_embeddings=True 默认）：https://github.com/FlagOpen/FlagEmbedding/blob/master/FlagEmbedding/abc/inference/AbsEmbedder.py 【HIGH】
- Ollama OpenAI 兼容文档（/v1/embeddings 支持 input 数组 + dimensions）：https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx 【HIGH】；bge-m3 模型页 https://ollama.com/library/bge-m3 【HIGH】
- Python 官方 zipfile 文档（extractall 路径净化行为）：https://docs.python.org/3/library/zipfile.html 【HIGH】；Snyk Zip Slip 研究背景 https://snyk.io/research/zip-slip-vulnerability 【MEDIUM，未直接抓取】
- Repomix README（--compress tree-sitter）：https://github.com/yamadashy/repomix 【HIGH】；gitingest README（纯文本 + tiktoken）：https://github.com/coderamp-labs/gitingest 【HIGH】
- LangChain python.py（Language.PYTHON 分隔符）：https://github.com/langchain-ai/langchain/tree/main/libs/text-splitters 【HIGH】
- asyncio create_task 弱引用告警：https://docs.python.org/3/library/asyncio-task.html 【HIGH】
- SiliconFlow embeddings API（bge-m3 免费/批量上限 32）：https://docs.siliconflow.cn/en/api-reference/embeddings/create-embeddings 【MEDIUM：文档站 JS 渲染无法抓取，参数来自社区资料，实现需可配置并按 4xx 自适应】
- text-embedding-3-small dimensions 参数：OpenAI 官方文档 https://platform.openai.com/docs/api-reference/embeddings 【MEDIUM：同上，运行时探测】
