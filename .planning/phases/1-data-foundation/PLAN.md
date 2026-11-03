---
phase: 1
name: 数据地基与前置加固
goal: 工程导入所需的全部数据结构（migration 010 + 6 ORM）与预算配置就绪且可安全重复部署，三类已知运维雷区（迁移永不执行、硬编码密钥、LLM 客户端缺陷）全部拆除
requirements: [OPS-01, OPS-02]
parallel: sequential (first phase, unblocks P2/P3)
user_setup:
  - service: higress LLM 网关
    why: "硬编码 API key 已从仓库移除（且历史上已泄露，必须作废）"
    env_vars:
      - name: LLM_API_KEY
        source: "higress 网关控制台 -> API Keys（rotate 生成新 key 后写入仓库根 .env.local，该文件已被 .gitignore 忽略）"
---

# Phase 1 Plan: 数据地基与前置加固

## ⚠ 人工动作（最高优先级，无法由代码完成）

**已泄露密钥必须在网关侧作废（rotate）。** `git log -S 4375b0f1-b3a6-46f9-9421-e1897c12aca8` 确认该
key 已提交进 git 历史（提交 `f590f00`、`54e0084`、`f5a9894`）。仅从工作区移除不能消除暴露——
任何拿到仓库历史的人都能用它调用网关。执行者（Claude）无法登录网关控制台，因此：

1. **用户**在 higress 网关控制台作废旧 key、生成新 key；
2. 新 key 写入仓库根 `.env.local`（本 phase 会把它加进 .gitignore）；
3. 执行者在 Task 4 完成后于 `.planning/STATE.md` 风险区记录「key 已出库 / 已确认在 git 历史中 / 待网关 rotate 完成前视为持续暴露」。

在 `.env.local` 就位之前部署本 phase 的启动脚本改动，脚本会以明确报错拒绝启动后端（这是预期行为，
不是回归）——请用户先完成第 1-2 步再合并。

**本 phase 全程零 LLM 调用**：所有测试 mock httpx 后端，验证命令不触碰真实网关。

## Must Haves

1. **migration 010 幂等可重复执行**——在已有 001-009 数据的 PG16 库上连续执行两次不报错、不破坏数据。
   验证：`docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_test -v ON_ERROR_STOP=1 -f - < growth-agent-integrated/backend/migrations/010_code_project.sql` 连跑两次均 exit 0；且 `information_schema` 查到 5 张新表与 knowledge_chunk 的 2 个新列（命令见 Verification #2）。
2. **6 个 ORM 模型可对库读写，sqlite create_all 不崩**（`_VECTOR` with_variant 变体，OPS-02）。
   验证：`cd growth-agent-integrated/backend && python -m pytest tests/test_data_models.py -q` 全绿（含 sqlite+aiosqlite 内存库 create_all + 插入回读）。
3. **预算配置就位且可环境覆盖**——`config.py` 新增 INGEST_*（max_files / max_llm_calls / max_total_bytes / max_file_bytes / chunk_max_chars / embed_batch / upload cap）与 EMBEDDING_* 字段。
   验证：`python -m pytest tests/test_config_budget.py -q` 全绿。
4. **运维雷区拆除**——dev_test_stack.sh 不再有 qa_session 门控（重复执行时全部迁移仍被安全应用）；3 个启动脚本零硬编码 key。
   验证：`grep -rn "4375b0f1-b3a6-46f9-9421-e1897c12aca8" --include="*.sh" .` 返回 0 行；`bash dev_test_stack.sh` 连跑两次，第二次日志显示迁移幂等应用且无失败。
5. **complete_text 加固且行为对称**——`OpenAICompatibleBackend.complete_text` 具备 raise_for_status、429/5xx 指数退避重试、显式 temperature，与 `AnthropicBackend` 对称；既有调用方零改动。
   验证：`python -m pytest tests/test_complete_text_retry.py -q` 全绿；`python -m pytest -q` 全套件绿。

## File Ownership Contract

本 phase 独占创建/修改以下文件；Phase 2/3/4/5/6 **只 import 其中产物（tables.py 的 ORM、config.py 的 settings），不再改动它们**：

