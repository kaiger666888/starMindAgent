---
phase: 5
name: 探索路线（由浅入深引导）
goal: 导入完成后自动生成基于认知心理学分层的 4 层探索路线（LEARNING-SCIENCE R1–R5），点击层引导问题即对上一层根 qa_step 发起 drilldown（复用 fork_child/SSE），路线面板展示每层状态（未开始/进行中/已通过）与整体进度——路线是现有探索树的导轨而非围栏
requirements: [RTE-01, RTE-02, RTE-03]
parallel:
  after: 4            # 路线规划需要 P4 的概念与报告；本计划编写于 P4 执行期，执行必须在 P4 合并后开始
  with: none          # P5 独占波；P6（checkpoint/卡片/MCP）等本阶段收口
wave: 4
depends_on: [phase-4]
autonomous: true
files_modified:
  - growth-agent-integrated/backend/migrations/011_route_payload.sql        # 新增
  - growth-agent-integrated/backend/app/models/tables.py                    # 仅追加 2 个 mapped_column（ExploreRoute.planner / ExploreRouteLevel.payload）
  - growth-agent-integrated/backend/app/ingest/route_planner.py             # 新增
  - growth-agent-integrated/backend/app/ingest/runner.py                    # 仅 planning 阶段分支 + _stage_planning 方法（P4 拥有其余分支）
  - growth-agent-integrated/backend/app/learning/route_service.py           # 新增
  - growth-agent-integrated/backend/app/api/routes_learning.py              # 只追加 route 端点段
  - growth-agent-integrated/backend/tests/test_route_planner.py             # 新增
  - growth-agent-integrated/backend/tests/test_route_api.py                 # 新增
  - growth-agent-integrated/backend/tests/test_route_plan_stage.py          # 新增
  - growth-agent-integrated/backend/tests/test_route_pg.py                  # 新增（opt-in P5_DB_TESTS）
  - growth-agent-integrated/frontend/src/api/client.js                      # 追加 2 个包装函数
  - growth-agent-integrated/frontend/src/components/ProjectRoutePanel.jsx   # 新增
  - growth-agent-integrated/frontend/src/components/TreeView.jsx            # 只追加：面板挂载 + 路线事件监听
user_setup:
  - service: llm-gateway (higress / OpenAI 兼容端点)
    why: "route 规划 LLM 调用与真栈 E2E 需要；未配置/失败时静态模板兜底，路线仍可生成，不阻塞单测（单测全 hermetic）"
    env_vars:
      - name: LLM_API_KEY
        source: ".env.local（STATE.md 挂起的人工 rotate 动作完成后写入；网关控制台生成）"
---

# Phase 5 Plan: 探索路线（由浅入深引导）

> 路径约定：`backend/` = `growth-agent-integrated/backend/`，`frontend/` = `growth-agent-integrated/frontend/`。中文说明，代码标识符一律英文。
> 权威规格：`.planning/research/LEARNING-SCIENCE.md` §Route Design Specification **R1–R10**（数字为硬规范）；`.planning/research/ARCHITECTURE.md` §Exploration Route Design（数据模型 + start=drilldown 语义）。
> 本阶段无 CONTEXT.md（未跑 discuss-phase），编排者口头裁定以【ORCH-n】标记并在正文引用。

## ⚠ 并行协调：Phase 4 正在执行（最高优先约束）

- **本计划编写时 P4（LLM 分层提炼）正在并行执行**，正在创建 `app/ingest/summarizer.py / synthesizer.py / extractor.py` 并接管 runner 的 S4/S5/S6 分支。P5 执行者**绝对不许**创建/修改这三个文件，也不许动 P4 的 runner 分支。
- **执行门**：Task 1 开工前必须确认 P4 已合并（见前置断言 #1）。P4 未合并 → halt 并报告，不要提前开工。
- **冲突面预判**：`runner.py` 的 stage dispatch（本计划只追加 planning 分支，见 Task 3 合并协议）；`tables.py` 预期无冲突（P4 只加 summarizer 侧逻辑）。
- P2 的静态零 LLM 门（`grep -rn "complete_text|default_backend" app/ingest/` == 0）已被 P4 的 S4–S7 有意取代（这些阶段设计上就是 LLM 阶段）；P5 的 plan 阶段同理含 LLM 调用。**不要去"修复" P2 的旧 grep 门或 P4 重做后的零 LLM 测试**——那是 P4 的领地。

