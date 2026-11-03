---
phase: 3-embedding-retrieval
plan: 01
name: Embedding 与混合检索
goal: 知识分块具备真实向量语义检索（bge-m3 批量写入 + embed_model 一致性守门），get_material_context_detail 升级为 jieba 词法腿 + pgvector 向量腿 RRF k=60 混合检索（可降级、签名与返回形状不变、3 个调用点零改动），QA 注入上下文片段携带 module_path/symbol_name/source_path 证据前缀。
requirements: [EMB-01, EMB-02, EMB-03]
parallel:
  after: 1     # 只依赖 Phase 1：KnowledgeChunk ORM（含 sqlite with_variant）+ EMBEDDING_* 配置 + 010 迁移（module_path/symbol_name）
  with: 2      # 与 Phase 2（摄取管线）同波并行；开发验证用夹具直插 knowledge_chunk 行，不依赖 P2 任何产物
wave: 2
depends_on: [phase-1]
autonomous: true
files_modified:
  - growth-agent-integrated/backend/scripts/embedding_spike.py   # 新增
  - growth-agent-integrated/backend/app/learning/embedder.py     # 新增
  - growth-agent-integrated/backend/app/learning/retrieval.py    # 新增
  - growth-agent-integrated/backend/app/learning/service.py      # 最小改动：仅 dispatch
  - growth-agent-integrated/backend/app/config.py                # +1 字段 embedding_backend
  - growth-agent-integrated/backend/app/concept/normalization.py # 底部 wiring 一行
  - growth-agent-integrated/backend/requirements.txt             # +httpx +pgvector（见合并顺序）
  - growth-agent-integrated/backend/tests/test_embedding_client.py    # 新增
  - growth-agent-integrated/backend/tests/test_embedding_contract.py  # 新增
  - growth-agent-integrated/backend/tests/test_retrieval_logic.py     # 新增
  - growth-agent-integrated/backend/tests/test_retrieval_db.py        # 新增（DB 集成，opt-in）
  - growth-agent-integrated/frontend/src/components/ReadingPane.jsx   # ContextBlock 证据前缀微调
  - .planning/PROJECT.md                                              # Key Decisions Outcome 回填
user_setup:
  - service: siliconflow (或任意 OpenAI 兼容 embedding 端点)
    why: "EMB-01 真实向量写入需要可用端点；未配置时系统按 NullEmbedder 降级纯词法，不阻塞"
    env_vars:
      - name: EMBEDDING_BASE_URL
        source: "SiliconFlow 控制台或 higress 网关；Ollama 回退为 http://localhost:11434/v1"
      - name: EMBEDDING_API_KEY
        source: "对应端点的 API Key（Ollama 填任意非空串）"
---

# Phase 3: Embedding 与混合检索 — 执行计划

> 路径约定：下文 `backend/` = `growth-agent-integrated/backend/`，`frontend/` = `growth-agent-integrated/frontend/`。中文说明，代码标识符一律英文。

## 现状锚点（已核对真实代码，执行前不必重读）

- `get_material_context_detail(material_id: str, query: str, max_chars: int = 2000) -> dict` @ `backend/app/learning/service.py:275`；返回形状 `{"context_text": str, "snippets": list[str], "preparation": float, "total_chunks": int, "matched_chunks": int}`；零命中返回空 context（防同质化决策，必须保留）。
- 3 个调用点：`backend/app/api/routes_qa.py:105`（经 `get_material_context` 包装 → /qa/start）、`:172`（/stream 断线重建）、`:242`（drilldown）——**零改动约束**。
- `Embedder` Protocol + `MockEmbedder` @ `backend/app/concept/normalization.py:26/:39`：`async embed(text)->list[float]`、`async recall(vec, session_id, topk)->list[tuple[str, float]]`；模块底部单例 `normalizer = ConceptNormalizer(embedder=MockEmbedder(), judge=LLMJudge())`（:306，wiring 点）。
- `knowledge_chunk` 表（migration 009）：`embedding vector(1024)`、`embed_model varchar(64) default 'bge-m3'`、`source_path varchar(512)`、UNIQUE(material_id, chunk_index)、HNSW `vector_cosine_ops` 索引已建；**module_path / symbol_name 列由 Phase 1 的 010 迁移补齐**。
- `db.py`：`session_scope()`、`is_sqlite()` 已有；sqlite 分支靠 PRAGMA foreign_keys。
- `ContextBlock` @ `frontend/src/components/ReadingPane.jsx:509`：snippets 按字符串经 `renderMarkdown` 原样渲染，折叠态 `truncateText(s, 120)`。
- `backend/requirements.txt` 现有：fastapi/uvicorn/sqlalchemy/asyncpg/pydantic/python-multipart/pytest/pytest-asyncio/aiosqlite/jieba——**无 httpx、无 pgvector**。
- 测试约定：`pytest.ini`（asyncio_mode=auto，testpaths=tests），现有测试全部纯逻辑、不触库。DB 集成测试为本阶段引入的新约定（opt-in 环境变量门控，见 Verification）。