| 动作 | 文件 |
|------|------|
| 创建 | `growth-agent-integrated/backend/migrations/010_code_project.sql` |
| 修改 | `growth-agent-integrated/backend/migrations/001_init.sql`（幂等化） |
| 修改 | `growth-agent-integrated/backend/migrations/009_knowledge_chunks.sql`（pg_dump 还原件 → 手写幂等版） |
| 修改 | `growth-agent-integrated/backend/app/models/tables.py`（+6 ORM） |
| 修改 | `growth-agent-integrated/backend/app/config.py`（+预算字段） |
| 修改 | `growth-agent-integrated/backend/app/inference/backend.py`（complete_text / _payload 加固） |
| 修改 | `growth-agent-integrated/backend/requirements.txt`（+pgvector、+httpx） |
| 修改 | `dev_test_stack.sh`（门控 + key） |
| 修改 | `start_all.sh`（key） |
| 修改 | `growth-agent-integrated/backend/start_backend.sh`（key） |
| 创建 | `.env.example`（根目录模板） |
| 修改 | `.gitignore`（补 `.env.local`） |
| 创建 | `growth-agent-integrated/backend/tests/test_data_models.py` |
| 创建 | `growth-agent-integrated/backend/tests/test_config_budget.py` |
| 创建 | `growth-agent-integrated/backend/tests/test_complete_text_retry.py` |
| 修改 | `.planning/STATE.md`（仅风险区追加密钥暴露记录） |

明确不动：`app/learning/`、`app/concept/`、`app/qastep/`、`app/harness/`、`app/memory/`、`frontend/`、`mcp-server/`。
`complete_text` 的既有调用方（`concept/service.py:282`、`concept/normalization.py:139`、
`learning/service.py:217`、`qastep/state_machine.py:361,390`）签名向后兼容，**零改动**。
`db.py` 的 `init_db()`（db.py:74-79）**无需改动**：`create_all` 默认 checkfirst，PG 生产以迁移为准，
sqlite 由 Task 2 的变体类型直接支撑。

## Tasks

### Task 1: migration 010（全幂等）+ 001/009 幂等化

