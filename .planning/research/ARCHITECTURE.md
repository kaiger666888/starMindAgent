# Architecture Research: 工程导入管线与系统集成

**Project:** starMindAgent — 里程碑「导入代码工程 → 概念可探索知识库 → 浅到深引导探索」
**Analysis Date:** 2026-11-03
**Mode:** Architecture（基于现有代码库的集成设计，非绿地设计）
**Grounding:** 已通读 backend/app/{learning,concept,inference,harness,qastep,search,api,models}、migrations 001-009、mcp-server/server.py、frontend/src/{api/client.js,components/TreeView.jsx,App.jsx} 全部关键文件；外部事实（pgvector RRF、zipfile 安全性）经官方来源核实并已写入 research-store。

---

## Key Findings

1. **project 就是"一份特殊的 learning_material"** —— 现有上下文注入链路（`routes_qa.py` 3 处调用 `get_material_context[_detail]`，子层经 `qa_step.material_id` 继承）和 L0 渲染链路（TreeView `setRoot(answer=md 原文)`）全部以 material_id 为锚。把代码工程的「综合报告 md」存为 material.content，项目探索即可**零改动**复用注入/渲染/下钻全链路。这是整个设计的支点。
2. **embedding 侧完全空白**：`knowledge_chunk.embedding vector(1024)`（009 迁移，HNSW 已建）存在但**无任何 ORM 模型、无 writer/reader**；`config.py` 无 embedding 配置；`requirements.txt` 无 pgvector 客户端。设计必须自带 EmbeddingBackend 协议 + 降级路径（词法优先，向量可选），不能假设网关一定有 `/embeddings`。
3. **ConceptEdge origin='domain_graph' 从未被写入**（grep 全库确认：`extend_domain_graph` 只返回内存中的灰色扩展节点，`memory/export.py` 注释明说"domain_graph 是扩展视图不导"）。前端概念图第三个 tab 永远为空。导入管线可首次填充它 —— 零 UI 改动获得"架构视图"。
4. **长任务基建选型**：`harness.WorkerPool/TaskStore`（claim/fail-to-dead 语义）是为"大量小而幂等的单件任务"设计的；导入是**单个有序多阶段作业**，需要 DB 持久化阶段机 + 进度 + 协作式取消 + sha1 断点续传。复用 WorkerPool 的*模式*（状态落库、重试上限、孤儿回收）但不复用类本身；runner 用 `get_harness()` 同款单例模式。
5. **LLM 调用是主要成本与故障面**：`complete_text` 实测单次 80-240s、网关有 thinking-leak 空正文问题（learning/service.py 已有重试+兜底模式）。导入管线的 LLM 调用必须设硬上限（模块摘要 ≤ 50 次调用）且每级都有非 LLM 兜底。
6. **路由探索可以完全建立在现有下钻机制上**：route level 的"开始探索" = 对上一层根 qa_step 做 `drilldown`（复用 `fork_child` 深度链、概念链压缩、SSE 事件）；完成度 = 现有 `qa_step.checked`（007）+ 概念 `understood` 派生，**无需新的完成度写入路径**。

**NEW vs REUSED 总账**（详见各节）：REUSED —— material 上下文注入、import_markdown 落库路径、三段式概念抽取 + normalizer、ConceptService 边/视图、fork_child/drilldown、checked/understood、complete_text、get_harness 单例模式、前端 setRoot/subscribe/startFromConcept 事件总线。NEW —— ingest 包（walker/chunker/embedder/summarizer/synthesizer/route_planner/runner）、hybrid 检索、5 张新表 + knowledge_chunk 2 列、9 个 API 端点、4 个 MCP 工具、RoutePanel 组件。

---

## Data Model

### 方案对比

