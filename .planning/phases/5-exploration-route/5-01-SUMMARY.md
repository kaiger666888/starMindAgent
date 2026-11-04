---
phase: 5-exploration-route
plan: 01
subsystem: exploration-route
tags: [explore-route, llm-planner, template-fallback, validator-clamp, drilldown-reuse, jsonb-payload, pg16-optin]
requires:
  - phase-4: 五节报告（learning_material.content）、project_module.summary+mechanisms（dict/str 双形状）、
    project_file.is_summarized/size_bytes、code_project.session_id 回填、L0 QAStep(depth=0,
    material_id) 幂等落库、domain_graph/co_occurrence 概念边、runner S7 skipped_phase5 桩位
  - phase-1: explore_route/explore_route_level 010 DDL + ORM、_JSONB with_variant 变体
  - phase-3: learning.service 容错解析复用面（经 llm_gateway.parse_json_array 委托）、
    fork_child/drilldown/SSE 既有契约（routes_qa 只读复用）
provides:
  - route_planner（LEVEL_SPECS R1–R5 硬规范常量 / validate_route_plan 钳制而非拒收 /
    build_template_route 全空输入安全兜底 / plan_route 幂等门 + IntegrityError 并发兜底 +
    cancel_check 前后双查；模块级零 app.inference 依赖）
  - runner S7 planning 真实接线（_stage_planning：cancelled 直返 / 异常落 failed: 不炸导入 MH-4）
  - explore_route.planner / explore_route_level.payload（011 迁移全幂等 + ORM 2 列）
  - route_service（get_project_route GET 契约含 per-question checked + progress 派生 /
    derive_level_status 纯函数 pending|active|passed（P6 单点换规则）/
    start_route_level start=drilldown 编排 + started_qa 显式幂等映射（ORCH-2）/
    _drilldown_via_qa 测试 seam 只读复用 routes_qa._pipeline_for）
  - 路线端点（GET /learning/projects/{id}/route 404=未规划合法态；POST …/levels/{n}/start
    409/422 换算）
  - 前端 ProjectRoutePanel（层级卡/状态徽标/概念 chip/teaser+pretest 展示/L4 learner 自拟输入/
    整体进度）+ client.js 2 包装 + TreeView routeLevelStart 事件树内生长（SSE）
affects:
  - phase-6: payload JSONB 扩展位（checkpoint_qids/remediation 零迁移可加）、
    derive_level_status 单点换 checkpoint 规则（3 题 ≥2 对）、status 枚举不含 P5 临时语义、
    planner 列区分路线来源 —— RTE-04/05 数据模型兼容位全部就绪
  - 路线 GET 404 噪声已由前端 404→null→「路线规划中…」文案吸收（无轮询风暴）
tech-stack:
  added: []   # 零新依赖：fastapi/sqlalchemy/JSONB/React 既有栈
  patterns: [钳制而非拒收（LLM 输出归一单点实现 R1–R5 帽）,
    测试 seam（_drilldown_via_qa 只读复用 routes_qa 全套 drilldown 语义）,
    payload JSONB 整体重赋值（expire_on_commit=False 纪律）,
    会话三段切分（读块→fork→写块，sqlite 嵌套写锁规避）,
    opt-in DB 集成测试（P5_DB_TESTS=1）, 事件总线驱动树内生长（与 ConceptGraph 同构）]
key-files:
  created:
    - growth-agent-integrated/backend/migrations/011_route_payload.sql
    - growth-agent-integrated/backend/app/ingest/route_planner.py
    - growth-agent-integrated/backend/app/learning/route_service.py
    - growth-agent-integrated/backend/tests/test_route_planner.py（8 例）
    - growth-agent-integrated/backend/tests/test_route_plan_stage.py（3 例）
    - growth-agent-integrated/backend/tests/test_route_api.py（11 例）
    - growth-agent-integrated/backend/tests/test_route_pg.py（2 例 opt-in）
    - growth-agent-integrated/frontend/src/components/ProjectRoutePanel.jsx
  modified:
    - growth-agent-integrated/backend/app/models/tables.py（仅追加 2 mapped_column）
    - growth-agent-integrated/backend/app/ingest/runner.py（仅 planning 分支 + _stage_planning +
      模块 docstring 1 行同步 + _stage_stub 注释 1 行）
    - growth-agent-integrated/backend/app/api/routes_learning.py（尾部追加 37 行，零删除行）
    - growth-agent-integrated/frontend/src/api/client.js（尾部追加 29 行，零删除行）
    - growth-agent-integrated/frontend/src/components/TreeView.jsx（追加 26 行，零删除行）
    - growth-agent-integrated/backend/tests/test_ingest_runner.py（3 处 P4 桩契约断言同步
      P5 接管，见偏差 #2）