- Files: `growth-agent-integrated/backend/migrations/010_code_project.sql`（新建）、`001_init.sql`、`009_knowledge_chunks.sql`
- What:
  1. **新建 `010_code_project.sql`，手写 SQL，全幂等**（`CREATE TABLE IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`；绝不从 pg_dump 拷贝——009 的 `\restrict` 伪指令就是教训，PITFALLS R15）。目标库是已应用 001-009 的 PG16。DDL 以 ARCHITECTURE.md §Data Model 为准，逐列照抄：

     ```sql
     -- 010_code_project.sql
     -- 代码工程导入：project = 1 份特殊 learning_material（content=综合报告 md）+ code_project 元数据行
     CREATE TABLE IF NOT EXISTS code_project (
         project_id      UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
         material_id     UUID        NOT NULL REFERENCES learning_material(material_id) ON DELETE CASCADE,
         user_id         TEXT        NOT NULL REFERENCES app_user(user_id) ON DELETE CASCADE,
         name            TEXT        NOT NULL,
         source_type     TEXT        NOT NULL DEFAULT 'zip',
         source_ref      TEXT,
         status          TEXT        NOT NULL DEFAULT 'pending',
         stage_progress  JSONB       NOT NULL DEFAULT '{}',
         stats           JSONB       NOT NULL DEFAULT '{}',
         error           TEXT,
         session_id      UUID,
         created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
         updated_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT ck_project_status CHECK (status IN (
             'pending','walking','chunking','embedding','summarizing',
             'synthesizing','extracting','planning','done','failed','cancelled'))
     );
     CREATE UNIQUE INDEX IF NOT EXISTS idx_code_project_material ON code_project (material_id);
     CREATE INDEX IF NOT EXISTS idx_code_project_user ON code_project (user_id, created_at DESC);

     CREATE TABLE IF NOT EXISTS project_file (
         file_id         UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
         project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
         rel_path        TEXT        NOT NULL,
         module_path     TEXT        NOT NULL DEFAULT '.',
         language        VARCHAR(32),
         size_bytes      INT         NOT NULL DEFAULT 0,
         sha1            CHAR(40)    NOT NULL,
         chunk_count     INT         NOT NULL DEFAULT 0,
         summary         TEXT,
         is_summarized   BOOLEAN     NOT NULL DEFAULT FALSE,
         created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT uq_project_file UNIQUE (project_id, rel_path)
     );
     CREATE INDEX IF NOT EXISTS idx_project_file_module ON project_file (project_id, module_path);

     CREATE TABLE IF NOT EXISTS project_module (
         module_id       UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
         project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
         module_path     TEXT        NOT NULL,
         file_count      INT         NOT NULL DEFAULT 0,
         summary         TEXT,
         mechanisms      JSONB       NOT NULL DEFAULT '[]',
         created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT uq_project_module UNIQUE (project_id, module_path)
     );

     ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS module_path VARCHAR(512);
     ALTER TABLE knowledge_chunk ADD COLUMN IF NOT EXISTS symbol_name VARCHAR(256);
     CREATE INDEX IF NOT EXISTS idx_chunk_module ON knowledge_chunk (material_id, module_path);

     CREATE TABLE IF NOT EXISTS explore_route (
         route_id        UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
         project_id      UUID        NOT NULL REFERENCES code_project(project_id) ON DELETE CASCADE,
         plan_version    INT         NOT NULL DEFAULT 1,
         rationale       TEXT,
         created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
         CONSTRAINT uq_route_project UNIQUE (project_id)
     );

     CREATE TABLE IF NOT EXISTS explore_route_level (
         id                   UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
         route_id             UUID        NOT NULL REFERENCES explore_route(route_id) ON DELETE CASCADE,
         level_index          INT         NOT NULL,
         title                TEXT        NOT NULL,
         guiding_question     TEXT        NOT NULL,
         target_concept_ids   JSONB       NOT NULL DEFAULT '[]',
         target_concept_names JSONB       NOT NULL DEFAULT '[]',
         root_qa_id           UUID,
         started_at           TIMESTAMPTZ,
         CONSTRAINT uq_route_level UNIQUE (route_id, level_index)
     );
     ```

  2. **幂等化 `001_init.sql`**（当前 6 张表 / 5 个索引 / 2 个触发器非幂等，是「始终执行迁移」安全化的前置）：6 处 `CREATE TABLE xxx (` → `CREATE TABLE IF NOT EXISTS xxx (`（concept_node/concept_edge/qa_session/qa_step/audit_log/backfill_task）；5 处 `CREATE INDEX idx_...` → `CREATE INDEX IF NOT EXISTS ...`（行 27/28/29/45/46，及 84-86/110-112/127 各索引行同改）；2 处 `CREATE TRIGGER trg_...`（行 181/188/190）改为 `DROP TRIGGER IF EXISTS trg_xxx ON <table>;` + `CREATE TRIGGER ...`。函数/视图本就是 `CREATE OR REPLACE`，不动。**纯加关键字，不改任何列/约束语义。**
  3. **重写 `009_knowledge_chunks.sql` 为手写幂等版**（现为 pg_dump 还原件：`\restrict`/`\unrestrict` 伪指令 + `OWNER TO` + 非幂等 DDL，老库重放必炸）。保持与现库形状完全一致：

     ```sql
     -- 009_knowledge_chunks.sql（手写幂等版，替换 pg_dump 还原件）
     CREATE EXTENSION IF NOT EXISTS vector;  -- embedding 列依赖；旧库为 no-op
     CREATE TABLE IF NOT EXISTS knowledge_chunk (
         id          BIGSERIAL   PRIMARY KEY,
         material_id UUID        NOT NULL REFERENCES learning_material(material_id) ON DELETE CASCADE,
         chunk_index INT         NOT NULL,
         content     TEXT        NOT NULL,
         chunk_type  VARCHAR(32) NOT NULL DEFAULT 'doc',
         source_path VARCHAR(512),
         language    VARCHAR(32),
         embedding   vector(1024),
         embed_model VARCHAR(64) NOT NULL DEFAULT 'bge-m3',
         created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
         UNIQUE (material_id, chunk_index)   -- 生成约束名与 pg_dump 版一致
     );
     CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_embedding
         ON knowledge_chunk USING hnsw (embedding vector_cosine_ops);
     CREATE INDEX IF NOT EXISTS idx_knowledge_chunk_material ON knowledge_chunk (material_id);
     ```

- Test:
  ```bash
  # 对已有数据的测试库连续应用两次（OPS-01 验收本体）
  docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_test -v ON_ERROR_STOP=1 -f - \
    < growth-agent-integrated/backend/migrations/010_code_project.sql   # 第 1 次 exit 0
  docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_test -v ON_ERROR_STOP=1 -f - \
    < growth-agent-integrated/backend/migrations/010_code_project.sql   # 第 2 次 exit 0
  # 全迁移链在全新库一遍跑通（验证 001/009 幂等化后 fresh 路径形状不漂移）
  docker exec growth-agent-db-1 psql -U dev -d postgres -c "CREATE DATABASE growth_agent_scratch"
  for sql in growth-agent-integrated/backend/migrations/0*.sql; do
    docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_scratch -v ON_ERROR_STOP=1 -f - < "$sql" || exit 1
  done
  docker exec growth-agent-db-1 psql -U dev -d postgres -c "DROP DATABASE growth_agent_scratch"
  ```
