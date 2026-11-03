# Roadmap: starMindAgent

## Milestones

- 🚧 **v1.0 工程导入 → 概念探索知识库** - Phases 1-6 (in progress)

## Overview

本里程碑把 starMindAgent 从「材料学习智能体」升级为「工程导入式概念探索知识库」：用户导入一个代码工程（zip / 本地目录），系统经「安全遍历 → 代码感知分块 → 真实 Embedding → LLM 分层提炼 → 概念入图 → 路线规划」的幂等管线，产出工程全景报告、工程概念图（首次填充 domain_graph 第三 tab）与一条基于认知心理学的 4 层由浅入深探索路线（L1 全景鸟瞰 → L2 架构地图 → L3 关键机制 → L4 细节精通），并打通 checkpoint / 记忆卡片 / 学习画像闭环，经 MCP 暴露给外部 agent。

结构原则：**Phase 1 数据地基先行**（migration 010 + ORM + 预算配置 + 三类运维雷区拆除，解锁一切）；之后 **Phase 2（摄取管线）与 Phase 3（Embedding + 混合检索）真并行**；Phase 4（LLM 提炼）只等 Phase 2 的 chunks，可与未完的 Phase 3 重叠；Phase 5（路线）等概念与报告就绪；Phase 6（闭环 + MCP）收口。合并点：LLM 提炼需要 chunks，路线规划需要概念，MCP 需要全部。

## Phases

**Phase Numbering:**
- Integer phases (1, 2, 3): Planned milestone work
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [ ] **Phase 1: 数据地基与前置加固** - migration 010 + 6 个 ORM + 预算配置 + 迁移门控/泄漏密钥/LLM 客户端三类雷区拆除
- [ ] **Phase 2: 摄取管线与导入体验（零 LLM）** - walker/chunker/runner/导入 API + 前端导入按钮与进度面板，工程→可检索分块全程零 LLM
- [ ] **Phase 3: Embedding 与混合检索** - bge-m3 向量写入 + hybrid RRF 检索升级 + source_path 证据锚点（可与 Phase 2 并行）
- [ ] **Phase 4: LLM 分层提炼** - 文件/模块摘要 → 工程全景报告 → 关键概念入图，硬预算约束 + 全链路非 LLM 兜底
- [ ] **Phase 5: 探索路线（由浅入深引导）** - 4 层路线规划（LEARNING-SCIENCE R1–R5 规格）+ drilldown 打通 + ProjectRoutePanel
- [ ] **Phase 6: 学习闭环与 Agent 接入** - checkpoint/记忆卡片/画像/概念图路线视图 + MCP 工具暴露

## Phase Details

### Phase 1: 数据地基与前置加固
**Goal**: 工程导入所需的全部数据结构与配置就绪且可安全重复部署——010 迁移幂等、6 个 ORM（含 sqlite 兜底）可用、导入/Embedding 预算可配置，三类已知运维雷区（迁移永不执行、硬编码密钥、LLM 客户端缺陷）拆除。
**Depends on**: Nothing (first phase)
**Requirements**: OPS-01, OPS-02
**Success Criteria** (what must be TRUE):
  1. 在已有数据的现有 PG16 库上重复执行 migrations/010_code_project.sql 不报错、不破坏现有数据；code_project / project_file / project_module / explore_route / explore_route_level 5 张新表与 knowledge_chunk 的 module_path / symbol_name 列全部就位（OPS-01）
  2. dev_test_stack.sh 在任何已有库上执行都会应用新迁移（门控修复，新迁移不再 dead-on-arrival），一键脚本仍可用；泄漏在脚本中的硬编码 API key 已 rotate 并移出仓库，根 .gitignore 补齐（OPS-01）
  3. sqlite 回退保留：create_all 不因向量列崩溃（with_variant 变体处理），现有测试套件全绿（OPS-02）
  4. 6 个 ORM 模型（CodeProject / ProjectFile / ProjectModule / ExploreRoute / ExploreRouteLevel / KnowledgeChunk）可对库读写；config.py 新增 INGEST_*（max_files / max_llm_calls / max_total_bytes 等）与 EMBEDDING_* 字段且全部可配置
  5. OpenAICompatibleBackend.complete_text 具备 raise_for_status、429/5xx 指数退避重试与显式 temperature，与 AnthropicBackend 行为对称