| 方案 | 描述 | 结论 |
|------|------|------|
| (a) 纯新 project 表 | 独立于 learning_material 建项目实体 | ✗ 上下文注入/渲染/下钻全部锚定 material_id，另起实体会分叉这三条链路 |
| (b) learning_material 加 kind='project' + metadata JSONB | 单表扛所有语义 | ✗ 11 态状态机 + 每秒级进度写 JSONB 打在热表上；content NOT NULL 反正要求我们给报告正文 —— (b) 的载荷最终就是 (a') 的 material 行 |
| (c) 只用 knowledge_chunk.material_id | 不建项目实体 | ✗ 无处放导入状态/进度/路线/模块摘要，取消与 resume 无锚点 |
| **(a') material 行 + 1:1 code_project 元数据表** | 项目综合报告存为 learning_material（content=报告 md），code_project 持有导入生命周期 | ✓ 推荐。报告是天然的"材料"，L0 根层与上下文注入零改动；生命周期列隔离在附属表 |

### Migration 010（确切 DDL）

```sql
-- 010_code_project.sql
-- 代码工程导入：project = 1 份特殊 learning_material（content=综合报告 md）+ code_project 元数据行

CREATE TABLE IF NOT EXISTS code_project (
    project_id      UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    material_id     UUID        NOT NULL REFERENCES learning_material(material_id) ON DELETE CASCADE,
    user_id         TEXT        NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
    name            TEXT        NOT NULL,                  -- 项目名（zip 文件名或目录名）
    source_type     TEXT        NOT NULL DEFAULT 'zip',    -- 'zip' | 'local_path'
    source_ref      TEXT,                                  -- zip 原始文件名或本地绝对路径
    status          TEXT        NOT NULL DEFAULT 'pending',
    stage_progress  JSONB       NOT NULL DEFAULT '{}',     -- {"files_done":12,"files_total":340,"chunks":1800,"skipped":["a.min.js"]}
    stats           JSONB       NOT NULL DEFAULT '{}',     -- {"file_count":..,"chunk_count":..,"concept_count":..,"languages":{"py":120,"ts":40}}
    error           TEXT,
    session_id      UUID,                                  -- 项目 qa_session（domain_tag='project:<slug>'，概念/边挂此）
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_project_status CHECK (status IN (
        'pending','walking','chunking','embedding','summarizing',
        'synthesizing','extracting','planning','done','failed','cancelled'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_code_project_material ON code_project (material_id);
CREATE INDEX IF NOT EXISTS idx_code_project_user ON code_project (user_id, created_at DESC);

-- 文件清单：sha1 去重（retry/续传跳过未变文件）+ 进度 + 文件摘要
CREATE TABLE IF NOT EXISTS project_file (
    file_id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    rel_path        TEXT        NOT NULL,
    module_path     TEXT        NOT NULL DEFAULT '.',      -- 归一化 '/' 分隔目录
    language        VARCHAR(32),
    size_bytes      INT         NOT NULL DEFAULT 0,
    sha1            CHAR(40)    NOT NULL,
    chunk_count     INT         NOT NULL DEFAULT 0,
    summary         TEXT,                                  -- 单文件摘要（LLM 或 docstring 启发式）
    is_summarized   BOOLEAN     NOT NULL DEFAULT FALSE,    -- resume 断点：True 则摘要阶段跳过
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_project_file UNIQUE (project_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_project_file_module ON project_file (project_id, module_path);

-- 模块（目录）聚合：synthesizer 的输入，前端"架构总览"数据源
CREATE TABLE IF NOT EXISTS project_module (
    module_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    module_path     TEXT        NOT NULL,
    file_count      INT         NOT NULL DEFAULT 0,
    summary         TEXT,                                  -- 模块职责一句话（LLM）
    mechanisms      JSONB       NOT NULL DEFAULT '[]',     -- ["质量评估装配", ...] 模块内关键机制名
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_project_module UNIQUE (project_id, module_path)
);

-- knowledge_chunk 增列（表来自 009，不动既有列；embedding vector(1024)+HNSW 已在）
ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS module_path VARCHAR(512);
ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS symbol_name VARCHAR(256);  -- 代码块首个顶层 def/class
CREATE INDEX IF NOT EXISTS idx_chunk_module ON knowledge_chunk (material_id, module_path);
-- chunk_type 语义扩展（列已存在，无需 DDL）：'doc'(默认) | 'code' | 'file_summary' | 'readme'

-- 探索路线：plan 骨架（LLM 规划结果）+ 每层运行时状态
CREATE TABLE IF NOT EXISTS explore_route (
    route_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
    plan_version    INT         NOT NULL DEFAULT 1,
    rationale       TEXT,                                  -- LLM 生成的浅->深主线说明
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_route_project UNIQUE (project_id)
);

CREATE TABLE IF NOT EXISTS explore_route_level (
    id                  UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    route_id            UUID        NOT NULL REFERENCES explore_route(route_id) ON DELETE CASCADE,
    level_index         INT         NOT NULL,              -- 1..N（L0 = 项目报告根层，不占 route level）
    title               TEXT        NOT NULL,              -- 「整体架构：模块如何拼起来」
    guiding_question    TEXT        NOT NULL,              -- 直接作为 drilldown 问句
    target_concept_ids  JSONB       NOT NULL DEFAULT '[]', -- 该层应弄懂的概念 id（规划期解析）
    target_concept_names JSONB      NOT NULL DEFAULT '[]', -- 规范名冗余（概念被 merge 后 ids 失效仍可显示）
    root_qa_id          UUID,                              -- 该层探索树根（POST start 后回填；即 drilldown 产物）
    started_at          TIMESTAMPTZ,
    CONSTRAINT uq_route_level UNIQUE (route_id, level_index)
);
```

ORM（`models/tables.py` 追加，复用现有 `_UUID`/`_JSONB` sqlite 兼容变体）：

```python
class CodeProject(Base):
    __tablename__ = "code_project"
    project_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    material_id: Mapped[str] = mapped_column(ForeignKey("learning_material.material_id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("app_user.user_id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text, default="zip")
    source_ref: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="pending")
    stage_progress: Mapped[dict] = mapped_column(_JSONB, default=dict)
    stats: Mapped[dict] = mapped_column(_JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    session_id: Mapped[str | None] = mapped_column(_UUID)   # 与 concept_edge 同约定：无 FK
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
# ProjectFile / ProjectModule / ExploreRoute / ExploreRouteLevel 同构，从略
# KnowledgeChunk（首个 ORM 模型，只读+写入两用）：
class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunk"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    material_id: Mapped[str] = mapped_column(ForeignKey("learning_material.material_id", ondelete="CASCADE"))
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    chunk_type: Mapped[str] = mapped_column(String(32), default="doc")
    source_path: Mapped[str | None] = mapped_column(String(512))
    language: Mapped[str | None] = mapped_column(String(32))
    module_path: Mapped[str | None] = mapped_column(String(512))
    symbol_name: Mapped[str | None] = mapped_column(String(256))
    embedding = None   # 向量列不进 ORM：插入/检索走 text() SQL（pgvector 字面量），避免方言纠缠
```

**设计注记**
- `qa_step.material_id` 外键不变：项目探索树的所有层继承项目 material_id（`fork_child` 已有继承逻辑），`routes_qa.py` 的 3 处注入调用**一行不改**。
- 概念抽取沿用 `concept_node`/`concept_edge`，`domain_tag = 'project:<slug>'`；项目 session 的边 origin='co_occurrence'（同文件共现）与 'domain_graph'（LLM 结构关系）—— 后者首次填满前端第三 tab。
- route 的 target_concept_names 冗余是刻意的：normalizer merge 后 ids 可能失效，名字保证前端永不空白。

---

## Ingestion Pipeline

### 阶段图

```
POST /learning/import-project (zip multipart) 或 /import-project-local {path}
  └─ runner.submit(project_id)          # 立即 202 返回；asyncio.create_task
      │
      ├─ S1 walking      walk_zip()/walk_local() → project_file 行
      │                  过滤(扩展名/排除目录/大小/数量上限) + sha1 + language + module_path 归一化
      ├─ S2 chunking     chunk_file() → knowledge_chunk 行（code: 顶层 def/class 切；doc: 标题/空行切）
      ├─ S3 embedding    EmbeddingBackend.embed_batch()（未配置/失败 → 整段跳过，embedding 留 NULL）
      ├─ S4 summarizing  重要文件摘要（≤80 文件：README/入口/配置/每模块最大文件）→ project_file.summary
      │                  模块聚合：每模块 1 次 LLM（文件骨架列表 → 模块职责 + mechanisms）→ project_module
      ├─ S5 synthesizing 1 次 LLM：模块摘要 + lockfile 技术栈探测 → 综合报告 md
      │                  ── 复用 import_markdown 落库路径 ──
      │                  写 learning_material(content=报告) + qa_session(domain_tag='project:<slug>')
      │                  + L0 qa_step(question=项目名, answer=报告, material_id=..., status='waiting', depth=0)
      ├─ S6 extracting   概念抽取：keyword_candidates(报告+模块摘要) → _llm_refine_concepts → normalizer.normalize
      │                  边：同文件概念共现 → origin='co_occurrence'；LLM 结构关系(module A 用机制 B)
      │                  → origin='domain_graph'；全部挂 code_project.session_id
      └─ S7 planning     1 次 LLM：模块摘要+概念清单 → 3-5 层路线 → explore_route + explore_route_level
      done（status='done'，前端轮询 GET /status 结束）
```

### 运行时载体：IngestRunner 单例（NEW）

**为什么不复用 harness.WorkerPool**：TaskStore 的 claim/fail-to-dead 语义面向"大量同质单件任务"（每 qa 补标注），任务间无序、无跨阶段依赖。导入是单作业 7 阶段有序流水，需要：阶段间状态落库（崩溃后知道死在 S4）、文件级进度、协作式取消、sha1 续传。复用的是 WorkerPool 的*设计模式*（状态持久化、重试上限、孤儿回收），不是类。

```python
# app/ingest/runner.py (NEW) —— get_harness() 同款单例模式 (REUSED pattern)
class IngestRunner:
    def __init__(self):
        self._jobs: dict[str, asyncio.Task] = {}
        self._cancel: set[str] = set()

    async def submit(self, project_id: str, source: "FileSource") -> None:
        self._jobs[project_id] = asyncio.create_task(self._run(project_id, source))

    async def cancel(self, project_id: str) -> None:
        self._cancel.add(project_id)   # 协作式：阶段边界与文件循环间检查

    async def _run(self, project_id: str, source: "FileSource") -> None:
        stages = [(ST_WALK, walker_stage), (ST_CHUNK, chunk_stage), (ST_EMBED, embed_stage),
                  (ST_SUMMARIZE, summarize_stage), (ST_SYNTH, synth_stage),
                  (ST_EXTRACT, extract_stage), (ST_PLAN, plan_stage)]
        try:
            for stage_id, fn in stages:
                await set_status(project_id, stage_id)          # UPDATE code_project
                if project_id in self._cancel:
                    await set_status(project_id, "cancelled"); return
                await fn(project_id, source,
                         cancel_check=lambda: project_id in self._cancel)
            await set_status(project_id, "done")
        except Exception as e:
            await set_failed(project_id, str(e))                # error 列 + status='failed'
        finally:
            self._jobs.pop(project_id, None)

_runner: IngestRunner | None = None
def get_ingest_runner() -> IngestRunner:
    global _runner
    if _runner is None:
        _runner = IngestRunner()
    return _runner
```

**取消 + resume**
- 取消：`POST /projects/{id}/cancel` → `_cancel.add(id)`；每个阶段函数在文件循环 / LLM 调用之间查 `cancel_check()`，最多滞后一个文件/一次调用。已写入的 chunk/file 行保留（一致：sha1 续传按文件粒度跳过）。
- resume：`POST /projects/{id}/retry` → 从当前 status 对应阶段重入 `fn` 链。续传判据：(1) S2/S3 按 `project_file` 行存在性 + sha1 跳过未变文件；(2) S4 按 `is_summarized`；(3) S5-S7 若产物已存在（material content 非空 / route 已建）则跳过。
- CPU 密集段（jieba 分词、大文件切分）用 `asyncio.to_thread` 包裹，避免卡 SSE 流事件循环。

### 失败 / 降级策略

| 失败点 | 策略 | 兜底产物 |
|--------|------|----------|
| 单文件读取/切分异常 | 跳过 + 记入 stage_progress.skipped | 其余文件不受影响 |
| 单文件 sha1 重复 | 跳过（续传语义） | — |
| 文件数 > 上限(2000)/解压总量 > 256MB | 拒绝或按目录深度截断 | stage_progress 记录截断 |
| LLM 模块摘要失败 | 3 次退避重试（REUSED `_llm_refine_concepts` 的 retry/thinking-leak 模式）→ 失败则启发式摘要（docstring+文件名拼接） | project_module.summary 非空可用 |
| LLM 综合报告失败 | 重试 → 降级为模板报告（技术栈 + 模块清单 + 文件统计表格，纯代码拼装） | learning_material.content 一定非空 |
| 概念抽取 LLM 失败 | REUSED `fallback_top(candidates, n=8)` | 概念仍然入库 |
| route 规划 LLM 失败 | 重试 → 静态 3 层模板（技术栈→核心机制→关键实现） | explore_route 永远可生成 |
| embedder 不可用/报错 | NullEmbedder 返回 None，embedding 留 NULL | 检索自动退词法（见下节） |
| 进程崩溃 | status 停留在当时阶段，error 空 | retry 端点续传 |

### walker / chunker 关键签名

```python
# app/ingest/walker.py (NEW)
@dataclass
class FileEntry:
    rel_path: str; module_path: str; language: str | None
    size_bytes: int; sha1: str; content: str   # zip 内全内存，local 路径读盘

INCLUDE_EXTS = {".py",".ts",".tsx",".js",".jsx",".go",".java",".rs",".c",".h",".cpp",
                ".md",".txt",".sql",".yaml",".yml",".toml",".json",".proto"}
EXCLUDE_DIRS = {"node_modules",".git","dist","build","__pycache__",".venv","venv",
                "vendor","target",".next","coverage",".idea",".vscode"}
# zip-slip：zipfile._extract_member 已滤 ''/'.'/'..'（CPython 3.12 源码核实），
# 但我们根本不落盘——zipfile.ZipFile.open(member) 全内存读；仍防御性跳过含 '..' 的条目名。
# zip-bomb：累计解压字节 > 上限即中止。GBK 文件名：flag_bits & 0x800 无 UTF-8 标记时按 cp437/gbk 尝试解码。

async def walk_zip(data: bytes, *, max_files: int = 2000,
                   max_total_bytes: int = 256 * 1024 * 1024) -> list[FileEntry]: ...
async def walk_local(root: str, *, max_files: int = 2000) -> list[FileEntry]: ...  # os.walk，同过滤器

# app/ingest/chunker.py (NEW)
@dataclass
class ChunkDraft:
    content: str; chunk_type: str   # 'code' | 'doc' | 'file_summary' | 'readme'
    symbol_name: str | None         # 代码块首个顶层 def/class

CODE_DEF_RE = re.compile(r"^(?:async\s+)?(?:def|class|function|func|fn|export|public\s+\w+)\b", re.M)
def chunk_file(entry: FileEntry, *, max_chars: int = 1200) -> list[ChunkDraft]:
    """代码：顶层符号切分（symbol_name 记录），无符号命中退 60 行窗口(重叠 4 行)；
    md/doc：标题/空行切分（语义同 learning/service.get_material_context_detail 的 blank-line 切法）。
    文件 < max_chars 直接单块。"""
```

```python
# app/ingest/embedder.py (NEW) —— 协议 + 双实现 + 环境开关
class EmbeddingBackend(Protocol):
    async def embed_batch(self, texts: list[str]) -> list[list[float] | None]: ...

class NullEmbedder:            # 默认。config 未配 EMBEDDING_BASE_URL 时使用
    async def embed_batch(self, texts): return [None] * len(texts)

class OpenAICompatibleEmbedder:  # 复用 LLM 网关 /embeddings（若可用；bge-m3=1024 维与 009 列匹配）
    def __init__(self, base_url, api_key, model, dim=1024, batch_size=32): ...
# config.py 增：EMBEDDING_BASE_URL/EMBEDDING_API_KEY/EMBEDDING_MODEL/EMBEDDING_DIM/INGEST_EMBED_BATCH
# 写入：INSERT ... embedding = CAST(:vec AS vector)，vec='[0.1,0.2,...]' 字面量 —— 无需 pgvector pip 包
```

---

## Retrieval Integration

### 升级 get_material_context_detail 为混合检索（签名不变）

现状：每次提问把 `content_plain` 按空行重切 + jieba 词命中打分（`learning/service.py:275`）。有 chunks 的材料（项目）改走 knowledge_chunk；普通 md 导入维持原路径。**三个调用点（/qa/start、/stream 重建、/drilldown）零改动**。

```python
# app/learning/retrieval.py (NEW)
async def hybrid_chunk_search(material_id: str, query: str, k: int = 6) -> list[dict]:
    """词法腿(总是可用) + 向量腿(配置了 embedder 才有) —— RRF 融合（k=60，
    算法经 pgvector 官方 rrf.py 示例核实；中文无 zhparser，故词法腿在应用侧做而非 FTS）。"""
    terms = [w for w in jieba.lcut(query) if len(w) >= 2][:12]
    async with session_scope() as s:
        lex_rows = (await s.execute(text("""
            SELECT id, content, COALESCE(module_path,'') AS mp, COALESCE(symbol_name,'') AS sym
            FROM knowledge_chunk
            WHERE material_id = CAST(:mid AS uuid)
              AND content ILIKE ANY(:terms)
            LIMIT 40"""), {"mid": material_id,
                           "terms": [f"%{t}%" for t in terms]})).mappings().all()
        scored = sorted(lex_rows, key=lambda r: -sum(1 for t in terms if t in r["content"]))
        lex_rank = {r["id"]: i + 1 for i, r in enumerate(scored[:20])}
        vec_rank = {}
        vec = await default_embedder().embed_query(query)   # NullEmbedder → None，跳过
        if vec:
            rows = (await s.execute(text("""
                SELECT id FROM knowledge_chunk
                WHERE material_id = CAST(:mid AS uuid) AND embedding IS NOT NULL
                ORDER BY embedding <=> CAST(:v AS vector) LIMIT 20"""),
                {"mid": material_id, "v": f"[{','.join(map(str, vec))}]"})).all()
            vec_rank = {r[0]: i + 1 for i, r in enumerate(rows)}
    K = 60
    ids = set(lex_rank) | set(vec_rank)
    fused = sorted(ids, key=lambda i: -(1/(K + lex_rank.get(i, 10**9))
                                      + 1/(K + vec_rank.get(i, 10**9))))
    return await load_chunks(s, fused[:k])   # content + mp + sym（provenance 用）

# learning/service.py 内改造（唯一改动点）：
async def get_material_context_detail(material_id, query, max_chars=2000) -> dict:
    if await _has_chunks(material_id):                      # NEW：SELECT 1 FROM knowledge_chunk LIMIT 1
        return await _context_from_chunks(material_id, query, max_chars)
    return await _context_from_plain(material_id, query, max_chars)   # REUSED：现有实现原样搬移
```

`_context_from_chunks`：把命中 chunk 组装为现有 dict 形状（`context_text/snippets/preparation/total_chunks/matched_chunks`），**向后兼容**；snippets 加 provenance 前缀 `"{module_path}/{symbol_name} — …"`，前端 ContextBlock 可直接渲染。`preparation = matched_chunks/total_chunks` 语义不变。零命中时同样返回空 context（沿用"不注入材料开头"的防同质化决策）。

### 注入预算（context.py）

**结构零改动**：`_MATERIAL_BUDGET = 600` 槽位继续承接 project chunks。代码片段按 `path:symbol — 前 160 字符` 紧凑格式拼装，600 token ≈ 5-7 个片段，够指引模型方向；细节由模型第二轮 `code_query` 工具（ripgrep，REUSED `search/codebase.py`）补齐 —— 这是现有双轮架构的自然分工：**chunks 定位模块，rg 拉真实代码**。

```python
# retrieval._context_from_chunks 内的格式化（保证预算效率）：
snippet = f"{mp}/{sym} — {content[:160]}" if sym else f"{mp} — {content[:160]}"
```

---

## Exploration Route Design

### 数据模型

见 DDL（explore_route + explore_route_level）。要点：
- **每层 = 引导问题 + 目标概念集合**，L0 是项目报告根层（S5 产物），route level 从 1 起。
- **完成度派生而非写入**：level 状态 = `root_qa_id IS NULL → pending`；root qa `checked=true`（REUSED 007 手动勾选）或目标概念中 ≥ 半数 `understood`（REUSED `explore_count>=2` 语义，前端 resumeSession 已在用同一判据）→ `done`；否则 `active`。GET 时计算，无写路径、无并发问题。

### 路线如何映射到现有 /qa 机制（核心复用）

```python
# routes_learning.py (NEW endpoint 实现)
@router.post("/projects/{project_id}/route/{level_index}/start")
async def start_route_level(project_id: str, level_index: int):
    async with session_scope() as s:
        proj, lvl, prev = await _load_route_ctx(s, project_id, level_index)
        if lvl.root_qa_id: raise HTTPException(409, "level already started")
        parent_qa_id = (prev.root_qa_id if prev and prev.root_qa_id
                        else await _project_l0_qa_id(s, proj.material_id))   # L1 从项目报告层下钻
        primary_concept = lvl.target_concept_ids[0] if lvl.target_concept_ids else None
    # 复用 drilldown 主流程：fork_child 继承 material_id + 深度链 + 概念链压缩
    started = await qa_service.drilldown(parent_qa_id, primary_concept,
                                         question=lvl.guiding_question, mode="ask")
    async with session_scope() as s:
        await s.execute(text("UPDATE explore_route_level SET root_qa_id=CAST(:q AS uuid), "
                             "started_at=now() WHERE id=CAST(:id AS uuid)"),
                        {"q": started["qa_id"], "id": lvl.id})
    return started   # 前端照常 subscribe SSE —— 与点击概念下钻完全同构
```

- **浅到深的载体就是现有探索树**：L1 根 = L0 的 drilldown 子层，L2 根 = L1 根的 drilldown 子层……`settings.max_explore_depth=6` 天然容纳 3-5 层路线；层内自由下钻走既有概念点击流程，不受路线约束（路线是导轨不是围栏）。
- **LLM 规划输出契约**（route_planner.py，复用 `_parse_items_lenient` 容错解析）：

```json
[{"level_index": 1, "title": "整体架构：模块如何拼起来",
  "guiding_question": "深入解释「整体架构分层」——各模块职责与依赖方向是怎样的？",
  "target_concepts": ["FastAPI 路由装配", "SQLAlchemy 会话管理"]},
 {"level_index": 2, "title": "核心机制：概念抽取与归一化", "...": "..."}]
```

### 前端呈现

新增 `ProjectRoutePanel.jsx`（约 150 行，挂在 explore 视图左栏 TreeView 下方）：纵向层级卡（L1..Ln：标题 / 引导问题 / 目标概念徽标 / 状态点）+「开始探索」按钮。点击 → `api.startRouteLevel()` → 返回 qa_id 后走 `pushLayer + subscribe`（TreeView 现有模式，经 `window.dispatchEvent('starmind:routeLevelStart')` 事件总线触发，与 ConceptGraph 的 `startFromConcept` 事件同构）。进度徽标复用 TreeView 的准备度/概念完成度进度条视觉语言。

---

## API & MCP Surface

### FastAPI（全部挂进现有 `routes_learning.py`，prefix=/learning 已注册，main.py 零改动）

```
POST /learning/import-project            multipart: file(.zip) + query: user_id
                                         → 202 {project_id, material_id, status:'pending'}
POST /learning/import-project-local      {user_id, path, name?}          # dev 便利（对齐 CODEBASE_DIR 用法）
                                         → 202 {project_id, ...}
GET  /learning/projects?user_id=                                         → [{project_id,name,status,stage_progress,stats,created_at}]
GET  /learning/projects/{pid}/status                                     → {status, stage_progress, error, stats}
POST /learning/projects/{pid}/cancel                                     → {status:'cancelled'}
POST /learning/projects/{pid}/retry                                      → 202 {status}  # sha1 断点续传
GET  /learning/projects/{pid}/route                                      → {route_id, rationale, levels:[{level_index,title,guiding_question,target_concept_names,status,root_qa_id}]}
POST /learning/projects/{pid}/route/{level}/start                        → {qa_id, session_id, ...}   # drilldown 语义，前端接 SSE
GET  /learning/projects/{pid}/modules                                    → [{module_path,file_count,summary,mechanisms}]
# 报告正文复用现有 GET /learning/materials/{material_id} —— 不加新端点
```

MCP（`mcp-server/server.py` 追加 4 个 tool，复用 `_request`/`_consume_sse`）：

```python
@mcp.tool()
async def import_project(path: str, user_id: str = DEFAULT_USER) -> str:
    """导入本地代码工程目录（或 .zip 绝对路径）建项目知识库：综合报告 + 概念图 + 探索路线。
    阻塞轮询 status 直至 done/failed（timeout 600s），返回 project_id/概念数/路线层数。"""

@mcp.tool()
async def get_project_status(project_id: str) -> str: ...
@mcp.tool()
async def get_project_route(project_id: str) -> str: ...
@mcp.tool()
async def start_route_level(project_id: str, level: int) -> str:
    """开始某层引导探索：内部调 start 端点 + _consume_sse 收口，返回首层回答与概念，
    后续层内自由下钻走现有 drilldown tool。"""
```

---

## Frontend Integration

最小触达策略：**只改 TreeView + client.js，新增一个组件，其余零改动**。

| 文件 | 改动 | NEW/REUSED |
|------|------|-----------|
| `api/client.js` | +8 个函数：importProject/importProjectLocal/getProjectStatus/cancelProject/retryProject/getProjectRoute/startRouteLevel/getProjectModules（~60 行，均照 uploadMarkdown/startQA 现有 fetch 风格） | NEW |
| `components/TreeView.jsx` | 导入行加第二按钮「导入代码项目」`accept=".zip"`；`onImportProject`：upload → 2s 轮询 `getProjectStatus` → done 后 `setRoot({qa_id: 项目L0, answer: 报告md})`（与 `onImportFile` 同构复用 resetStack/setRoot）；`subscribe` 函数原样共用 | REUSED 为主，NEW ~40 行 |
| `components/ProjectRoutePanel.jsx` | 新组件：路线层卡 + 状态 + 开始按钮；经事件总线与 qaStore 交互（`starmind:routeLevelStart` → pushLayer + subscribe，同 ConceptGraph 的 startFromConcept 模式） | NEW |
| `components/ConceptGraph.jsx` | **零改动**：项目 session 的 domain_graph 边自动出现在现有第三 tab（该 tab 当前永远为空，导入项目后首次有真实内容）；灰色扩展节点点击触发下钻的机制照旧 | REUSED |
| `components/ReadingPane.jsx` | 可选小改（P1）：ContextBlock 的 snippet 带 `module_path/symbol_name` 时渲染 `<code>` 徽标（~20 行）；无它也不破功能 | NEW 可选 |
| `App.jsx` | 零改动（RoutePanel 由 TreeView 列内挂载，不新开 view） | REUSED |

导入入口视觉：两个按钮并列（「导入学习文件」虚线描边样式沿用，zip 按钮同款）。轮询在组件卸载时清理（useEffect return clearInterval）。

---

## New Module Layout

```
backend/app/ingest/               ← 新包（7 文件 + __init__）
├── __init__.py
├── walker.py        FileEntry/walk_zip/walk_local：过滤、sha1、语言识别、模块路径归一化、zip 安全守卫
├── chunker.py       chunk_file()：代码顶层符号切分 / 文档标题空行切分 → ChunkDraft
├── embedder.py      EmbeddingBackend 协议 + OpenAICompatibleEmbedder + NullEmbedder；embed_query/embed_batch
├── summarizer.py    重要文件挑选（≤80）+ 文件摘要 + 模块聚合 LLM 摘要 → project_file/project_module
├── synthesizer.py   技术栈探测（lockfile）+ 全局报告 md 生成 + 结构关系（domain_graph 边素材）
├── concepts.py      项目概念抽取编排：keyword_candidates → LLM refine（复用 learning.service 的私有函数，
│                    建议顺手提炼为 learning/concept_extract.py 共享模块）→ normalizer.normalize → 边写入
├── route_planner.py LLM 路线规划（3-5 层）→ explore_route/level 行；失败退静态模板
└── runner.py        IngestRunner 单例：阶段机、协作取消、sha1 续传、进度落库

backend/app/learning/retrieval.py  ← 新：hybrid_chunk_search + _context_from_chunks
backend/app/learning/service.py    ← 改：get_material_context_detail 分派（~10 行），其余不动
backend/app/api/routes_learning.py ← 改：+9 端点（状态轮询/取消/续传/路线/模块）
backend/app/models/tables.py       ← 改：+6 ORM（CodeProject/ProjectFile/ProjectModule/ExploreRoute/
│                                         ExploreRouteLevel/KnowledgeChunk）
backend/app/config.py              ← 改：+INGEST_*（max_files/max_file_bytes/summary_cap）+EMBEDDING_*
backend/migrations/010_code_project.sql ← 新（DDL 见上）
mcp-server/server.py               ← 改：+4 tools
frontend/src/api/client.js         ← 改：+8 函数
frontend/src/components/TreeView.jsx ← 改：zip 导入按钮 + 轮询（~40 行）
frontend/src/components/ProjectRoutePanel.jsx ← 新

明确不动：qastep/*（状态机/repository/stream_candidates 全复用）、inference/*（context.py 预算结构、
backend.complete_text、search/codebase.py rg grounding 全复用）、concept/service.py、harness/*、memory/*。
```

依赖增量：**零新 pip 依赖**（zipfile 标准库；向量经 pgvector 字面量 SQL，asyncpg 直传；jieba 已有）。可选：`pgvector` pip 包仅当需要 ORM 端向量编码时再加。

---

## Risks

| # | 风险 | 等级 | 缓解 |
|---|------|------|------|
| 1 | 网关 `/embeddings` 可能不可用或维度≠1024（bge-m3 列宽） | 高（向量腿整个失效） | NullEmbedder 默认 + 词法腿独立可用；上线前先探测网关能力再决定是否启用向量腿；维度不匹配时改列（010b）或换 embedder |
| 2 | LLM 成本与时延：模块摘要 + 合成 + 抽取 + 规划 ≈ 30-60 次 complete_text，单次实测 80-240s | 高 | 硬上限（文件摘要 ≤80、模块调用 ≤50）；全部阶段可降级（见失败表）；项目导入是离线作业，不占问答链路 |
| 3 | 综合报告质量决定 L0 体验：垃圾输入（minified/binary/巨文件）会污染 | 中 | walker 过滤 + 每文件字节上限 + 报告模板兜底；min.js 等默认排除 |
| 4 | context 600-token 材料槽装不下代码上下文，回答泛化 | 中 | 紧凑 provenance 格式（5-7 片段）；真代码细节由第二轮 rg（code_query）补齐 —— 现有双轮架构分工 |
| 5 | route target concept 被 merge 后 ids 失效 | 低 | target_concept_names 冗余列；start 时 id 失效则退化为 mode='ask' 纯问句 drilldown |
| 6 | Windows 路径分隔符污染 module_path（`a\b` vs `a/b`） | 低 | walker 统一 norm 为 `/`；rg 输出剥前缀逻辑（codebase.py）已有同类处理 |
| 7 | zip 非 UTF-8 文件名（Windows 压缩的 GBK 包） | 低 | flag_bits 无 0x800 标记时按 cp437→gbk 尝试解码，失败保底占位名 |
| 8 | 大仓库轮询压力 / asyncio 任务泄漏（前端关页任务照跑） | 低 | runner 作业表有界；cancel 端点 + 服务重启时 status≠done 的作业标记 failed（启动钩子） |
| 9 | 项目概念涌入全局图造成噪声 | 中 | domain_tag='project:<slug>' 隔离 + normalizer 既有别名归一；全局图前端已有 origin 筛选 |
| 10 | 010 迁移在 sqlite 测试环境不可跑（HNSW/向量） | 低 | no-DB 契约测试照旧；KnowledgeChunk ORM 的向量列不进 create_all（见 ORM 注记） |

---

## Sources

**本地代码（HIGH，直接通读）**：`growth-agent-integrated/backend/app/learning/service.py`、`api/routes_learning.py`、`api/routes_qa.py`、`models/tables.py`、`concept/service.py`、`concept/normalization.py`、`inference/context.py`、`inference/backend.py`、`harness/{app,reannotation,store}.py`、`qastep/{state_machine,repository}.py`、`search/{codebase,provider}.py`、`config.py`、`db.py`、`main.py`、`backend/migrations/006_material.sql`、`009_knowledge_chunks.sql`、`backend/requirements.txt`、`mcp-server/server.py`、`frontend/src/{api/client.js,components/TreeView.jsx,App.jsx}`

**外部核实（HIGH，已入 research-store）**：pgvector 官方 README「Hybrid Search」节 + pgvector-python `examples/hybrid_search/rrf.py`（RRF k=60 双 CTE 融合式）；CPython 3.12.10 `zipfile.ZipFile._extract_member` 源码（zip-slip 防护行为，inspect.getsource 现场核实）

**外部参考（MEDIUM，WebFetch 网关故障未在线复核，属公认工程惯例）**：FastAPI BackgroundTasks 适用边界与长任务单例/DB 进度轮询模式（已由本地 harness 单例 + TaskStore 源码交叉印证）