## 选型裁定（消解 STATE.md 挂起决策）

**pgvector pip 包（ORM 路径）为主选型**：写入 `chunk.embedding = [list]` 走 `pgvector.sqlalchemy.VECTOR.bind_processor`，查询走 `KnowledgeChunk.embedding.cosine_distance(vec)`——asyncpg 下无需 `register_vector`（STACK.md §4 已验证）。`CAST(:q AS vector)` 裸 SQL 仅作依赖缺失时的文档化兜底，不进主链路。Spike（Task 1）对真实 PG16 实测确认后回填 PROJECT.md Key Decisions。**词法腿用 OR-of-ILIKE 链**（对 PG/sqlite 双方言可移植，替代 research 草图的 `ILIKE ANY`——sqlite 语义必须保留）。

---

## Must Haves（每条含精确验证命令）

| # | 必须为真 | 验证命令（cwd = `growth-agent-integrated/backend`，除非注明） |
|---|---------|---------|
| MH-1 | `EmbeddingClient` 批量嵌入：batch≤32 切批、L2 归一化、维度≠1024 fail-fast、429/5xx 退避重试、端点不可达返回 `EmbeddingUnavailable`（不 crash） | `python -m pytest tests/test_embedding_client.py -q` 全绿 |
| MH-2 | `embed_missing_chunks(material_id, batch)` 公共函数：只补 `embedding IS NULL OR embed_model <> 当前模型` 的行，回写 embedding + embed_model；未配置 embedder 时返回 0 | `python -m pytest tests/test_retrieval_db.py -q -k embed` （PG16 集成，opt-in）；hermetic 侧 `python -m pytest tests/test_embedding_client.py -q -k missing` |
| MH-3 | 混合检索：词法腿（jieba ≥2 字词 ≤12 个，OR-ILIKE + 应用侧打分）+ 向量腿（`cosine_distance` + `embed_model == 当前模型` 过滤）→ RRF k=60 融合；向量腿不可用（未配置/宕机/sqlite/空 embedding）自动纯词法，返回形状不变 | `python -m pytest tests/test_retrieval_logic.py -q` 全绿（RRF 已知输入断言 + 降级门控）；`grep -c "embed_model" app/learning/retrieval.py` ≥ 2 |
| MH-4 | `get_material_context_detail` 签名与返回形状不变，`routes_qa.py` 3 个调用点零改动 | `grep -n "def get_material_context_detail(material_id: str, query: str, max_chars: int = 2000)" app/learning/service.py` 命中；`grep -n "get_material_context" app/api/routes_qa.py` 仍为 :105/:172/:242 三处 |
| MH-5 | 证据前缀：有 chunk 材料的 snippets 带 `module_path/symbol_name — 内容[:160]` 前缀（module_path 缺失回退 source_path），前端 ContextBlock 可渲染并展示路径 | `python -m pytest tests/test_retrieval_logic.py -q -k prefix` 全绿；`cd frontend && npm run build` 成功 |
| MH-6 | 真实 Embedder 按 `EMBEDDING_BACKEND=real` 接入 ConceptNormalizer，与 MockEmbedder 通过同一套接口契约测试；默认仍是 mock | `python -m pytest tests/test_embedding_contract.py -q` 全绿；`grep -n 'EMBEDDING_BACKEND.*mock' backend/app/config.py` 命中默认值 |
| MH-7 | Spike 结论落地：端点可用性/批量上限/维度实测 + pgvector 绑定二选一确认，写入 PROJECT.md Key Decisions | `grep -n "pgvector" .planning/PROJECT.md` 的 Outcome 列非 Pending；`python backend/scripts/embedding_spike.py --help` 可运行 |
| MH-8 | 现有测试全绿 + P2 领地零侵入 | `python -m pytest tests/ -q` 全绿；`git status --porcelain backend/app/ingest backend/app/api/routes_learning.py` 为空 |