**Parallel**: no — 首个阶段，其产物（表结构/ORM/配置）解锁全部后续阶段
**Plans**: TBD（预期 2-3 个：010+ORM / 配置预算+门控修复+key rotate+complete_text 加固）

### Phase 2: 摄取管线与导入体验（零 LLM）
**Goal**: 用户上传工程 zip（或指定本地目录）后，工程被安全遍历、过滤、redact 并切分为可检索的 knowledge_chunk 全集——全程零 LLM 调用，进度实时可见，可取消、失败可重试、断点续传。
**Depends on**: Phase 1
**Requirements**: ING-01, ING-02, ING-03, ING-04, ING-05, CHK-01, CHK-02, CHK-03, OPS-03
**Success Criteria** (what must be TRUE):
  1. 用户上传工程 zip 或指定本地目录 → 接口立即返回 202 + project_id，导入在后台管线执行；完成后源文件全部落为 knowledge_chunk（chunk_type='code'/'doc'，含 source_path/language/module_path/symbol_name），孤立函数/类符号可被定位（ING-01, CHK-01）
  2. 导入运行中用户在前端看到实时阶段进度（当前阶段名 + 各阶段状态），进度查询接口即时返回，可一键取消（ING-02）
  3. Python/JS/TS 按 AST 顶层函数/类完整切分（函数/类体不被切断，超长块二分降级），其余主流语言行级降级，全部文件可分块可检索（CHK-02, CHK-03）
  4. .git/node_modules/venv/dist 等依赖目录、二进制与锁定文件被自动过滤；.env 等疑似密钥文件内容 redact 后才入 chunk/prompt——以本仓库自身为夹具导入不泄漏任何密钥（ING-04）
  5. 导入中断（进程重启/取消/失败）后 retry 从断点续传：sha1 相同的文件与已完成的阶段不重复执行；失败时用户看到明确的失败阶段与原因，可一键重试；服务重启后孤儿任务被识别标记（ING-03, ING-05, OPS-03）
**Parallel**: after:1 — yes，可与 Phase 3 同波并行
**Plans**: TBD（预期 4 个：walker+redact / chunker / runner+API / 前端导入体验；四条线内部可并行）

### Phase 3: Embedding 与混合检索
**Goal**: 知识分块具备真实向量语义检索，材料上下文检索升级为词法+向量混合（可降级），QA 回答注入的工程上下文携带可跳转的文件证据。
**Depends on**: Phase 1（仅需 KnowledgeChunk ORM 与 EMBEDDING_* 配置；测试用夹具直插 chunk 行，不依赖 Phase 2）
**Requirements**: EMB-01, EMB-02, EMB-03
**Success Criteria** (what must be TRUE):
  1. 导入分块批量写入 1024 维 embedding（SiliconFlow bge-m3 或 OpenAI 兼容端点，批量上限可配置自适应）；embed_model 一致性守门生效——查询永远过滤同模型行，混入旧模型向量不参与命中（EMB-01）
  2. get_material_context_detail 升级为混合检索（jieba 词法腿 + 向量腿 RRF k=60 融合），函数签名不变、现有 3 个调用点零改动（EMB-02）
  3. 未配置 embedder 或向量腿故障时检索自动退化为纯词法且结果可用；sqlite 路径同样不崩（EMB-02）
  4. QA 回答注入的工程上下文片段带 `module_path/symbol_name — 内容` 证据前缀，用户可从证据跳转到对应文件:行（EMB-03）
  5. Spike 结论落地（折叠进本阶段首个 plan）：SiliconFlow bge-m3 可用性/批量上限实测、首个 embedding 维度 1024 fail-fast 断言、asyncpg 向量绑定方案（CAST 字面量 vs register_vector listener）二选一确定并记入 PROJECT.md Key Decisions
