---
phase: 6-learning-loop
plan: 01
subsystem: learning-loop-mcp
tags: [checkpoint-grading, remediation, fading, route-cards, route-mastery, route-graph-overlay, mcp-tools, pg16-optin]
requires:
  - phase-5: explore_route/explore_route_level（payload JSONB started_qa 显式映射 / derive_level_status
    单点 / root_qa_id 父锚 / _drilldown_via_qa seam）、route GET 404 合法态、ProjectRoutePanel 层级卡
  - phase-4: memory_card 复习状态机（due/streak/grade）+ routes_cards due/grade 端点、
    code_project.session_id（概念图 session 种子）、七阶段导入管线
  - phase-2/3: qa_step.checked（007 列，ReadingPane 写路径）、concept_service.get_graph
    三状态视图 + ConceptGraph TIER_FILL 热色、fork_child/SSE 契约
provides:
  - route_mastery 模块（checkpoint_score 3题≥2对纯函数 / compute_fading 连续2层首轮过降档 /
    suggest_remediation / get_route_mastery 分层 open|mastered 聚合 / collect_user_route_mastery 多项目聚合）
  - route_service P6 增量（derive 换 checkpoint 规则单点 / GET 增量 checkpoint+suggest_remediation+
    failed_concepts+remediation+fading / start fading 钩子：payload 持久化 + 问句骨架后缀 /
    remediate_level 幂等补救编排）
  - route_cards 模块（CARD_QUOTAS 12–17 配额 / 卡型映射 locate|module|why|trace|tradeoff|what_if /
    证据候选构造 path#symbol / 自有 LLM 卡生成 + 兜底卡 / FK 安全插卡 + null_done 读侧幂等 /
    GET route/cards 自有序列化出口）
  - route_graph 模块（get_route_graph：种子=层目标 ∪、1-hop 双向扩展、≤30 护栏 filtered/total_before_cap、
    节点三态 mastered|route_touched|untouched + level_tags、cross-links 仅 L4、concept 包零编辑）
  - 端点追加段（POST remediate / POST+GET route/cards / GET route/graph，routes_learning 尾部零删除）
  - routes_memory 读侧合并（ProfileWithRouteResponse 本地子类 + try/except 合并块，画像读取绝不阻塞）
  - MCP 4 工具（import_project 目录/zip 双形状 + 600s 轮询 / get_project_status / get_project_route
    压缩 + 404 hint / start_route_level SSE 收口）+ _request_multipart/_poll_import_done helpers
  - 前端闭环触达（MemoryView 工程路线行 / ConceptGraph 路线 overlay：事件驱动 + 热色保留 + 描边语义 +
    4 段进度条 + 退出 chip / ProjectRoutePanel 建议修复徽标 + 补救按钮 + fading teaser 折叠 + pretest 隐藏 +
    图/生成卡片动作 / client.js 3 包装 / TreeView P4 副标后缀移除）
affects:
  - milestone-close: profile.route_mastery（SC4）、GET route 契约扩展字段、GET route/graph 契约、
    MCP 4 工具名与形状 —— v1.0 里程碑收口素材就绪；R6 完整 LLM rubric 判分 / RTE-11 路线自定义 /
    MCP-11 卡片工具留 v2（REQUIREMENTS 明文）
  - memory.cards worker 路径的哨兵 FK 潜在缺陷已上报（并行工作领地，route_cards 已先行修正同款问题）
tech-stack:
  added: []   # 零新依赖：httpx（MCP 已有）/ mcp（既有）/ fastapi/sqlalchemy/React 既有栈
  patterns: [读侧合并（route_mastery 是 DB 派生确定性状态，读时现算绕开 refresh 早退）,
    建议而非闸门（remediation 从不锁死路线，start 前置仍只是「上一层已启动」）,
    fading 三件套（payload 留痕 + GET 读侧重算真相源 + 问句骨架后缀自有 seam ORCH-4）,
    FK 安全幂等（写侧 NULL + 读侧 null_done 去重键，替代跨 FK 哨兵直插）,
    只读复用+追加段（route_graph 复用 get_graph 零编辑 concept 包；MCP 照 _request/_consume_sse 模式）,
    opt-in DB 集成测试（P6_DB_TESTS=1，照 P5 先例）]
