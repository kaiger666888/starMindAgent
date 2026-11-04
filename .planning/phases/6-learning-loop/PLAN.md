---
phase: 6
plan: 01
name: 学习闭环与 Agent 接入
type: execute
goal: 路线探索形成完整学习闭环——checkpoint 检索练习（3题≥2对 + remediation 不锁死 + fading 降档）、命题式记忆卡片进既有复习系统（12-17 张/路线，path#symbol 证据指针）、画像反映 route_mastery、概念图可视化路线进度（route-touched/mastered 节点态 + ≤30 节点护栏）——并通过 MCP 把工程导入与路线探索暴露给外部 agent
requirements: [RTE-04, RTE-05, CLO-01, CLO-02, MCP-01]
parallel:
  after: 5            # 依赖 P5 的路线数据模型（payload JSONB / derive_level_status 单点 / started_qa 映射）
  then: milestone-close   # 本里程碑（v1.0）最后阶段，完成后收口
wave: 5
depends_on: [phase-5]
autonomous: true
files_modified:
  - growth-agent-integrated/backend/migrations/012_route_cards.sql           # 新增（memory_card +3 列，R10 明文授权）
  - growth-agent-integrated/backend/app/models/tables.py                     # 仅追加 3 个 mapped_column（MemoryCard）
  - growth-agent-integrated/backend/app/learning/route_mastery.py            # 新增（checkpoint 评分/fading 纯函数 + 画像聚合）
  - growth-agent-integrated/backend/app/learning/route_cards.py              # 新增（路线卡片生成，零编辑 cards.py）
  - growth-agent-integrated/backend/app/learning/route_graph.py              # 新增（路线图视图 ≤30 护栏，只读复用 get_graph）
  - growth-agent-integrated/backend/app/learning/route_service.py            # 换 derive 规则 + start fading 钩子 + remediate 编排 + GET 增量
  - growth-agent-integrated/backend/app/api/routes_learning.py               # 尾部追加：remediate / cards / route graph 端点段
  - growth-agent-integrated/backend/app/api/routes_memory.py                 # 仅追加：profile 响应 + route_mastery 读侧合并（勾子避开 foreign 的 service.py）
  - growth-agent-integrated/backend/app/ingest/route_planner.py              # 仅 1 行：_llm_user_prompt 重复 append 去重
  - growth-agent-integrated/mcp-server/server.py                             # 尾部追加 4 个 tool（照既有 _request/_consume_sse 模式）
  - growth-agent-integrated/backend/tests/test_route_checkpoint.py           # 新增
  - growth-agent-integrated/backend/tests/test_route_cards.py                # 新增
  - growth-agent-integrated/backend/tests/test_route_mastery.py              # 新增
  - growth-agent-integrated/backend/tests/test_route_graph.py                # 新增
  - growth-agent-integrated/backend/tests/test_mcp_project_tools.py          # 新增（httpx MockTransport）
  - growth-agent-integrated/backend/tests/test_phase6_pg.py                  # 新增（opt-in P6_DB_TESTS）
  - growth-agent-integrated/backend/tests/test_route_api.py                  # 仅机械同步 derive 用例（P5 临时规则断言 → checkpoint 规则）
  - growth-agent-integrated/frontend/src/api/client.js                       # 追加 3 个包装函数
  - growth-agent-integrated/frontend/src/components/ProjectRoutePanel.jsx    # 追加：建议修复徽标 + fading 降档 + 生成卡片按钮 + 图视图按钮
  - growth-agent-integrated/frontend/src/components/ConceptGraph.jsx         # 追加：路线视图 overlay 模式（既有三视图逻辑零改动）
  - growth-agent-integrated/frontend/src/components/MemoryView.jsx           # 追加：ProfileCard route_mastery 行
  - growth-agent-integrated/frontend/src/components/TreeView.jsx             # 仅删 2 处：P4 期遗留副标后缀与集合（P4 Deferred 收口）
user_setup:
  - service: llm-gateway (higress / OpenAI 兼容端点)
    why: "路线卡片 LLM 生成与真栈 E2E 需要；未配置/失败时卡片走兜底卡面（问题=引导问句、证据=首个候选），不阻塞单测（单测全 hermetic）"
    env_vars:
      - name: LLM_API_KEY
        source: ".env.local（STATE.md 挂起的 rotate 动作完成后写入；网关控制台生成）"
must_haves:
  truths:
    - 层通过由 checkpoint 3题≥2对派生（引导题前 3 槽的 qa_step.checked），remediation 建议从不锁死路线
    - 连续 2 层首轮通过 → 下一层 payload.fading 落库、问句带骨架后缀、前端 teaser 折叠
    - 每条全过的路线产出 12–17 张 question-first 记忆卡（path#symbol 证据指针），出现在既有 due 复习队列
    - GET /memory/users/{uid}/profile 响应携带 route_mastery（分项目分层状态 + fading）
    - GET …/route/graph 输出 mastered/route_touched/untouched 节点态且单视图 ≤30 节点，cross-links 仅 L4
    - 外部 agent 经 MCP 可 import_project → get_project_route → start_route_level 完成引导探索
  artifacts:
    - backend/app/learning/route_mastery.py
    - backend/app/learning/route_cards.py
    - backend/app/learning/route_graph.py
    - backend/migrations/012_route_cards.sql
    - mcp-server/server.py（+4 tools）
  key_links:
    - derive_level_status 单点换规则 ← payload.started_qa + qa_step.checked（P5 契约兑现）
    - route_cards → memory_card 唯一索引 (user_id, qa_id, concept_id) + 零 UUID 哨兵（进既有复习系统）
    - routes_memory.get_profile ← collect_user_route_mastery（读侧合并，避开并行工作的 service.py）
    - ConceptGraph overlay ← starmind:routeGraphView 事件 ← ProjectRoutePanel「图」按钮
---

# Phase 6 Plan: 学习闭环与 Agent 接入

> 路径约定：`backend/` = `growth-agent-integrated/backend/`，`frontend/` = `growth-agent-integrated/frontend/`。中文说明，代码标识符一律英文。
> 权威规格：`.planning/research/LEARNING-SCIENCE.md` §Route Design Specification **R6–R10**（数字为硬规范）；`.planning/research/ARCHITECTURE.md` §API & MCP Surface（MCP 4 工具命名与形状）。
> 本阶段无 CONTEXT.md（未跑 discuss-phase），编排者口头裁定以【ORCH-n】标记并在正文引用。

## ⚠ 并行协调：工作区存在他方未提交改动（最高优先约束）

本计划编写时（2026-11-04）工作区有**并行工作的未提交修改**（`git status` 实证）：

| 文件 | 状态 | 已核对到的在盘内容（P6 设计依据） | P6 处置 |
|---|---|---|---|
| `backend/app/api/routes_cards.py` | M | **D1→D2→D4 扩展间隔已实现**（`_UNDERSTOOD_INTERVALS_DAYS=[1,2,4]`，R7 间隔策略已由并行工作落地）；`_card_out` 序列化、grade 端点在位 | **零编辑**。P6 不重做扩展间隔；不扩 `_card_out`（新字段经 P6 自有序列化出口暴露） |
| `backend/app/memory/cards.py` | M | 仅 docstring 4 行（D1→D2→D4 注记）；`_llm_make_card`/`_insert_card`/零 UUID 哨兵 `_NO_CONCEPT_ID`/CardGenerationWorker 在盘 | **零编辑、零 import**（route_cards 自带插入函数与哨兵常量，注释指回 cards.py 同款语义） |
| `backend/app/memory/service.py` | M | `_collect_user_qa` 概念名解析、`_validate_profile` 名字索引回查（画像防编造）；**line 89 有在盘缺陷**：`list_sessions` 兜底分支引用未定义的 `last_q`（应为 `last_map`）——`root_q` 未命中时 NameError | **零编辑**。profile 合并勾子改放 `routes_memory.py`（未被并行工作触碰，见 Task 4）。`last_q` 缺陷**上报编排者**，P6 不修（他人领地） |
| `backend/app/learning/retrieval.py` + `tests/test_retrieval_logic.py` | M | 检索侧小改 | 零编辑 |
| `backend/tests/test_cards_schedule.py`、`tests/test_profile_service.py` | ?? (untracked) | 并行工作的新测试（间隔/画像校验） | 零编辑；**必须保持全绿**（回归门） |
| `.planning/research/LEARNING-SCIENCE.md` | M | 在盘版 R6 已含「判分机制（2026-11-04 增补，DeepTutor 借鉴）」段（参考答案落库 + LLM rubric + confidence<0.8 ungraded） | 只读引用；【ORCH-1】裁定以确定性 checked 判分为 P6 落地语义（见下），R6 完整判分机制不在本期 |