**Parallel**: after:1 — yes，可与 Phase 2 同波并行
**Plans**: TBD（预期 3 个：spike+EmbeddingBackend / 批量写入+守门 / hybrid 检索+证据前缀）

### Phase 4: LLM 分层提炼
**Goal**: 导入的工程被 LLM 分层提炼为文件/模块摘要与工程全景报告，关键概念/技术手段/架构组件以 domain_graph origin 进入现有概念图——全程受每工程硬预算约束，每个 LLM 失败点都有非 LLM 兜底。
**Depends on**: Phase 2（需要 chunks 与 runner 阶段挂钩）
**Requirements**: SYN-01, SYN-02, SYN-03, SYN-04
**Success Criteria** (what must be TRUE):
  1. 每个重要源文件有短摘要（project_file.summary，is_summarized 断点续传），每个模块有聚合职责摘要与关键机制（project_module.mechanisms）；未进 LLM 的文件有 docstring 启发式兜底摘要非空（SYN-01）
  2. 生成工程全景报告（技术栈/架构地图/关键机制/模块清单/阅读建议）存为项目 learning_material.content：作为 L0 根层展示，且 QA 探索自动以其为上下文底座（复用现有注入链路零改动）（SYN-02）
  3. 关键概念/技术手段/架构组件进入三态概念图：origin='domain_graph'、domain_tag='project:<slug>' 跨工程隔离、概念数受配额约束且候选预去重；前端概念图第三 tab 首次出现真实内容（SYN-03）
  4. LLM 调用受每工程硬预算上限（import_max_llm_calls / max_files）约束，超限按文件重要性采样降级；摘要→docstring、报告→模板拼装、概念→fallback_top 各兜底产物非空（SYN-04）
  5. golden_concept_clusters.json（108 对标注概念）复测工程概念抽取质量不低于既有基线（SYN-03）
**Parallel**: after:2 — yes，可与尚未完成的 Phase 3 重叠执行（提炼不依赖 embedding）
**Plans**: TBD（预期 4 个：重要性排序+文件/模块摘要 / 全景报告+落库 / 概念抽取入图 / 预算帽+兜底+golden 复测）

### Phase 5: 探索路线（由浅入深引导）
**Goal**: 导入完成后自动生成基于认知心理学分层的 4 层探索路线，点击层引导问题即发起该层 QA 探索，进度可追踪——路线是现有探索树的导轨而非围栏。
**Depends on**: Phase 4（路线规划需要概念清单与全景报告）
**Requirements**: RTE-01, RTE-02, RTE-03
**Success Criteria** (what must be TRUE):
  1. 导入完成后自动生成 4 层路线（L1 全景鸟瞰→L2 架构地图→L3 关键机制→L4 细节精通），每层含引导问题（3–5 个/级）、目标概念（≤4/层）、掌握检查点，符合 LEARNING-SCIENCE.md 路线规格 R1–R5（问题类型分级映射、层内 dependency-first 排序、级尾 curiosity gap、级首 pretest）（RTE-01）
  2. 路线规划 LLM 失败时退静态模板路线，explore_route 永远可生成；target_concept_names 冗余列保证概念 merge 后前端不空白（RTE-01）
  3. 用户在路线面板（ProjectRoutePanel）查看每层状态（未开始/进行中/已通过，由 checked/understood 派生，无新写路径）与整体进度（RTE-02）
  4. 点击层引导问题即对上一层根 qa_step 发起 drilldown（复用 fork_child/SSE 流式），该层 root_qa_id 回填、回答计入路线进度；层内自由下钻走既有概念点击流程不受路线约束（RTE-03）
**Parallel**: after:4
**Plans**: TBD（预期 3 个：route_planner+静态兜底 / start-route 端点+route GET / ProjectRoutePanel）