- Commit: `feat(1): migration 010 工程导入五表 + knowledge_chunk 增列，001/009 幂等化`

### Task 2: 六个 ORM 模型（含 sqlite 向量变体）+ 依赖补齐

- Files: `growth-agent-integrated/backend/app/models/tables.py`、`growth-agent-integrated/backend/requirements.txt`、`growth-agent-integrated/backend/tests/test_data_models.py`
- What:
  1. `requirements.txt` 追加两行：`pgvector>=0.5`（ORM 向量列类型必需，Phase 3 复用）与 `httpx>=0.27`（backend.py 内 `import httpx` 全是函数内延迟导入，真实 LLM 路径缺它运行时 ImportError——CONCERNS.md 已记录）。执行 `pip install -r requirements.txt`。
  2. `tables.py` 顶部紧跟现有 `_JSONB`/`_UUID`（行 21-22）定义向量变体（PITFALLS R14 方案，roadmap 成功标准 3 指定）：
     ```python
     from pgvector.sqlalchemy import VECTOR
     _VECTOR = VECTOR(1024).with_variant(JSON(), "sqlite")  # sqlite 下 create_all 编译为 JSON，不崩
     ```
     注意：这是对 ARCHITECTURE.md ORM 注记（embedding 列不进 ORM）的**有意偏离**——roadmap 成功标准 3 与本计划用户决策锁定「with_variant 变体处理」，二者冲突时以用户锁定决策为准。pgvector 的 bind_processor 直接序列化 Python list（STACK.md 已核实在 asyncpg 下无需 register_vector），写入路径 Phase 3 落地。
  3. 在 `tables.py` 末尾追加 6 个模型，列与 Task 1 的 010 DDL **逐列一一对应**，全部复用 `_UUID`/`_JSONB` 变体与客户端默认 `_uuid`（与现有模型同模式）：
     - `CodeProject`（`__tablename__ = "code_project"`）：project_id PK、material_id FK(learning_material, CASCADE)、user_id FK(app_user, CASCADE)、name、source_type default "zip"、source_ref 可空、status default "pending"、stage_progress/stats `_JSONB` default dict、error 可空、session_id 可空 `_UUID`（**无 FK**，与 concept_edge 同约定）、created_at/updated_at `server_default=func.now()`（updated_at 加 `onupdate`）。`__table_args__` = CheckConstraint("status IN (...) ", name="ck_project_status") + `Index("idx_code_project_material", "material_id", unique=True)` + Index("idx_code_project_user", "user_id", "created_at")。
     - `ProjectFile`：file_id PK、project_id FK、rel_path、module_path default "."、language String(32) 可空、size_bytes default 0、sha1 String(40) 非空、chunk_count default 0、summary 可空、is_summarized Boolean default False、created_at。`__table_args__` = UniqueConstraint("project_id","rel_path",name="uq_project_file") + Index("idx_project_file_module","project_id","module_path")。
     - `ProjectModule`：module_id PK、project_id FK、module_path、file_count default 0、summary 可空、mechanisms `_JSONB` default list、created_at。UniqueConstraint("project_id","module_path",name="uq_project_module")。
     - `ExploreRoute`：route_id PK、project_id FK、plan_version default 1、rationale 可空、created_at。UniqueConstraint("project_id", name="uq_route_project")。
     - `ExploreRouteLevel`：id PK、route_id FK、level_index Integer 非空、title、guiding_question、target_concept_ids/target_concept_names `_JSONB` default list、root_qa_id 可空 `_UUID`（无 FK）、started_at 可空。UniqueConstraint("route_id","level_index",name="uq_route_level")。
     - `KnowledgeChunk`（首个向量 ORM）：id `BigInteger` PK autoincrement=True、material_id FK(learning_material, CASCADE)、chunk_index Integer 非空、content Text 非空、chunk_type String(32) default "doc"、source_path String(512) 可空、language String(32) 可空、**embedding `_VECTOR` 可空**、embed_model String(64) 非空 default "bge-m3"、created_at timestamptz server_default。UniqueConstraint("material_id","chunk_index")（009 已有）。
  4. `db.py` **不改**（create_all 默认 checkfirst=True；PG 走迁移、sqlite 由变体类型支撑）——在 commit message 注明此结论。
  5. 新建 `tests/test_data_models.py`（沿用现有 no-DB 契约测试风格 + sqlite 内存库；pytest.ini 已设 `asyncio_mode = auto`）：
     - `test_create_all_sqlite_with_vector_variant`：`create_async_engine("sqlite+aiosqlite://")` → `run_sync(Base.metadata.create_all)` 不抛异常（核心验收：向量列变体不崩 create_all）。
     - `test_code_project_roundtrip`：插入 AppUser + LearningMaterial + CodeProject(status 默认 'pending'、stage_progress/stats 默认 {} 等) 回读断言默认值。
     - `test_project_file_unique_and_defaults`：插入 ProjectFile，验证 is_summarized 默认 False、sha1 存取；重复 (project_id, rel_path) 违反唯一约束抛 IntegrityError。
     - `test_knowledge_chunk_roundtrip`：插入 KnowledgeChunk(chunk_index=0, content="x")，embedding=None、embed_model 默认 "bge-m3" 回读；同 (material_id, chunk_index) 重复抛 IntegrityError。
     - `test_route_tables_roundtrip`：ExploreRoute + ExploreRouteLevel(level_index=1) 默认值断言。
     注意：所有测试**不触碰真实 PG、不发任何网络请求**（本 phase 零 LLM）。