**Must-have 备注（证据行级的诚实边界）**：schema（009 + P1 的 010）无行号列，P2 chunker 也不产出行号——EMB-03 的"可跳转到文件:行"在本阶段落地为**文件级锚点**（module_path ↔ 目录路径、source_path ↔ 文件路径，前缀文本机器可解析）。行号精度需 P2 chunker 增加 line_start 列后才有数据源，本阶段在 Risks 中记录，不静默砍功能。

---

## File Ownership Contract（P2 并行运行，红线勿碰）

**本阶段独占（可写）**：`backend/app/learning/embedder.py`（新）、`backend/app/learning/retrieval.py`（新）、`backend/app/learning/service.py`（仅 `get_material_context_detail` 顶部 dispatch，其余行不动）、`backend/app/config.py`（Settings 追加 1 个字段）、`backend/app/concept/normalization.py`（仅 :306 一行 wiring）、`backend/tests/test_embedding_*.py`、`backend/tests/test_retrieval_*.py`、`backend/scripts/embedding_spike.py`、`frontend/src/components/ReadingPane.jsx`（仅 ContextBlock 函数体）、`.planning/PROJECT.md`（Key Decisions Outcome 回填）。

**P2 独占（禁止触碰）**：`backend/app/ingest/**`、`backend/app/api/routes_learning.py`、frontend TreeView 导入 UI（`src/components/TreeView.jsx` 及导入面板）、`requirements.txt`。

**requirements.txt 协调**：P2 会追加 tree-sitter/tree-sitter-language-pack/pathspec。P3 需追加 `httpx>=0.27` 与 `pgvector>=0.5`。执行顺序：Task 2 开始前先 `git pull --rebase` 确认 P2 的 requirements 变更已在（若 P2 未合入，直接追加——两边都是尾部追加，rebase 冲突面极小，冲突时保留双方行）。**本阶段不得删除 P2 的任何行**。

**Phase 1 产物契约（precondition）**：执行任何 DB 相关任务前断言 `python -c "from app.models.tables import KnowledgeChunk; print([c.name for c in KnowledgeChunk.__table__.columns])"` 输出含 `module_path` 与 `symbol_name`，且 `python -c "from app.config import settings; print(settings.embedding_model)"` 不抛 AttributeError。若 P1 尚未合入 → 停止并上报，不得自行在 P3 内建 ORM/加 EMBEDDING_* 字段（那是 P1 领地；`embedding_backend` 单字段除外，见 Task 4）。

---

## Tasks

### Task 1 (Spike, 必须最先): 端点探测 + pgvector 绑定实测 + 结论落 PROJECT.md

**Files**: `backend/scripts/embedding_spike.py`（新）、`.planning/PROJECT.md`（Key Decisions 表）

**What**:
1. 写 `backend/scripts/embedding_spike.py`（argparse，`--json` 输出机器可读结论）。探测流程：
   - 读 `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL`（默认 `BAAI/bge-m3`）环境变量；未设时回退探测 higress 网关（`LLM_BASE_URL` 指向的 `/embeddings`）与 Ollama `http://localhost:11434/v1`。
   - 探针 A：3 条短文本（中英混合）→ `POST {base}/embeddings`，记录每条向量维度、L2 范数（判断端点是否已归一化）。
   - 探针 B：batch=32 → 期望 200；batch=33 → 期望 4xx（记录响应，作为"4xx 自适应减半"策略依据；若 33 也 200 则记录实际上限）。
   - 探针 C：故意错 model 名 → 确认错误形态（fail-fast 分类用）。
   - 端点全部不可达 → 输出 `{available: false, fallback: "ollama|none"}`，**exit 0**（降级是合法结论，脚本永不因端点缺失而 crash）。
2. `--pg` 探针（需 `dev_test_stack.sh` 起的 PG16）：对 `knowledge_chunk` 实测两条绑定路——`pgvector.sqlalchemy.VECTOR` ORM 赋 list + `cosine_distance` 查询 vs 裸 SQL `CAST(:v AS vector)`；各自 INSERT+SELECT 成功与否记入结论。测试数据用 `--pg-cleanup` 删除自插行（幂等，不留脏数据）。
3. 用 `Edit` 回填 `.planning/PROJECT.md` Key Decisions：「真实 Embedder」行 Outcome 列写实测结论（端点/维度/批量上限）；「pgvector pip 包 vs CAST 字面量」挂起决策补一行 Outcome（预期：ORM 路径，除非 --pg 探针推翻）。