key-files:
  created:
    - growth-agent-integrated/backend/app/learning/route_mastery.py
    - growth-agent-integrated/backend/app/learning/route_cards.py
    - growth-agent-integrated/backend/app/learning/route_graph.py
    - growth-agent-integrated/backend/migrations/012_route_cards.sql
    - growth-agent-integrated/backend/tests/test_route_checkpoint.py（9 例）
    - growth-agent-integrated/backend/tests/test_route_cards.py（9 例，含 FK 回归 1 例）
    - growth-agent-integrated/backend/tests/test_route_mastery.py（5 例）
    - growth-agent-integrated/backend/tests/test_route_graph.py（7 例）
    - growth-agent-integrated/backend/tests/test_mcp_project_tools.py（7 例 MockTransport）
    - growth-agent-integrated/backend/tests/test_phase6_pg.py（3 例 opt-in）
  modified:
    - growth-agent-integrated/backend/app/learning/route_service.py（derive 换规则单点 + GET 增量
      + start fading 钩子 + remediate_level 编排）
    - growth-agent-integrated/backend/app/api/routes_learning.py（P6 只追加段 5 端点，零删除行）
    - growth-agent-integrated/backend/app/api/routes_memory.py（ProfileWithRouteResponse 子类
      + get_profile 合并块，service.py 零触碰）
    - growth-agent-integrated/backend/app/models/tables.py（MemoryCard 仅追加 3 mapped_column）
    - growth-agent-integrated/backend/app/ingest/route_planner.py（仅 1 行重复 append 去重）
    - growth-agent-integrated/mcp-server/server.py（尾部追加 4 tool + 2 helper，既有 10 tool 逐字不动，
      git diff 零删除行）
    - growth-agent-integrated/frontend/src/api/client.js（尾部追加 3 包装，零删除行）
    - growth-agent-integrated/frontend/src/components/ProjectRoutePanel.jsx（追加徽标/折叠/动作行 +
      回调，3 删除行均为 fading 分支改造的既有 teaser/pretest 行）
    - growth-agent-integrated/frontend/src/components/ConceptGraph.jsx（追加 overlay 模式 97 行；
      仅 2 删除行 = loadGraph 注释扩充 + effect deps 增 routeData，三视图 render 主路径/VIEWS 零改动）
    - growth-agent-integrated/frontend/src/components/MemoryView.jsx（ProfileCard 追加工程路线块）
    - growth-agent-integrated/frontend/src/components/TreeView.jsx（仅删 P4 副标后缀表达式与集合）
decisions:
  - 画像合并点走「routes_memory 本地子类」路径（ProfileResponse 定义在 app/schemas 非 P6 编辑面，
    子类化 wire 契约等价）——计划预备的 fallback（独立 route-mastery 端点）未启用
  - 判分用 checked 确定性单信号（【ORCH-1】裁定）；understood 只归 CLO-02 mastered 节点态，
    不参与 checkpoint（双信号会让「3题≥2对」不可解释）
  - route_graph 的 level=N 范围语义：scope 只裁剪展示集（种子 + 1-hop）；route_state/level_tags
    是全局学习者状态（R9「属任一层」）——已掌握概念在单层视图仍显示 mastered
  - 缺省总览（level 缺省）cross_links=False：R9「cross-links 仅 L4」按字面执行，L4 focus 视图才含
    co_occurrence
  - 无概念卡写侧改直插 NULL（FK 安全）+ 读侧 null_done 去重键承担幂等；哨兵常量保留为读侧归一化
    键语义（Rule 1 修正，见偏差 #1）
metrics:
  duration: 75min   # 12:56 Task 1 首提交 → 14:11 Task 6 提交（含中断续跑；并发工作者提交交错在库）
  completed: 2026-11-04
actuals:
  tokens: 50900   # chars/4 over P6-owned 7 commits diff（203656 chars，31 files 区间含并发 4 提交）
  tasks: 6
  commits: 7      # MEASURED: P6-owned 56cbe97..34e83c2（区间总 11 = 含并行工作 4 提交交错）
  plan_head_before: ae7686e
  plan_head_after: 34e83c2
status: complete
---

# Phase 6 Plan 01: 学习闭环与 Agent 接入 Summary

路线探索形成完整学习闭环：checkpoint 3题≥2对判分（checked 单信号）+ remediation 建议不锁死 + fading 连续 2 层首轮过降档（payload 留痕 + 问句骨架后缀 + 前端折叠）；全过层按 R7 配额产 12–17 张 question-first 路线卡（path#symbol 证据指针）进既有 due 复习队列；画像 route_mastery 读侧合并进 GET profile（分项目分层状态 + fading，绝不阻塞画像读取）；概念图路线视图 ≤30 节点护栏 + 节点三态 + L4 cross-links（ConceptGraph overlay 热色保留）；外部 agent 经 MCP 4 工具完成 import_project → get_project_route → start_route_level 全链。真栈 E2E（dummy key 全兜底）实证 fading 后缀/卡片幂等/补救幂等/MCP stdio 全链。