- Test: `cd growth-agent-integrated/backend && python -m pytest tests/test_data_models.py -q`
- Commit: `feat(1): 六个 ORM 模型（sqlite with_variant 向量列）+ pgvector/httpx 依赖`

### Task 3: config.py 预算配置（INGEST_* / EMBEDDING_*）

- Files: `growth-agent-integrated/backend/app/config.py`、`growth-agent-integrated/backend/tests/test_config_budget.py`
- What:
  1. `Settings`（frozen dataclass，行 11）末尾（`thresholds_path` 之后、`settings = Settings()` 单例之前）按现有风格追加两段字段，全部 `os.getenv` 默认值（环境变量在 import 期生效，与现有字段一致）：

     ```python
     # —— 工程导入预算（Phase 1 数据地基；worker 全程检查，PITFALLS R1/R16）——
     ingest_max_files: int = int(os.getenv("INGEST_MAX_FILES", "2000"))
     ingest_max_total_bytes: int = int(os.getenv("INGEST_MAX_TOTAL_BYTES", str(256 * 1024 * 1024)))
     ingest_max_file_bytes: int = int(os.getenv("INGEST_MAX_FILE_BYTES", str(256 * 1024)))
     ingest_max_llm_calls: int = int(os.getenv("INGEST_MAX_LLM_CALLS", "50"))
     ingest_llm_concurrency: int = int(os.getenv("INGEST_LLM_CONCURRENCY", "2"))
     ingest_chunk_max_chars: int = int(os.getenv("INGEST_CHUNK_MAX_CHARS", "1600"))
     ingest_embed_batch: int = int(os.getenv("INGEST_EMBED_BATCH", "32"))
     ingest_summary_timeout_s: float = float(os.getenv("INGEST_SUMMARY_TIMEOUT_S", "120"))
     ingest_upload_max_bytes: int = int(os.getenv("INGEST_UPLOAD_MAX_BYTES", str(200 * 1024 * 1024)))

     # —— Embedding（Phase 3 消费；未配置 base_url 时后端退 NullEmbedder，词法检索独立可用）——
     embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "")
     embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
     embedding_model: str = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
     embedding_dim: int = int(os.getenv("EMBEDDING_DIM", "1024"))
     ```

     命名遵循用户锁定的 INGEST_*/EMBEDDING_* 前缀（PITFALLS 里的 import_* 命名弃用）。frozen dataclass 加带默认值字段对既有调用方零影响。
  2. 新建 `tests/test_config_budget.py`（契约测试，不触库不触网）：
     - `test_budget_defaults`：断言 `settings.ingest_max_files == 2000`、`ingest_max_total_bytes == 256*1024*1024`、`ingest_max_llm_calls == 50`、`ingest_chunk_max_chars == 1600`、`ingest_embed_batch == 32`、`embedding_dim == 1024`、`embedding_base_url == ""`（未配置 = Phase 3 走 NullEmbedder 降级语义）。
     - `test_settings_frozen_field_override`：`Settings(ingest_max_files=5)` 可构造且字段类型 int/float/str 正确（frozen dataclass 加字段零成本验证）。
     - `test_llm_timeouts_unchanged`：`settings.inference_timeout_s == 60.0`、`settings.json_parse_timeout_s == 60.0` 仍为原值（防误改既有字段）。
- Test: `cd growth-agent-integrated/backend && python -m pytest tests/test_config_budget.py -q`
- Commit: `feat(1): INGEST_*/EMBEDDING_* 导入与向量预算配置`