**Sketch**（探针 A 核心逻辑，仅示意）:
```python
async def probe(base: str, key: str, model: str, texts: list[str]) -> dict:
    async with httpx.AsyncClient(base_url=base, timeout=60) as c:
        r = await c.post("/embeddings", json={"model": model, "input": texts},
                         headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        data = sorted(r.json()["data"], key=lambda d: d["index"])
        dims = {len(d["embedding"]) for d in data}
        norms = [math.sqrt(sum(x*x for x in d["embedding"])) for d in data]
        return {"dims": sorted(dims), "l2_norms": [round(n, 4) for n in norms]}
```

**Test**: 脚本本身不进 pytest（外部探针）；`--json` 输出可被 `json.loads` 解析。hermetic 冒烟：`python -c "import scripts.embedding_spike"`（backend cwd，确认无 import 期副作用）。
**Verify**: `python scripts/embedding_spike.py --json` 退出码 0 且输出含 `"dims"` 或 `"available": false`；`.planning/PROJECT.md` Key Decisions 无本阶段遗留 Pending。
**Commit**: `feat(3-embedding): spike probe script + pgvector binding verdict`

### Task 2: `learning/embedder.py` — EmbeddingClient / NullEmbedder / embed_missing_chunks + 依赖

**Files**: `backend/app/learning/embedder.py`（新）、`backend/requirements.txt`、`backend/tests/test_embedding_client.py`（新）

**What**:
1. `requirements.txt` 追加两行（先 `git pull --rebase`，见 Ownership）：`httpx>=0.27`、`pgvector>=0.5`。
2. `embedder.py` 新模块，全量 env 驱动（对齐 `config.py` Settings dataclass 风格，但 Embedding 配置读 P1 已加的 `settings.embedding_*` 字段；若字段名与 ARCHITECTURE 草图有出入，以 config.py 实际为准做一层私有 `_cfg()` 适配，不改 P1 字段名）：
   - `class EmbeddingError(Exception)` 基类；`EmbeddingUnavailable(EmbeddingError)`（网络/5xx/超时穷尽后）；`EmbeddingDimError(EmbeddingError)`（维度守门 fail-fast，报实际维度 vs 期望）。
   - `class EmbeddingClient`：构造参数 `base_url, api_key, model, batch_size=32, timeout=60.0, max_retries=3, transport=None`（`transport` 仅供测试注入 `httpx.MockTransport`，生产传 None）。`async embed_batch(texts: list[str]) -> list[list[float]]`：按 `batch_size` 切批；每批 `POST /embeddings` `{"model": model, "input": batch}`，Bearer 头；响应按 `data[i]["index"]` 排序还原顺序；逐向量 L2 归一化（幂等，防端点不归一）；`len(vec) != 1024`（取 `EMBEDDING_DIM`，默认 1024）→ 抛 `EmbeddingDimError`（首批即抛，整批 fail-fast）。429/5xx/超时 → 指数退避 1s/2s/4s 共 3 次后抛 `EmbeddingUnavailable`；其他 4xx 且批大小 >1 → 半批重试一次（自适应减半，Spike 探针 B 依据），401/403 直接抛 `EmbeddingUnavailable`（不重试）。进程级共享 `httpx.AsyncClient`（对齐 `inference/backend.py` 惰性单例模式）。
   - `class NullEmbedder`：`embed_batch()` 返回 `None`（"无向量腿"信号）、`available` 属性 False。未配置 `EMBEDDING_BASE_URL` 时 `default_embedder()` 返回它——运行时永不因缺配置 crash。
   - `def default_embedder() -> EmbeddingClient | NullEmbedder`：工厂，按 settings 判定；模块内惰性缓存。
   - `async def embed_missing_chunks(material_id: str, *, batch_size: int = 32, model: str | None = None) -> int`：**P2 runner 将调用的公共契约**（本任务只交付函数，不改 `app/ingest/**`）。`NullEmbedder` → 直接 return 0。否则 ORM select `KnowledgeChunk` WHERE `material_id == mid AND (embedding.is_(None) | (embed_model != model))`，按 id 升序分批 embed_batch，批量回写 `embedding`（Python list 直赋，bind_processor 序列化）与 `embed_model = model`（默认取 settings.embedding_model）；返回补嵌行数。维度错配异常向上抛（调用方 P2 决定失败语义），函数自身不吞。