decisions:
  - 解析器改用 app.ingest.llm_gateway.parse_json_array（计划字面 _parse_items_lenient 只保留
    含 "name" 键的项 —— P4 偏差 #2 明文 —— 路线层数组必被滤空恒落模板）；gateway 解析器
    委托优先 + 通用容错路径，且同属 ingest 包（「ingest 唯一触点」约定不破坏）
  - plan 阶段 LLM 调用按计划设计为独立 1 次 complete_text（ARCHITECTURE S7），不入 P4 的
    ingest BudgetLedger（账本 scope = S4–S6）；P4 记账口径断言同步为 fake 总调用 −1 = 账本
  - start 编排会话三段切分（读块→fork→写块）：单块内读事务持锁期间嵌套 fork 写会话，
    sqlite 非 WAL 下有 BUSY 风险 —— 计划「一个 session 落链」的落库仍单块，仅与读块分离
  - 幂等回读走 DB 行（started_qa 映射命中后读 qa_step），fake seam 照 fork_child 语义真实
    落一行 QAStep —— 保证幂等/父锚链条与真实 fork 行为一致
  - L4 learner 主线覆写仅在 role=='primary' 生效（R2），前端渲染输入框替代点击（空输入禁用）
metrics:
  duration: 45min
  completed: 2026-11-04
actuals:
  tokens: 31300   # chars/4 over realized diff（125191 chars, 14 files, 2373+/12-）
  tasks: 6
  commits: 6      # MEASURED: git rev-list --count 6f0d096..8bcc572
  plan_head_before: 6f0d09675b2cdf97e387b2513f61f0bcd0c99887
  plan_head_after: 8bcc5728793a4e7864cc5fdbd6a4798926382fb7
status: complete
---

# Phase 5 Plan 01: 探索路线（由浅入深引导） Summary

导入完成后 planning 阶段自动生成 LEARNING-SCIENCE R1–R5 四层探索路线（LLM 规划 1 次调用 + validator 钳制 + LLM 全灭静态模板兜底，planner 列留痕）；GET route / POST start=drilldown 端点复用 fork_child/SSE 全套（routes_qa 零编辑），started_qa 显式映射幂等；前端 ProjectRoutePanel 层级卡（未开始/进行中/已通过徽标 + 整体进度）点击问题即树内生长，L4 主线学习者自拟。LLM 不可达时路线永远可生成（真栈 E2E 实证 planner='template' 4 层全题非空）。

## Tasks Delivered

| Task | 内容 | Commit | 结果 |
|------|------|--------|------|
| 1 | migration 011（payload JSONB + planner TEXT，全幂等）+ ORM 2 列 + 往返测试 | ceca2f7 | 全绿 |
| 2 | route_planner（LLM 规划 + validator 钳制 + 模板兜底）+ 8 测试 | c9b7272 | 全绿 |
| 3 | runner planning 接线（两处追加）+ 3 测试 + P4 桩契约断言同步 | 92af3c5 | 全绿 |
| 4 | route_service（GET/start/derive）+ 端点追加段 + 11 测试 | 7cc4a49 | 全绿 |
| 5 | 前端 ProjectRoutePanel + client.js 2 函数 + TreeView 挂载/事件 | 7ecf6cc | build ✓ 门 ✓ |
| 6 | 收口验证（全量回归 + PG16 opt-in + 迁移重放 + 真栈 E2E-2）+ test_route_pg | 8bcc572 | 见下表 |

## Verification（逐项实测输出，按计划 Verification 节顺序）

