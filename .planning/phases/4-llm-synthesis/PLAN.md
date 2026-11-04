---
phase: 4
name: LLM 分层提炼
goal: 导入的工程被 LLM 分层提炼为文件/模块摘要与工程全景报告，关键概念/技术手段/架构组件以 domain_graph origin 进入现有概念图——全程受每工程硬预算约束，每个 LLM 失败点都有非 LLM 兜底，LLM 全挂时管线照样 done 且产物非空
requirements: [SYN-01, SYN-02, SYN-03, SYN-04]
parallel: after:2+3, then:5
estimate:
  tokens: 48000
  raw_tokens: 38000
  tasks: 5
  confidence: med
---

# Phase 4 Plan: LLM 分层提炼（文件/模块摘要 → 全景报告 → 概念入图）

## 前置断言（执行任何 Task 前先跑，不满足即停）

Phase 2/3 已交付（本阶段 `parallel: after:2+3`）。开工前逐条确认，任一失败 → halt 并报告，不要自行造轮子：

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated
cd backend
# 1) P2 阶段机与四桩在位（summarizing/synthesizing/extracting 走 _stage_stub，标 skipped_phase4）
grep -n "_stage_stub\|skipped_phase4" app/ingest/runner.py
# 2) P1 加固后的 complete_text：raise_for_status + 429/5xx 退避 + 显式 temperature（默认 0.2）
python -c "import inspect; from app.inference.backend import OpenAICompatibleBackend as B; sig=inspect.signature(B.complete_text); assert 'temperature' in sig.parameters and 'max_tokens' in sig.parameters; print('complete_text ok')"
# 3) P1 预算字段在位（本阶段只读；新增字段见 Task 1）
grep -n "ingest_max_llm_calls\|ingest_llm_concurrency\|ingest_summary_timeout_s" app/config.py
# 4) P2/P3 基线全绿（128 passed, 6 skipped 为 P3 交付时基线，允许 ±新增）
python -m pytest tests/test_ingest_runner.py tests/test_config_budget.py -q
# 5) 归一化现状确认：_alias_exact_match/_create_node 不感知 domain_tag（跨项目同名会误合并 —— 本阶段加 guard）
grep -n "def normalize\|def _alias_exact_match\|def _create_node" app/concept/normalization.py
# 6) golden 基线文件在仓库根（SYN-03 质量门）
ls ../../../golden_concept_clusters.json
```

关键现状锚点（2026-11-04 实读代码）：
- `runner.py`：`_run` 按 `jobs.STAGES` 七阶段循环，S3 embedding 已接 P3 契约（no-op-safe 降级），S4..S7 走 `_stage_stub(project_id, stage)` 标 `skipped_phase4`；测试 monkeypatch 点为 `app.ingest.runner.chunk_file`；`ctx` dict 跨阶段携带 `entries/skipped/files_total/files_done/chunks`。
- `jobs.py`：schema 触点集中在该文件（ingest 包其余不 import tables 的约定仅对 jobs 成立，runner 已例外 import ProjectFile/KnowledgeChunk）；`update_progress` int 键累加、`set_progress` 绝对覆盖；`MAX_SKIPPED_RECORDS=500`。
- `learning/service.py`：`import_markdown`（:46）的下游形状 = material 行 + `QASession(domain_tag=...)` + L0 `QAStep(question=title, answer=md原文, status='waiting', depth=0, material_id=...)` + `_extract_concepts_from_material`（jieba 候选 → `_llm_refine_concepts` → `fallback_top` → `normalizer.normalize` → 回填 `extracted_concept_ids`）。P4 的 S5/S6 **逐形状复刻**（不调用 import_markdown 本身——它会另建 material 行，而 P2 已建 content='' 的行）。
- `concept/normalization.py`：`normalizer.normalize(item, qa_id, session_id)` 三级流水线；`_alias_exact_match` 全局匹配（**不过滤 domain_tag**，收了 session_id 不用）；`MockEmbedder.recall` 全局扫描；`_create_node` 不设 domain_tag、source 默认 `'llm_extracted'`（concept_node CHECK 仅允许 `preset/llm_extracted`）。
- `concept/service.py`：`get_graph/get_global_graph` 的 `origin_filter` 默认已含 `'domain_graph'`（第三 tab 数据侧就绪）；`extend_domain_graph` 只返回内存扩展**从不写边** —— `origin='domain_graph'` 的边全库尚无写入方，P4 是首个写入者（edge CHECK 已允许该值）。
- `tables.py`：`CodeProject.session_id`（无 FK，注释「与 concept_edge 同约定」现为 NULL）；`ProjectModule.mechanisms JSONB default '[]'`；`ConceptEdge` CHECK `origin IN ('user_click','co_occurrence','domain_graph')`。
- `config.py`：`ingest_max_llm_calls=50`、`ingest_llm_concurrency=2`、`ingest_summary_timeout_s=120` 已在；`max_concepts_per_session=200` 是 QA 会话上限（非导入配额）。
- golden：`golden_concept_clusters.json` 在**仓库根**（非 backend/ 下），`clusters` 数组 108 项（`{pair_id, domain_tag, concept_a, concept_b, should_merge, canonical_name, aliases}`），文件内声明基线 `false_merge_rate < 5% / merge_recall > 85%`。
- 前端：TreeView 对 P4 桩阶段显示「· 即将可用」副标——本阶段后端接真后该副标过时，属纯文案，**本阶段不改前端**（归 P6 概念图视图收口时一并刷新）。

## Must Haves

每条附确切验证命令。pytest 一律在 `growth-agent-integrated/backend/` 下运行（pytest.ini: `asyncio_mode=auto`, `testpaths=tests`）。全部 hermetic（LLM 用 monkeypatch 假后端，零网络零成本），PG16 为 opt-in。

| # | Must Have（可观测事实） | 验证命令 |
|---|---|---|
| MH-1 | **文件/模块摘要（SYN-01）**：导入完成后 project_file 每行 `summary` 非空且 `is_summarized=True`（LLM top-N 文件用 LLM 摘要，其余文件 docstring/首行兜底，永不空）；project_module 每模块一行（file_count 正确），`summary` 非空 | `python -m pytest tests/test_ingest_summarizer.py tests/test_ingest_runner.py::test_full_ingest_with_mock_llm -q` |
| MH-2 | **全景报告落库 + L0（SYN-02）**：`learning_material.content` 为含五节（## 技术栈 / ## 架构地图 / ## 关键机制 / ## 模块清单 / ## 阅读建议）的 markdown；项目 session（domain_tag=`project:<slug>`）+ L0 qa_step（depth=0, answer=报告原文, material_id）创建；code_project.session_id 回填 | `python -m pytest tests/test_ingest_synthesizer.py -q` |
| MH-3 | **概念入图三态（SYN-03）**：概念节点带 `domain_tag='project:<slug>'`；LLM 结构关系写 `concept_edge(origin='domain_graph', session_id=项目session)`；同文件摘要共现写 `origin='co_occurrence'`；配额（`ingest_max_concepts`）在**建节点前**强制；候选预去重；两个项目抽同名概念**不互并**（域 guard） | `python -m pytest tests/test_ingest_extractor.py -q` |
| MH-4 | **预算硬帽 + 确定性采样（SYN-04）**：`ingest_max_llm_calls` 被压低时全管线 complete_text 实调次数 ≤ 帽；同 zip 两次导入被 LLM 摘要的文件集合逐字节一致（排序 + 稳定 tie-break） | `python -m pytest tests/test_ingest_runner.py::test_budget_cap_deterministic tests/test_ingest_llm_gateway.py -q` |
| MH-5 | **全兜底链（SYN-04）**：LLM 后端为炸弹（每次调用抛错）时管线仍 `done`：摘要/报告/概念全部走兜底产物且非空，planning=`skipped_phase5`，失败不置 failed | `python -m pytest tests/test_ingest_runner.py::test_full_ingest_all_fallback -q` |
| MH-6 | **golden 复测不低于基线（SYN-03 质量门）**：域 guard 上线后 108 对标注概念 `false_merge_rate < 5%` 且 `merge_recall > 85%`（hermetic：纯相似度 + Mock 判定，零 LLM） | `python -m pytest tests/test_golden_clusters.py -q` |
| MH-7 | **既有契约不倒退**：全量套件绿（P3 交付基线 128 passed + 6 skipped 不倒退）；walking/chunking/embedding 阶段仍零 LLM；PG16 opt-in 形状测试绿（JSONB mechanisms / UUID / domain_tag 隔离查询） | `python -m pytest tests/ -q`；`P4_DB_TESTS=1 python -m pytest tests/test_ingest_db.py -q`（有 docker PG16 时） |

## File Ownership Contract

**本阶段（P4）独占（可创建/修改）：**

| 路径 | 动作 |
|---|---|
| `backend/app/ingest/llm_gateway.py` | 新建：预算账本 + 数据围栏 + complete_text 封装 + 容错解析（全包唯一 import app.inference 的文件） |
| `backend/app/ingest/summarizer.py`、`synthesizer.py`、`extractor.py` | 新建：S4/S5/S6 阶段实现 |
| `backend/app/ingest/runner.py` | 修改：S4-S6 分发到真实阶段、S7 桩改标 `skipped_phase5`、ledger/semaphore 装配、完成标记扩展、stats 扩展。**job/进度/取消/续传机制一行语义不改** |
| `backend/app/config.py` | 仅追加（grep 确认缺失后）：`ingest_llm_max_files`（默认 80）、`ingest_max_concepts`（默认 40），os.getenv frozen-dataclass 模式，不动既有字段 |
| `backend/app/concept/normalization.py` | **仅 additive**：`normalize/_alias_exact_match/_create_node` 增可选 `domain_tag=None` 参数 + 新私有 `_filter_recall` helper；不带该参数的调用路径行为逐字节不变（test_normalization.py 全绿为门） |
| `backend/tests/test_ingest_llm_gateway.py`、`test_ingest_summarizer.py`、`test_ingest_synthesizer.py`、`test_ingest_extractor.py`、`test_ingest_db.py`、`test_golden_clusters.py` | 新建 |
| `backend/tests/test_ingest_runner.py` | 修改既有断言（`skipped_phase4` → 真实阶段 / 零 LLM 契约收窄到零 LLM 阶段）+ 新增预算/兜底/采样集成用例；既有用例逻辑不删除 |
| `backend/tests/conftest.py` | 只追加 `fake_llm` fixture（canned 后端），不改既有 fixture |
| `backend/tests/test_normalization.py` | 只追加域 guard 用例，不改既有用例 |

**禁止修改（他人所有 —— 违反即返工）：**

| 路径 | 归属 | 原因 |
|---|---|---|
| `backend/app/learning/retrieval.py`、`embedder.py` | P3 | 本阶段只消费 chunks，不碰检索/向量 |
| `backend/app/learning/service.py` | P3/共用 | **只 import 复用**（`_strip_markdown`、`_parse_items_lenient`、`keyword_candidates.fallback_top`），零修改 |
| `backend/app/api/routes_learning.py` | P2 | 本阶段零新端点、签名零改 |
| `backend/app/inference/backend.py` | P1 | complete_text 已加固（retry/raise_for_status/temperature），零改 |
| `backend/app/concept/service.py` | 既有 | get_graph origin_filter 已含 domain_graph，零改；若实现中确需加 helper → 停下回报 orchestrator，不得自行扩权 |
| `backend/app/models/tables.py`、`backend/migrations/**` | P1 | 本阶段零 schema 变更（全部复用 010 列） |
| `backend/app/qastep/**`、`harness/**`、`memory/**` | 既有 | 不碰 |
| `frontend/**` | — | 零改动（阶段副标文案过时归 P6 刷新） |
| `mcp-server/**` | P6 | — |

**P4 欠 P5 的接口承诺：** S7 planning 保持桩（`skipped_phase5`）；`code_project.session_id` 已回填（P5 路线层 QA 挂此）；`project_module.summary/mechanisms` 与五节报告已就绪（P5 路线规划输入）；概念节点 `domain_tag='project:<slug>'` 可按域查询。

## Tasks

约定：所有相对路径基于 `growth-agent-integrated/`。pytest 在 `backend/` 目录运行。每 Task 一个 commit，消息格式 `feat(phase4): ...`。确定性铁律：一切文件/模块/候选列表**先 sorted 再消费**（`rel_path` / `module_path` / `(-score, name)` 稳定序），LLM batch 组批按该序切，测试才能逐字节复现。

---

### Task 1: config 增补 + llm_gateway（预算账本 / 数据围栏 / 容错调用）

**Requirements:** SYN-04（预算硬帽的记账基座）, R5/R9/R16（PITFALLS：注入围栏、JSON 脆弱、限流并发）

**Files:** 修改 `backend/app/config.py`（grep 确认后追加 2 字段）；新建 `backend/app/ingest/llm_gateway.py`；新建 `backend/tests/test_ingest_llm_gateway.py`。

**config.py 追加（先 `grep -q ingest_max_concepts app/config.py ||` 缺失才加）：**

```python
ingest_llm_max_files: int = int(os.getenv("INGEST_LLM_MAX_FILES", "80"))   # 单工程进 LLM 摘要的文件上限（ARCHITECTURE S4 ≤80）
ingest_max_concepts: int = int(os.getenv("INGEST_MAX_CONCEPTS", "40"))     # 每工程概念配额（PITFALLS R8）
```

**llm_gateway.py（全包唯一触碰 app.inference 的模块；其余阶段模块只 import 本文件）：**

```python
RESERVE_SYNTH_CALLS = 1     # 给 S5 报告保留的调用额度
RESERVE_EXTRACT_CALLS = 3   # 给 S6 概念精判保留（retry-once=2 次 + 余量）
BATCH_FILES_PER_CALL = 8    # map-reduce 批摘要：单次调用送 8 个文件骨架（PITFALLS R1.5，200 文件 25 次）

@dataclass
class BudgetLedger:
    total: int; used: int = 0
    @classmethod
    def from_settings(cls) -> "BudgetLedger": ...   # total=int(getattr(settings, "ingest_max_llm_calls", 50))
    def remaining(self) -> int
    def try_consume(self, n: int = 1) -> bool       # used+n <= total 才扣账返回 True，否则 False（调用方走兜底）
    def allowance(self, reserve: int) -> int        # max(0, remaining() - reserve)：本阶段可用额度

def strip_sentinels(text: str) -> str:
    # settings.concept_sentinel（≡≡CONCEPT_BLOCK≡≡）及 ``` 围栏内假 sentinel → "[SENTINEL-REMOVED]"
    # （PITFALLS R5.2：堵住文件内容伪造 sentinel 触发分流）

async def call_llm(ledger, system, user, *, timeout=None, max_tokens=8000,
                   sem=None) -> str | None:
    """记账 + 并发门 + 永不抛的 LLM 调用。返回正文或 None（调用方兜底）。
    - timeout 缺省取 settings.ingest_summary_timeout_s；
    - 每次真实 complete_text 调用（含其内部 429/5xx 传输重试的每次尝试）先 ledger.try_consume(1)，
      超帽直接返回 None（SYN-04 硬帽：记账口径 = complete_text 次数，保守可测）；
    - sem=asyncio.Semaphore(settings.ingest_llm_concurrency) 包住调用（PITFALLS R16.1）；
    - backend = default_backend()（函数内惰性 import，monkeypatch 可见）；无 complete_text 属性 → None；
    - 任何异常（含炸弹测试的 AssertionError）捕获 → log.warning → None。应用层 retry-once 由调用方控制
      （complete_text 自带传输级 3 次退避，应用层不再叠加 3 次）；
    - system 侧统一追加数据围栏声明（见 Task 2/3/4 prompt 模板）。"""

def parse_json_array(raw: str) -> list[dict] | None:
    # REUSED：from app.learning.service import _parse_items_lenient（import 复用不复制，P3/P2 已验证的容错解析）
```

**Test:**
```bash
cd backend && python -m pytest tests/test_ingest_llm_gateway.py tests/test_config_budget.py -q
```
断言：strip_sentinels 对夹带 sentinel 的文本替换、正常文本原样；BudgetLedger 决策表（remaining/try_consume 超帽 False/allowance 扣保留额度，total=0 时 allowance=0）；call_llm 用 monkeypatch 假后端——成功返回正文且 used=1、抛异常返回 None 不向上抛、无 complete_text 属性返回 None、超帽不调用后端（后端 spy 计数 0）、sem 并发 ≤2（并发 spy 记录峰值）；config 两新字段默认值与 frozen 行为（沿用 test_config_budget 风格补两断言即可，该文件本 Task 可追加）。

**Commit:** `feat(phase4): ingest llm_gateway（预算账本/数据围栏/容错调用）+ 2 个预算配置字段`

---

### Task 2: summarizer —— 重要性排序 + 预算内批摘要 + 模块聚合（SYN-01）

**Requirements:** SYN-01, SYN-04（超限采样降级 + docstring 兜底）

**Files:** 新建 `backend/app/ingest/summarizer.py`；新建 `backend/tests/test_ingest_summarizer.py`。

**What：**

```python
# —— 纯函数层（零 IO，to_thread 友好，单测直测）——
@dataclass
class FileRow:            # 从 jobs 装载的文件行投影（rel_path/module_path/language/size_bytes/sha1/
    ...                   # chunk_count/summary/is_summarized）

def importance_score(rows, contents: dict[str, str]) -> list[tuple[float, FileRow]]:
    """确定性重要性分（PITFALLS R1.2 的轻量实现，无 PageRank 依赖）：
    score = doc_boost + depth_boost + size_boost + centrality_boost - test_penalty
    - doc_boost:  basename 匹配 ^README → +3.0；路径含 docs/ 或 .md/.rst → +2.0；
                  清单文件（package.json/requirements.txt/pyproject.toml/go.mod/Cargo.toml/pom.xml）→ +2.5
    - depth_boost: 2.0 / (1 + 路径段数)（浅路径优先）
    - size_boost: 200-800 行（'\n' 计数）→ +1.5；<30 行 → -0.5
    - centrality_boost: min(3, 0.5 * 他文件 import/require/include 行中本文件 stem 出现次数)
                  （预扫描：每文件收集 ^\s*(from|import|require\(|#include|using)\s 行 → 倒排索引，O(F+I)）
    - test_penalty: rel_path 匹配 (^|/)test_|_test\.|/tests?/ → -2.0
    排序 key=(-score, rel_path) —— 稳定可复现。"""

def select_top_n(ranked, limit) -> tuple[list[FileRow], list[FileRow]]   # (进 LLM 的, 走兜底的)

def fallback_summary(rel_path: str, content: str, language: str | None) -> str:
    """docstring 正则（首段三引号）→ 前 3 个非空行（≤240 字符）→ f"{rel_path} ({language}) 源文件"
    三级兜底，永不返回空串。"""

def group_modules(rows) -> dict[str, list[FileRow]]:
    """module = module_path 顶层段：'src/core/engine.py'→'src'，根文件→'.'（ARCHITECTURE S4
    顶层目录聚合；有界：模块数 = 顶层目录数）。返回按 module_path sorted 的 dict。"""

def fallback_module_summary(module_path: str, rows: list[FileRow]) -> tuple[str, list]:
    """LLM 兜底：summary=f"模块 {module_path}：{file_count} 个文件，含 {前5个 rel_path}"
    mechanisms=[]（非空 summary 保底，mechanisms 允许空数组）。"""

# —— 异步阶段层（Task 5 由 runner 调用）——
async def summarize_stage(project_id, ctx, *, cancel_check, ledger, sem, progress_cb) -> dict:
    """S4。rows = jobs.load_file_rows_full(project_id)（新 jobs helper：全部列投影，sorted by rel_path）；
    未 is_summarized 的行：
      contents = {rel_path: ctx['entries'][rel_path].content}（entry 缺失的防御兜底：
                  取该文件首条 knowledge_chunk.content —— 走 jobs helper load_file_head_chunks）
      ranked = await asyncio.to_thread(importance_score, rows, contents)
      allowance = ledger.allowance(RESERVE_SYNTH_CALLS + RESERVE_EXTRACT_CALLS)
      top, rest = select_top_n(ranked, min(settings.ingest_llm_max_files, allowance // ?))  # 批数×8 ≤ allowance
      按 sorted rel_path 每 8 文件一批：call_llm（system=数据围栏+输出 JSON 数组
        [{"path": "...", "summary": "一句中文职责"}]，user=每文件 path+language+骨架
        （docstring+签名行+首 40 行，≤1200 字/文件））→ parse_json_array → 按 path 回填；
        批失败/条目缺 → 该批文件逐个 fallback_summary（批内失败不连坐别批）
      rest 直接 fallback_summary；全部写回 project_file.summary + is_summarized=True
        （LLM 与兜底都置位——降级产物即终态，resume 不重烧预算）
      每批间 cancel_check；每批后 progress_cb(summarized_files=+n, llm_calls_used=ledger.used)
    模块聚合：group_modules → upsert project_module（file_count；已有 summary 非空的模块跳过）；
      剩余额度 > 0 时每模块 1 次 call_llm（输入=该模块 sorted 文件 rel_path+summary 列表，
      输出 JSON {"summary": "模块职责一句话", "mechanisms": [{"name","files":[...]}]}），
      写 project_module.summary/mechanisms；失败/超帽 → fallback_module_summary
    返回进度 dict（summarized_files/fallback_files/modules_rolled/module_llm_used）。"""
```

注意：`is_summarized` 判定先于预算扣账（resume 时已摘要文件零成本跳过）；LLM 摘要写入前 strip_sentinels 处理输入骨架。

**Test:**
```bash
cd backend && python -m pytest tests/test_ingest_summarizer.py -q
```
（mem_db + fake_llm fixture；直接调 summarize_stage 或其内部函数，不经 runner）
断言：importance_score 决策表（README > 清单 > 浅层普通文件 > test 文件；两次调用同序）；select_top_n 边界（limit=0 / 超过总数）；fallback_summary 三级（docstring 文件 / 无 docstring 取首行 / 空内容文件 → 文件名行）全部非空；group_modules 对 mini_repo 形状（'src'/'docs'/'data'/'.'，assets/logo.bin 不在行内）；LLM 批摘要路径（fake 返回 JSON → 对应文件 summary=fake 文本、is_summarized=True）；批内部分缺失 → 缺失文件兜底非空；LLM 全炸 → 全部文件兜底非空且 done；预算耗尽（allowance=0）→ 零调用 + 全兜底；模块聚合（fake LLM → summary/mechanisms 落 project_module，file_count 正确；失败 → fallback summary 非空）；resume（预置 is_summarized=True 行 → 不再消耗调用，spy 计数）。

**Commit:** `feat(phase4): summarizer（确定性重要性排序/预算内批摘要/docstring 兜底/模块聚合）`

---

### Task 3: synthesizer —— 全景报告 + material/session/L0 落库链（SYN-02）

**Requirements:** SYN-02, SYN-04（报告模板兜底）

**Files:** 新建 `backend/app/ingest/synthesizer.py`；新建 `backend/tests/test_ingest_synthesizer.py`。

**What：**

```python
def slugify(name: str) -> str:
    # re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "project"；domain_tag = f"project:{slug}"

def detect_tech_stack(contents: dict[str, str]) -> dict:
    """纯函数确定性清单探测：package.json(deps+devDeps 键名) / requirements.txt(行去版本) /
    pyproject.toml(dependencies 行) / go.mod / Cargo.toml / pom.xml 存在即记录；
    返回 {"stacks": sorted 去重清单名, "languages": {ext: count}}（language 计数自 project_file 行）。"""

def build_template_report(name, modules, tech, stats) -> str:
    """确定性模板报告：五节齐备（## 技术栈 / ## 架构地图 / ## 关键机制 / ## 模块清单 / ## 阅读建议），
    模块清单=每模块 file_count+summary 表格；技术栈=detect_tech_stack 结果；关键机制=各模块
    mechanisms 名列表；阅读建议=固定三行引导（读 README→按模块清单→挑关键机制下钻）。
    永非空 —— SYN-04 报告兜底产物。"""

REPORT_SECTIONS = ("## 报告" ... 五节标题常量)  # 供校验与复用

def report_ok(md: str) -> bool:   # ≥3/5 节标题命中 且 len(md) ≥ 200

async def ensure_project_session(project_id) -> str:
    """get-or-create：code_project.session_id 非 NULL 直接返回；否则建 QASession(user_id, domain_tag=
    'project:<slug>') + 回填 code_project.session_id，返回 session_id。幂等（S5/S6 共用）。"""

async def synth_stage(project_id, ctx, *, cancel_check, ledger, sem, progress_cb) -> dict:
    """S5。resume：material.content 非空 → ensure_project_session（幂等补挂）→ 标 done 返回。
    输入：module rollups（sorted by module_path）+ detect_tech_stack + top-20 文件名 + files/chunks 统计。
    LLM 1 次 call_llm：system=数据围栏 + 「输出 markdown 报告，固定五节标题：技术栈/架构地图/
      关键机制/模块清单/阅读建议，中文，不要代码块包裹」；user=上述输入（数据置于定界符内）。
    report_ok 校验失败 → retry-once（call_llm 再一次，记账照扣）→ 仍败 → build_template_report。
    落库（复刻 import_markdown 下游形状，learning/service.py:60-84）：
      material.content=report；content_plain=_strip_markdown(report)（REUSED import）；
      material.size_bytes=len(report.encode())
      session_id = await ensure_project_session(project_id)
      L0 QAStep(session_id, question=project.name, answer=report, status='waiting', depth=0,
                material_id=material_id) —— 幂等：同 session 已有 depth=0 行则跳过
    返回 {report_fallback: bool, report_chars: int}。"""
```

**Test:**
```bash
cd backend && python -m pytest tests/test_ingest_synthesizer.py -q
```
断言：slugify 决策表（'My App!' → 'my-app'、空串 → 'project'、中文名兜底）；detect_tech_stack 对 package.json/requirements.txt 夹具提取正确且 sorted；build_template_report 五节齐且含模块行；report_ok 边界（缺节/过短 False）；LLM 路径（fake 返回五节 md → material.content 五节齐、content_plain 无 markdown 标记、size_bytes 一致）；retry-once（fake 第一次返回垃圾第二次返回好 md → 恰 2 次调用、采纳第二次）；全炸 → 模板报告落库非空 + report_fallback=True；落库链（QASession domain_tag='project:mini-repo'、code_project.session_id 回填、L0 qa_step depth=0/status='waiting'/answer=report/material_id 正确）；幂等（重复调 synth_stage → session/qa_step 不重复建，fake 调用计数不再增长）。

**Commit:** `feat(phase4): synthesizer（五节全景报告/模板兜底/material+session+L0 落库链）`

---

### Task 4: extractor —— 候选预去重 + 配额 + 域 guard + 双 origin 边（SYN-03）

**Requirements:** SYN-03, SYN-04（fallback_top 兜底）, PITFALLS R2/R8

**Files:** 新建 `backend/app/ingest/extractor.py`；修改 `backend/app/concept/normalization.py`（仅 additive）；新建 `backend/tests/test_ingest_extractor.py`；`backend/tests/test_normalization.py` 追加用例。

**normalization.py additive guard（唯一允许的概念包改动；不带 domain_tag 时行为逐字节不变）：**

```python
async def normalize(self, item, qa_id: str, session_id: str, *, domain_tag: str | None = None) -> dict:
    # 透传 domain_tag 给 _alias_exact_match / recall 过滤 / _create_node
async def _alias_exact_match(self, name, session_id, domain_tag=None):
    # domain_tag 非 None 时排除「异项目」节点：PG 分支 WHERE 追加
    #   AND NOT (domain_tag LIKE 'project:%' AND domain_tag <> :tag)
    #   （preset 域/QA 'imported'/NULL 域节点仍可合并 —— 全局知识复用，仅项目间隔离）
    # sqlite 分支：python 端对全表扫描结果套同一谓词
async def _filter_recall(self, candidates: list[tuple[str, float]], domain_tag) -> list[tuple[str, float]]:
    # 新私有 helper：单条 SELECT concept_id, domain_tag WHERE concept_id IN (...)，
    # 剔除 domain_tag LIKE 'project:%' 且 != domain_tag 的候选（recall 全局扫描的项目间防火墙）
async def _create_node(self, item, session_id, domain_tag=None):
    # ConceptNode(..., domain_tag=domain_tag)（None 时与现状一致）
```

**extractor.py：**

```python
def pre_dedup(candidates: list[Candidate]) -> list[Candidate]:
    """键 = name.lower().strip() 去分隔符（-_.空格 折叠）；同键合并（频次相加、sections 并集、
    score 取 max）；输出按 (-score, name) 稳定排序（PITFALLS R8.2 预去重在 LLM 前）。"""

async def extract_stage(project_id, ctx, *, cancel_check, ledger, sem, progress_cb) -> dict:
    """S6。resume：stage_progress['extracting']=='done' → 直接返回（normalize 对同名同域幂等，
    重入至多多记一次 alias 命中，不会重复建节点）。
    session_id = await synthesizer.ensure_project_session(project_id)
    qa_id = 该 session 的 depth=0 qa_step（jobs/synthesizer 装载；缺失 → 退化 qa_id=None，仅记 log）
    text = report(material.content) + 各模块 summary + top-8 文件 summary（sorted 拼接）
    candidates = await asyncio.to_thread(generate_candidates, text)   # jieba CPU → to_thread（R2/R4）
    candidates = pre_dedup(candidates)
    quota = int(getattr(settings, "ingest_max_concepts", 40))
    n0 = 本域已有节点数（SELECT count WHERE domain_tag=:tag）；slot = max(0, quota - n0)
    items = None
    if candidates and ledger.allowance(0) > 0:
        # LLM 精判 ≤1 次逻辑调用（retry-once）：复刻 _llm_refine_concepts 的 prompt 结构
        # （system=数据围栏+项目域精判规则+输出 JSON 数组
        #   [{"name","aliases":[],"confidence":0.9,"related":[{"name","relation":"uses|part_of|related"}]}]，
        #  user=大纲(报告##标题)+候选带证据行）→ call_llm ×≤2 → parse_json_array
    if not items:
        items = fallback_top(candidates, n=min(8, slot))   # REUSED keyword_candidates.fallback_top（SYN-04 兜底）
    逐项（遇 slot 用尽即停，剩余记 dropped_quota）：
      resolved = await normalizer.normalize(ConceptItem(name, aliases, confidence),
                                            qa_id, session_id, domain_tag=tag)   # guard 生效
      created/复用节点 id 收集
    edges（全部 session_id=项目 session）：
      domain_graph：items 的 related 输出解析，两端 id 均已解析（本批或本域已存在，按
        canonical_name/aliases 在本域查 id）→ ConceptEdge(relation_type=relation 或 'related',
        origin='domain_graph')；LLM 兜底路径无 related → 不产 domain_graph 边（如实：该边
        本就是 LLM 结构关系），概念与 co_occurrence 边仍保证非空
      co_occurrence：同文件 summary 文本中共同出现的概念对（名称互为子串/精确出现，n≤配额
        O(n²) 有界）→ origin='co_occurrence', relation_type='co_occurs'；去重
    L0 extracted_concept_ids 回填：照 _extract_concepts_from_material 的 sqlite/PG 双路写法
      （learning/service.py:150-163 同款，sqlite 走 text() 直传 JSON 串）
    progress：concepts_created/concepts_dropped_quota/edges_domain/edges_cooccur + 'done'
    stats：ctx['concept_count']（runner 收口写 stats JSONB）"""
```

**Test:**
```bash
cd backend && python -m pytest tests/test_ingest_extractor.py tests/test_normalization.py -q
```
断言：pre_dedup（'FastAPI'/'fastapi '/'fast-api' 三变体合并、频次累计、排序稳定）；配额（monkeypatch ingest_max_concepts=3 + 10 候选 → 恰 3 个本域节点 + progress 记 dropped_quota=7，且**建第 4 个节点前停止**——spy _create_node 计数 ≤3）；domain_tag 落库（新节点 domain_tag='project:mini-repo'、source='llm_extracted'）；跨项目隔离（项目 A 建完概念后项目 B 抽同名 'Engine' → 两个不同节点、domain_tag 互异、B 的 normalize 不返回 A 的 id）；同域复用（同项目第二次抽取同名 → 复用已有节点不新建）；域 guard 不影响 QA 路径（不传 domain_tag 的 normalize 旧行为不变——test_normalization 既有用例全绿 + 追加用例：传入 domain_tag 时 preset 域节点仍可命中合并）；edges（fake LLM 返回 related → concept_edge 出现 origin='domain_graph' 且 session_id=项目 session、relation_type 透传；同文件共现对 → origin='co_occurrence'；边两端 id 有效）；fallback_top 路径（LLM 炸 → 概念仍 ≥1 入图 + co_occurrence 边可能为空但概念非空）；extracted_concept_ids 回填非空（sqlite 路径）。

**Commit:** `feat(phase4): extractor（预去重/配额前置/domain_tag 域 guard/domain_graph+co_occurrence 边）`

---

### Task 5: runner 接线 + 集成收口（预算/兜底/采样/隔离/golden/PG16）

**Requirements:** SYN-01..04 全链路, OPS（失败语义/进度/续传不倒退）

**Files:** 修改 `backend/app/ingest/runner.py`、`backend/app/ingest/jobs.py`（仅追加 load_file_rows_full/load_file_head_chunks 两个只读 helper）；修改 `backend/tests/test_ingest_runner.py`；修改 `backend/tests/conftest.py`（追加 fake_llm）；新建 `backend/tests/test_ingest_db.py`、`backend/tests/test_golden_clusters.py`。

**runner.py 改动（机制行不动，只换阶段分发）：**

```python
# _run 开头装配：
ctx["ledger"] = llm_gateway.BudgetLedger.from_settings()
ctx["sem"] = asyncio.Semaphore(int(getattr(settings, "ingest_llm_concurrency", 2)))
# 分发替换 else 分支：
elif stage == "summarizing":   await self._stage_summarizing(project_id, ctx)
elif stage == "synthesizing":  await self._stage_synthesizing(project_id, ctx)
elif stage == "extracting":    await self._stage_extracting(project_id, ctx)
else:                          await self._stage_stub(project_id, stage, tag="skipped_phase5")
# 完成标记扩展：if stage in ("walking","chunking","summarizing","synthesizing","extracting"):
#     await jobs.set_progress(project_id, **{stage: "done"})
# 阶段包装：三个新 _stage_X 均「调 summarizer/synthesizer/extractor 的 *_stage(...)，
#   把返回进度 merge 进 stage_progress + set_progress(llm_calls_used=ledger.used)；
#   阶段函数内部已永不抛（全兜底）——但 DB 异常仍走外层 set_failed（失败表不变）
# _collect_stats 扩展：+ {"summary_files", "llm_calls_used", "concept_count"}
# _stage_stub 增 tag 参数（默认 'skipped_phase4' 保留签名兼容，planning 传 'skipped_phase5'）
```

**test_ingest_runner.py 改造（既有用例不删，断言更新）：**
- `test_full_ingest_zero_llm` → 改名 `test_full_ingest_all_fallback`：炸弹后端照旧 monkeypatch `app.inference.backend.default_backend`；断言 status=done、S4-S6 stage_progress='done'、planning='skipped_phase5'、全部 project_file.summary 非空、material.content 非空且含 '## 模块清单'、concept_node ≥1、**炸弹计数 > 0**（证明 LLM 被真实尝试并被兜底吞掉）、无 '## 架构地图' 之外的假 LLM 痕迹（兜底产物可识别）。
- 新增 `test_full_ingest_with_mock_llm`：conftest `fake_llm`（按 system 提示词标记路由：含"模块职责"→模块 JSON、含"全景报告"→五节 md、含"核心概念"→概念 JSON 数组、默认→文件摘要 JSON 数组）→ 断言全链路 done、摘要/报告/概念来自 LLM 路径、progress['llm_calls_used'] ≤ settings.ingest_max_llm_calls、edges origin='domain_graph' 存在。
- 新增 `test_budget_cap_deterministic`：monkeypatch settings 不可变 → 改 monkeypatch `llm_gateway.BudgetLedger.from_settings` 返回 total=6 的账本 → 跑两次同 zip 导入（独立 project）→ 断言两次 complete_text 总调用数 ≤ 6（fake spy）、两次被 LLM 摘要的 rel_path 集合**逐字节相等**（确定性采样）、超限文件 summary 非空（兜底）。
- 新增 `test_planning_stage_noop`：planning 后 stage_progress['planning']=='skipped_phase5' 且 explore_route 表零行。
- `test_no_llm_imports` 收窄：仅扫描 `walker.py/chunker.py/redact.py/jobs.py` 四文件无 `complete_text|default_backend` 字面量（零 LLM 阶段契约；llm_gateway 是唯一合法引用方）。
- 既有 resume/cancel/idempotent 用例改期望：S4-S6 done 后 retry 不重烧 LLM（fake 计数不增，is_summarized/content 非空/done 标记三重断点生效）。

**test_ingest_db.py（PG16 opt-in，镜像 test_retrieval_db.py 模式：`P4_DB_TESTS=1` 门控、`postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test`、PROBE_USER=`__p4_db_test__`、teardown CASCADE）：** JSONB mechanisms 列写读往返；PG 分支 `_alias_exact_match` 的 domain guard SQL（异 project:* 行被排除、preset/NULL 行可命中）；L0 qa_step/material/session UUID 链路；concept_edge origin 双值落库。sqlite 分支同形状（mem_db）作默认非门控用例。

**test_golden_clusters.py（hermetic，零 LLM）：** 加载 `Path(__file__).parents[3] / "golden_concept_clusters.json"`（缺文件 → `pytest.skip`，诚实降级）；对 108 对逐对跑判定：alias 精确（概念互为对方 canonical/aliases）→ merge；否则 `_text_similarity` ≥0.85 → merge（MockLLMJudge 同款阈值）；domain guard 用例抽 10 对人工构造异 project 节点场景验证不误并。统计 `false_merge_rate = should_merge=false 且判 merge 的比例`、`merge_recall = should_merge=true 且判 merge 的比例`；断言 `< 0.05` / `> 0.85`（文件内 evaluation_targets 即既有基线）。

**Test:**
```bash
cd backend
python -m pytest tests/ -q                          # 全量绿（MH-4/5/7 一次验收）
python -m pytest tests/test_golden_clusters.py -q   # MH-6
```

**Commit:** `feat(phase4): runner 接线 S4-S6 + 预算/兜底/采样/隔离/golden 收口测试`

---

## Verification（全量验收，按序执行）

```bash
# ── 1. hermetic 全量（零网络零 LLM 零成本；P3 交付基线 128 passed + 6 skipped 不得倒退）──
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated/backend
python -m pytest tests/ -q

# ── 2. Must Have 逐条（已在各 Task Test 覆盖，此处整门复跑）──
python -m pytest tests/test_ingest_summarizer.py tests/test_ingest_synthesizer.py \
    tests/test_ingest_extractor.py tests/test_ingest_llm_gateway.py -q
python -m pytest tests/test_ingest_runner.py::test_budget_cap_deterministic \
    tests/test_ingest_runner.py::test_full_ingest_all_fallback \
    tests/test_ingest_runner.py::test_full_ingest_with_mock_llm -q
python -m pytest tests/test_golden_clusters.py -q

# ── 3. 零 LLM 阶段契约（收窄后的静态门）──
grep -rn "complete_text\|default_backend" app/ingest/walker.py app/ingest/chunker.py \
    app/ingest/redact.py app/ingest/jobs.py | wc -l        # 必须 0
grep -rln "default_backend" app/ingest/ | sort             # 仅 llm_gateway.py 一个文件

# ── 4. 概念包契约 ──
grep -c "domain_tag" app/concept/normalization.py          # ≥ 5（guard 在位）
python -m pytest tests/test_normalization.py tests/test_concept_service.py -q   # QA 路径不倒退

# ── 5. PG16 opt-in（docker growth-agent-db-1 在跑时）──
P4_DB_TESTS=1 python -m pytest tests/test_ingest_db.py -q

# ── 6. 真栈 E2E（可选，LLM_API_KEY 可用时；P3 期间 key 轮换中，缺席不阻塞验收）──
# bash dev_test_stack.sh → :8100 导入 mini_repo.zip（LLM_BACKEND 配好真端点）
# 轮询 done 后：
#   psql: SELECT summary IS NOT NULL, is_summarized FROM project_file ...      → 全 t / 全 t
#   psql: SELECT left(content, 80) FROM learning_material WHERE material_id=... → 五节报告
#   psql: SELECT origin, count(*) FROM concept_edge WHERE session_id=<项目session> GROUP BY 1
#         → domain_graph / co_occurrence 两行
#   psql: SELECT DISTINCT domain_tag FROM concept_node WHERE domain_tag LIKE 'project:%'
#   curl :8100/learning/projects/<pid>/status → stats.llm_calls_used ≤ INGEST_MAX_LLM_CALLS
#   curl :8100/concept/graph?session_id=<项目session> → 第三 tab 数据源非空（前端可视化归 P6 验收）
```

**范围注记（诚实边界）：** 路线图成功标准 5「golden_concept_clusters 108 对复测不低于既有基线」由 MH-6 以 hermetic 判定流水线落地（基线 = golden 文件内声明的 false_merge_rate<5% / merge_recall>85%）；涉及真实 LLM 网关的端到端摘要质量评测依赖 LLM_API_KEY（P3 期间轮换中），恢复后按验证第 6 条复跑，缺席不阻塞本阶段验收（全兜底链已保证产物非空）。

## Risks & Rollback

| # | 风险 | 缓解 | 回滚 |
|---|---|---|---|
| 1 | LLM 端点不可用/限流（P3 实测 key 轮换中） | 全兜底链是**测试路径**而非异常路径：炸弹测试（MH-5）即全兜底验收；complete_text 自带 429/5xx 退避，应用层 retry-once + 超帽走兜底，单点失败绝不置 failed | 无需回滚——降级即合法终态 |
| 2 | 既有 runner 测试断言 `skipped_phase4` 倒退（P2 交付的 10 例会红） | Task 5 显式改造既有断言并保持用例不删；全量回归是最后一道门 | 断言回滚 = git revert 单 commit |
| 3 | normalizer 域 guard 波及既有 QA 归一化 | additive 默认参数（不传=旧行为）；test_normalization 既有用例零改动全绿 + golden 108 对复测（MH-6）双门 | guard 参数化隔离，revert normalization.py 单文件 diff 即回旧行为 |
| 4 | 预算记账口径争议（transport 重试叠加扣账） | 口径显式锁定 = complete_text 次数（保守、可测、测试断言 ≤ 帽）；文档写在 call_llm docstring | 常量/参数可调，无数据迁移 |
| 5 | jieba/generate_candidates 卡事件循环（PITFALLS R2/R4） | to_thread 包裹（与 chunker 同约定）；jieba 预热归既有 main.py lifespan（不属本阶段改动面） | — |
| 6 | 跨项目同名概念 preset/QA 节点合并语义 | 设计决策明示：仅 `project:*` 域之间互斥；preset/'imported'/NULL 域可合并（全局知识复用，增强图连通）——测试用例锁定该语义 | 谓词一处（_alias_exact_match + _filter_recall），改一行即收紧 |
| 7 | golden 文件位于仓库根（git 工作区差异/CI 浅克隆缺文件） | 缺文件 → pytest.skip 诚实降级；路径 parents[3] 从测试文件锚定 | — |
| 8 | 概念图第三 tab「真实内容」前端验收落空 | 本阶段交付数据层真实性（origin/domain_tag/session_id 正确落库，`GET /concept/graph?session_id=<项目session>` 可查、origin_filter 已含 domain_graph 零改）；前端可视化验收归 P6（CLO-02），已在范围注记声明 | — |
| 9 | 批摘要部分失败导致整批兜底（8 文件连坐） | 批内逐条回填、缺失条目逐文件兜底，批间互不连坐；测试用例覆盖部分缺失 | BATCH_FILES_PER_CALL 可调小 |

**总体回滚**：P4 全部为新文件 + runner/normalization/config 三处小 diff；`git revert` 各 Task commit 即整体摘除，runner 回到 P2 桩态（stage_progress 重新标 skipped_phase4）、normalization 回全局匹配；无 schema 变更、无数据迁移反噬（概念/边行随 project CASCADE 可清）。