3. `tests/test_embedding_client.py`（hermetic，`httpx.MockTransport`）：① 70 条文本 → 3 次请求（32/32/6）、顺序还原正确；② L2 归一化后范数≈1；③ 端点返回 1023 维 → `EmbeddingDimError`；④ 429→429→200 → 成功且请求间隔退避（用 monkeypatch 缩短退避）；⑤ 3 次 500 → `EmbeddingUnavailable`；⑥ batch 4xx → 减半重试成功；⑦ NullEmbedder.embed_batch 返回 None。测试不触库。

**Test**: 上列 ①–⑦ 即测试清单；`python -m pytest tests/test_embedding_client.py -q`。
**Verify**: `python -m pytest tests/test_embedding_client.py -q` 全绿；`grep -E "^(httpx|pgvector)" backend/requirements.txt` 命中 2 行；`git status --porcelain backend/app/ingest` 为空。
**Commit**: `feat(3-embedding): EmbeddingClient (batch/L2/dim-guard/backoff) + embed_missing_chunks`

### Task 3: `learning/retrieval.py` — 混合检索 + service.py dispatch（签名不变）

**Files**: `backend/app/learning/retrieval.py`（新）、`backend/app/learning/service.py`（仅 dispatch）、`backend/tests/test_retrieval_logic.py`（新）、`backend/tests/test_retrieval_db.py`（新）

**What**:
1. `retrieval.py` 新模块，四个公共入口：
   - `async def has_chunks(material_id: str) -> bool`：`SELECT 1 FROM knowledge_chunk WHERE material_id = :mid LIMIT 1`（text() + `CAST(:mid AS uuid)`，沿用 service.py:160 现有 CAST 先例；sqlite 分支无 CAST 直查）。
   - `def rrf_fuse(lex_rank: dict[int, int], vec_rank: dict[int, int], k: int = 60) -> list[int]`：**纯函数**，`sorted(ids, key=-(1/(k+lex.get(i, 10**9)) + 1/(k+vec.get(i, 10**9))))`，缺腿贡献 0。
   - `def extract_query_terms(query: str) -> list[str]`：jieba.lcut 过滤 ≥2 字、去重、截断 12（jieba ImportError 时回退标点切词——复刻 service.py:305-311 现有逻辑原样搬移）。
   - `def evidence_prefix(mp: str | None, sym: str | None, source_path: str | None) -> str`：`f"{mp}/{sym}"` 优先，退化 `sym` → `mp` → `source_path` → `""`。
   - `async def context_from_chunks(material_id: str, query: str, max_chars: int = 2000) -> dict`：词法腿 = ORM select `id, content, module_path, symbol_name, source_path` WHERE `material_id == mid` AND（`content.ilike(f"%{t}%")` 的 OR 链），取回后应用侧打分 `sum(t in content for t in terms)` 排序取 top20 rank；向量腿 = 门控 `not is_sqlite() and default_embedder().available`，`embed_batch([query])[0]` 后 `select(KnowledgeChunk.id).where(material_id == mid, embed_model == model, embedding.is_not(None)).order_by(embedding.cosine_distance(qvec)).limit(20)`——**embed_model 过滤是混模型防线，永不省略**；embedder 抛任何异常 → `log.warning` + 空向量腿（降级，不 crash）。RRF 融合取前 k=12 个 id，按原 content 取回组装：`snippet = f"{prefix} — {content[:160]}"`（prefix 空则裸内容）；预算装箱复刻现语义——按融合序贪心装、超预算跳过、全空但首命中存在则截断保留首命中；`total_chunks` = 该 material 的 chunk 总数（COUNT），`matched_chunks` = 融合候选数，`preparation = matched/total`（round 3）；零命中 → 空返回（防同质化决策保留）。返回形状与现有 dict 完全一致。