## Tasks Delivered

| Task | 内容 | Commit | 结果 |
|------|------|--------|------|
| 1 | checkpoint 规则（3题≥2对）+ remediation + fading（route_mastery 纯函数 + route_service 单点换规则 + 端点追加）+ 9 测试 | 56cbe97 | 全绿 |
| 2 | 路线记忆卡片（migration 012 + route_cards 模块 + POST/GET 端点）+ 8 测试 | 9f58d28 | 全绿 |
| 3 | 画像 route_mastery（routes_memory 读侧合并 + MemoryView 工程路线行）+ 5 测试 | e5468e0 | 全绿 |
| 4 | 概念图路线视图（route_graph 模块 + ConceptGraph overlay + 面板徽标/折叠/动作 + client.js 3 包装）+ 7 测试 | 100969e | 全绿 |
| 5 | MCP 4 工具（import_project/status/route/start_route_level）+ 7 MockTransport 测试 | 68a15f6 | 全绿 |
| 5.5 | [Rule 1] 无概念兜底卡 FK 安全修正（写侧 NULL + null_done 读侧幂等）+ 1 回归测试 | 55b9f70 | 全绿 |
| 6 | 收口（TreeView 副标移除 + route_planner 去重 + PG16 opt-in 3 测试 + 全量回归 + 真栈 E2E） | 34e83c2 | 见下表 |

（并发工作者 4 提交 e19f4f1/1c81286/9115f7a/7b812a8 交错落库，均不属 P6 领地；P6 7 提交逐文件 add，零卷入。）

## Verification（逐项实测输出，按计划 Verification 节顺序）

| # | 验证项 | 结果 | 输出摘录 |
|---|--------|------|---------|
| 1 | 后端全量 hermetic | PASS | `273 passed, 15 skipped in 109.59s`（P5 基线 232+12 不倒退：+41 P6 用例含 FK 回归，+3 = test_phase6_pg opt-in skip；2 SAWarning 为 P4 Deferred 已记录的 GC 时机性警告） |
| 2 | P6 焦点面（MH-1..5） | PASS | checkpoint+cards+mastery+graph+mcp → `41 passed in 20.10s` |
| 3 | 并行工作测试面（协调门） | PASS | test_cards_schedule+test_profile_service+test_retrieval_logic → `28 passed`；并行改动已提交入库（1c81286/9115f7a/7b812a8），P6 零触碰其文件 |
| 4 | P5 面不倒退（derive 换规则后） | PASS | test_route_api+test_route_planner+test_route_plan_stage → `22 passed` |
| 5 | 前端构建 + grep 门（MH-6） | PASS | `npm run build` ✓ 17.52s 无错；starmind:routeGraphView 合计=4（≥2）；client.js 3 包装（=3）；MemoryView route_mastery=3（≥2）；TreeView「即将可用」=0（=0） |
| 6 | opt-in PG16（MH-8） | PASS | `P6_DB_TESTS=1 pytest tests/test_phase6_pg.py` → `3 passed` ×2 轮（012 幂等重放 ×2 + information_schema 3 新列 + 新列 MemoryCard 往返 + route_graph 真库形状） |
| 7 | 迁移幂等重放（MH-8） | PASS | `bash dev_test_stack.sh` ×2：日志「迁移已应用(幂等)」001–012 全 12 文件 ×2 轮（含 `012_route_cards.sql` 13:48:29 / 13:49:49）、「迁移失败」0 行 |
| 8 | 领地门禁（并行协调复核） | PASS | `git diff 9f58d28..HEAD` 文件清单 grep 禁改清单（memory/cards.py、routes_cards.py、memory/service.py、retrieval.py、llm_gateway/summarizer/synthesizer/extractor、routes_qa、embedder、qastep）→ 0 命中；P6 提交不含并行工作文件 |
| 9 | 真栈 E2E（dummy key 全兜底，:8100/:5266） | PASS | 见下「真栈 E2E 实录」 |
| 10 | 测试栈停干净 | PASS | kill 后 `netstat` :8100/:5266 监听计数 = 0 |

### 真栈 E2E 实录（mini_repo 导入 → 闭环主链，planner=template 全兜底）