### Task 4: 运维雷区——迁移门控修复 + 硬编码密钥出库

- Files: `dev_test_stack.sh`、`start_all.sh`、`growth-agent-integrated/backend/start_backend.sh`、`.env.example`（新建）、`.gitignore`、`.planning/STATE.md`（仅风险区）
- What:
  1. **dev_test_stack.sh:43-53 门控修复**：删除「qa_session 表存在则跳过迁移」的 if 块（它是 010 dead-on-arrival 的根因），改为**无条件循环应用全部 `migrations/0*.sql`**——Task 1 已让每个文件幂等，重放安全（PITFALLS R15 方案 a）。循环体保持现有 `psql -v ON_ERROR_STOP=1 -f -` 与失败即 `exit 1`，日志文案改为 `迁移已应用(幂等): ...`。
  2. **密钥出库（3 个脚本同改）**——删除 `export LLM_API_KEY=4375b0f1-...` 字面量（dev_test_stack.sh:64、start_all.sh:41、start_backend.sh:18），替换为「本地密钥文件 + 环境变量兜底 + 缺失即明确报错」：
     - dev_test_stack.sh / start_all.sh（ROOT=仓库根）：在原 export 位置改为
       ```bash
       [ -f "$ROOT/.env.local" ] && . "$ROOT/.env.local"
       : "${LLM_API_KEY:?LLM_API_KEY 未设置：请 export LLM_API_KEY=<网关 key> 或写入仓库根 .env.local（已被 .gitignore 忽略，严禁提交）。旧 key 已泄露，见 .planning/STATE.md}"
       ```
       注意保持 guard 在「端口未监听才启动」的 else 分支内原位置（不影响跳过路径）。
     - start_backend.sh（脚本在 `backend/` 下，ROOT=`cd "$(dirname "$0")/../.." && pwd` 解析仓库根后 source `$ROOT/.env.local`，同款 `: "${LLM_API_KEY:?...}"` guard；`set -e` 已存在，guard 失败即终止）。
     - 三个脚本其余行（LLM_BACKEND / LLM_BASE_URL / LLM_MODEL / DATABASE_URL / CODEBASE_DIR）原样保留。
  3. **`.gitignore` 补 `.env.local`**（现有 Env 段落 `.env` 下追加一行；`.env.example` 保持被跟踪——现规则已有 `!.env.example`）。
  4. **新建 `.env.example`**（根目录，模板：LLM_BACKEND=openai / LLM_BASE_URL=https://higress.devops.ecp.digitalvolvo.com/gateway/v1 / LLM_API_KEY=<在网关控制台申领，严禁提交> / LLM_MODEL=deepseek-v4.1-flash，附中文注释说明 cp 为 .env.local 使用）。
  5. **STATE.md 风险区追加一行**（不改动既有条目）：「已确认 LLM_API_KEY 泄露进 git 历史（f590f00/54e0084/f5a9894）；工作区已移除 + .env.local 机制就位；**网关侧 rotate 是人工动作，完成前视为持续暴露**」。
- Test:
  ```bash
  bash -n dev_test_stack.sh && bash -n start_all.sh && bash -n growth-agent-integrated/backend/start_backend.sh   # 语法
  grep -rn "4375b0f1-b3a6-46f9-9421-e1897c12aca8" --include="*.sh" .    # 期望 0 行
  grep -rn "export LLM_API_KEY=" --include="*.sh" .                     # 期望 0 行（改为 source/guard）
  LLM_API_KEY= python growth-agent-integrated/backend/start_backend.sh  # 期望立刻报错退出且错误文案含 LLM_API_KEY（验证 guard）
  bash dev_test_stack.sh   # 门控修复后对已有库安全重放（010 被应用；幂等迁移重放无错）
  ```
- Commit: `fix(1): 迁移门控修复（新迁移总是被应用）+ 硬编码 API key 出库`

### Task 5: complete_text 加固（raise_for_status + 退避重试 + 显式 temperature）