2. `service.py` 最小改动：`get_material_context_detail` 开头、加载 material 之后、`if not plain: return empty` **之前**插入 dispatch——`if await has_chunks(material_id): from app.learning.retrieval import context_from_chunks; return await context_from_chunks(material_id, query, max_chars)`。其余函数体一行不动；`get_material_context` 包装不动。
3. `tests/test_retrieval_logic.py`（hermetic，纯函数 + 门控，不触库）：① `rrf_fuse` 已知输入：仅词法 {1:1,2:2} vs 双腿 {1:1,3:1} → 断言 1 第一、3 与 2 的序由公式决定（手算期望值写死）；② k 参数生效；③ `extract_query_terms` 中文问句切词 + 长度过滤 + 12 截断 + jieba 缺失回退；④ `evidence_prefix` 四档退化矩阵；⑤ 预算装箱：超长 snippet 跳过 / 首命中截断保留 / max_chars 耗尽；⑥ 降级门控矩阵：monkeypatch `default_embedder` 返回 NullEmbedder / 抛异常 / `is_sqlite()==True` → 断言向量腿查询不发起（用计数 stub）。
4. `tests/test_retrieval_db.py`（DB 集成，**opt-in**：模块级 `P3_DB_TESTS=1` 否则 `pytest.mark.skip`——本仓库现有测试零 DB 触碰，这是新约定，文件 docstring 写明启用方式）：夹具直插 knowledge_chunk 行（不依赖 P2）。PG16（DATABASE_URL 指向 dev_test_stack.sh 的库）：① 词法腿命中排序；② 手工 1024 维单位向量直插（绕过 embedder）→ 向量腿 cosine 排序确定性强断言；③ 混模型防线：插入 `embed_model='other'` 行 → 不参与命中；④ `embed_missing_chunks`：插 5 行无 embedding → 调用后 5 行有向量且 embed_model 正确，重跑幂等（0 行）；⑤ `get_material_context_detail` 全链路返回形状五键齐全。sqlite（`sqlite+aiosqlite` 内存库 + P1 的 with_variant create_all）：⑥ 插 chunk 行 → has_chunks True → 走 chunk 路径纯词法不崩。

**Test**: 上列 ①–⑦；hermetic 部分进默认套件，DB 部分默认 skip（CI/无 PG 环境安全）。
**Verify**: `python -m pytest tests/test_retrieval_logic.py -q` 全绿；`grep -n "def get_material_context_detail(material_id: str, query: str, max_chars: int = 2000)" app/learning/service.py` 命中；`grep -c "embed_model" app/learning/retrieval.py` ≥ 2；`python -m pytest tests/ -q` 现有套件不回归。
**Commit**: `feat(3-embedding): hybrid retrieval (lex+vector RRF k=60) with graceful degradation`

### Task 4: 真实 Embedder 接入 ConceptNormalizer（EMBEDDING_BACKEND，默认 mock）

**Files**: `backend/app/learning/embedder.py`（追加）、`backend/app/config.py`（+1 字段）、`backend/app/concept/normalization.py`（:306 wiring）、`backend/tests/test_embedding_contract.py`（新）

**What**:
1. `embedder.py` 追加 `class RealConceptEmbedder`：满足 normalization.py:26 的 `Embedder` Protocol——`async embed(text) -> list[float]` = `EmbeddingClient.embed_batch([text])[0]`（1024 维真向量，不再用 MockEmbedder 的 `[len, text]` 塞文本技巧）；`async recall(vec, session_id, topk)`：select `ConceptNode.concept_id, canonical_name`（limit topk*8，对齐 MockEmbedder 取样宽度的现有行为），对候选 canonical_name 批量 `embed_batch`，Python 余弦相似度（向量已 L2 归一化，点积即余弦），降序返回 `[(concept_id, round(sim, 4))][:topk]`。构造注入 client（可传测试 transport）。候选批量 embed 失败 → 抛 `EmbeddingUnavailable`（normalizer 的调用方已有 try/except，:143）。
2. `config.py` Settings 追加一个字段：`embedding_backend: str = os.getenv("EMBEDDING_BACKEND", "mock")`（frozen dataclass 内追加，风格对齐现有 os.getenv 模式；这是本阶段对 config.py 的唯一改动）。
3. `normalization.py` 仅改 :306 一行为工厂调用：`normalizer = ConceptNormalizer(embedder=_default_concept_embedder(), judge=LLMJudge())`；`_default_concept_embedder()` 定义在同文件底部（从 `app.learning.embedder` import RealConceptEmbedder——注意 import 方向单向，embedder.py 不得 import normalization）：`EMBEDDING_BACKEND != "real"` 或 base_url 未配置或构造抛错 → `log.warning` + `MockEmbedder()`。**默认行为与今天完全一致**。
4. `tests/test_embedding_contract.py`（hermetic）：对 `[MockEmbedder, RealConceptEmbedder(stub transport)]` 参数化同一组契约——`embed("一致哈希")` 返回 `list[float]`、同输入同输出（确定性）、`recall` 返回 `list[tuple[str, float]]` 按 sim 降序、长度 ≤ topk、空库/无候选返回空列表不抛。RealConceptEmbedder 的 stub transport 返回固定 1024 维向量（可预置两正交向量制造确定性排序）。