### Phase 6: 学习闭环与 Agent 接入
**Goal**: 路线探索形成完整学习闭环——checkpoint 检索练习、命题式记忆卡片进复习系统、画像反映工程掌握度、概念图可视化路线进度——并通过 MCP 把工程导入与路线探索暴露给外部 agent。
**Depends on**: Phase 5
**Requirements**: RTE-04, RTE-05, CLO-01, CLO-02, MCP-01
**Success Criteria** (what must be TRUE):
  1. 每层末有 3 题 checkpoint（识别题/自解释题/追踪题），≥2 对标记该层已通过；未通过生成 remediation fork（不占自由下钻预算）后可换题重测，路线不锁死但显示"建议先修复"（RTE-04）
  2. 连续 2 层 checkpoint 一次通过 → 下一层引导自动降档（完整答案→骨架），fading 判据可观测（RTE-04）
  3. 路线探索产出 12–17 张命题式记忆卡片（卡面问题先行、卡背命题式答案 + path#symbol 代码证据指针、按级配额 L1:2 / L2:3–4 / L3:4–6 / L4:3–5）进入现有间隔复习系统（RTE-05）
  4. 学习画像反映 route_mastery 分层状态；概念图可视化路线进度（untouched → route-touched → mastered 节点态），每级 focus-question 过滤视图 ≤30 节点 + 1-hop 边，L4 视图开启 cross-links（CLO-01, CLO-02）
  5. MCP 暴露 import_project / get_import_status / exploration_route 工具（按研究细化为 import_project / get_project_status / get_project_route / start_route_level），外部 agent 可导入工程并按路线引导探索（MCP-01）
**Parallel**: after:5
**Plans**: TBD（预期 5 个：checkpoint / 记忆卡片 / 画像+fading / 概念图路线视图 / MCP 工具）

## Parallel Execution

```
Wave 1:  Phase 1 数据地基（migration 010 + ORM + 配置 + 运维加固）
                    │ 解锁一切
         ┌──────────┴──────────┐
Wave 2:  Phase 2 摄取管线   ∥  Phase 3 Embedding + 混合检索
         （walker/chunker/      （只依赖 Phase 1，夹具直插
           runner/API/前端）      chunk 行即可开发验证）
         └──────────┬──────────┘
                    ▼
Wave 3:  Phase 4 LLM 分层提炼（只需 Phase 2 的 chunks，可与未完的 Phase 3 重叠）
                    ▼
Wave 4:  Phase 5 探索路线（需要 Phase 4 的概念 + 报告）
                    ▼
Wave 5:  Phase 6 学习闭环 + MCP（需要路线；MCP 收口全部端点）
```

**合并点**：LLM 提炼（摘要/报告/概念/规划）需要 Phase 2 的 chunks 与 runner；路线规划需要 Phase 4 的概念与报告；MCP 需要全部端点就绪。
**前端策略**：前端触达极小（TreeView + client.js 约 100 行、ProjectRoutePanel 约 150 行、ConceptGraph 零改动），随所属功能同阶段交付（导入体验在 Phase 2、路线面板在 Phase 5、图视图在 Phase 6），不设独立前端阶段。
**Spike 策略**：embedder 可用性与 asyncpg 绑定选型折叠进 Phase 3 首个 plan，不设独立研究阶段。

## Progress

**Execution Order:**
Phases execute in numeric order with parallel waves: 1 → (2 ∥ 3) → 4 → 5 → 6

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. 数据地基与前置加固 | 0/TBD | Not started | - |
| 2. 摄取管线与导入体验（零 LLM） | 0/TBD | Not started | - |
| 3. Embedding 与混合检索 | 0/TBD | Not started | - |
| 4. LLM 分层提炼 | 0/TBD | Not started | - |
| 5. 探索路线（由浅入深引导） | 0/TBD | Not started | - |
| 6. 学习闭环与 Agent 接入 | 0/TBD | Not started | - |