| 步骤 | 实测 |
|------|------|
| 导入→七阶段 | `import-project-local` → done（walking/chunking/summarizing/synthesizing/extracting/planning=done(template)，embedding=skipped_phase3；concept_count=2，llm_calls_used=11 全降级） |
| checkpoint 判分 | L1 启动 q0/q1 → PATCH checked → GET route：`L1 status=passed checkpoint={'score': 2, 'total': 3, 'started_slots': [0, 1]}`；L2 同 → passed |
| fading 主路径 | GET route L3：`fading={'active': True, 'based_on': [1, 2]}`；start L3 → 问句末尾带「（引导降档：请给骨架式要点，留白细节由我补全）」+ payload.fading 落库；幂等重放同题不加后缀（单测锁定） |
| remediation | L3 再启动 1 题不勾 → suggest_remediation=True → POST remediate → `{qa_id, already_created: False, question: '补救下钻：…'}`；二次调用 `already_created: True` 同 qa_id；payload.remediation 落库；不锁死：L4 learner 自拟问题 start 仍 200 |
| 路线卡片 | POST route/cards → created=2（L1 locate / L2 module，evidence_pointer=`src/app.ts#boot`）；二次 created=0（幂等）；未 passed 层 `skipped_reason: "level_not_passed"`；素材不足记 shortfall 不硬失败 |
| due 队列 | `GET /memory/cards/users/p6e2e/due` 含 2 张路线卡，卡背末行「证据：src/app.ts#boot」可见（R10 既有端点不扩的出口约定）；P6 自有 `GET route/cards` 暴露 card_type/source_level/evidence_pointer 全字段 |
| 画像 | POST refresh（规则兜底 mastered/weak 原样）→ GET profile 响应含 `route_mastery`：L1/L2 mastered(score 2)、L3 open、`levels_passed=2`、`route_complete=false`、first_pass_streak=2 |
| route/graph | nodes=0 ≤30 ✓（模板路线 target_concept_ids 全空 → 种子空集为合法空图）、levels 4 段进度数据 ✓、缺省 cross_links=False ✓、L4 视图 cross_links=True ✓；节点三态/护栏由 hermetic 40 节点夹具证明（40→30 filtered=true） |
| MCP stdio | SMA_BACKEND=:8100 mcp 客户端 `list_tools` = 14 个（10 既有 + import_project/get_project_status/get_project_route/start_route_level）；`get_project_route` 真库返回 planner/levels checkpoint；404 情形返回 `{'error': 'route not ready', 'hint': …}` |

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] 无概念兜底卡 FK 违反静默丢卡（route_cards）**
- **Found during:** Task 6 真栈 E2E（POST route/cards created=0，shortfall 全满）
- **Issue:** `_insert_route_card` 沿计划规格把 None concept_id 映射为零值哨兵 `00000000-…` 直插——但 `memory_card.concept_id` 带 FK → concept_node，哨兵行不存在库中，FK 开启的库必然 IntegrityError → rollback → 静默丢卡（PG docker 实证 `memory_card_concept_id_fkey` 违反；sqlite `PRAGMA foreign_keys=ON` 同样）。单测未覆盖：夹具恒 seed 真实概念行（≥3 目标概念），无概念兜底锚路径从未被走到。
- **Fix:** 写侧直插 NULL（FK 不校验 NULL）；无概念卡幂等改由读侧 null_done 去重键（user + qa + concept NULL + source_level 非空）承担；哨兵常量保留读侧归一化语义。新增回归 `test_no_concept_anchor_null_insert_fk_safe`（模板路线无 UUID 概念 → 兜底卡落库 + 二次 created=0）。
- **Files modified:** app/learning/route_cards.py、tests/test_route_cards.py
- **Commit:** 55b9f70
- **上报项：** app/memory/cards.py worker 路径存在同款潜在缺陷（`_insert_card` 同款哨兵直插；无概念普通卡在 FK 库静默丢）——**并行工作领地，只上报不代修**（执行纪律 #2）。