**执行纪律（违反即返工）：**
1. **提交隔离**：每 Task 提交时逐个 `git add` P6 拥有的路径，**禁止 `git add -A` / `git add .`**——工作区里的并行改动绝不可被 P6 的 commit 卷走。
2. **不修不碰**：上表 M/?? 文件一律零编辑；若测试暴露它们的问题 → 记录上报，不代改。
3. **避开策略**：所有 P6 需求优先落**新模块**（route_mastery / route_cards / route_graph）+ 追加段端点；对既有文件的改动压缩到下表「协调面」所列的最小钩子，每个钩子都带 fallback。

## 前置断言（执行任何 Task 前先跑，不满足即停）

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent
# 1) P5 已收口：SUMMARY 在库 + route 模块在盘（执行门）
ls .planning/phases/5-exploration-route/5-01-SUMMARY.md
ls growth-agent-integrated/backend/app/learning/route_service.py growth-agent-integrated/backend/app/ingest/route_planner.py
# 2) 全量基线绿（P5 记录 232 passed, 12 skipped；并行工作的测试文件亦绿）——以此为本阶段回归基线
cd growth-agent-integrated/backend && python -m pytest tests/ -q 2>&1 | tail -2
# 3) 并行改动现状快照（commit 前后 diff 对照用；出现新文件/新改动 → 重新执行「并行协调」节核对）
cd .. && git status --short
# 4) mcp 包可导入（Task 5 测试前提；已核实 Python312 全局 site-packages 有 mcp）
cd backend && python -c "import mcp, httpx; print('mcp/httpx ok')"
# 5) P5 欠 P6 的接口承诺在位（payload JSONB 可扩展 / derive 单点 / started_qa 映射）
grep -n "def derive_level_status" app/learning/route_service.py
grep -n "payload" app/models/tables.py | head -3
```

## 现状锚点（已核对真实代码，执行前不必重读）

- **P5 数据模型**：`ExploreRouteLevel.payload` JSONB（questions/teaser/pretest/answer_len_cap/started_qa，整体重赋值纪律）；`started_qa` = `{question_index_str: qa_uuid}` 显式映射；`derive_level_status` 纯函数（route_service.py:59，P5 临时规则：全空→pending；root checked 或概念半数 understood→passed；否则 active）——**P6 在此单点换 checkpoint 规则**。
- **MemoryCard**（tables.py:211）：唯一约束 `uq_card_user_qa_concept (user_id, qa_id, concept_id)`；`concept_id` NULL 不去重 → 零 UUID 哨兵 `00000000-0000-0000-0000-000000000000`（cards.py `_NO_CONCEPT_ID`）；`qa_id` 可空 FK→qa_step（ondelete SET NULL）；复习状态机（streak≥3 归档 + D1→D2→D4）由 routes_cards.py grade 端点消费，**已含扩展间隔**。
- **卡片生成既有管线**：`cards.generate_for_checked`（worker 周期扫 checked QA）+ `generate_from_selection`（选段建卡）——路线引导题被 checked 后**本来就会**被 worker 建普通卡；P6 的 route_cards 是**配额/卡型/证据指针增强**的独立生成入口，两者靠唯一索引天然去重不冲突。
- **routes_learning.py**：P2 project 段 + P5 route 段（GET route / POST start）在文件尾；`POST /learning/import-project` 为 **multipart zip**（`user_id` query + `file` UploadFile，PK 魔数校验，202），`POST /learning/import-project-local` 为 JSON `{user_id, path, name}`——MCP 上传形状据此裁定【ORCH-3】。
- **concept_service.get_graph(session_id)**（concept/service.py:106）：返回 `{session_id, nodes, edges, views}`，节点含 explore_count/understood/color_tier 素材；项目 session = `code_project.session_id`（P4 S5 写入）。**只读复用**，零编辑 concept 包。
- **qa_step.checked**：ReadingPane 勾选（PATCH /qa/{id}/checked 既有写路径，007 迁移列）；`understood`（concept_node 列）由 evaluate_concept_maturity 维护（无子层 + explore_count≥2）——CLO-02 mastered 节点态用它。
- **mcp-server/server.py**：11 个 tool；`_request(method, path, json_body, params, timeout)` 统一 HTTP 封装（≥400 → BackendError）、`_consume_sse(path)` 收口 SSE 成 `{answer, concepts, search_sources, error}`、`SMA_BACKEND` env、tool 返回 `json.dumps(..., ensure_ascii=False)`。**后端默认端口 8000，dev 栈 8100 由 SMA_BACKEND 指向**。
- **前端**：ProjectRoutePanel.jsx（层级卡/徽标/teaser/pretest/进度条，`starmind:routeLevelStart` 事件）；ConceptGraph.jsx（三状态视图 VIEWS + TIER_FILL 热色 + `render(cy, g, view)` + understood 节点已有特殊描边视觉）；MemoryView.jsx ProfileCard（mastered/weak 两列）；TreeView.jsx:234/244/315 有 P4 Deferred 的副标后缀。
- **测试约定**：pytest 直呼端点函数 + `mem_db`（aiosqlite 文件库，conftest.py）；`fake_llm` 夹具按 system 提示词路由罐头返回；opt-in PG 照 `test_retrieval_db.py`（`P{n}_DB_TESTS` skipif + `postgresql+asyncpg://dev:dev@127.0.0.1:5432/growth_agent_test`，**必须 127.0.0.1**）。当前基线 244 collected。
- **route_planner.py:357-359**：`_llm_user_prompt` 里 `"\n# 模块清单…"` 行重复 append 两次（P5 遗留无害小疵）——Task 6 顺手修（P6 拥有 route 模块演化权）。

## 数据模型与规格裁定（先读再动手）

### migration 012（Task 2，全幂等；R10 明文授权「复用现有卡片表 + 新增字段」）

```sql
-- 012_route_cards.sql：路线记忆卡片扩展列（全部可空，加性无害，旧行为不读不写）
ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS card_type        TEXT;  -- locate|module|why|trace|tradeoff|what_if
ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS source_level     INTEGER; -- 1..4 路线级
ALTER TABLE memory_card ADD COLUMN IF NOT EXISTS evidence_pointer TEXT;  -- "path#symbol" 代码证据指针
```

tables.py 的 `MemoryCard` 同步追加 3 个 `mapped_column(..., nullable=True)`（P1/P5 已确立「仅追加列」先例）。sqlite 由 create_all 直接建列，无迁移依赖。

### Checkpoint 规则（RTE-04，【ORCH-1】编排者裁定 2026-11-04）

- **checkpoint 集 = 每层前 3 道引导问题**（question index 0/1/2，即主线 + 前 2 支线——P5 validator 保证每层 3–5 题，index 恒定，与启动顺序无关）。
- **「对」= 该题 qa_step.checked == true**（ReadingPane 手动勾选信号，零新写路径）。`understood` 不参与判分——它是概念级信号，归 CLO-02 的 mastered 节点态；双信号会让「3题≥2对」不可解释（此为对 R6「checked/understood 状态」裁定语的显式解释）。R6 的 LLM rubric 判分/参考答案落库**不在本期**（LEARNING-SCIENCE 在盘增补段属研究备料，【ORCH-1】选确定性判分）。
- `checkpoint_score(started_qa, qa_checked, slots=3) -> int`：|{i ∈ {0,1,2} : started_qa[str(i)] 存在且 checked}|。
- **passed ⟺ score ≥ 2**（R6「3题≥2对」）；未启动任何题 → pending；其余 → active。P5 的「root checked / 概念半数 understood」临时规则随单点换函数**退役**。
- **remediation（建议而非闸门）**：`POST …/route/levels/{n}/remediate` 对该层根 fork 1 个补救下钻（幂等：payload.remediation 已存在 → 原样返回）；概念取该层首个未 understood 的 UUID 目标概念，无则空串（fork_child 跳过建边不炸）。payload 写 `remediation: {qa_id, created_at, concept_name}`。**不锁死**：下一层 start 的前置仍只是「上一层已启动」（P5 语义原样，零改动）；未过层在 GET/前端显示「建议先修复：{concept}」（`suggest_remediation` = 前 3 槽已启动 ≥2 且 score < 2）。深度预算：补救 fork 挂层根（最深 L4→depth 5 ≤ max 6），**不新增任何预算计数**——「不占自由下钻预算」由 GET 输出 `remediation` 字段标记归属路线（区别于自由探索层），文档级语义。
- **fading（RTE-04 / ROADMAP SC2）**：`compute_fading(levels_ctx) -> dict[int, dict]` 纯函数——`first_pass[n] = status==passed 且 payload.remediation 缺失`（补救 fork 是「首轮未过」的唯一持久信号，代理裁定）；连续 2 个 first-pass 层（n-2、n-1）→ 第 n 层 `fading = {active: true, based_on: [n-2, n-1]}`。L1/L2 恒无 fading。
- **fading 落地三件套**：① `start_route_level` 写块把 fading 标志**持久化进 payload**（`payload["fading"]`，判据可观测，ROADMAP SC2）；② GET 读侧**始终重算**（真相源 = remediation 存在性 + 各层 status，payload 记录为授予留痕）；③ 降档行为：前端 teaser 默认折叠 / pretest 行隐藏；**「完整答案→骨架」经问句后缀**——start 时若该层 fading 激活，drilldown 问句追加固定后缀「（引导降档：请给骨架式要点，留白细节由我补全）」（P6 自有 seam，qastep/routes_qa 零编辑【ORCH-4】）；route_cards 建卡素材剥离该后缀。