**Test**: 上列契约组；`python -m pytest tests/test_embedding_contract.py -q`。
**Verify**: `python -m pytest tests/test_embedding_contract.py tests/test_normalization.py -q` 全绿（后者确认 wiring 未破坏既有行为）；`grep -n 'EMBEDDING_BACKEND.*"mock"' backend/app/config.py` 命中；`EMBEDDING_BACKEND=real` 且无 base_url 的构造路径返回 MockEmbedder（测试断言）。
**Commit**: `feat(3-embedding): RealConceptEmbedder behind EMBEDDING_BACKEND (default mock)`

### Task 5: ContextBlock 证据前缀渲染微调

**Files**: `frontend/src/components/ReadingPane.jsx`（仅 ContextBlock 函数体 + styles 一项）

**What**: 现状核实：snippets 经 `renderMarkdown(text, [], () => null)` 原样渲染，前缀文本（`app.learning/get_material_context_detail — …`）已可显示，**无功能性问题**。微调（服务 EMB-03 可跳转性）：渲染前按首个 `" — "` 分隔符拆分，前缀段用等宽 `<code>`（新增 `styles.contextEvidence`：monospace、fontSize 11、opacity 0.75）包裹并带 `title={prefix}`（悬停可见完整路径，可复制跳转）；无分隔符的 snippet 走原路径不变。折叠态 `truncateText` 逻辑不动。不新增依赖、不动其他组件。

**Test**: 人工核对 + 构建门。
**Verify**: `cd frontend && npm run build` 退出码 0。
**Commit**: `feat(3-embedding): ContextBlock renders evidence prefix in monospace`

### Task 6: 收口验证（全量回归 + 调用点/领地门禁）

**Files**: 无新文件（只跑验证；若前序任务留有遗漏在本任务内修复，修复走各属主任务的 commit 风格）

**What**: 按 Verification 节命令逐条执行并记录输出；任何红项回溯对应 Task 修复后重跑。

**Verify**: 见下方 Verification 全节。
**Commit**: 无（或修复时 `fix(3-embedding): ...`）。

---

## Verification（精确命令）

```bash
# 0. 前置：P1 产物契约（不满足 → 停）
cd growth-agent-integrated/backend
python -c "from app.models.tables import KnowledgeChunk; print([c.name for c in KnowledgeChunk.__table__.columns])"   # 含 module_path, symbol_name
python -c "from app.config import settings; print(settings.embedding_model, settings.embedding_backend)"              # 不抛错

# 1. Hermetic 套件（默认必须全绿，无 DB 无网络）
python -m pytest tests/test_embedding_client.py tests/test_embedding_contract.py tests/test_retrieval_logic.py -q
python -m pytest tests/ -q          # 全量回归（现有套件不破坏）

# 2. 调用点零改动门禁
grep -n "def get_material_context_detail(material_id: str, query: str, max_chars: int = 2000)" app/learning/service.py
grep -n "get_material_context" app/api/routes_qa.py    # 仍恰 3 处（105/172/242），无 diff
git diff --stat -- app/api/routes_qa.py                # 输出为空

# 3. P2 领地零侵入门禁
git status --porcelain backend/app/ingest backend/app/api/routes_learning.py   # 空
git diff -- backend/requirements.txt | grep "^-" | grep -v "^---"              # 无删除行（只增不删）

# 4. Spike（一次性；结论已入 PROJECT.md 后可复跑核对）
python scripts/embedding_spike.py --json                       # 端点结论（不可达也 exit 0）
bash ../../dev_test_stack.sh &  sleep 15                        # 起 PG16 + 后端（已有脚本）
python scripts/embedding_spike.py --json --pg                   # + pgvector 绑定实测
grep -n "pgvector" ../../.planning/PROJECT.md                   # Key Decisions Outcome 非 Pending

# 5. PG16 集成套件（opt-in，PG 已起时跑）
P3_DB_TESTS=1 python -m pytest tests/test_retrieval_db.py -q

# 6. 前端
cd ../frontend && npm run build

# 7. 端到端冒烟（可选，后端已起）：导入带 chunk 夹具的材料 → 问一句 → 检查 drilldown payload
#    snippets 含 " — " 证据前缀、preparation/total_chunks 数值合理；停掉 embedding 端点重问 → 仍正常返回（降级）
```