## 前置断言（执行任何 Task 前先跑，不满足即停）

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent
# 1) P4 已合并：phase-4 目录存在且 SUMMARY 已入库（执行门，未满足 → halt）
ls .planning/phases/4-*/ 2>/dev/null && cat .planning/phases/4-*/*-SUMMARY.md 2>/dev/null | head -60
# 2) P4 的三个模块在盘（P4 产物名以其 SUMMARY 为准；名字有出入 → 以 SUMMARY 适配本计划，接口假设 A1–A5 逐条复核）
ls growth-agent-integrated/backend/app/ingest/
# 3) 路线表 ORM 与 010 DDL 在位（P1 产物）
cd growth-agent-integrated/backend && python -c "from app.models.tables import ExploreRoute, ExploreRouteLevel, ProjectModule; print('orm ok')"
grep -n "explore_route_level" migrations/010_code_project.sql
# 4) P4 交付的接口形状核对（A1–A4）：读 P4 SUMMARY 的 Tasks Delivered / provides 段，
#    重点确认 —— S5 是否落了 depth=0 的 L0 qa_step、mechanisms 元素形状（dict{name,...} 还是 str）、
#    code_project.session_id 在哪一阶段写入。有出入 → 以 P4 实际为准适配 route_planner 的输入读取，
#    只许改 P5 新文件内的读取代码，不许改 P4 产物。
```

## 现状锚点（已核对真实代码，执行前不必重读）

- **runner 阶段机** @ `backend/app/ingest/runner.py`：`_run` 循环 `jobs.STAGES = ("walking","chunking","embedding","summarizing","synthesizing","extracting","planning")`（jobs.py:17）；当前 dispatch `else: await self._stage_stub(project_id, stage)`（runner.py:92）覆盖 S4–S7，stub 标 `skipped_phase4`。`_stage_embedding`（:278）示范了「惰性导入 P3 契约 + no-op-safe + 自写 stage_progress」的模式——P5 的 planning 分支照此模式。`jobs.set_progress` 为绝对值覆盖写（jobs.py:84）；`sweep_orphans`/retry 语义不变，plan 阶段崩溃后 retry 会重入 planning（幂等门见 Task 2）。
- **010 DDL** @ `backend/migrations/010_code_project.sql:63-84`：`explore_route(route_id, project_id UNIQUE, plan_version, rationale, created_at)`；`explore_route_level(id, route_id, level_index, title, guiding_question TEXT NOT NULL, target_concept_ids JSONB, target_concept_names JSONB, root_qa_id, started_at, UNIQUE(route_id, level_index))`。**没有** per-level 问题列表/teaser/pretest 字段 → Task 1 加 011 迁移。
- **ORM** @ `backend/app/models/tables.py:338/353`：`ExploreRoute` / `ExploreRouteLevel` 已存在（P1 交付）；`_JSONB = JSONB().with_variant(JSON(), "sqlite")`（:21）。`ProjectModule.mechanisms` 注释为 `[{name, files, evidence}]`（:329），而 010 DDL 注释为字符串数组——**双形状都要容错**。
- **concept_node 没有 session_id 列**（tables.py:39-57）：项目概念靠 `concept_edge.session_id`（:63）关联——查项目概念必须走 edge join，不能按 node 查 session。
- **qa_step**：`depth` 列（:104，默认 1）；L0 根层范式 = `QAStep(session_id, question=项目名, answer=报告, status="waiting", depth=0, material_id=...)`（learning/service.py `import_markdown` :77-82）。`checked` 布尔由 007 迁移提供（PATCH /qa/{id}/checked 已有）。
- **fork_child** @ `backend/app/qastep/repository.py:217`：`fork_child(session_id, parent_qa_id, concept_id, question) -> CreatedQA(qa_id, question)`；子层继承 `material_id`、depth=parent+1、超 `settings.max_explore_depth`（=6，config.py:29）抛 `DepthLimitReached`；concept_id 非 UUID 时跳过 user_click 建边（不炸）。
- **drilldown 语义** @ `backend/app/api/routes_qa.py:194`（本文件**只读复用**）：`_pipeline_for(qa_id, session_id, question)`（:27，内含概念链注入 + harness 会话）→ `pipe.drill_down(parent_qa_id, concept_id, question)`（state_machine.py:409）→ 前端对子层 qa_id `subscribeStream`（SSE）；SSE 流式路由会按子层 material_id 现检索注入材料上下文（routes_qa.py:170-176），故 start 端点**无需**注入上下文。`mode="ask"` 问句直接作子层问题（不走概念名包装）。
- **routes_learning.py** @ `backend/app/api/routes_learning.py`：`router = APIRouter(prefix="/learning")` 已在 main.py 注册（P2 确认 main.py:67），P2 追加段在文件尾部（:87-266）——P5 继续向后追加，main.py 零改动。
- **前端**：`TreeView.jsx` 导入区含 ProjectImportPanel（:169-174，P2 内联组件，自带轮询；阶段标签表已含 `planning: '路线'` :209-217）；`qaStore` 的 `pushLayer`（store/qaStore.js:454）= 无树建根、否则挂 currentPath 末层之下；`setRoot/popToLayer/findNode/resetStack/setActiveSession` 均已导出；`client.js` 尾部为 P2 project 段（:334-377）。`App.jsx` 零改动（面板由 TreeView 列内挂载，ARCHITECTURE 前端策略）。
- **测试约定**：`pytest.ini`（asyncio_mode=auto, testpaths=tests）；`conftest.py` 的 `mem_db`（aiosqlite 文件库 + monkeypatch app.db 三全局 + create_all）；API 测试**直呼端点函数**不走 TestClient（test_ingest_api.py:3）；opt-in PG 模式照 `test_retrieval_db.py`（`P3_DB_TESTS` skipif + 直连 `postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test`，注意 127.0.0.1 而非 localhost）。
- `_parse_items_lenient` @ `backend/app/learning/service.py:234`（容错 JSON 数组解析）；`_llm_refine_concepts` 的重试模式（3 次、2s 退避、thinking-leak 空正文重试）是 plan 阶段 LLM 调用的照抄范本（service.py:210-231）。

## 接口假设（P4 契约 —— 编写于 P4 执行期，执行时以前置断言 #4 核实为准）

| # | 假设 | 不成立时的适配 |
|---|------|----------------|
| A1 | S5 后 `learning_material.content` 非空（报告 md，含 `##` 标题），`code_project.session_id` 已写 | 模板兜底本就空输入安全；session_id 缺失 → 概念清单为空，target_concept_names 只用模块/机制名 |
| A2 | S5 后存在 L0 根 qa_step：`material_id = code_project.material_id AND depth = 0`（复用 import_markdown 范式） | start 端点查不到 → 409 "report root not ready"，前端提示重试；不许改 P4 产物 |
| A3 | S4 后 `project_module` 行有 `summary` 与 `mechanisms`；mechanisms 元素为 `{name,...}` dict 或纯 str（两处注释矛盾） | `_mechanism_names()` 双形状归一（P5 文件内实现） |
| A4 | S6 后项目概念 = `concept_edge(session_id = code_project.session_id)` 触达的 `concept_node` 行（origin='domain_graph'/'co_occurrence'） | 无边则概念清单为空 → 路线 target_concepts 只落名字 |
| A5 | P4 不改 fork_child / drilldown / SSE / checked 契约（ARCHITECTURE「明确不动 qastep/routes_qa」） | 若 P4 SUMMARY 显示契约变化 → 以实际签名适配 `_drilldown_via_qa`，只改 P5 文件 |

## 数据模型与规格裁定（先读再动手）

### migration 011（Task 1，全幂等）

```sql
-- 011_route_payload.sql：路线层 R1–R5 扩展载荷（JSONB 优先，编排者裁定 ORCH-1）
ALTER TABLE explore_route_level ADD COLUMN IF NOT EXISTS payload JSONB NOT NULL DEFAULT '{}';
ALTER TABLE explore_route      ADD COLUMN IF NOT EXISTS planner TEXT NOT NULL DEFAULT 'llm';
```

**为什么是 JSONB payload 而非逐列 ALTER**：R1–R5 每层需要「问题列表（3–5 条，各带 q_type/role）+ curiosity-gap teaser + pretest 题 + 每题已启动 qa_id 映射 + 答案长度帽」约 6 类字段；逐列加会得到 6+ 个稀疏列且 P6 的 checkpoint 字段（checkpoint_qids、remediation）还要再加轮迁移。JSONB 一列吃下全部演化，010 的刚性列（guiding_question/root_qa_id/started_at）保留不动，ARCHITECTURE 的 GET 契约不破坏。`planner` 单列是为了可验证地区分 LLM 路线与模板兜底（MH-2 的判据）。sqlite 侧由 ORM create_all 直接建列，无迁移依赖。

### payload 形状（写入方 Task 2/Task 4，读取方 Task 4/5）

```json
{
  "questions": [
    {"index": 0, "text": "各模块如何拼装成完整系统？依赖方向与数据流是怎样的？", "q_type": "how",  "role": "primary"},
    {"index": 1, "text": "…", "q_type": "where", "role": "fork"}
  ],
  "teaser_question":  {"text": "你已知道{A}负责{职责}；但它是如何与{B}协作的？", "anchored_on": ["A", "B"]},
  "pretest_question": {"text": "在开始前先猜猜：…", "q_type": "what"},
  "answer_len_cap": 500,
  "started_qa": {"0": "<qa_uuid>", "2": "<qa_uuid>"}
}
```

- `guiding_question`（刚性列）恒等于 `questions[index=0].text`，写入时同步（读取方兼容旧契约）。
- `answer_len_cap`：L1/L2=500、L3/L4=800（R3）。P5 只**记录**（数据模型兼容），答案长度约束属答案生成链路（P4/既有 pipeline），P5 不改任何写路径。
- `started_qa`：**显式 qa_id 映射**（ORCH-2）——首次 start 时写入，不靠 question text 反查。
- P6 兼容：checkpoint_qids / remediation fork 直接进 payload，**零迁移**（RTE-04/05 不在本阶段实现，仅保兼容）。

### 状态派生（ORCH-3，纯函数，P6 可换规则不动 schema）

- 枚举：`"pending" | "active" | "passed"`（API 值；前端徽标 未开始/进行中/已通过）。
- P5 临时规则（`derive_level_status`，Task 4）：`root_qa_id 与 started_qa 全空 → pending`；否则若 `root qa_step.checked == true` **或** 目标概念中 ≥ 半数 `understood=true`（ARCHITECTURE §Exploration Route Design 的派生式，零新写路径）→ `passed`；其余 → `active`。
- P6 换规则：把 passed 条件换成 checkpoint 3 题 ≥2 对（R6）——只改这一个纯函数，枚举与表结构不变。

### R1–R5 落点表（生成器必须满足，validator 钳制兜底）

| 规格 | 落点 |
|------|------|
| R1 恰好 4 级（L1 全景鸟瞰→L2 架构地图→L3 关键机制→L4 细节精通）；L1–L4 占探索树 depth 1–4，剩 2 层自由下钻 | L0 根 depth=0（A2）→ L1 start=对 L0 drilldown（depth 1）→ … L4 depth 4 ≤ max_explore_depth=6 ✓ |
| R1/R3 每级 3–5 题（1 主线 + 2–4 支线）；每级新概念 ≤4（硬上限 5） | prompt 内嵌 + `validate_route_plan` 钳制（>5 裁、<3 补、概念 >4 裁） |
| R2/R4 每级问题类型矩阵 | L1∈{what,where,why}；L2∈{what,where,how,why}；L3∈{how,why,what-if}；L4∈{tradeoff,why,what-if,learner}；越界 → 级默认类型 |
| R5.2 层内 dependency-first（先主流程 entry→core 后周边） | prompt 规则 + validator 保序检查（不重排只验收，LLM 排序输入含模块摘要） |
| R5.3 级尾 curiosity gap | 每级 `payload.teaser_question`（模板：`你已知道{A}负责{职责}；但它是如何与{B}协作的？`，锚定上级概念） |
| R5.4 级首 pretest | 每级 `payload.pretest_question`（UI 明示「猜错就是任务的一部分」） |
| R5.1 advance organizer / R5.5 概念先于代码 / R5.6 slicing 视角 | 属答案生成行为（问答链路），P5 不改写路径——R2 的 L4「主线问题由学习者自拟」通过 start 端点 `question_text` 覆写实现（见 Task 4） |

LLM 预算：plan 阶段 **1 次** complete_text（ARCHITECTURE S7），重试 ≤2 次 + 2s 退避，失败即模板兜底（ORCH-6）。

---

## Must Haves（每条含精确验证命令）

pytest 一律在 `growth-agent-integrated/backend/` 下运行（`python -m pytest …`）。

| # | Must Have（可观测事实） | 验证命令 |
|---|---|---|
| MH-1 | **LLM 路线合规生成**：mock LLM 返回合法 JSON → plan 阶段产出恰好 4 层；每层 3–5 题（1 主线 + 支线）、q_type 在 R4 矩阵内、目标概念 ≤4 且 id 按 canonical_name/aliases 解析、每层有 teaser + pretest、answer_len_cap=500/500/800/800、`guiding_question == questions[0].text` | `python -m pytest tests/test_route_planner.py -q`（含 `test_llm_route_generated_respects_caps`） |
| MH-2 | **LLM 挂 → 路线仍生成**：mock `default_backend.complete_text` 抛异常 → 静态模板路线照常 4 层（L1 源报告章节 / L2 源模块清单 / L3 源 mechanisms / L4 源最弱覆盖文件 + learner 主线），R1–R5 帽同样满足，`explore_route.planner == 'template'` | `python -m pytest tests/test_route_planner.py::test_llm_down_template_fallback -q`；真栈 E2E-2（脏 key 全兜底导入 → GET route `planner=='template'`） |
| MH-3 | **plan 阶段幂等**：plan_route 跑两遍 → explore_route 仍 1 行、explore_route_level 仍 4 行、问题文本不变；runner 重组件后 retry 不重复 | `python -m pytest tests/test_route_plan_stage.py::test_plan_route_idempotent tests/test_route_plan_stage.py::test_plan_stage_full_run -q` |
| MH-4 | **plan 失败不炸导入**：plan_route 抛异常 → 导入仍 done，`stage_progress["planning"]` 以 `failed:` 开头（最后一阶段的降级语义） | `python -m pytest tests/test_route_plan_stage.py::test_plan_failure_does_not_fail_import -q` |
| MH-5 | **start=drilldown 打通**：POST start L1 对 L0 根（depth=0）fork；L2+ 对上一层 root_qa_id fork（上一层未开始 → 409）；per-question qa_id 写入 `payload.started_qa`、主线程回填 root_qa_id/started_at；同题重复 start 幂等返回同一 qa_id；超深度 422 | `python -m pytest tests/test_route_api.py -q`（直呼端点函数，mem_db） |
| MH-6 | **状态派生 + 路由契约**：GET route 返回 404（未规划）/200（levels+questions+per-question checked+progress）；`derive_level_status` 纯函数产出 pending/active/passed（ARCHITECTURE 派生式，零新写路径），P6 换规则只动这一个函数 | `python -m pytest tests/test_route_api.py::test_get_route_contract tests/test_route_api.py::test_derive_level_status -q` |
| MH-7 | **前端路线面板**：TreeView 探索列挂 ProjectRoutePanel（层级卡 + 状态徽标 + 概念 chip + teaser/pretest 展示 + 整体进度）；点问题 → startRouteLevel → `starmind:routeLevelStart` 事件 → pushLayer + subscribe（SSE 树内生长）；L4 主线可自拟问题输入 | `cd frontend && npm run build` 无错；`grep -c "getProjectRoute\|startRouteLevel" frontend/src/api/client.js` ≥ 2；`grep -c "starmind:routeLevelStart" frontend/src/components/TreeView.jsx frontend/src/components/ProjectRoutePanel.jsx` 合计 ≥ 2；真栈 E2E-1 手动三态 |
| MH-8 | **011 迁移幂等 + 双方言**：PG16 连跑两次不报错；sqlite create_all 含新列且 payload 往返无损 | `P5_DB_TESTS=1 python -m pytest tests/test_route_pg.py -q`；`cd growth-agent-integrated && bash dev_test_stack.sh` 日志含「011_route_payload」且无「迁移失败」 |

## File Ownership Contract

**本阶段（P5）独占（可创建/修改）：**

| 路径 | 动作 |
|---|---|
| `backend/app/ingest/route_planner.py` | 全新文件，P5 完全拥有（LLM 规划 + validator + 模板兜底 + 落库） |
| `backend/app/ingest/runner.py` | **仅两处**：dispatch 链加 `elif stage == "planning"` 分支 + 新增 `_stage_planning` 方法。P4 拥有其余全部分支——冲突时按 Task 3 合并协议最小合并 |
| `backend/app/learning/route_service.py` | 全新文件（读侧：GET 组装 + start 编排 + `derive_level_status` 纯函数 + `_drilldown_via_qa` seam） |
| `backend/app/api/routes_learning.py` | **只追加** route 端点段（文件尾），不动 import/upload/materials 与 P2 project 段 |
| `backend/app/models/tables.py` | **仅追加** 2 个 mapped_column：`ExploreRoute.planner`、`ExploreRouteLevel.payload`（P1 拥有此文件；P4 预期不触它，若 P4 SUMMARY 显示也改了 tables.py → 只做行级合并，不删对方行） |
| `backend/migrations/011_route_payload.sql` | 新增 |
| `backend/tests/test_route_*.py` | 新增 4 个文件；不改既有测试文件（含 P4 重做后的 test_ingest_runner.py） |
| `frontend/src/api/client.js` | 追加 `getProjectRoute` / `startRouteLevel` 两个函数 |
| `frontend/src/components/ProjectRoutePanel.jsx` | 新增 |
| `frontend/src/components/TreeView.jsx` | **只追加**：import 面板、渲染面板（projectImport 存在时）、`starmind:routeLevelStart` 监听 useEffect。不改 P2 的 onImportProjectZip/ProjectImportPanel 内部逻辑 |

**禁止修改（他人所有 —— 违反即返工）：**

| 路径 | 归属 | 原因 |
|---|---|---|
| `backend/app/ingest/summarizer.py` `synthesizer.py` `extractor.py` | **P4（正在并行创建）** | 碰即冲突 |
| `backend/app/ingest/runner.py` 中 summarizing/synthesizing/extracting 分支 | P4 | 同上 |
| `backend/app/api/routes_qa.py` | 既有/只读 | 只许 import `_pipeline_for` 复用，零编辑（复用 drilldown 全套语义的最低风险路径） |
| `backend/app/qastep/**` `app/concept/**` `app/inference/**` `app/harness/**` | 既有 | ARCHITECTURE「明确不动」清单 |
| `backend/app/learning/service.py` `retrieval.py` `embedder.py` | P3/P4 | 检索与提炼领地；只读 import `_parse_items_lenient` |
| `backend/migrations/001-010` | P1 | 011 之外不加迁移 |
| `backend/tests/test_ingest_runner.py` 等既有测试文件 | P2/P4 | P4 合并后以其现状为准，P5 不碰 |
| `frontend/src/App.jsx` `ConceptGraph.jsx` `ReadingPane.jsx` | 既有 | ARCHITECTURE 前端零改动承诺 |
| `mcp-server/server.py` | P6 | MCP 收口在后 |

**P5 欠 P6 的接口承诺：** payload JSONB 可扩展（checkpoint_qids/remediation 零迁移可加）；`derive_level_status` 单点换规则；status 枚举 `pending/active/passed` 不含 P5 临时语义字样；`planner` 列区分路线来源。

## Tasks

约定：所有相对路径基于 `growth-agent-integrated/`；pytest 在 `backend/` 目录运行；每 Task 一个 commit，消息格式 `feat(phase5): ...`（或 `test(phase5): ...`）。

---

### Task 1: migration 011 + ORM 增列（数据地基）

**Requirements:** RTE-01（数据模型前置）【ORCH-1】

**Files:**
- 新增 `backend/migrations/011_route_payload.sql`
- 修改 `backend/app/models/tables.py`（仅 2 个 mapped_column）
- 新增 `backend/tests/test_route_planner.py`（先只放 ORM 往返一例，Task 2 扩充）

**Action:**
1. 按「数据模型与规格裁定」节的 SQL 原文创建 `011_route_payload.sql`：文件头注释写明幂等语义与「全迁移由 dev_test_stack.sh 无条件重放」的约定（对齐 010 风格）。全文件只用 `ADD COLUMN IF NOT EXISTS`，禁止任何数据改写语句。
2. `tables.py`：`ExploreRouteLevel` 追加 `payload: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)`（紧随 `started_at` 之后，注释注明「R1–R5 扩展载荷，形状见 .planning/phases/5-exploration-route/PLAN.md」）；`ExploreRoute` 追加 `planner: Mapped[str] = mapped_column(Text, nullable=False, default="llm")`。**不许**动既有列/约束。
3. sqlite 兼容确认：`_JSONB` 变体已处理（tables.py:21），无需额外 variant。
4. 新建 `test_route_planner.py`，先写 `test_orm_payload_roundtrip`：mem_db 内 insert ExploreRoute(planner='template') + ExploreRouteLevel(payload=完整形状 dict) → 重读断言 dict 相等（证明 JSONB→JSON 变体往返无损）。

**Verify:** `python -m pytest tests/test_route_planner.py -q` 全绿；`grep -c "ADD COLUMN IF NOT EXISTS" migrations/011_route_payload.sql` == 2。

**Done:** ORM 与 011 DDL 形状一致；sqlite 往返测试绿；010 未被改动。

---

### Task 2: route_planner.py —— LLM 规划 + validator 钳制 + 静态模板兜底

**Requirements:** RTE-01【ORCH-1, ORCH-6】；LEARNING-SCIENCE R1–R5

**Files:**
- 新增 `backend/app/ingest/route_planner.py`
- 扩充 `backend/tests/test_route_planner.py`

**Action:**
1. **常量**：`LEVEL_SPECS = {1: ("全景鸟瞰", {"what","where","why"}, 500), 2: ("架构地图", {"what","where","how","why"}, 500), 3: ("关键机制", {"how","why","what-if"}, 800), 4: ("细节精通", {"tradeoff","why","what-if","learner"}, 800)}`（级名/类型矩阵/答案帽，R2/R3/R4）；`MIN_Q, MAX_Q, MAX_CONCEPTS = 3, 5, 4`。
2. **纯函数 `_mechanism_names(mechanisms) -> list[str]`**：元素为 dict 取 `m.get("name")`、为 str 直用（A3 双形状容错），去空去重保序。
3. **纯函数 `validate_route_plan(raw: list[dict], concepts: list[dict]) -> list[dict]`**（钳制而非拒收）：
   - 重排 level_index 为 1..4：恰 4 层直用；3 层 → 缺层从模板池补；>4 层 → 超出层的问题并入 L4 后丢弃。
   - 每层问题：dict 形状归一（纯字符串 → `{"text": s, "q_type": 级默认, "role": i==0?"primary":"fork"}`）；index 0 强制 primary；>MAX_Q 裁到 5（保 primary）；<MIN_Q 从该级类型模板池补足到 3；q_type 不在级集合 → 置级默认。
   - 概念：按 canonical_name/aliases 大小写不敏感匹配 `concepts`（`[{concept_id, canonical_name, aliases}]`）→ `target_concept_ids`（UUID 串）+ `target_concept_names`（匹配名优先、未匹配 LLM 名照收）；>MAX_CONCEPTS 裁到 4。
   - 补齐每层 `teaser_question`（LLM 未给 → 模板 `你已知道{上级首概念名}负责{上级标题}；但它是如何与{本级首概念名}协作的？`）与 `pretest_question`（固定池：L1「在开始前先猜猜：这个系统最核心的模块是哪一个？」等 4 条）。
   - 输出 4 层结构：`{"level_index", "title", "guiding_question"(=questions[0].text), "questions", "target_concept_ids", "target_concept_names", "teaser_question", "pretest_question", "answer_len_cap"}`。
4. **纯函数 `build_template_route(report_md: str, modules: list[dict], files: list[dict], concepts: list[dict]) -> list[dict]`**（LLM 全灭时的静态路线，空输入也必须产出非空问题）：
   - L1 全景鸟瞰：primary「这个系统解决什么问题？技术栈与架构风格是什么？」；支线取 report_md 的 `##`/`#` 标题前 2 个生成「报告「{h}」一节讲了什么？」+「系统由哪些模块组成？边界在哪？」。
   - L2 架构地图：primary「各模块如何拼装成完整系统？依赖方向与数据流是怎样的？」；支线每模块 1 条「{module_path} 模块的职责是什么？它与哪些模块有依赖？」（file_count 降序取 3，模块空则用「核心模块」占位句）。
   - L3 关键机制：primary「一次典型请求/调用从入口到落点经过哪些模块与环节？」；支线取 `_mechanism_names` 跨模块去重前 3：「{mech} 机制是如何实现的？为什么需要它？」。
   - L4 细节精通：primary 固定 `{"text": "这个工程里你最想深挖的设计取舍是什么？（输入你自己的问题）", "q_type": "learner", "role": "primary"}`；支线取最弱覆盖文件（`is_summarized==False` 或 `summary` 空者优先，size_bytes 降序前 2）：「如果把 {rel_path} 的职责挪到别处会怎样？这个设计的代价是什么？」；无文件则用 what-if 固定句。
   - teaser/pretest/answer_len_cap 由 validate 的补齐逻辑统一填（template 输出直接过一遍 validate 的补齐分支，保证 R1–R5 帽单点实现）。
5. **编排 `async def plan_route(project_id: str, cancel_check=lambda: False) -> str`**（返回 `"llm" | "template" | "cancelled"`；**不写 stage_progress**——那是 runner 的领地，对齐 `_stage_embedding` 模式）：
   - 幂等门【ORCH-4】：`SELECT ExploreRoute WHERE project_id` 已存在 → 直接 return `"llm"`（调用方无法区分来源也无妨——重跑不许产生第二份）。
   - 取数（一次 session）：project 行（material_id/session_id/name）、material.content、project_module 全行、project_file 全行（rel_path/is_summarized/size_bytes/chunk_count）、项目概念 = edge join：`SELECT DISTINCT n.concept_id, n.canonical_name, n.aliases FROM concept_node n JOIN concept_edge e ON e.source_id=n.concept_id OR e.target_id=n.concept_id WHERE e.session_id=:sid LIMIT 30`（A4；session_id 为空 → 空清单）。
   - `cancel_check()` 为真 → return `"cancelled"`（LLM 前后各查一次）。
   - LLM 尝试：**函数内惰性** `from app.inference.backend import default_backend`（ingest 包模块级不 import app.inference，对齐 P2/P4 约定）+ `from app.learning.service import _parse_items_lenient`。system prompt 内嵌 R1–R5 规则原文（4 级结构、每级 3–5 题 1 主线、类型矩阵、概念 ≤4、dependency-first 排序、teaser 模板、pretest 要求、只输出 JSON 数组）；user 段 = 报告标题结构（## 行 + 首行摘要，≤2000 字符）+ 模块清单（module_path + summary 前 160 字 + 机制名，≤20 模块）+ 概念名（≤30）+ 未摘要文件 top10 路径。`complete_text(system, user, timeout=240.0, max_tokens=8000)`，重试 ≤2 次、2s 退避、空正文重试（照抄 `_llm_refine_concepts` 范本 service.py:210-231）。解析 → `validate_route_plan(raw, concepts)`。
   - 任何异常/解析为空 → `build_template_route(...)` 兜底（ORCH-6）。
   - 落库（一个 session）：`ExploreRoute(project_id, plan_version=1, rationale=LLM 主线说明或固定模板文案, planner="llm"|"template")` + 4 行 `ExploreRouteLevel`（title 缺省 `f"L{n} {级名}"`；guiding_question=questions[0].text；payload=questions/teaser/pretest/answer_len_cap + `started_qa: {}`）。唯一约束兜底：并发双跑撞 `uq_route_project` 时捕获 IntegrityError → 视为已存在，return 不抛。
6. **测试**（mem_db；LLM 一律 monkeypatch `app.inference.backend.default_backend` 返回 fake backend 对象，绝不真调网关）：
   - `test_llm_route_generated_respects_caps`：seed 报告 md（3 个 ## 节）+ 2 个 project_module（mechanisms 双形状混放）+ 若干 project_file（部分 is_summarized=False）+ 3 个 concept_node/edge（domain_graph）→ mock 返回 4 层合法 JSON → 断言 MH-1 全项。
   - `test_llm_down_template_fallback`：mock complete_text 抛 `RuntimeError` → planner=='template'、4 层、帽满足、L3 支线含 mechanism 名、L4 primary q_type=='learner'、L1 问题引用报告标题。
   - `test_validate_route_plan_clamps`（纯函数）：5 题→裁 5、2 题→补 3、`"what"` 入 L3 → 置默认 how、概念 6 个→4 个、3 层输入→补成 4 层。
   - `test_plan_route_idempotent`：连跑两遍 → route 1 行、level 4 行、questions 文本不变。
   - `test_plan_route_cancelled`：cancel_check 恒真 → 返回 "cancelled" 且零落库。

**Verify:** `python -m pytest tests/test_route_planner.py -q` 全绿；`grep -n "^from app.inference\|^import app.inference" app/ingest/route_planner.py` == 0（惰性导入在函数体内）。

**Done:** MH-1/MH-2 的单测面全绿；route_planner 模块级零推理依赖；模板兜底对全空输入仍产出 4 层非空问题。

---

### Task 3: runner plan-stage 接线（P4 协调合并）

**Requirements:** RTE-01【ORCH-4, ORCH-5】

**Files:**
- 修改 `backend/app/ingest/runner.py`（仅 dispatch + `_stage_planning`）
- 新增 `backend/tests/test_route_plan_stage.py`

**Action:**
1. **合并协议（P4 已并行改过此文件，先读后改）**：执行时重读 `runner.py` 的 `_run` dispatch 链——P4 会把 summarizing/synthesizing/extracting 换成真实分支。**保留 P4 的全部分支原样**，只做两处追加：
   - dispatch 链加 `elif stage == "planning": await self._stage_planning(project_id)`（放在 P4 分支之后、`else: _stage_stub` 之前；若 P4 已删掉 else 桩则 planning 分支为链尾）。
   - 类内新增 `_stage_planning` 方法（下）。除这两处外**一个字符都不动**；发现 P4 分支与计划理解不符 → 以 P4 实际为准，不"修正"它。
2. `_stage_planning`：
   - 惰性 `from app.ingest.route_planner import plan_route`（runner 模块级不 import route_planner，保持「无路线功能时 runner 可独立导入」）。
   - `planner = await plan_route(project_id, cancel_check=lambda: self._is_cancelled(project_id))`；`planner == "cancelled"` → 直接 return（外层循环的阶段后取消检查会落 cancelled）。
   - 成功 → `await jobs.set_progress(project_id, planning=f"done({planner})")`。
   - 异常 → `log.warning` + `await jobs.set_progress(project_id, planning=f"failed: {type(e).__name__}: {e}")`，**不 re-raise**（MH-4：最后一阶段失败不炸导入；route GET 404 → 用户可 retry 重入 planning）。
3. 测试 `test_route_plan_stage.py`（mem_db；P4 合并后其 full-run 测试形态是范本——若 P4 提供了「绕过 LLM 跑全管线」的夹具/monkeypatch 约定就直接复用）：
   - `test_plan_stage_full_run`：seed project + monkeypatch route_planner 的 LLM fake → 经 runner 全链（或直接调 `runner._stage_planning(pid)`）→ route 4 行存在 + `stage_progress["planning"].startswith("done(")`。
   - `test_plan_failure_does_not_fail_import`：monkeypatch `app.ingest.runner` 命名空间内可达的 plan_route 入口抛 RuntimeError → `_stage_planning` 吞掉 → progress 以 `failed:` 开头、project 状态不被置 failed。
   - `test_plan_route_idempotent`（与 Task 2 同名不同层：这里经 runner 重入语义跑两遍 planning）→ 无重复行。

**Verify:** `python -m pytest tests/test_route_plan_stage.py tests/test_ingest_runner.py -q` 全绿（后者验证未破坏 P2/P4 既有行为）。

**Done:** planning 是状态机里被真实执行的阶段；P4 分支零改动；plan 失败可观测且不传染。

---

### Task 4: route_service.py + 路线端点（GET route / POST start）

**Requirements:** RTE-02, RTE-03【ORCH-2, ORCH-3】

**Files:**
- 新增 `backend/app/learning/route_service.py`
- 修改 `backend/app/api/routes_learning.py`（文件尾追加）
- 新增 `backend/tests/test_route_api.py`

**Action:**
1. **`route_service.py`**：
   - `async def _project_l0_qa_id(s, material_id) -> str | None`：`SELECT qa_id FROM qa_step WHERE material_id=:mid AND depth=0 ORDER BY created_at LIMIT 1`（A2 锚；**必须** depth=0 过滤——路线 fork 子层共享同一 material_id，不能学 `get_material` 的 limit-1 写法）。
   - `def derive_level_status(root_qa_id, started_qa, target_concept_ids, qa_checked: dict, concepts_understood: dict) -> str`：纯函数，按「状态派生」节规则实现（全空→pending；root checked 或 ≥半数概念 understood→passed；否则 active）。**P6 换 checkpoint 规则只改这里**。
   - `async def get_project_route(project_id: str) -> dict | None`：route 缺失 → None（端点转 404）；否则 levels 按 level_index 排序，批量查 `qa_step.checked`（所有 started qa id）与 `concept_node.understood`（所有 target ids）→ 每层输出 `{level_index, title, guiding_question, target_concept_names, target_concept_ids, status, root_qa_id, started_at, answer_len_cap, questions: [{index, text, q_type, role, qa_id, checked}]}`（qa_id 取 payload.started_qa，checked 同表批量）；顶层 `{route_id, planner, rationale, project_id, material_id, levels, progress: {levels_passed, levels_total: 4, questions_started, questions_checked, questions_total}}`。
   - `async def _drilldown_via_qa(parent_qa_id, session_id, question, concept_id) -> dict`（**测试 seam**）：真实实现 = `from app.api.routes_qa import _pipeline_for`（只读复用，概念链注入 + harness 会话全继承）→ `pipe = await _pipeline_for(parent_qa_id, session_id, question)` → `new_pipe = await pipe.drill_down(parent_qa_id=parent_qa_id, concept_id=concept_id, question=question)` → 返回 `{"qa_id": new_pipe.qa_id, "session_id": new_pipe.session_id, "question": new_pipe.question}`。`DepthLimitReached` 向上抛（端点转 422）。**不复刻** routes_qa 的 selection 缓存与 diff-hint（路线问句本身完整，mode 语义即 ask）。
   - `async def start_route_level(project_id, level_index, question_index=0, question_text=None) -> dict`：
     a. 404 链：project → route（"route not ready"）→ level → question_index 越界。
     b. 幂等【ORCH-2】：`str(question_index) in payload.started_qa` → 返回既有 qa_id + `already_started: True`（前端重复点击安全）。
     c. 父锚：L1 → L0 根（查不到 → 409 "report root not ready"）；L2+ → `prev_level.root_qa_id`（None → 409 "previous level not started"——依赖主线顺序启动，层内/树内自由下钻不受此限，导轨非围栏）。
     d. 问句：`question_text` 非空且目标题 role=="primary" 时用它（L4 学习者自拟，R2）；否则用 `question.text`。
     e. concept_id：`target_concept_ids[0]` 为 UUID 形状则用之，否则空串（fork_child 对非 UUID 跳过建边，不炸）。
     f. 父 session_id：从 parent qa_step 行读。
     g. 调 `_drilldown_via_qa` → 落链（一个 session）：q_index==0 → `level.root_qa_id = qa_id`；`started_at` 空则置 now；`level.payload = {**old, "started_qa": {**old_started, str(q_index): qa_id}}`（**整体重赋值**——expire_on_commit=False 下原位改 dict 不触发 UPDATE，jobs.py 同款纪律）。
     h. 返回 `{qa_id, session_id, parent_qa_id, question, level_index, question_index, already_started: False}`（前端照常 subscribeStream）。
2. **routes_learning.py 追加段**（带 `# ==== 探索路线（Phase 5）只追加段 ====（P5 文件所有权契约）====` 头注释）：
   - `class RouteLevelStartRequest(BaseModel): question_index: int = 0; question_text: str | None = None`
   - `GET /projects/{project_id}/route` → service None → `HTTPException(404, "route not ready")`。
   - `POST /projects/{project_id}/route/levels/{level_index}/start` → 换算 409/422（DepthLimitReached → `HTTPException(422, str(e))`）→ 200 返回 service 结果。
3. **测试 `test_route_api.py`**（mem_db + 直呼端点函数，照 test_ingest_api.py 约定；`_drilldown_via_qa` monkeypatch 为返回 `{"qa_id": "<uuid>", "session_id": ..., "question": ...}` 的 fake seam——真实 seam 链路由真栈 E2E 覆盖）：
   - `test_get_route_contract`：未规划 404；seed route+4 层（一层带 started_qa+checked qa_step、一层带半数 understood 概念）→ 200、status 分别为 pending/active/passed、questions[].checked 正确、progress 数字正确。
   - `test_start_l1_drills_from_l0_root`：seed L0 qa_step(depth=0) → start L1 → fake seam 收到的 parent_qa_id == L0 id；level.root_qa_id/started_at/payload.started_qa["0"] 落库。
   - `test_start_l2_requires_prev_started`：L1 未开始 → 409；seed prev.root_qa_id 后 → 200 且 parent 为 prev root。
   - `test_start_same_question_idempotent`：二次 start 同题 → 同 qa_id、already_started=True、qa_step 无新增（fake seam 计数）。
   - `test_start_fork_question_keeps_root`：question_index=2 → started_qa["2"] 写入、root_qa_id 不变。
   - `test_start_question_text_override_primary`：question_text 只在 primary 生效。
   - `test_derive_level_status`（纯函数三态 + 概念半数路径）。

**Verify:** `python -m pytest tests/test_route_api.py -q` 全绿；`grep -c "route" app/api/routes_learning.py` 增量仅来自追加段（`git diff` 检查无删除行）。

**Done:** MH-5/MH-6 单测面全绿；routes_learning.py 既有端点零改动；状态派生为可单换的纯函数。

---

### Task 5: 前端 ProjectRoutePanel + client.js + TreeView 挂载

**Requirements:** RTE-02, RTE-03【ORCH-3】

**Files:**
- 修改 `frontend/src/api/client.js`（追加 2 函数）
- 新增 `frontend/src/components/ProjectRoutePanel.jsx`（约 150 行）
- 修改 `frontend/src/components/TreeView.jsx`（只追加）

**Action:**
1. **client.js 追加**（照 P2 project 段 fetch 风格）：
   - `getProjectRoute(projectId)`：GET `/learning/projects/${projectId}/route`；**404 → return null**（路线未生成是合法进行中状态，面板显示「路线规划中…」，与既有「抛错」风格有意不同，注释注明）；其余 !ok 抛错。
   - `startRouteLevel(projectId, levelIndex, questionIndex = 0, questionText)`：POST `/learning/projects/${projectId}/route/levels/${levelIndex}/start`，JSON body `{question_index, question_text}`；!ok 抛错（409/422 的 detail 透传给调用方 alert）。
2. **ProjectRoutePanel.jsx**：props `{ projectId, name }`。
   - 挂载即 `getProjectRoute`；null → 渲染「路线规划中…」副标（不报错弹窗）；有值渲染。
   - 头部：「探索路线 · {name}」+ 整体进度（`{progress.levels_passed}/4 层 · {questions_checked}/{questions_total} 题已核对`，复用 TreeView layerProg 进度条视觉语言）。
   - 每层一张层级卡：`L{n} {title}` + 状态徽标（pending→灰「未开始」/active→蓝「进行中」/passed→绿「已通过」）；目标概念 chip（target_concept_names，≤4 个）；`teaser_question.text` 斜体「级尾预告」行 + `pretest_question.text`「级首自测（猜错就是任务的一部分）」行（**仅展示不可点**——不在 3–5 引导问题预算内）。
   - 问题列表：primary 加「主线」粗体标签，fork 常规；已启动且有 qa_id 的题显示 ✓（checked=true 时实心）。行点击 → `onStart(level_index, question_index, role)`。
   - L4 的 primary（q_type=="learner"）渲染单行输入框替代点击（占位「输入你自己的问题」），提交时带 questionText。
   - `onStart` 流程：busy 守卫（inflight 防双击）→ `api.startRouteLevel(...)` → 成功后 `window.dispatchEvent(new CustomEvent('starmind:routeLevelStart', { detail: res }))` → 重新 `getProjectRoute` 刷新徽标（该层翻「进行中」）。409/422 → alert detail。
3. **TreeView.jsx 只追加**：
   - import `ProjectRoutePanel`；在 `{projectImport && (<ProjectImportPanel …/>)}` 之后追加 `{projectImport && <ProjectRoutePanel projectId={projectImport.id} name={projectImport.name} />}`（面板自行处理 route 未就绪态；不改 ProjectImportPanel 任何内部逻辑）。
   - 新增一个 useEffect 监听 `starmind:routeLevelStart`（与 ConceptGraph 的 startFromConcept 事件同构，ARCHITECTURE 前端呈现节）：handler 解构 `{qa_id, session_id, parent_qa_id, question}` → `findNode(parent_qa_id)` 命中则 `popToLayer(parent_qa_id)` 后 `pushLayer({qa_id, question, answer:'', status:'generating', concepts:[], layer_summary:'', loading:true})`；未命中（刷新/别的树在栈上）→ `setActiveSession(session_id)` + `resetStack()` + 同款 pushLayer（独立根层，回答内容经 SSE 到位）→ 复用组件内已有 `subscribe(qa_id)`。

**Verify:** `cd frontend && npm run build` 无错；MH-7 的两条 grep 门达标。

**Done:** MH-7 达成；App.jsx/ReadingPane/ConceptGraph 零改动（`git diff --stat` 确认）。

---

### Task 6: 收口验证（全量回归 + opt-in PG + 真栈 E2E）

**Requirements:** 全部

**Files:** 无新产物（只跑验证 + 修 defects）；如 E2E 暴露修复，改动落回对应文件并在 SUMMARY 记偏差。

**Action:**
1. 后端全量：`cd backend && python -m pytest tests/ -q` —— 全绿（既有 128+ 通过、6+ skip 保持 skip；P4 合并后的新增测试照其现状全绿）。
2. 前端构建 + grep 门（MH-7 三条命令）。
3. opt-in PG16（`test_route_pg.py`，照 test_retrieval_db.py 模式：`P5_DB_TESTS` skipif 门 + 直连 `postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test`，数据挂 `__p5_db_test__` user 标记、teardown CASCADE 清除）：
   - 011 内容经 `text()` 连跑两次（幂等）→ `information_schema.columns` 查得 `explore_route_level.payload` 与 `explore_route.planner`；
   - 插入 route+level（payload 全形状）→ 读回 dict 相等（PG JSONB 往返）。
4. 真栈 E2E（`cd growth-agent-integrated && bash dev_test_stack.sh`，:8100/:5266）：
   - **E2E-1 主路径**：前端上传 mini_repo.zip（或本仓 zip，配 .env.local 真 key）→ ProjectImportPanel 走完七阶段（planning 显示「路线」）→ done 后 ProjectRoutePanel 出现 4 层卡 → 点 L1 主线问题 → 树内生长新层（SSE 流式）→ ReadingPane 勾选该层 checked → 路线面板 L1 徽标翻「已通过」；点 L2 → 409 前置（L1 主线未先启动时）与 200 两态各验一次。
   - **E2E-2 LLM 全灭**：`.env.local` 置脏 key 重启后端 → 导入 → done（P4 各级兜底 + planning 模板）→ `curl :8100/learning/projects/{id}/route` → `"planner":"template"`、4 层、每层 questions 非空（**这就是「LLM down → route 仍生成」的端到端证据**）。
   - 迁移重放门：dev_test_stack.sh 日志含 011 幂等应用、无「迁移失败」。

**Verify:** 上列 1–4 全部执行并记录结果（含 skip 数与 E2E 截图级描述）。

**Done:** 本计划 Verification 节全序列通过；测试栈停干净（:8100/:5266 无监听）。

---

## Verification（全量验收，按序执行）

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated

# 1) 单元/集成（hermetic，默认全跑）
cd backend && python -m pytest tests/ -q
#    预期：既有 + P4 + P5 全绿；P5 新增 ≥15 例（planner 5 / api 7 / plan_stage 3 / pg opt-in 另计）

# 2) P5 焦点面
python -m pytest tests/test_route_planner.py tests/test_route_api.py tests/test_route_plan_stage.py -q

# 3) LLM-down 路线仍生成（MH-2 单测面）
python -m pytest tests/test_route_planner.py::test_llm_down_template_fallback -q

# 4) 幂等（MH-3）
python -m pytest tests/test_route_plan_stage.py::test_plan_route_idempotent -q

# 5) 前端（MH-7）
cd ../frontend && npm run build
grep -c "getProjectRoute\|startRouteLevel" src/api/client.js        # ≥ 2
grep -c "starmind:routeLevelStart" src/components/TreeView.jsx src/components/ProjectRoutePanel.jsx  # 合计 ≥ 2
grep -c "ProjectRoutePanel" src/components/TreeView.jsx             # ≥ 2（import + 渲染）

# 6) opt-in PG16（MH-8；docker growth-agent-db-1 在跑时）
cd ../backend && P5_DB_TESTS=1 python -m pytest tests/test_route_pg.py -q

# 7) 迁移幂等重放（MH-8）
cd .. && bash dev_test_stack.sh   # 日志：011 应用 ×2 轮无错

# 8) 真栈 E2E-1 / E2E-2（Task 6 手动序列，记录进 SUMMARY）
```

## Risks & Rollback

| # | 风险 | 等级 | 缓解 / 回滚 |
|---|------|------|-------------|
| 1 | **P4 并行合并冲突（runner.py）**——本计划与 P4 同时改 stage dispatch | 高 | 执行门（P4 SUMMARY 未入库不开工）+ Task 3 合并协议（重读→只追加 planning 分支与 `_stage_planning`，P4 分支原样保留）+ 回归门（test_ingest_runner.py 全绿）。冲突不可解 → halt 报告编排者，不自行裁决 P4 语义 |
| 2 | **P4 接口漂移**（L0 qa_step 未落 / mechanisms 形状 / session_id 时机） | 中 | 前置断言 #4 逐条核对 SUMMARY；A3 双形状归一、A2 运行时 409 兜底；适配只落在 P5 文件 |
| 3 | LLM 概念名与 concept_node 对不上 → target ids 空 | 中 | `target_concept_names` 冗余列保证前端永不空白（ARCHITECTURE 设计注记）；start 时 id 空 → 纯问句 mode='ask' drilldown，功能不降级 |
| 4 | LLM 网关超时/脏 key | 中 | 重试 ≤2 → 模板兜底（ORCH-6）；`planner` 列留痕；E2E-2 作为常备验收 |
| 5 | payload JSONB 原位变更丢失（expire_on_commit=False 不追踪 dict 内部突变） | 中 | 一律整体重赋值 `level.payload = {**old, ...}`（Task 4 显式条款 + 幂等测试覆盖） |
| 6 | route GET 在 planning 中被前端轮询打 404 噪声 | 低 | 前端 404→null→「路线规划中…」文案；不重试风暴（面板挂载时查一次 + start 后刷新） |
| 7 | L4 learner 主线被直接当问题起树产生空问句 | 低 | start 端点 primary 才接受 question_text；L4 primary 未输入时前端禁用按钮 |
| **回滚** | 任何阶段发现路线功能致命缺陷 | — | `git revert` 对应 feat(phase5) 提交：runner 回桩（planning 重新落 skipped 标记）、端点消失、前端面板卸载；011 已加列为**加性无害**（旧行为不读它），无需 down migration。回滚后导入照常 done，仅路线不可用 |

## 源覆盖审计（Multi-Source Coverage Audit）

| 来源 | 项 | 状态 | 落点 |
|------|----|------|------|
| GOAL（ROADMAP Phase 5） | 导入后自动生成 R1–R5 四层路线（每层 3–5 问 / ≤4 概念 / checkpoint 数据模型位 / teaser / pretest / 类型分级 / dependency-first / 级尾级首） | COVERED | Task 2/3（MH-1）；checkpoint 仅**数据模型兼容**（payload JSONB），规则实现属 P6（RTE-04） |
| GOAL | LLM 失败退静态模板，explore_route 永远可生成；target_concept_names 冗余 | COVERED | Task 2（MH-2） |
| GOAL | ProjectRoutePanel 每层状态（checked/understood 派生，无新写路径）+ 整体进度 | COVERED | Task 4/5（MH-6/7） |
| GOAL | 点击问题 → 对上一层根 drilldown（fork_child/SSE 复用）、root_qa_id 回填、层内自由下钻不受路线约束 | COVERED | Task 4/5（MH-5）；自由下钻零改动即达成 |
| REQ | RTE-01 | COVERED | Task 2, 3 |
| REQ | RTE-02 | COVERED | Task 4, 5 |
| REQ | RTE-03 | COVERED | Task 4, 5 |
| REQ | RTE-04/RTE-05 | **EXCLUDED（P6）** | 仅保数据模型兼容（payload 扩展位 + derive 单点换规则），不实现 |
| RESEARCH（LEARNING-SCIENCE） | R1/R2/R3/R4/R5 各条 | COVERED | 「数据模型与规格裁定」落点表 → Task 2 prompt+validator、Task 4 start 语义（L4 learner 自拟）、Task 5 teaser/pretest 展示 |
| RESEARCH | R6 checkpoint / R7 卡片 / R8 画像 / R9 概念图 / R10 映射 | **EXCLUDED（P6）** | R10 中「路线数据结构」一项即本阶段的表（已建）；其余 P6 |
| RESEARCH（ARCHITECTURE §Exploration Route Design） | start=drilldown 伪码 / 完成度派生式 / GET 契约 / target_names 冗余 / ProjectRoutePanel 挂 TreeView 下方 + 事件总线 | COVERED | Task 4（按 A1–A5 适配伪码：`qa_service.drilldown` 实为 `_pipeline_for`+`pipe.drill_down`，routes_qa 只读 import）、Task 5 |
| CONTEXT（编排者裁定） | ORCH-1 JSONB payload 优先 | COVERED | Task 1 |
| CONTEXT | ORCH-2 显式 started qa id | COVERED | Task 4（payload.started_qa） |
| CONTEXT | ORCH-3 checked 临时通过信号 + enum 可换 | COVERED | Task 4 `derive_level_status` |
| CONTEXT | ORCH-4 幂等 | COVERED | Task 2 幂等门 + Task 3 测试 |
| CONTEXT | ORCH-5 P4 协调 | COVERED | 执行门 + Task 3 合并协议 + Risk 1 |
| CONTEXT | ORCH-6 LLM 失败模板兜底 | COVERED | Task 2（MH-2） |

**结论：无 MISSING 项。** 唯二 EXCLUDED 均为 ROADMAP 明文划给 Phase 6 的 RTE-04/05 及其 LEARNING-SCIENCE 下游（R6–R9），且本计划已建立其数据模型兼容位——不构成范围缩减。