### 路线卡片（RTE-05，R7 硬规范）

- **配额**：`CARD_QUOTAS = {1: (2, 2), 2: (3, 4), 3: (4, 6), 4: (3, 5)}`（min, max）→ 全路线总量被构造性钳在 **12–17**（2+3+4+3=12 下限，2+4+6+5=17 上限）。
- **卡型**：L1→`locate`（定位卡）；L2→`module`（职责+依赖卡）；L3→`why` 与 `trace` 交替（trace ≤2 张，R7）；L4→`tradeoff` 与 `what_if` 交替。
- **锚定与去重**：卡锚 = 该层已启动引导题的 qa_id（index 序）× 目标概念 UUID 组合；沿用唯一索引 `(user_id, qa_id, concept_id)` 天然幂等；无概念卡用零 UUID 哨兵（语义同 cards.py，常量在 route_cards 本地重声明）。**配额不足时**记 `shortfall`（LLM 不可达/素材不足），不硬失败。
- **卡面/卡背**（R7）：卡面 = LLM 生成的测试性问题（question-first，不泄露答案）；卡背 = 命题式要点答案 + `path#symbol` 证据指针 + 级标签（source_level 列）。**证据候选**确定性构造：`knowledge_chunk(source_path, symbol_name 非空)` 按文件聚组 ≤30 条 + `project_file.rel_path` 兜底；LLM 从候选中选 `evidence_pointer`，未给 → 首个候选；LLM 全灭 → 兜底卡（卡面=引导问句、卡背=原答案要点切段、证据=首个候选）。
- **生成时机**（【ORCH-5】）：按需端点 `POST /learning/projects/{pid}/route/cards`（body 可选 level_index；默认只处理 checkpoint 已 passed 的层）——前端 passed 层「生成卡片」按钮 + 幂等重放；**不加后台钩子**（worker 是并行工作领地；checked 引导题已被 worker 建普通卡，两条入口靠唯一索引互不去重冲突）。
- **新列出口**：cards 列表/详情的既有端点不扩（并行工作领地）；P6 在 route_cards 模块提供自有序列化（GET route cards 汇总含 evidence_pointer/card_type/source_level），复习队列里证据指针随 `answer` 文本行可见（卡背末行「证据：path#symbol」）。

### 画像 route_mastery（CLO-01，R8）

- 形状：`{project_id: {name, route_complete, levels_passed, levels: {"1": {status, checkpoint_score, fading}, …}}}`（status ∈ open|mastered，映射 derive 枚举 pending/active→open、passed→mastered）。
- **合并点**：`routes_memory.py` 的 `GET /memory/users/{uid}/profile`（`ProfileResponse` 增可选字段 `route_mastery: dict | None = None` + 端点内 try/except 合并）——**刻意避开并行工作正在改的 service.py**【ORCH-6】。读侧合并理由：route_mastery 是 DB 派生的确定性状态（非 LLM 观点），读时现算永远新鲜，绕开 refresh 的 fresh/no_data 早退路径。MCP `learning_profile` 免费受益。
- **fallback**：若执行时发现 ProfileResponse/response_model 结构阻止加字段 → 改为独立端点 `GET /learning/users/{uid}/route-mastery`（routes_learning.py 追加段）+ MemoryView 单独拉取，语义等价；两条路径都要在 SUMMARY 记录走了哪条。

### 概念图路线视图（CLO-02，R9）

- `GET /learning/projects/{pid}/route/graph?level=N`（N 可选；缺省 = 全路线目标概念总览）：
  - 种子 = N 层（或全部层）的 `target_concept_ids`；1-hop 邻居经该 session 全部边扩展；**≤30 节点护栏**（explore_count 降序截断，`filtered: true, total_before_cap` 记录，R3 硬规范）。
  - 节点态：`mastered`（属 passed 层目标概念 或 `understood==true`）→ 实心描边；`route_touched`（属任一层目标概念）→ 虚线描边；`untouched`（仅 1-hop 上下文）→ 默认。每节点 `level_tags` = 触达它的层号列表。
  - **cross-links 仅 L4**：`level_index==4` 时边集含 `co_occurrence`（跨模块），L1–L3 仅 `user_click`（R9）。
  - 顶层附 `levels: [{level_index, status, checkpoint_score}]`（前端 4 段进度条数据源）。
  - 实现只读复用 `concept_service.get_graph(session_id)` 结果做过滤/富化（新模块 route_graph.py，concept 包零编辑）。
- **前端最小承诺**：ConceptGraph 增路线 overlay 模式（`starmind:routeGraphView` 事件触发，复用 TIER_FILL 热色，mastered 实心/route_touched 虚线，顶部 4 段进度条 + 「退出路线视图」chip）；**既有三视图逻辑与 render 主路径零改动**；ProjectRoutePanel 每层加「图」按钮派发事件。热色保留、路线语义叠加（R9）。

### MCP 工具（MCP-01，ARCHITECTURE §API & MCP Surface 命名，【ORCH-3】）

- `import_project(path, user_id=DEFAULT_USER, name=None)`：目录 → `POST /learning/import-project-local`（JSON）；`.zip` 文件 → **multipart**（httpx `files=`，新增 `_request_multipart` 小 helper 沿用 `_request` 的错误语义）；二者都不是 → 工具内报错文案。随后**轮询** `GET /projects/{pid}/status` 每 2s 至终态（≤600s，ROADMAP 语义「导入工程并按路线引导探索」），返回 `{project_id, status, error, concept_count, route: {planner, levels_passed, levels_total} | null}`。
- `get_project_status(project_id)`：status 端点透传。
- `get_project_route(project_id)`：route GET 压缩输出（levels: index/title/status/checkpoint/suggest_remediation/fading/题数 + progress）；404 → 提示「路线未生成」。
- `start_route_level(project_id, level_index, question_index=0, question_text=None)`：POST start → `_consume_sse(f"/qa/{qa_id}/stream")` 收口（照 ask tool 模式逐字复用），返回首层回答 + 概念名。
- 命名采用研究细化名（import_project / get_project_status / get_project_route / start_route_level），`exploration_route` 语义由 get_project_route 承载（ROADMAP SC5 明文「按研究细化」）。

## Must Haves（每条含精确验证命令）

pytest 一律在 `growth-agent-integrated/backend/` 下运行（`python -m pytest …`）。