**Spike 判定程序**（Task 1 的结论标准，防止"跑了但没结论"）：`--json` 输出满足其一即判定完成——`{available: true, dims: [1024], batch_max: ≥32, l2_normalized: bool}` 或 `{available: false, fallback: "ollama|none"}`；`--pg` 输出 `{"orm_bind": pass|fail, "cast_literal": pass|fail}`，二者任一 pass 即确定选型（预期 orm pass；双双 fail 才升级为阻断上报）。

---

## Risks & Rollback

| 风险 | 缓解 | 回滚 |
|------|------|------|
| SiliconFlow 免费额度/批量上限与社区情报不符 | Spike 探针 B 实测；batch_size 可配置 + 4xx 自适应减半已内建 | 降级路径常在：`EMBEDDING_BASE_URL` 留空 → NullEmbedder → 纯词法，零代码回滚 |
| 端点宕机/网络抖动导致检索变慢（重试占 7s+） | 检索向量腿 max_retries 收紧为 1 次（写路径保持 3 次），失败即降级词法 | 同上，运行时降级非故障 |
| pgvector ORM 路径在真实 asyncpg 下意外失败（bind_processor 版本差异） | Spike `--pg` 先行实测；兜底 `CAST(:v AS vector)` 字符串序列化方案已在 STACK.md 验证，替换点集中在 retrieval.py 向量腿一处 | 单文件切换裸 SQL，接口不变 |
| 维度漂移（换 embedder → 1536 维插入爆库） | `EmbeddingDimError` 首批 fail-fast（整批不落库）；embed_model 过滤保证旧向量不参与查询 | 换模型 = 该 material 重嵌入（embed_missing_chunks 幂等重跑天然支持） |
| dispatch 引入每问一次额外 has_chunks 查询 | material_id 已有 btree 索引（009），单行 LIMIT 1，微秒级 | 无需回滚 |
| P2 requirements.txt 合并冲突 | 尾部追加 + rebase 顺序约定（Ownership 节） | `git checkout --theirs` 保留双方行 |
| 证据无行号，"跳转文件:行"精度不足 | 已在 Must-haves 备注声明文件级锚点边界；P2 chunker 未来加 line 列后 prefix 函数单点升级 | 不适用（无破坏性） |
| EMBEDDING_BACKEND=real 误开导致概念归一化走网络 | 默认 mock；构造失败/缺配置自动回落 MockEmbedder + warning | `EMBEDDING_BACKEND` 撤回即回今天行为 |

**整体回滚**：Phase 3 全部新逻辑收敛在 3 个新文件 + 2 个单行改动 + 1 个 dispatch 入口；`git revert` 本阶段 commit 区间即可回到纯词法现状，schema 零改动（无新迁移）。

---

## 源覆盖审计（Multi-Source Coverage Audit）

| 来源 | 条目 | 覆盖 |
|------|------|------|
| GOAL（ROADMAP Phase 3） | 真实向量检索 / hybrid RRF 可降级 / QA 证据可跳转 | MH-1,2 · MH-3,4 · MH-5 |
| REQ | EMB-01 批量写入 + embed_model 守门 | Task 2（MH-1,2）+ MH-3 过滤 |
| REQ | EMB-02 混合检索 + 降级 + 签名不变 | Task 3（MH-3,4） |
| REQ | EMB-03 source_path 证据 | Task 3 前缀 + Task 5（MH-5） |
| RESEARCH（STACK §3/§4, ARCHITECTURE §Retrieval, PITFALLS R9/R10/R11） | bge-m3 1024 维/L2/批量 32、pgvector ORM 绑定、asyncpg 坑、HNSW 批量插入 | Task 1 spike、Task 2/3 实现（R10 批量插入属 P2 runner 调用侧，本阶段提供批函数契约） |
| CONTEXT/STATE 挂起决策 | pgvector vs CAST 二选一 | 选型裁定节 + Task 1 --pg 实测 + PROJECT.md 回填 |
| ROADMAP SC5 | Spike 折叠进首个 task | Task 1 |