- Files: `growth-agent-integrated/backend/app/inference/backend.py`、`growth-agent-integrated/backend/tests/test_complete_text_retry.py`
- What:
  1. **`OpenAICompatibleBackend._payload`**（backend.py:247-252）加可选参：`def _payload(self, messages, stream: bool, max_tokens: int | None = None, temperature: float | None = None) -> dict`，两者非 None 时并入 payload（`"max_tokens"` / `"temperature"`）。既有调用点（stream/extract_only/_stream_plain，行 424/444/458 等）不传参、行为不变。
  2. **`OpenAICompatibleBackend.complete_text`**（backend.py:455-466）加固。现状问题（PITFALLS R9 实测）：无 `raise_for_status`（网关 500 返回 HTML 时 `r.json()` 抛失真的 JSONDecodeError）、无重试、无 temperature。新签名：
     ```python
     async def complete_text(self, system: str, user: str, timeout: float = 30.0,
                             max_tokens: int | None = None,
                             temperature: float | None = 0.2) -> str:
     ```
     - **向后兼容**：既有调用方按位置传 (system, user, timeout=X) 不受影响；`learning/service.py:217` 传的 `max_tokens=16000` 在 OpenAI 后端上当前是**潜伏 TypeError**（现签名无此参）——本改动顺带修复它。
     - 抽模块级共享 helper `def _gateway_retryable(status_code: int, body: str) -> bool`：`status_code == 429 or status_code >= 500 or "Out of Memory" in body or "1210" in body`（对齐 AnthropicBackend 的判定，行 604/664，PITFALLS R9 建议抽共享）。
     - 重试循环 **3 次尝试**，退避指数化（第 1 次重试 sleep 2s、第 2 次 sleep 4s；响应带 `Retry-After` 头时取 `min(header 值, 10)` 覆盖该次 sleep）；继续用 `self._http`（`_shared_client()`，backend.py:25/242，保连接复用）。可重试错误重试耗尽后 `raise RuntimeError("推理服务繁忙（429/5xx 已重试），请稍后重试")`；**不可重试错误（401/404 等）立即 `r.raise_for_status()`** 暴露真实状态码与响应体。
     - 成功路径不变：`data["choices"][0]["message"].get("content") or ""`。
     - temperature 默认 0.2 显式下发（PITFALLS R17：网关默认温度使摘要输出不可复现；调用方可显式覆盖为 None 恢复网关默认）。
  3. **`AnthropicBackend` 对称化**：`complete_text`（backend.py:643-679）现只重试 5xx/OOM-1210、固定 sleep 2s、无 temperature——改用同一 `_gateway_retryable` helper、同样 3 次尝试 + 指数退避 + Retry-After，签名加 `temperature: float | None = 0.2` 透传进 `_payload`（其 `_payload` 行 529 加同款可选参）。max_tokens 透传已有，保留。
  4. **既有调用方零改动**（concept/service.py:282、concept/normalization.py:139、qastep/state_machine.py:361/390、learning/service.py:217、AnthropicBackend.extract_only:636）。
  5. 新建 `tests/test_complete_text_retry.py`（全部 mock，零网络）：
     - 构造 `OpenAICompatibleBackend(base_url="http://test", api_key="k", model="m")`，monkeypatch `backend._http` 为 FakeAsyncClient（`.post` 按脚本返回 FakeResponse：含 status_code / json() / raise_for_status() / text / headers）。
     - `test_retries_on_500_then_succeeds`：脚本 [500, 500, 200] → 返回正文，post 调用 3 次。
     - `test_retries_on_429_with_backoff`：脚本 [429, 200] → 成功；monkeypatch `asyncio.sleep` 记录退避序列为 [2]（429 带 Retry-After 头时用其值）。
     - `test_exhausted_retries_raise`：脚本 [500, 500, 500] → 抛 RuntimeError（文案含「重试」），post 3 次。
     - `test_non_retryable_raises_immediately`：脚本 [401] → 抛 httpx.HTTPStatusError（raise_for_status 语义），post 仅 1 次。
     - `test_temperature_and_max_tokens_in_payload`：捕获 post 收到的 json payload，断言 `temperature == 0.2` 且传 max_tokens 时 payload 含该键。
     - `test_signature_backward_compatible`：`inspect.signature` 断言前三个位置参为 system/user/timeout（既有调用零改动保证）。
- Test: `cd growth-agent-integrated/backend && python -m pytest tests/test_complete_text_retry.py -q`
- Commit: `fix(1): complete_text raise_for_status + 429/5xx 指数退避 + 显式 temperature`

### Task 6: 全套件回归收口

- Files: 无新文件（只跑测试与修复回归）
- What: 依次执行下方 Verification 全序列；任何既有测试（test_concept_service / test_normalization / test_qastep）因本 phase 改动转红则修复实现（而非改测试断言语义）。确认三件套：(a) `pytest -q` 全绿；(b) sqlite create_all 冒烟通过（OPS-02）；(c) `git grep 4375b0f1` 在工作区为空。
- Test: 见 Verification
- Commit: `test(1): 数据地基测试套件全绿回归`（如有零星修复；全绿无改动则跳过）