| # | Must Have（可观测事实） | 验证命令 |
|---|---|---|
| MH-1 | **checkpoint 规则生效**：表驱动全绿——3 槽计分（0/3、1/3、2/3、3/3、主线未勾支线勾、>3 题只计前 3 槽）、pending/active/passed 派生、`suggest_remediation` 判定、remediate 幂等（二次调用同 qa_id、payload.remediation 落库、409 层未启动）、fading 表（L1+L2 首轮过→L3 激活；补救破坏首轮性→不激活；start L3 时问句带骨架后缀 + payload.fading 落库）、下一层 start 在未过层时仍 200（不锁死） | `python -m pytest tests/test_route_checkpoint.py -q` |
| MH-2 | **路线卡片 12–17**：4 层全 passed + 素材充足 → 生成总量 ∈ [12,17] 且逐层配额帽满足；二次生成 created=0（唯一索引幂等）；未 passed 层跳过；卡片带 source_level/card_type/evidence_pointer（LLM 缺省 → 首候选兜底）；生成的卡出现在既有 due 队列 | `python -m pytest tests/test_route_cards.py -q` |
| MH-3 | **画像 route_mastery**：GET profile 响应含 route_mastery（分项目 levels 分层状态 + fading）；无路线项目标 route=false；多项目聚合正确；合并失败不炸 profile 读取 | `python -m pytest tests/test_route_mastery.py -q` |
| MH-4 | **图路线视图 ≤30**：40 节点夹具 → 输出 ≤30 且 filtered=true、total_before_cap=40；mastered/route_touched/untouched 三态与 level_tags 正确；L4 才含 co_occurrence 边；level=N 只含该层目标种子 | `python -m pytest tests/test_route_graph.py -q` |
| MH-5 | **MCP 4 工具**：import_project（目录→local JSON 上传、zip→multipart、轮询至 done、route 摘要）；get_project_status/get_project_route 透传与压缩；start_route_level 收口 SSE 首层回答——全部经 httpx MockTransport hermetic 验证 | `python -m pytest tests/test_mcp_project_tools.py -q` |
| MH-6 | **前端闭环最小触达**：构建无错；路线面板「建议先修复」徽标 + fading 折叠 + 生成卡片/图视图按钮；ConceptGraph 路线 overlay（mastered 实心描边/4 段进度条）且既有三视图零改动；ProfileCard route_mastery 行；TreeView 副标后缀移除 | `cd frontend && npm run build` 无错；`grep -c "starmind:routeGraphView" src/components/ConceptGraph.jsx src/components/ProjectRoutePanel.jsx` 合计 ≥2；`grep -c "generateRouteCards\|getProjectRouteGraph" src/api/client.js` ≥2；`grep -c "route_mastery" src/components/MemoryView.jsx` ≥2；`grep -c "即将可用" src/components/TreeView.jsx` ==0 |
| MH-7 | **全量回归不倒退**：基线 232 passed/12 skipped 之上新增 ≥30 例全绿；并行工作测试文件（test_cards_schedule / test_profile_service / test_retrieval_logic）保持全绿 | `python -m pytest tests/ -q`（记录 passed/skipped 数） |
| MH-8 | **012 迁移幂等 + 双方言**：PG16 连跑两次不报错、information_schema 查得 memory_card 3 新列；PG 上路线图查询与卡片列往返无损；dev_test_stack.sh 重放含 012 无失败 | `P6_DB_TESTS=1 python -m pytest tests/test_phase6_pg.py -q`；`cd growth-agent-integrated && bash dev_test_stack.sh` 日志含 012 且无「迁移失败」 |

## File Ownership Contract

**本阶段（P6）独占（新建）：**

| 路径 | 内容 |
|---|---|
| `backend/app/learning/route_mastery.py` | checkpoint_score / compute_fading / suggest 判定纯函数 + get_route_mastery + collect_user_route_mastery |
| `backend/app/learning/route_cards.py` | 配额常量 / 卡型映射 / 证据候选构造 / 自有 LLM 卡生成与解析 / 自有 `_insert_route_card`（哨兵+冲突跳过）/ 汇总序列化 |
| `backend/app/learning/route_graph.py` | get_route_graph（get_graph 结果过滤富化 + ≤30 护栏 + 节点态 + L4 cross-links） |
| `backend/migrations/012_route_cards.sql` | 3 列 ADD COLUMN IF NOT EXISTS |
| `backend/tests/test_route_checkpoint.py` `test_route_cards.py` `test_route_mastery.py` `test_route_graph.py` `test_mcp_project_tools.py` `test_phase6_pg.py` | 新增 6 个测试文件 |

**本阶段（P6）独占（既有文件编辑——P5/P2 已收口，P6 为其演化者）：**

| 路径 | 允许的改动 |
|---|---|
| `backend/app/learning/route_service.py` | derive_level_status 换规则（单点）；get_project_route 增 checkpoint/fading/suggest_remediation/remediation 输出；start_route_level 写块加 fading 持久化 + 骨架后缀；新增 remediate_level 编排。**不删 P5 既有函数/端点语义**（start 幂等/父锚/409 链原样） |
| `backend/app/api/routes_learning.py` | **只追加** P6 端点段（remediate / route cards / route graph） |
| `backend/app/models/tables.py` | **仅追加** MemoryCard 3 个 mapped_column |
| `backend/app/api/routes_memory.py` | **仅追加/最小改**：ProfileResponse 加可选字段 + get_profile 端点合并块（该文件未被并行工作触碰，为 service.py 的替代勾子） |
| `backend/app/ingest/route_planner.py` | **仅 1 行**：重复的模块清单 append 去重（route_planner.py:357-359） |
| `mcp-server/server.py` | **只追加** 4 个 tool + `_request_multipart` helper（既有 11 个 tool 与 `_request`/`_consume_sse` 逐字不动） |
| `frontend/src/api/client.js` | 追加 `generateRouteCards` / `getProjectRouteGraph` / `remediateRouteLevel` |
| `frontend/src/components/ProjectRoutePanel.jsx` | 只追加：建议修复徽标行、fading 折叠/隐藏分支、「生成卡片」与「图」按钮、remediate 调用 |
| `frontend/src/components/ConceptGraph.jsx` | 只追加：路线 overlay 模式（state + 事件监听 + render 分支 + 样式 + 4 段进度条）；**既有 VIEWS/三视图逻辑零改动** |
| `frontend/src/components/MemoryView.jsx` | 只追加：ProfileCard 内 route_mastery 渲染块 |
| `frontend/src/components/TreeView.jsx` | **只删**：P4 期副标后缀表达式（:315）与对应集合/注释（:234/:244）；其余零改动 |
| `backend/tests/test_route_api.py` | **仅机械同步** `test_derive_level_status` 与 `test_get_route_contract` 中 P5 临时规则断言 → checkpoint 规则（先例：P5 Task 3 对 P4 桩断言的同步）；其余用例零改动 |

**禁止修改（他人所有 / 并行工作在盘 —— 违反即返工）：**

| 路径 | 归属 | 原因 |
|---|---|---|
| `backend/app/memory/cards.py`、`backend/app/api/routes_cards.py` | **并行工作（未提交 M）** | D1→D2→D4 已在盘；P6 零编辑、零 import，卡片插入逻辑在 route_cards 自带 |
| `backend/app/memory/service.py` | **并行工作（未提交 M，含在盘 last_q 缺陷）** | 勾子改走 routes_memory.py；last_q 缺陷上报编排者不代修 |
| `backend/app/learning/retrieval.py`、`backend/tests/test_retrieval_logic.py`、`backend/tests/test_cards_schedule.py`、`backend/tests/test_profile_service.py` | **并行工作（M/未跟踪）** | 零编辑；回归门要求其保持全绿 |
| `backend/app/qastep/**`、`app/api/routes_qa.py`、`app/concept/**`、`app/inference/**`、`app/harness/**` | 既有稳定域 | ARCHITECTURE 不动清单；骨架降档经问句后缀进答案生成（ORCH-4），不碰管线 |
| `backend/app/ingest/runner.py`、`summarizer/synthesizer/extractor/llm_gateway` | P4 领地 | P6 零触碰 |
| `backend/migrations/001-011` | P1/P5 | 012 之外不加迁移 |
| `.planning/research/LEARNING-SCIENCE.md`（未提交 M）、`DEEPTUTOR-REFERENCE.md`（未跟踪） | 用户/研究者 | 只读 |
| `frontend/src/App.jsx`、`ReadingPane.jsx` | 既有 | ARCHITECTURE 前端最小触达承诺延续 |

**P6 欠下游（milestone-close）的接口承诺：** profile 响应含 `route_mastery`；GET route 含 `checkpoint`/`fading`/`suggest_remediation`/`remediation`；`GET …/route/graph` 契约（nodes[].route_state/level_tags、filtered/total_before_cap、levels）；MCP 4 工具名与返回形状按 ARCHITECTURE。R6 完整 LLM 判分、RTE-11 路线自定义、MCP-11 卡片工具均为 v2（REQUIREMENTS 明文），不在本期。

## Tasks

约定：所有相对路径基于 `growth-agent-integrated/`；pytest 在 `backend/` 目录运行；每 Task 一个 commit，消息格式 `feat(phase6): ...`（或 `test(phase6): ...`）；**提交只 add 本 Task 文件清单内的路径**（见并行协调纪律 #1）。

---

### Task 1: checkpoint 规则 + remediation + fading（route_mastery 模块 + route_service 单点换规则）

**Requirements:** RTE-04【ORCH-1, ORCH-4】

**Files:**
- 新增 `backend/app/learning/route_mastery.py`
- 修改 `backend/app/learning/route_service.py`（derive 换规则 + GET 增量 + start 钩子 + remediate 编排）
- 修改 `backend/app/api/routes_learning.py`（尾部追加 remediate 端点）
- 新增 `backend/tests/test_route_checkpoint.py`
- 修改 `backend/tests/test_route_api.py`（仅 derive/契约用例机械同步）