| # | 验证项 | 结果 | 输出摘录 |
|---|--------|------|---------|
| 1 | 后端全量 hermetic | PASS | `232 passed, 12 skipped in 90.79s`（P4 基线 210+10 不倒退；+20 P5 用例，+2 = 新增 PG opt-in skip；12 skipped = 6 P3 + 4 P4 + 2 P5 opt-in；2 SAWarning 为 P4 Deferred 已记录的 GC 时机性警告，非泄漏） |
| 2 | P5 焦点面 | PASS | planner+api+plan_stage → `22 passed in 10.12s`（≥15 例门：planner 8 / api 11 / plan_stage 3 / pg 2 另计） |
| 3 | LLM-down 路线仍生成（MH-2 单测面） | PASS | `test_llm_down_template_fallback` → `1 passed`；模板 4 层、L3 支线含双形状机制名、L4 主线 learner、L1 引用报告标题 |
| 4 | 幂等（MH-3） | PASS | `test_plan_route_idempotent` → `1 passed`（连跑两遍 route 1 行 / level 4 行 / 问题文本不变） |
| 5 | 前端构建 + grep 门（MH-7） | PASS | `npm run build` ✓ 12.74s 无错；client.js 门=2、routeLevelStart 合计=3（TreeView 2 + Panel 1）、ProjectRoutePanel 挂载=2；App.jsx/ConceptGraph/ReadingPane 零改动 |
| 6 | opt-in PG16（MH-8） | PASS | `P5_DB_TESTS=1 pytest tests/test_route_pg.py` → `2 passed in 0.41s`（011 连跑两次 + information_schema 双列 + PG JSONB 全形状往返） |
| 7 | 迁移幂等重放（MH-8） | PASS | dev_test_stack.sh ×2 轮：日志「迁移已应用(幂等): 011_route_payload.sql」×2、「迁移失败」×0 |
| 8a | 真栈 E2E-2（LLM 全灭） | PASS | dummy key 导入 mini_repo → done（S4-S6 全兜底，llm_calls_used=11 全降级）→ GET route：`"planner":"template"`、4 层、14 题全非空、cap=500/500/800/800、类型全在 R4 矩阵；planning progress=`done(template)` |
| 8b | 真栈 start=drilldown 链 | PASS | POST start L1 → fork 子层（parent=L0 根 qa_step）→ L1 pending→active、root_qa_id/started_at/started_qa 落库；重放同题 → 同 qa_id + already_started=true；start L2 → parent=L1 root 链式成立 |
| 8c | 真栈 E2E-1（真 key + UI 三态） | DEFERRED | 本地无真实 LLM_API_KEY（轮换中，dummy .env.local）——与 P4 同因同解：fake_llm 全链路（test_plan_stage_full_run：全链 S1–S7 done(template)+4 层）+ E2E-2 全兜底真栈证据 + 8b 真栈 drilldown 三层覆盖；UI 三态（徽标/进度条视觉）留待 key 恢复后人工复核 |

**领地门禁：** `git diff --name-only 6f0d096..HEAD` 对照禁改清单（llm_gateway/summarizer/synthesizer/extractor.py、retrieval.py、embedder.py、routes_qa.py、qastep/**、learning/service.py、migrations 001-010、App.jsx/ConceptGraph.jsx/ReadingPane.jsx、mcp-server）——零触碰。工作区现存 retrieval.py/routes_cards.py/memory/**/test_cards_schedule.py 等未提交改动系并行工作所留，P5 未触碰；全量套件中该并行测试文件亦全绿（0 失败，无需上报）。

## Deviations from Plan

1. **[Mechanical] 路线解析器：`_parse_items_lenient` → `llm_gateway.parse_json_array`**
   - **Found during:** Task 2
   - **Issue:** 计划字面复用 learning.service._parse_items_lenient，但其只保留含 "name" 键的项（概念精判契约；P4 SUMMARY 偏差 #2 明文记录）—— 路线层 dict（level_index/title/questions）无 name 键，必被整体滤空 → LLM 路线恒落模板，MH-1 结构性不可达。
   - **Fix:** 改用 ingest 包自有 llm_gateway.parse_json_array（委托 _parse_items_lenient 优先 + 通用容错路径兜底，P4 为批摘要同类问题已建）；零新依赖、同包约定不破坏。
   - **Files modified:** app/ingest/route_planner.py；**Commit:** c9b7272

2. **[Mechanical] P4 桩契约断言同步（test_ingest_runner.py 3 处）**
   - **Found during:** Task 3
   - **Issue:** 计划要求「不改既有测试文件」且「test_ingest_runner.py 全绿」，但 planning 变真实阶段（本计划 Task 3 的设计目标、P4 SUMMARY 明文接口承诺「skipped_phase5 桩，P5 接管」）使 3 处桩断言必然转红：noop 测试（planning==skipped_phase5+零行）、炸弹全链（同断言）、记账口径（fake 总调用=账本）与预算帽（≤6）。
   - **Fix:** 最小同步：noop→test_planning_stage_real（done(...)+1 route+4 level）；炸弹链 planning 改断言 done(template)（同时验证 MH-4 降级）；记账断言改 `fake_llm.calls - 1 == llm_calls_used`、帽 ≤7（+1 = planning 独立调用，见 #3）。P4 断言面其余零改动。
   - **Files modified:** tests/test_ingest_runner.py；**Commit:** 92af3c5