**2. [机械适配] Task 4 承载了 MH-6 前端闭环项（计划任务清单归属缺口）**
- **Found during:** Task 4 执行时核对 MH-6 门
- **Issue:** 计划 frontmatter files_modified 把「建议修复徽标 + fading 折叠 + 生成卡片按钮 + remediate 调用 + client.js 3 包装」记为 P6 交付面，MH-6 在 Task 6 验收，但 Tasks 1/2 的 Files 清单均未列前端文件，Task 4 只列了「图」按钮——前端闭环项无任务归属。
- **Fix:** 折叠进 Task 4 提交（其本就触达同两文件）：client.js 追加 remediateRouteLevel/generateRouteCards/getProjectRouteGraph；ProjectRoutePanel 追加建议修复徽标行 + 补救按钮 + fading teaser 折叠/pretest 隐藏 + 生成卡片/图动作行。行为均按计划正文规格实现，无设计变更。

### 记录在案的裁定澄清（非偏离）

- **profile 合并路径**：走「routes_memory 本地子类 ProfileWithRouteResponse」路径（app/schemas 非 P6 编辑面）；计划预备的 fallback 独立端点未启用。
- **route_graph level=N 语义**：scope 只裁剪展示集（种子 + 1-hop）；route_state/level_tags 为全局学习者状态（R9「属任一层目标概念」字面）。单层视图内他层已掌握概念仍显示 mastered。
- **缺省总览 cross_links=False**：R9「cross-links 仅 L4」按字面执行，仅 L4 focus 视图边集含 co_occurrence。
- **get_route_mastery levels 增 `started` 标志**（计划形状超集）：前端「open 有启动=● / 其余=○」判据所需（Rule 2 最小增补）。
- **计划笔误**：mcp-server 既有 tool 数实为 10（计划写 11）；追加后共 14。

## Known Stubs

无阻塞 stub。逐项核对：
- due 复习队列不显示 evidence_pointer 列——按计划 R10 约定的出口设计（既有端点不扩，证据经卡背「证据：path#symbol」行可见 + P6 自有 GET route/cards 全字段出口），非桩。
- 模板路线（planner=template）target_concept_ids 为空 → route/graph 空图 + remediate concept_name 空串：计划明文兜底语义（「无则空串（fork_child 跳过建边不炸）」），LLM 规划路线才填充 UUID 目标概念。
- SAWarning ×2：P4 Deferred 文档化结论维持（有界尝试无效已还原，见 Deferred）。

## Deferred

1. **真栈 E2E-1（真 key + 前端视觉人工复核）**：LLM_API_KEY 仍在轮换（dummy .env.local），与 P4/P5 同因同解。当前等价覆盖：全链 hermetic 单测（fading 后缀/折叠分支/overlay 渲染分支）+ dummy key 全兜底真栈 E2E（本 SUMMARY 表 9）+ 构建与 grep 门。**待 key 恢复后人工复核**：ConceptGraph 路线 overlay 视觉（mastered 实心描边/4 段进度条）、面板「建议先修复」徽标与 teaser 折叠点击、ReadingPane 勾选后徽标翻转。
2. **app/memory/cards.py worker 哨兵 FK 潜在缺陷**：并行工作领地（禁改清单），同款修法可参照 55b9f70；建议 milestone-close 时由该文件属主处理。
3. **memory/service.py:89 `last_q` NameError 缺陷**（root_q 未命中分支引用未定义变量，应为 `last_map`）：计划并行协调节已上报，本轮复核**仍在盘上未修**（并行工作 1c81286 修的是画像校验，未触此处）——继续上报编排者，P6 不代修。
4. **SAWarning ×2（non-checked-in connection，GC 时机性）**：计划有界尝试（conftest dispose 前后 gc.collect()）实测无效（2 警告依旧），按计划退出路径还原 conftest，维持 P4/P5 文档化结论。
5. **R6 完整 LLM rubric 判分 + 参考答案落库**：研究备料（LEARNING-SCIENCE 在盘增补段），【ORCH-1】裁定 v1 用确定性 checked 判分，完整机制留 v2。
6. **route_mastery.failed_concepts → profile.weak 回流**：数据已暴露（GET route failed_concepts 字段），grade 端点钩子属并行工作领地，留 milestone-close 评估（计划源覆盖审计 PARTIAL 明文）。

## Self-Check: PASSED

- 关键文件在盘：route_mastery.py / route_cards.py / route_graph.py / 012_route_cards.sql / mcp-server/server.py（14 tools）/ 6 个测试文件 / 5 个前端改动文件 — 全部 FOUND
- 提交链：56cbe97 → 9f58d28 → e5468e0 → 100969e → 68a15f6 → 55b9f70 → 34e83c2 全部 FOUND（git log 核对）
- 测试栈：:8100/:5266 监听清零（netstat 复核 = 0）
- 领地门禁：P6 提交文件清单 grep 禁改清单 0 命中