**Action:**
1. `route_mastery.py`：常量 `CHECKPOINT_SLOTS = 3`、`PASS_THRESHOLD = 2`；纯函数 `checkpoint_score(started_qa: dict, qa_checked: dict, slots=CHECKPOINT_SLOTS) -> int`（槽 = question index 0..slots-1；`started_qa[str(i)]` 存在且 `qa_checked` 命中为对）；纯函数 `compute_fading(levels_ctx: list[dict]) -> dict[int, dict]`（入参按 level_index 升序的 `{level_index, status, has_remediation}`；first_pass = passed 且无补救；连续 2 个 first-pass → 下一层 `{"active": True, "based_on": [n-2, n-1]}`，否则 `{"active": False, "based_on": []}`）；纯函数 `suggest_remediation(started_slot_count: int, score: int) -> bool`（started ≥2 且 score < 2）。
2. `route_service.py`：
   - `derive_level_status` 换体：新签名 `derive_level_status(started_qa, qa_checked, *, slots=CHECKPOINT_SLOTS, threshold=PASS_THRESHOLD) -> str`——未启动任何题 → pending；score ≥ threshold → passed；否则 active。docstring 注明「R6 3题≥2对，【ORCH-1】checked 单信号，P5 临时规则退役」。get_project_route 的调用点同步改参。
   - `get_project_route` 每层输出追加：`checkpoint: {score, total: 3, started_slots: [已启动的槽号]}`、`suggest_remediation`、`failed_concepts`（suggest 时 = 该层目标概念中 understood==False 的名字列表，复用已加载的 concepts_understood）、`remediation`（payload.remediation 原样或 None）、`fading`（读侧 compute_fading 重算结果，真相源）。顶层 `progress` 增 `checkpoints_passed`。
   - `start_route_level` 写块追加：fork 落链后按 1..n-1 各层（status 经 derive 重算 + payload.remediation 存在性）算 `compute_fading`；该层 fading.active → `lv.payload = {**old, "started_qa": new_started, "fading": {...}}`（整体重赋值纪律）；且该层 fading 激活时 fork 问句追加骨架后缀（常量 `_FADING_SKELETON_SUFFIX = "（引导降档：请给骨架式要点，留白细节由我补全）"`，仅拼接当次问句，不改 payload.questions 原文）。幂等路径（already_started）不加后缀、不改 payload。
   - 新增 `async def remediate_level(project_id, level_index) -> dict`：404 链同 start；幂等——payload.remediation 存在 → 返回 `{qa_id, already_created: True, ...}`；父锚 = `level.root_qa_id`（None → 409 "level not started"）；concept_id = 该层目标概念中首个未 understood 的 UUID 形状 id，无则首目标，再无则空串；session 从层根 qa_step 行读；fork 后写块整体重赋值 `payload["remediation"] = {"qa_id", "created_at" iso, "concept_name"}`；返回含 `already_created: False`。
3. `routes_learning.py` 追加段（带 `# ==== 学习闭环（Phase 6）只追加段 ====` 头注释）：`POST /projects/{project_id}/route/levels/{level_index}/remediate` → 409/422 换算同 start 端点（DepthLimitReached → 422）。
4. **测试 `test_route_checkpoint.py`**（mem_db + 直呼端点 + fake seam 照 test_route_api.py 约定）：
   - `test_checkpoint_score_table`：参数化 [(无启动,0)、(3 启动 0 勾,0)、(3 启动 2 勾,2)、(3 启动 3 勾,3)、(主线未勾+支线 2 勾,2)、(5 题启动勾 3/4/5 号,0——只计前 3 槽)]。
   - `test_derive_status_checkpoint_rule`：pending/active/passed 三态经 score 判定。
   - `test_fading_table`：L1/L2 无 fading；L1+L2 首轮过 → L3 激活；L2 带 remediation → L3 不激活；L1 未过 → L3 不激活。
   - `test_remediate_idempotent`、`test_remediate_requires_started_level`（409）、`test_remediate_concept_prefers_unmastered`。
   - `test_start_with_fading_persists_flag_and_suffix`：seed L1/L2 首轮过 → start L3 → payload.fading.active 真 + fake seam 收到的问句 endswith 骨架后缀；对照组（无 fading）问句不带后缀。
   - `test_next_level_startable_when_prev_not_passed`：L1 active（1/3）→ start L2 仍 200（不锁死）+ 层卡建议修复标记在 GET 输出。
5. **test_route_api.py 机械同步**：`test_derive_level_status` 参数与 `test_get_route_contract` 的 passed 夹具改 checkpoint 语义（勾 2 题而非概念半数 understood）；新增 pending 原样保留。commit 信息注明「P5 临时规则断言同步（先例：P5 对 P4 桩断言的同步）」。

**Verify:** `python -m pytest tests/test_route_checkpoint.py tests/test_route_api.py -q` 全绿；`grep -c "def derive_level_status" app/learning/route_service.py` == 1。

**Done:** MH-1 单测面全绿；derive 仍是单点纯函数；qastep/routes_qa/concept 零编辑（`git diff --name-only` 对照）。

---

### Task 2: 路线记忆卡片（migration 012 + route_cards 模块 + 端点）

**Requirements:** RTE-05【ORCH-5】；LEARNING-SCIENCE R7/R10

**Files:**
- 新增 `backend/migrations/012_route_cards.sql`
- 修改 `backend/app/models/tables.py`（MemoryCard 仅追加 3 列）
- 新增 `backend/app/learning/route_cards.py`
- 修改 `backend/app/api/routes_learning.py`（P6 段内追加）
- 新增 `backend/tests/test_route_cards.py`

**Action:**
1. `012_route_cards.sql` 按上文 SQL 原文创建（全幂等、无数据改写），文件头注释对齐 011 风格。
2. `tables.py`：`MemoryCard` 追加 `card_type: Mapped[str | None]`、`source_level: Mapped[int | None]`、`evidence_pointer: Mapped[str | None]`（均 nullable，注释指回本 PLAN「路线卡片」节；**不动**既有列/约束）。
3. `route_cards.py`（**零编辑、零 import cards.py**）：
   - 常量：`CARD_QUOTAS = {1: (2, 2), 2: (3, 4), 3: (4, 6), 4: (3, 5)}`；`_NO_CONCEPT_ID = "00000000-0000-0000-0000-000000000000"`（注释：语义同 app.memory.cards._NO_CONCEPT_ID，为避免触碰并行工作文件而本地重声明）；卡型映射函数 `_card_type_for(level, i)`（L1 locate / L2 module / L3 i<2→why、其余→trace 但全层 trace ≤2 / L4 交替 tradeoff、what_if）；`_FADING_SKELETON_SUFFIX` 剥离 helper（从 route_service import 该常量，建卡素材去后缀）。
   - `async def _evidence_candidates(s, material_id) -> list[str]`：`SELECT source_path, symbol_name FROM knowledge_chunk WHERE material_id=:mid AND symbol_name IS NOT NULL` 去重聚 `path#symbol` ≤30 条；不足用 `SELECT rel_path FROM project_file WHERE project_id=:pid ORDER BY chunk_count DESC LIMIT 10` 的裸路径补位；返回列表（首元素即兜底指针）。
   - `async def _make_route_card(question, answer, concept_name, evidence_pool) -> tuple[dict, str]`：函数内惰性 `from app.inference.backend import default_backend`；system 提示词要求输出单 JSON `{question(卡面测试性问题，问题先行、不泄露答案), answer(命题式要点 3-6 条，末行固定「证据：<path#symbol>」), evidence_pointer(从给定候选列表原样选一个)}`；user 段含层问题/答案摘要/概念名/证据候选 ≤30；重试 ≤1 次 + 2s 退避；解析失败或全灭 → 兜底卡（question=层引导问句截断 80、answer=原答案按句号切段 ≤6 条 + 证据行、evidence_pointer=pool[0]）。返回 (card_dict, model_name)。
   - `async def _insert_route_card(user_id, concept_id, concept_name, qa_id, session_id, question, answer, source_answer, generator_model, card_type, source_level, evidence_pointer) -> str | None`：复制 cards._insert_card 的哨兵与「flush 冲突 → rollback 返回 None」语义 + 3 新列。
   - `async def generate_route_cards(project_id, level_index=None) -> dict`：读块——route/levels（404 语义抛 HTTPException("route not ready")）、project(user_id/material_id/session_id/name)、各层 derive 状态（import route_service 的纯函数，勿重实现）；scope = level_index 给定则单层（未 passed → 记 `skipped_reason: "level_not_passed"`），否则全部 passed 层。对每层：锚 = 已启动题 qa_id（index 序）× 目标概念 UUID 组合枚举 + 无概念兜底锚（首个启动题 × 哨兵，仅当概念数 < min 配额）；预查既有 `(qa_id, concept_id)` 已建卡集合去重；按 quota max 截断、按 min 判 shortfall；fork 剥离骨架后缀后作素材。逐锚 `_make_route_card` → `_insert_route_card`。返回 `{"created": 总数, "total_route_cards": 全路线现有路线卡数, "per_level": [{level_index, created, skipped_existing, shortfall, quota: {min, max}}]}`。
   - 汇总序列化 `async def list_route_cards(project_id) -> list[dict]`：路线卡（source_level 非空）按层输出全字段（card_id/question/answer/evidence_pointer/card_type/source_level/concept_name/status/due_at）。