3. **[Mechanical·计划明文] planning 的 1 次 complete_text 不入 ingest BudgetLedger**
   - **Found during:** Task 3
   - **Issue:** P4 记账断言为项目级口径「complete_text 次数=账本」，planning 新增调用后差 1。计划 LLM 预算节明文「plan 阶段 1 次 complete_text（ARCHITECTURE S7）」且未给 plan_route 接 ctx/ledger —— 账本 scope 按 P4 设计停留在 S4–S6。
   - **Fix:** 保持 plan_route 独立调用（重试 ≤2/2s 退避/空正文重试照 _llm_refine_concepts 范本），仅在 P4 断言面按 #2 口径同步；预算帽本身未破（每次导入 planning 恰 1 次有界调用）。
   - **Commit:** 92af3c5

4. **[Rule 3] start_route_level 会话三段切分（读块→fork→写块）**
   - **Found during:** Task 4
   - **Issue:** 计划「调 _drilldown_via_qa → 落链（一个 session）」若实现为单 session 块，则读事务持锁期间 fork_child 的独立写会话在 sqlite 非 WAL 下有 BUSY 死锁风险（session_scope 事务到块尾才提交）。
   - **Fix:** 拆为 读块（404/409 链+幂等+父锚）→ fork（自持会话）→ 写块（root_qa_id/started_at/payload 整体重赋值单块）；计划要求的「落链一个 session」语义保留在写块。
   - **Files modified:** app/learning/route_service.py；**Commit:** 7cc4a49

5. **[Rule 1] 测试 fake seam 照 fork_child 语义真实落行**
   - **Found during:** Task 4
   - **Issue:** 初版 fake seam 只返回罐头 qa_id 不落库 → 幂等回读（读 qa_step 行）与 L2 父锚（父行必须存在）两条真实链路测不出/假红。
   - **Fix:** fake seam 插入真实 QAStep 子行（session/depth/material 继承），与 fork_child 行为一致；11 用例全绿。
   - **Files modified:** tests/test_route_api.py；**Commit:** 7cc4a49

6. **[Mechanical] runner 模块 docstring 与 _stage_stub 注释各 1 行同步**
   - **Found during:** Task 3
   - **Issue:** 合并协议「除两处追加外一个字符都不动」，但 docstring「S7 planning 仍为桩（skipped_phase5）」与 stub docstring「planning 传 tag='skipped_phase5'」接线后成为不实陈述。
   - **Fix:** 仅改这两行注释陈述（无代码语义变化）；其余 P4 分支逐字未动。
   - **Commit:** 92af3c5

7. **[Mechanical] LLM 重试退避提为 `_RETRY_BACKOFF_S` 模块常量（默认 2.0s）**
   - **Found during:** Task 2
   - **Issue:** 计划字面 `await asyncio.sleep(2)` 使 3 次重试的兜底测试固定 +4s。
   - **Fix:** 常量化（生产值不变），测试 monkeypatch 为 0 提速；行为逐字节一致。
   - **Commit:** c9b7272

## Auth Gates

None.（全程无认证错误；LLM 网关走 dummy key 降级路径，属计划设计的兜底信号而非门。）

## Known Stubs

None.（grep 全部新建文件无 TODO/FIXME/placeholder/coming-soon；唯一 placeholder 命中为
L4 输入框的 HTML placeholder 属性，属 UI 文案非占位实现。）

## Deferred Items

- **真栈 E2E-1（真 key + 前端 UI 三态人工复核）**：待 LLM_API_KEY 轮换完成后按计划 Task 6
  第 4 条序列复跑（上传 → 七阶段 → 4 层卡 → 点 L1 主线 → SSE 树内生长 → ReadingPane 勾选
  → L1 翻「已通过」→ L2 409/200 两态）。当前等价覆盖：fake_llm 全链路 hermetic + E2E-2
  真栈全兜底 + 真栈 drilldown/idempotent/L2 链式三项 curl 实证。
- **2 处 SAWarning（non-checked-in connection）**：P4 Deferred 遗留（GC 时机性，非泄漏），
  本阶段新增代码未引入新警告实例，维持 P4 的排查约定留待 P6 顺手处理。
- **前端阶段副标「· 即将可用」文案**：P4 Deferred 遗留（归 P6 概念图视图收口时刷新），
  planning 阶段标签「路线」已随 P5 真实接线生效。

## Self-Check: PASSED

- 6 个 commit 均可查（ceca2f7/c9b7272/92af3c5/7cc4a49/7ecf6cc/8bcc572），
  `git rev-list --count 6f0d096..8bcc572` = 6，与 actuals.commits 一致。
- 8 个新建文件 + 6 个修改文件均存在且已提交；领地门禁 diff 对照通过（见 Verification 表）。
- 全量套件最终态：232 passed, 12 skipped（hermetic）；P5_DB_TESTS=1 下 route_pg 2 passed。
- 测试栈已停干净（:8100/:5266 无监听，netstat 复核为空）。