## Verification

```bash
cd /c/Kais_Projects/Git_Projects/Github/starMindAgent

# 1) 010 幂等：已有数据库上连续两次应用（成功标准 1）
docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_test -v ON_ERROR_STOP=1 -f - \
  < growth-agent-integrated/backend/migrations/010_code_project.sql
docker exec -i growth-agent-db-1 psql -U dev -d growth_agent_test -v ON_ERROR_STOP=1 -f - \
  < growth-agent-integrated/backend/migrations/010_code_project.sql

# 2) 结构就位：5 张新表 + 2 个新列（两条命令各应输出 5 行 / 2 行）
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -tAc \
  "SELECT table_name FROM information_schema.tables WHERE table_name IN
   ('code_project','project_file','project_module','explore_route','explore_route_level') ORDER BY 1"
docker exec growth-agent-db-1 psql -U dev -d growth_agent_test -tAc \
  "SELECT column_name FROM information_schema.columns WHERE table_name='knowledge_chunk'
   AND column_name IN ('module_path','symbol_name') ORDER BY 1"

# 3) 门控修复：一键脚本连跑两次，第二次迁移幂等重放无错（成功标准 2）
bash dev_test_stack.sh
bash dev_test_stack.sh
tail -30 /tmp/starMind_test_stack.log   # 应见「迁移已应用(幂等)」且无「迁移失败」

# 4) 密钥出库（成功标准 2 后半；git 历史中的暴露只能靠网关 rotate 消除）
grep -rn "4375b0f1-b3a6-46f9-9421-e1897c12aca8" --include="*.sh" .   # 期望 0 行

# 5) sqlite create_all + ORM 冒烟（成功标准 3，OPS-02）
cd growth-agent-integrated/backend
python -c "
import asyncio
import sqlalchemy.ext.asyncio as sa
from app.models.tables import Base

async def main():
    e = sa.create_async_engine('sqlite+aiosqlite://')
    async with e.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await e.dispose()
    print('sqlite create_all OK')

asyncio.run(main())"

# 6) 预算配置可见（成功标准 4）
python -c "from app.config import settings; print(settings.ingest_max_files, settings.ingest_max_llm_calls, settings.embedding_dim)"

# 7) pytest 全套件绿（成功标准 3/4/5；全程零 LLM 网络调用）
python -m pytest -q

cd ../..
```

## Risks & Rollback

| 风险 | 等级 | 缓解 / 回滚 |
|------|------|------------|
| **密钥已进 git 历史**（f590f00/54e0084/f5a9894），工作区移除不消除暴露 | 高 | 计划顶部人工动作区 + STATE.md 风险记录；**网关 rotate 是唯一根治**，rotate 后用户更新 .env.local 即可（脚本行为不变）。回滚：无（移除硬编码本身就是修复） |
| 001/009 幂等化改错，fresh 建库形状漂移 | 中 | Task 1 的 scratch 库全链验证（001→010 一遍跑通）保证形状等价；改动是纯加 `IF NOT EXISTS` 关键字 + 触发器 DROP/CREATE，无列/约束语义变化。回滚：revert 单个 commit，迁移文件回到原样 |
| pgvector 包未装导致 tables.py ImportError（sqlite-only 环境连锁崩） | 中 | requirements.txt 固定 `pgvector>=0.5`，Task 2 第一步 pip install；测试在 import tables.py 前即暴露缺包 |
| temperature 默认 0.2 改变既有摘要类输出分布 | 低 | 有意为之（PITFALLS R17 确定性收益）；调用方可显式传 None 回网关默认；golden 复测属 Phase 4 范围 |
| `.env.local` 未就位时启动脚本拒绝起后端（fail-fast） | 低 | 预期行为且报错文案指路；文档顺序明确「先建 .env.local 再部署本 commit」 |
| frozen Settings 新字段与既有字段冲突 | 低 | 全部为新增带默认值字段，零调用方影响；test_config_budget 的 `test_llm_timeouts_unchanged` 守住既有字段 |
| 整体回滚 | - | 每任务独立 commit 可单独 revert；migration 010 为纯增量，回滚 SQL：`DROP TABLE IF EXISTS explore_route_level, explore_route, project_module, project_file, code_project CASCADE; ALTER TABLE knowledge_chunk DROP COLUMN IF EXISTS module_path; ALTER TABLE knowledge_chunk DROP COLUMN IF EXISTS symbol_name;` |