4. `routes_learning.py` P6 段内追加：`POST /projects/{project_id}/route/cards`（body `{level_index?: int}`）与 `GET /projects/{project_id}/route/cards`。
5. **测试 `test_route_cards.py`**（mem_db；LLM 用 conftest fake_llm 思路自建罐头 route-card 后端 monkeypatch default_backend，返回 `{question, answer, evidence_pointer}` JSON；route/qa 夹具复用 test_route_api 的 seed 模式）：
   - `test_quota_full_route_12_to_17`：4 层全 passed（每层 5 题全启动、≥3 目标概念）→ created 总量 ∈ [12,17] 且逐层 ≤ quota max。
   - `test_generation_idempotent`：二次调用 created==0、skipped_existing>0。
   - `test_skips_unpassed_level`。
   - `test_evidence_fallback_and_fields`：fake LLM 不给 evidence_pointer → 落首个候选；卡行含 source_level/card_type；`test_llm_down_fallback_card`：complete_text 抛错 → 兜底卡卡面=引导问句。
   - `test_cards_enter_due_queue`：生成的卡经 routes_cards.due_cards 端点可见（跨模块只读复用证明「进既有复习系统」）。
   - `test_skeleton_suffix_stripped`：fading 层启动后生成的卡素材不含后缀。

**Verify:** `python -m pytest tests/test_route_cards.py -q` 全绿；`grep -rn "from app.memory\|import app.memory" app/learning/route_cards.py` == 0（零 import 并行工作文件）；`grep -c "ADD COLUMN IF NOT EXISTS" migrations/012_route_cards.sql` == 3。

**Done:** MH-2 达成；cards.py/routes_cards.py 零编辑（git diff 对照）；012 幂等。

---

### Task 3: 画像 route_mastery（routes_memory 读侧合并 + MemoryView）

**Requirements:** CLO-01【ORCH-6】；LEARNING-SCIENCE R8

**Files:**
- 修改 `backend/app/api/routes_memory.py`（仅追加：ProfileResponse 可选字段 + get_profile 合并块）
- 新增 `backend/tests/test_route_mastery.py`
- 修改 `frontend/src/components/MemoryView.jsx`（ProfileCard 追加 route_mastery 行）

**Action:**
1. `route_mastery.py` 补聚合（Task 1 已建文件）：`async def get_route_mastery(project_id) -> dict | None`（route 缺失 → None；每层 `{status: "open"|"mastered", checkpoint_score, fading, remediation}`，open=derive 的 pending/active、mastered=passed；顶层 `{project_id, name, planner, levels, levels_passed, route_complete: levels_passed==4, first_pass_streak}`）；`async def collect_user_route_mastery(user_id) -> dict`（`code_project WHERE user_id` 全行 join explore_route：有路线 → get_route_mastery 形状；无路线 → `{name, route: false}`）。
2. `routes_memory.py`：`ProfileResponse` 增 `route_mastery: Optional[dict] = None`；`get_profile` 端点在 service 调用后追加合并块——`try: out["route_mastery"] = await collect_user_route_mastery(user_id) except Exception: log.warning(...)`（**绝不**让画像读取失败；**不动** service.py——并行工作领地，fallback 见「数据模型与规格裁定」画像节）。
3. `MemoryView.jsx` ProfileCard：mastered/weak 两列下方追加「工程路线」块——`profile.route_mastery` 逐项目一行：项目名 + `L1✓ L2● L3○ L4○`（mastered=✓ 实心、open 有启动=● 、其余=○）+ `{levels_passed}/4 层` + fading 激活数（`· 引导降档 ×n`）；route=false 项目显示名称 + 「路线未生成」。样式沿用 ProfileCard 现有 mono 小字视觉，约 30 行。
4. **测试 `test_route_mastery.py`**（mem_db）：`test_get_route_mastery_shape`（seed 路线 + 勾题/补救/fading 夹具 → 分层 status/score/fading 断言）；`test_collect_multi_project`（两项目一有一无）；`test_profile_response_contains_route_mastery`（直呼 routes_memory.get_profile 端点函数，seed UserProfile 行绕过 LLM → 响应含 route_mastery 且 mastered/weak 原样）；`test_profile_survives_mastery_failure`（monkeypatch collect 抛 RuntimeError → 端点仍 200、route_mastery 为 None/缺省）。

**Verify:** `python -m pytest tests/test_route_mastery.py tests/test_profile_service.py -q` 全绿（后者是并行工作文件，必须不倒退）；`grep -c "route_mastery" app/api/routes_memory.py` ≥ 2。

**Done:** MH-3 达成；service.py 零编辑（git diff 对照）；MCP learning_profile 无需改动即携带 route_mastery。

---

### Task 4: 概念图路线视图（route_graph 模块 + ConceptGraph overlay）

**Requirements:** CLO-02；LEARNING-SCIENCE R9

**Files:**
- 新增 `backend/app/learning/route_graph.py`
- 修改 `backend/app/api/routes_learning.py`（P6 段内追加）
- 修改 `frontend/src/api/client.js`（追加 1 函数）
- 修改 `frontend/src/components/ConceptGraph.jsx`（只追加 overlay 模式）
- 修改 `frontend/src/components/ProjectRoutePanel.jsx`（只追加「图」按钮）
- 新增 `backend/tests/test_route_graph.py`

**Action:**
1. `route_graph.py`：`async def get_route_graph(project_id, level_index=None) -> dict | None`——route 缺失 → None；`level_index` 给定则校验 1..4（越界 ValueError，端点转 422）。读 route+levels+derive 状态（复用 route_service/route_mastery 纯函数）；`session_id = code_project.session_id`，None → 返回空图 + levels 进度（合法早退态）。**只读复用** `from app.concept.service import concept_service; g = await concept_service.get_graph(session_id)`；种子 = level_index 给定 ? 该层 target_concept_ids : 全部层并集；1-hop = g.edges 中与种子相邻的 node id（双向）；候选按 `(explore_count desc, canonical_name)` 排序截 30（`filtered/total_before_cap`）；节点富化 `route_state`（mastered：属 passed 层目标 或 understood==true；route_touched：属任一层目标；否则 untouched）与 `level_tags`；边 = 展示节点间 `user_click` 边 +（level_index==4 时）`co_occurrence` 边（cross_links 标志）；顶层 `{project_id, level_index, cross_links, levels: [{level_index, status, checkpoint_score}], nodes, edges, filtered, total_before_cap}`。**concept 包零编辑。**
2. `routes_learning.py` P6 段内追加：`GET /projects/{project_id}/route/graph`（query `level: int | None = None`；service None → 404 "route not ready"；ValueError → 422）。
3. `client.js` 追加 `getProjectRouteGraph(projectId, level)`（404 → return null，照 getProjectRoute 风格注释）。
4. `ConceptGraph.jsx` 只追加：state `routeData`（null=普通模式）；useEffect 监听 `starmind:routeGraphView`（`{detail: {project_id, level_index}}` → fetch → setRouteData）；loadGraph 前置分支——routeData 存在时跳过常规拉取、`renderRoute(cy, routeData)`：节点样式 mastered→`border-width 3` + 实心描边色（沿用 understood 的 #8B5A3C 视觉家族）、route_touched→虚线描边、untouched→默认，底色仍 TIER_FILL 热色（热色保留 R9）；顶部渲染 4 段进度条（levels status：passed=深、active=中、pending=浅，复用热度梯度色）；「退出路线视图」chip → setRouteData(null) 并 loadGraph()。**VIEWS 数组、三视图 render 主路径、merge/search 逻辑逐字不动**；图例追加「路线已掌握 / 路线触及」两项（route 模式下显示）。
5. `ProjectRoutePanel.jsx` 只追加：每层卡头部「图」小按钮（passed 或 active 层可见）→ `window.dispatchEvent(new CustomEvent('starmind:routeGraphView', {detail: {project_id: projectId, level_index: lv.level_index}}))`；不引入新状态。
6. **测试 `test_route_graph.py`**（mem_db）：`test_cap_30_filtered`（seed 40 概念含边 → ≤30 + filtered/total_before_cap==40）；`test_node_states_and_tags`（passed 层目标=mastered、active 层目标=route_touched、1-hop=untouched、level_tags 正确、understood 兜底 mastered）；`test_cross_links_only_l4`（L1 无 co_occurrence 边、L4 有）；`test_level_scope`（level=2 种子仅 L2 目标；缺省=全层并集）；`test_route_missing_404`；`test_level_out_of_range_422`。

**Verify:** `python -m pytest tests/test_route_graph.py tests/test_concept_service.py -q` 全绿（后者证明 concept 包零回归）；`grep -rn "app.concept" app/learning/route_graph.py | grep -v "import"` 计 0 处赋值/调用写路径（只读复用）。

**Done:** MH-4 达成；ConceptGraph 既有三视图 diff 零删除行（`git diff --stat` 复核）。

---

### Task 5: MCP 工具（server.py 追加 4 tool + httpx MockTransport 测试）

**Requirements:** MCP-01【ORCH-3】；ARCHITECTURE §API & MCP Surface

**Files:**
- 修改 `mcp-server/server.py`（尾部追加）
- 新增 `backend/tests/test_mcp_project_tools.py`

**Action:**
1. `server.py` 尾部按既有模式逐字对齐（`@mcp.tool()` + 中文 docstring + Args 段 + `json.dumps(..., ensure_ascii=False)` 返回）：
   - `_request_multipart(path, file_path, params)` helper：`async with _http() as c: r = await c.post(path, files={"file": (os.path.basename(file_path), open(file_path,"rb").read())}, params=params, timeout=120.0)`；错误语义照 `_request`（httpx.HTTPError → BackendError；≥400 → BackendError 带 body 前 300 字）。
   - `import_project(path, user_id=DEFAULT_USER, name=None)`：`os.path.isdir` → `_request("POST", "/learning/import-project-local", json_body={...})`；`path.endswith(".zip") 且 isfile` → `_request_multipart("/learning/import-project", path, {"user_id": user_id})`；否则返回 `{"error": "path must be a directory or .zip file"}`。取 `project_id` 后轮询：`asyncio.sleep(2)` 循环 `GET /learning/projects/{pid}/status`（单次 timeout 30s），终态（status ∈ done/failed/cancelled）即出，总帽 600s（超时返回最后状态 + `"error": "import timeout"`）；done 时附拉 route（404 → route=null）+ `stats` 里的概念数；返回 `{project_id, status, error, concept_count, route}`。
   - `get_project_status(project_id)`：status 端点透传 json。
   - `get_project_route(project_id)`：`_request("GET", f"/learning/projects/{project_id}/route")`；404 已由 `_request` 抛 BackendError → 捕获后返回 `{"error": "route not ready", "hint": "导入完成且 planning 阶段结束后路线可用"}`；正常压缩为 `{route_id, planner, progress, levels: [{level_index, title, status, checkpoint, suggest_remediation, fading, questions_started, questions_checked}]}`。
   - `start_route_level(project_id, level_index, question_index=0, question_text=None)`：照 ask tool 模式——POST start（409/422 的 BackendError 透出 detail）→ `_consume_sse(f"/qa/{qa_id}/stream")` → `{qa_id, level_index, question, answer, concept_names, error}`。
2. **测试 `test_mcp_project_tools.py`**（hermetic，零网络）：`pytest.importorskip("mcp")` + `sys.path.insert(0, <repo>/growth-agent-integrated/mcp-server)` 后 `import server as mcp_server`；用 `httpx.MockTransport(handler)` 构造 `monkeypatch.setattr(mcp_server, "_http", lambda: httpx.AsyncClient(transport=..., base_url=...))`（handler 按 path 分派罐头 JSON；status 端点首次 202 → 二次 200 done 模拟轮询）。用例：`test_import_project_local_dir`（tmp_path 目录 → 断言 json body 含 path/user_id + 轮询至 done + route 摘要）；`test_import_project_zip_multipart`（tmp_path 伪 zip → handler 校验 Content-Type 含 multipart/form-data 与文件名）；`test_import_project_rejects_bad_path`；`test_get_project_status_passthrough`；`test_get_project_route_compact`（404 情形返回 error 文案）；`test_start_route_level_closes_sse`（`_consume_sse` monkeypatch 罐头 → qa_id/answer/concept_names）。SMA_BACKEND 指向 mock base_url。
3. **不改**既有 11 个 tool 与 `_request`/`_consume_sse` 逐字（`git diff` 复核只有追加）。

**Verify:** `python -m pytest tests/test_mcp_project_tools.py -q` 全绿；`python -c "import sys; sys.path.insert(0,'../mcp-server'); import server"` 无语法错；`git diff mcp-server/server.py | grep -c "^-[^-]"` == 0（零删除行）。

**Done:** MH-5 达成；外部 agent 可经 MCP 完成导入→查路线→开层→收答案全链（MockTransport 层面证明）。

---

### Task 6: 收口验证 + 遗留清理（cosmetic + SAWarning 有界尝试 + 全量回归 + PG16 + 真栈 E2E）

**Requirements:** 全部

**Files:**
- 修改 `frontend/src/components/TreeView.jsx`（仅删 P4 Deferred 副标后缀与集合，见下）
- 修改 `backend/app/ingest/route_planner.py`（仅 1 行去重）
- 修改 `backend/tests/conftest.py`（仅当 SAWarning 尝试有效时；否则零改动）
- 其余：只跑验证 + 修 defects（改动落回对应 Task 文件并在 SUMMARY 记偏差）

**Action:**
1. **P4 Deferred 收口（前端阶段副标）**：TreeView.jsx 删除 :315 的副标后缀表达式（P4 桩期的「即将可用」字样——该字面量此后不得出现在本文件）与 :244 的 `PROJECT_P4_STAGES` 集合、:234 注释同步为「P2–P5 全阶段已真实接线」。七阶段全部真实，副标只显示 `PROJECT_STAGE_LABELS[stage]`。
2. **route_planner.py 去重**：`_llm_user_prompt` 中重复的 `lines.append("\n# 模块清单…")`（:357-359）删一行；test_route_planner.py 全绿确认无行为变化。
3. **SAWarning 有界尝试（≤30 分钟）**：P4 Deferred 的 2 处 non-checked-in connection 警告（GC 时机性）——尝试在 conftest `mem_db` teardown 的 `engine.dispose()` 前后加 `gc.collect()`；跑 `python -m pytest tests/test_ingest_runner.py -q -W error::sqlalchemy.exc.SAWarning 2>/dev/null || python -m pytest tests/test_ingest_runner.py -q` 观察是否消失。**有效 → 保留 + SUMMARY 记录；无效 → 还原 conftest，维持 P4/P5 的文档化结论，不再追。**
4. **全量回归 + PG16 opt-in + 迁移重放**：
   - `python -m pytest tests/ -q`（全绿 + 记录 passed/skipped；并行工作测试文件必须全绿）。
   - 新增 `tests/test_phase6_pg.py`（照 test_route_pg.py 模式：`P6_DB_TESTS` skipif + 127.0.0.1 直连 + `__p6_db_test__` 标记 + teardown CASCADE）：012 内容经 text() 连跑两次幂等；`information_schema.columns` 查得 memory_card 3 新列；PG 插入带新列的 MemoryCard 行读回相等；route_graph 的 PG 真库查询（seed 项目概念 + 路线 → get_route_graph 返回形状）。
   - `bash dev_test_stack.sh` 日志含 012 幂等应用、无「迁移失败」。
5. **前端构建 + grep 门（MH-6 全序列）**。
6. **真栈 E2E**（`bash dev_test_stack.sh`，:8100/:5266；LLM_API_KEY 在位走主路径，否则按 P4/P5 先例走脏 key 全兜底路径并记录）：
   - 导入 mini_repo → 七阶段 done → start L1 → ReadingPane 勾 2 题 → GET route L1 `checkpoint.score==2`、status passed → 调 remediate 前置态（L1 只勾 1 题时 suggest_remediation=true → remediate 返回 qa_id → 二次调用 already_created）→ POST route/cards → due 队列见路线卡（evidence_pointer 非空）→ GET profile 含 route_mastery → GET route/graph ≤30 节点 + 节点态 → 「图」按钮 overlay 视觉 → MCP stdio 冒烟（`SMA_BACKEND=http://127.0.0.1:8100` 下用 mcp 客户端调 get_project_route 一次）。
   - fading 主路径：L1、L2 均首轮勾 2 题 → start L3 → 问句带骨架后缀 + 面板 teaser 折叠。

**Verify:** 上列 1–6 全部执行并记录结果（含 skip 数与 E2E 截图级描述）。

**Done:** 本计划 Verification 节全序列通过；测试栈停干净（:8100/:5266 无监听，netstat 复核为空）。

---

## Verification（全量验收，按序执行）

```bash
cd C:/Kais_Projects/Git_Projects/Github/starMindAgent/growth-agent-integrated

# 1) 单元/集成（hermetic，默认全跑；基线 232 passed/12 skipped 不倒退）
cd backend && python -m pytest tests/ -q

# 2) P6 焦点面（MH-1..5 一次验收）
python -m pytest tests/test_route_checkpoint.py tests/test_route_cards.py tests/test_route_mastery.py tests/test_route_graph.py tests/test_mcp_project_tools.py -q

# 3) 并行工作测试面不倒退（协调门）
python -m pytest tests/test_cards_schedule.py tests/test_profile_service.py tests/test_retrieval_logic.py -q

# 4) P5 面不倒退（derive 换规则后）
python -m pytest tests/test_route_api.py tests/test_route_planner.py tests/test_route_plan_stage.py -q

# 5) 前端（MH-6）
cd ../frontend && npm run build
grep -c "starmind:routeGraphView" src/components/ConceptGraph.jsx src/components/ProjectRoutePanel.jsx   # 合计 >= 2
grep -c "generateRouteCards\|getProjectRouteGraph\|remediateRouteLevel" src/api/client.js               # >= 3
grep -c "route_mastery" src/components/MemoryView.jsx                                                    # >= 2
grep -c "即将可用" src/components/TreeView.jsx                                                           # == 0

# 6) opt-in PG16（MH-8；docker growth-agent-db-1 在跑时）
cd ../backend && P6_DB_TESTS=1 python -m pytest tests/test_phase6_pg.py -q

# 7) 迁移幂等重放（MH-8）
cd .. && bash dev_test_stack.sh   # 日志：012 应用 ×2 轮无错

# 8) 领地门禁（并行协调纪律复核）
git diff --name-only HEAD | grep -E "memory/cards.py|routes_cards.py|memory/service.py|retrieval.py" # 期望：仅并行工作自身的既有改动，P6 零新增触碰
git log --oneline -8   # P6 提交不含并行工作文件
```

## Risks & Rollback

| # | 风险 | 等级 | 缓解 / 回滚 |
|---|------|------|-------------|
| 1 | **并行工作合并冲突**（service.py/routes_cards.py 后续被其提交改动） | 高 | 勾子避开策略（profile 走 routes_memory.py、卡片插入走 route_cards 自有函数、零 import cards.py）；执行前快照 git status（前置断言 #3）；提交逐文件 add。若 routes_memory.py 也被并行工作占据 → fallback 改独立 route-mastery 端点（裁定节已备），并在 SUMMARY 上报 |
| 2 | **derive 换规则破坏 P5 断言面**（test_route_api 契约用例） | 中 | 机械同步清单化（Task 1 Action 5，P5→P4 桩断言同步先例）；P5 面单独回归（Verification #4） |
| 3 | 卡片唯一索引 NULL 语义（无概念卡重复建卡） | 中 | 复用零 UUID 哨兵（语义同 cards.py）；幂等测试锁定二次生成 created==0 |
| 4 | 配额素材不足（目标概念 < min 配额）→ 总量 <12 | 中 | shortfall 显式记录不硬失败（「间隔重复质量优先于数量」R7 语义）；LLM 不可达走兜底卡保底卡面 |
| 5 | fading 判据代理误差（补救是「首轮失败」唯一持久信号；用户未经 remediate 直接补勾会计首轮） | 低 | 语义在裁定节明文；不影响 fading 数据可观测性（ROADMAP SC2 的验收即「判据可观测」） |
| 6 | ConceptGraph 回归（overlay 触碰 render 主路径） | 中 | 追加式分支 + 既有逻辑逐字不动 + test_concept_service 回归 + `git diff --stat` 零删除行门 + 真栈 E2E 视觉复核 |
| 7 | MCP `mcp` 包不在 CI/干净环境 → 测试静默 skip | 低 | importorskip 显式 skip 记录；前置断言 #4 已核实本机可导入；SUMMARY 报告 skip 状态 |
| 8 | 012 迁移与并行工作未来 schema 改动撞车 | 低 | 列名带 route 语义前缀（card_type/source_level/evidence_pointer 为 R10 明文名）；全幂等 ADD COLUMN；回滚 = 删 ORM 3 列即可（加性无害，无需 down migration） |
| **回滚** | 任何闭环功能致命缺陷 | — | `git revert` 对应 feat(phase6) 提交：derive 回 P5 临时规则（单函数）、端点消失、前端 overlay/面板增量卸载、MCP 4 tool 移除；012 已加列为加性无害。回滚后导入/QA/复习系统全部既有行为不变 |

## 源覆盖审计（Multi-Source Coverage Audit）

| 来源 | 项 | 状态 | 落点 |
|------|----|------|------|
| GOAL（ROADMAP Phase 6） | SC1 每层末 3 题 checkpoint、≥2 对通过、remediation fork 不占自由层、不锁死显示「建议先修复」 | COVERED | Task 1（MH-1）；「3 题」经 ORCH-1 裁定由引导题前 3 槽承载 |
| GOAL | SC2 连续 2 层首轮过 → 下一层降档，fading 判据可观测 | COVERED | Task 1（payload.fading + 问句骨架后缀 + compute_fading）+ Task 4/6（前端折叠 + E2E）；「完整答案→骨架」的管线级改造被 qastep 不动清单阻断，以 P6 自有 seam（问句后缀）最小承载——依赖冲突见 Risk 5 注 |
| GOAL | SC3 12–17 张命题式卡片（question-first + path#symbol + 级配额）进现有复习系统 | COVERED | Task 2（MH-2）；D1→D2→D4 间隔由并行工作已在盘实现（P6 不重做，见并行协调表） |
| GOAL | SC4 画像 route_mastery + 图 untouched→route-touched→mastered + ≤30 节点 + 1-hop + L4 cross-links | COVERED | Task 3（MH-3）+ Task 4（MH-4） |
| GOAL | SC5 MCP 暴露导入/进度/路线/开层（按研究细化命名） | COVERED | Task 5（MH-5） |
| REQ | RTE-04 / RTE-05 / CLO-01 / CLO-02 / MCP-01 | COVERED | Task 1 / 2 / 3 / 4 / 5 |
| RESEARCH（LEARNING-SCIENCE） | R6 checkpoint（3题≥2对、不锁死、结果入画像）；完整 LLM 判分机制（在盘增补段） | COVERED / **EXCLUDED（裁定）** | 判分 = checked 确定性信号【ORCH-1】；R6 LLM rubric + 参考答案落库不在 v1（REQUIREMENTS RTE-04 无此细分，属研究备料——非范围缩减， Semantic 收窄经编排者裁定记录在案） |
| RESEARCH | R7 卡面/卡背/配额/卡型/间隔 | COVERED | Task 2（间隔已由并行工作落地） |
| RESEARCH | R8 route_mastery 字段族 / failed_concepts ∪ 复习失败 → profile.weak / fading / L4 后 interests 自由探索 | PARTIAL | 字段族 + fading COVERED（Task 1/3）；「复习失败概念回流 weak」依赖 grade 端点钩子（并行工作领地）——** flagged**：以 route_mastery.failed_concepts 暴露数据，weak 回流留 milestone-close 评估；interests 收敛为 UI 文案级，不在 v1 硬规范 |
| RESEARCH | R9 热色保留 / 节点级标签与三态 / 每级 focus 视图 / 4 段进度条 | COVERED | Task 4（级标签以 level_tags 承载，进度条数据源 levels） |
| RESEARCH | R10 映射清单（checkpoint 复用 QAStep、图复用着色、卡片新字段、画像注入） | COVERED | Task 1/2/3/4 逐条对应 |
| RESEARCH（ARCHITECTURE §API & MCP Surface） | 4 个 MCP tool 名与形状 / multipart+local 双导入形状 | COVERED | Task 5（ORCH-3） |
| CONTEXT（编排者裁定） | ORCH-1 checked 判分 / ORCH-2 新模块优先+最小钩子 / ORCH-3 MCP 命名 / ORCH-4 骨架经问句后缀 / ORCH-5 按需生成无后台钩子 / ORCH-6 profile 读侧合并 | COVERED | 各 Task 引用 |
| CONTEXT（编排者指令） | 化妆收口：P4 副标后缀移除；2 处 SAWarning 仅 trivially fixable | COVERED | Task 6（有界尝试 + 文档化退出路径） |

**结论：无 MISSING 项。** 两个 PARTIAL/EXCLUDED 均有显式裁定与数据兼容位（failed_concepts 字段已落库可查；R6 判分语义经 ORCH-1 锁定），不构成静默范围缩减。
