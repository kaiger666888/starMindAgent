# Project Research Summary

**Project:** starMindAgent (sMA)
**Date:** 2026-11-03
**Milestone:** 工程导入 → 概念探索知识库（codebase-to-concept-kb）
**研究文件:** STACK.md / FEATURES.md / ARCHITECTURE.md / LEARNING-SCIENCE.md / PITFALLS.md
**Confidence:** HIGH（SiliconFlow 批量上限、asyncpg register_vector listener 两处为 MEDIUM，见文末缺口）

## Executive Summary

本里程碑要给 sMA 增加的核心能力是：把一个代码工程导入，自动解析成「可概念探索的知识库」——分层摘要出工程全景，关键概念/技术手段进入现有三态概念图，并生成一条由浅入深的引导探索路线。竞品调研（14 个产品 + 5 篇论文）确认：repo→wiki 赛道（DeepWiki、CodeWiki、Repomix）已很拥挤但**全部止步于文档/图，没有一家做教学**；sMA 的「概念图 + QA 探索树 + SRS 复习 + 学习画像」组合是零实现的真实空位。护城河必须建在学习闭环上——Bloop、CodeSee 两个前车之鉴证明纯理解工具活不下去。

推荐路线：**架构研究已给出确切集成设计**——project = 一份特殊 learning_material + 1:1 code_project 元数据表，综合报告存 material.content 使上下文注入/渲染/下钻三条链路零改动复用；7 阶段幂等摄取管线（walking→chunking→embedding→summarizing→synthesizing→extracting→planning），每个 LLM 阶段都有非 LLM 兜底；探索路线直接架设在现有 drilldown 机制上。技术栈新增依赖仅 4 个轻量包（tree-sitter-language-pack / pgvector / pathspec / tree-sitter），embedding 用 bge-m3（1024 维，与已有 vector(1024) schema 完美匹配）。

最大风险不在功能而在运维面：**LLM 成本爆炸**（全仓逐文件摘要 ≈111 小时，必须分层采样 + 预算硬上限）、**长任务孤儿化**（dev 脚本默认 --reload，状态必须全落 DB）、**敏感文件入库**（本仓库 dev_test_stack.sh:64 就有硬编码 API key，导入自举即复现）、**迁移永不执行**（dev_test_stack.sh 门控会让 010 迁移 dead-on-arrival）。这四项都有具体预防方案（见 PITFALLS.md），应直接写成需求验收标准。

## Key Findings

### Stack（来自 STACK.md）

- **代码分块用 tree-sitter + `tree-sitter-language-pack`（>=1.23）**：AST 顶层 function/class 成块、语法容错永不抛异常；预编译 win_amd64 wheel、372 语言。弃用已停更的 tree-sitter-languages。尺寸对齐 bge-m3：≤1600 字符/块、函数/类尽量整块、超限 leaf 按字符二次切分。
- **Embedding 首选 SiliconFlow `BAAI/bge-m3`**（OpenAI 兼容 /v1/embeddings，1024 维，社区普遍报告免费；批量上限 32 需可配置自适应），回退链 Ollama（同一客户端换 base_url）→ sentence-transformers（本网络需 HF_ENDPOINT=hf-mirror.com）；客户端统一 L2 归一化（幂等）。
- **pgvector 0.5.1 SQLAlchemy `VECTOR(1024)`** 覆盖 async 场景：ORM 直接赋 Python list，**无需 register_vector**；裸 SQL 必须 `CAST(:q AS vector)` + `'[0.1,...]'` 字符串字面量，否则 asyncpg 报 invalid input。
- **过滤与 zip 安全纯 Python**：`pathspec.GitIgnoreSpec`（gitwildmatch，尊重仓库自带 .gitignore）+ 标准 zipfile 自研 safe_members（zip-bomb 累计上限 / 条目数 / 拒绝符号链接 / GBK 文件名修复）；zip-slip 已被 CPython extractall 缓解，真正的坑是 bomb 与编码。
- **新增 requirements 仅 4 个轻量包**：pgvector / tree-sitter / tree-sitter-language-pack / pathspec；torch 系全部列为可选。
- **三条红线**：查询与入库 embed_model 必须一致（查询永远带 `WHERE embed_model = :model`）；extractall 前必过 safe_members；向量测试必须打真实 PG16（aiosqlite 不支持 vector）。

### Features（来自 FEATURES.md）

- **Table stakes（缺了就不像话）**：工程导入（zip/本地目录）、文件树、逐文件/模块摘要、架构总览、Mermaid 架构图、词汇搜索（已有 ripgrep）、**可点击的 `source_path:line` 证据锚点**（DeepWiki/OnBoard 都把接地当第一卖点，缺了答案当场不被信任）、SSE 流式（已有）、大仓库降级分档、用户可引导解析（`sma.import.json` 等价 DeepWiki `.devin/wiki.json`）。
- **Differentiators（护城河，按含金量）**：由浅入深引导路线（仅 OnBoard 有 reading paths 且无掌握度追踪，企业付费）、概念图三态视图（调研零同类）、QA 探索树（DeepWiki Ask 是平铺无树）、掌握度 + 学习画像、SRS 记忆卡片、学习语义 MCP（现有 MCP 都只暴露文档检索）。
- **Anti-features（明确不做）**：repo 打包器（Repomix/gitingest 免费红海）、全量语义索引/CPG（Cursor 2026 已弃 embedding 转 grep + agentic 检索，验证 Out-of-Scope）、IDE 插件、对标 DeepWiki 的 wiki 站点、实时同步、协作、画布编辑器。
- **分层 zoom 是行业共识**：C4（system→container→component→code）、DeepWiki 父子页面、OnBoard subsystems→workflows→entry points 全部收敛到「全景 → 子系统 → 机制 → 代码」——直接验证 sMA 的 L1→L4 路线设计。
- **两个前车之鉴**：Bloop（9.5k star，归档转型）、CodeSee（收购后下线）——共性是纯理解/可视化、无学习闭环、无工作流嵌入。学习闭环（探索→掌握→复习）是必须反复强化的主叙事。
- bge-m3 混合检索定位为**增强项而非立身之本**（可降级可替换）；价值必须落在解析后的概念层，不与免费打包器竞争。

### Architecture（来自 ARCHITECTURE.md）

- **核心支点：project = 一份特殊 learning_material + 1:1 `code_project` 元数据表**。综合报告存为 material.content，`routes_qa.py` 3 处上下文注入与 L0 渲染链路**零改动**复用；qa_step.material_id 继承使项目探索树与现有机制完全同构。
- **Migration 010（确切 DDL 已给出）**：`code_project`（11 态状态机 + stage_progress/stats JSONB + session_id）、`project_file`（sha1 断点续传 + is_summarized）、`project_module`、`explore_route`、`explore_route_level`；knowledge_chunk 增 module_path/symbol_name 两列（表来自 009，HNSW 索引已建）。
- **7 阶段幂等管线**：walking → chunking → embedding → summarizing → synthesizing → extracting → planning；IngestRunner 单例（get_harness 同款模式），协作式取消、sha1 续传、状态/进度全落 DB。不复用 harness.WorkerPool 类（它面向大量同质单件任务），复用其设计模式。
- **混合检索升级 `get_material_context_detail`（签名不变，3 个调用点零改动）**：词法腿（jieba，总是可用）+ 向量腿（配置了 embedder 才有），RRF k=60 融合（pgvector 官方示例核实）。双轮分工：chunks 定位模块，ripgrep（现有 code_query）拉真实代码。
- **路线 = 现有下钻机制的导轨而非围栏**：level start = 对上一层根 qa_step 做 drilldown（复用 fork_child/SSE/概念链压缩）；完成度由 checked/understood 派生，**无新写路径**；target_concept_names 冗余列防概念 merge 后 ids 失效。
- **每个 LLM 阶段都有非 LLM 兜底**：模块摘要失败→docstring 启发式；报告失败→模板拼装（技术栈 + 模块清单表格）；概念失败→fallback_top；路线失败→静态 3 层模板。learning_material.content 永不为空。
- **前端最小触达**：只改 TreeView + client.js（+8 函数），新增 ProjectRoutePanel 组件；ConceptGraph **零改动**（domain_graph 边 origin 从未被写入过，导入管线首次填充永远为空的第三 tab）。
- **依赖增量存在分歧点**：ARCHITECTURE 主张零新 pip 依赖（向量走 CAST 字面量 SQL），STACK 主张引入 pgvector 包走 ORM——两条路都已验证可行，规划时二选一即可（都避开了 asyncpg 绑定坑）。

### Learning Science（来自 LEARNING-SCIENCE.md）

- **4 级路线规格（R1–R10，即需求规格）**：L1 全景鸟瞰 → L2 架构地图 → L3 关键机制 → L4 细节精通；复用现有探索树 depth 6，留 2 层给自愿下钻（fork）。理论依据：Ausubel advance organizer + progressive differentiation + Brooks top-down 模型 + Sillito 实证——**自底向上起步是头号反模式**。
- **硬上限（hard caps）**：每层新概念 **≤4**（Cowan 2001 的 4 组块，非 Miller 7±2；硬上限 5 须分组）；每级 **3–5** 个引导问题（1 主线 + 2–4 支线）；答案 L1/L2 **≤500 字**、L3/L4 **≤800 字**（≥2 个分节标题）；代码 **≤2 块 × ≤30 行**且注释行内锚定（split-attention 禁止代码/解释分离布局）。
- **问题类型按级分配**：what/where（L1–L2）→ how（L2–L3）→ why（L2 末–L4）→ tradeoff/what-if + **学习者自拟问题**（L4，ICAP 最高层）；映射 Sillito 四组问题 + 程序理解模型（Pennington/von Mayrhauser）。
- **排序规则**：层间 progressive differentiation——L1 expository organizer 开场，L2+ comparative 开场且**第一段必须引用上一级已通过的概念**（个性化锚定）；层内 dependency-first（模块依赖图拓扑排序，先主流程 entry→core 后周边）；级尾固定 1 条 curiosity gap 预告题（中等熟悉度缺口感最大）；级首 1 道 pretest（UI 明示「答错就是任务」）。
- **Checkpoint = 检索练习而非确认弹窗**（testing effect，Dunlosky 2013 两项 high utility 之一）：每级 **3 题**（识别题 / 自解释题 rubric 评分 / 追踪题——reachability 问题产品化），**≥2 对 → 级 mastered**；不锁死路线（ZPD 指南非闸门），失败生成 remediation fork（不占自由层预算）后换题重测。
- **Guidance fading（expertise reversal 防护）**：L1–L2 强支架 → L3 faded worked example（前半完整带读、末段留 1–2 处自解释留白）→ L4 学习者自拟；可操作判据：**连续 2 级 checkpoint 一次通过 → 下一级自动降档**（完整答案→骨架）。
- **记忆卡片**：全路线 **12–17 张**（L1:2 / L2:3–4 / L3:4–6 / L4:3–5），卡面=问题（question-first，generation effect）、卡背=命题式答案（概念—连接词→概念，Novak 规范）+ `path#symbol` 代码证据指针；名词 fact cloze 是反模式。间隔沿用 streak-3 机制，可调则 D1→D2→D4。
- **概念图 = 导航与进度面板，不是学习设备**（Karpicke & Blunt 2011, Science：检索练习优于概念图学习）：每级一个 focus-question 过滤视图 **≤30 节点** + 1-hop 边；cross-links 仅 L4 开启（integrative reconciliation）；学习闭环靠 checkpoint/卡片。

### Pitfalls（来自 PITFALLS.md）

- **R1 LLM 成本爆炸（高 × 几乎必然）**：5k 文件全仓逐文件摘要 ≈ 111 小时串行（实测 ~80s/次）——静态优先（分块/embedding 零 LLM）、文件重要性排序（import 图度数 + README/路径深度启发式，top-N 才进 LLM）、预算硬上限（import_max_llm_calls=50 / max_files=200 / 单文件 256KB）、摘要缓存 key=(model, temperature, prompt_version, sha256)、map-reduce 批摘要压到 ~25 次。
- **R3 长任务孤儿化（dev 默认 --reload）**：状态必须全落 DB（import 表 + 心跳 + 启动回收 interrupted 任务，复用 BackfillQueue 模式）；入口立即 202 + id 返回，**绝不在请求内 await 整个流程**（现状 import_markdown 模式照搬必超时）；文件粒度 sha1 断点续跑天然幂等。
- **R4 敏感文件入库（高，本仓库可自举复现）**：dev_test_stack.sh:64 有硬编码 LLM_API_KEY——文件名 denylist（.env*/**.pem/id_rsa*…）+ 内容正则 REDACT 后才入 chunk/embedding/prompt；**立即 rotate 该 key**（与导入无关也应做）+ 补根 .gitignore。
- **R5 迁移门控（dead-on-arrival）**：dev_test_stack.sh 仅在 qa_session 不存在时跑迁移，010 在任何现有库上**永不执行**——010 全幂等（IF NOT EXISTS 系）+ 脚本改为始终执行；新迁移手写 SQL 绝不拷 pg_dump（\restrict 伪指令坑）。
- **R6 概念爆炸 + MockEmbedder.recall 字母序 LIMIT 96 缺陷**：节点多时相似概念因字母序永远遇不上——导入概念硬配额（~40）+ 候选预归一去重 + 单次聚类 LLM 调用；domain_tag='project:<slug>' 隔离跨项目；recall 去掉字母序截断（中期 concept_node 向量化 recall，bge-m3 多语特性顺带解决中英同义归一）。
- **R2/R16 事件循环阻塞与限流**：jieba 初始化与 extract_tags 全同步——一律 asyncio.to_thread + lifespan 预热；LLM 调用统一 Semaphore(2) + 429/Retry-After 指数退避（任务转 paused 可恢复而非 failed）；修 OpenAICompatibleBackend.complete_text（无 raise_for_status、无重试、无 temperature，与 AnthropicBackend 行为不对称）。
- **R14/R11 sqlite 兜底与向量绑定**：ORM 向量列必须 `VECTOR(1024).with_variant(JSON, "sqlite")`，否则 create_all 直接崩、免 PG 测试路径全灭；asyncpg register_vector 需每连接注册（listener 方案需 spike），兜底是 CAST(:emb AS vector) 字符串字面量；首个 embedding 维度断言 1024 fail-fast。
- **R12 前端大图冻结**：get_graph/get_global_graph 均无 LIMIT，导入后全局图上千节点 cose 布局卡死——服务端 cap（session 150 / global 300）+ truncated 标记；>300 节点 animate:false，>800 列表降级。

## Implications for Roadmap

基于研究，建议 6 个 Phase（依赖关系：数据地基 → 摄取骨架 → [embedding 与 LLM 提炼可并行] → 路线 → 学习闭环）：

1. **Phase 1 — 数据地基与前置加固**（一切的前置）：migration 010（全幂等 DDL 已在 ARCHITECTURE.md 给出）+ 6 个 ORM（KnowledgeChunk 向量列走 sqlite variant）+ config 预算字段 + dev_test_stack.sh 迁移门控修复 + requirements 补 httpx（pgvector 按选型）+ rotate 泄漏 key + 修 complete_text（raise_for_status/退避/显式 temperature）。**验证门**：010 在已有 PG16 库重复执行幂等；sqlite create_all 不崩。
2. **Phase 2 — 摄取管线骨架（零 LLM）**：walker（zip 安全 + pathspec 过滤 + 解码链 utf-8→utf-8-sig→gb18030→replace + sha1 + posix 相对路径）+ chunker + IngestRunner 状态机 + import 端点（202 + 轮询）+ 前端导入按钮。**内部可并行**：walker / chunker / runner / 前端四条线互不依赖。**验证门**：导入真实仓库 → chunk 全落 DB、零 LLM 调用；--reload 重启后 retry 续传不重做。
3. **Phase 3 — Embedding 与混合检索**（依赖 Phase 2 的 chunks；与 Phase 4 可并行）：EmbeddingBackend 协议 + NullEmbedder 默认 + bge-m3 客户端（32/批 + Semaphore(4) + 退避）+ get_material_context_detail 混合改造（词法腿独立可用）。**验证门（spike）**：SiliconFlow bge-m3 可用性与 1024 维断言；asyncpg 向量绑定方案（register_vector listener vs CAST 字面量）二选一落地；未配置 embedder 时检索自动退词法。
4. **Phase 4 — LLM 分层提炼（依赖 chunker；概念抽取依赖摘要）**：文件重要性排序 + 模块聚合摘要 → 全景报告（复用 import_markdown 落库路径）→ 概念抽取入图（配额 + 预去重 + domain_tag 隔离 + domain_graph 边首次填充）。**验证门**：import_max_llm_calls 硬上限生效；每个 LLM 失败点的非 LLM 兜底产物非空；golden_concept_clusters（108 对）复测抽取质量。
5. **Phase 5 — 探索路线（依赖 Phase 4 的概念与报告）**：route_planner（LEARNING-SCIENCE R1–R5 即需求规格：4 级、≤4 概念/层、3–5 问题/级、pretest + curiosity gap、dependency-first）+ start-route 端点（drilldown 复用）+ ProjectRoutePanel 前端。**验证门**：route LLM 失败退静态模板仍可生成；层 start 实际产出 QA 子层且 SSE 正常。
6. **Phase 6 — 学习闭环与打磨**：checkpoint 3 题制（R6）+ 记忆卡片按级配额与命题卡（R7）+ 画像 route_mastery 与 fading 判据（R8）+ 概念图 focus-question 过滤视图 ≤30 节点（R9）+ 证据锚点 chip（`path:line` 可点击跳阅读区）+ 4 个 MCP 工具（import_project / get_project_status / get_project_route / start_route_level）+ 图 cap/降级。

**研究建议写进需求的验收标准（研究共识，非可选项）**：embed_model 一致性红线（查询永远带 embed_model 过滤，换模型=重嵌入）；混合检索可降级纯词法（sqlite 亦然）；概念配额 + 预去重 + domain_tag 隔离；secret 文件名/内容双重 REDACT；import_max_files / max_llm_calls / max_total_bytes / file_size_cap 预算帽；长任务状态全落 DB + 心跳 + 启动回收；sqlite fallback（with_variant）必须保留；迁移 010 幂等 + 脚本始终执行；证据锚点（Table Stakes 但依赖分块元数据，应与 Phase 2 同期落地而非最后补）。

**Research Flags**：Phase 3 需要 `/gsd:plan-phase --research-phase`（embedder 网络可用性 + asyncpg 绑定 spike）；Phase 5/6 前端集成建议轻量计划但无需正式研究（TreeView/SSE/事件总线模式已有先例）；Phase 1/2 的模式已被研究写透（DDL/签名/算法级），跳过研究直接计划。

**Confidence 与缺口**：Stack HIGH（PyPI 元数据/官方源码/模型卡多源核验）；Features HIGH（14 产品 + 5 论文一手抓取，OnBoard 为 MEDIUM 单源）；Architecture HIGH（现有代码通读后的集成设计）；Learning Science HIGH/MEDIUM（理论 DOI 双源核验，Route 规格为理论综合）；Pitfalls 外部事实 HIGH、预防方案 MEDIUM。**待规划期解决**：① pgvector 包 vs 字面量 SQL 选型（二选一，都可行）；② SiliconFlow 免费额度与批量上限（实现按可配置 + 4xx 自适应减半）；③ L0 报告质量对体验的影响需真实仓库试跑验证（DeepWiki 学术评测仅 64 分，自动生成的架构文档天然粗糙——已有概念合并/撤销机制兜底）。

## Sources

### STACK.md（最承重的 5 项）
- tree-sitter-language-pack 1.23.1 PyPI 元数据（win_amd64 wheel / 372 语言）: https://pypi.org/pypi/tree-sitter-language-pack/json
- LlamaIndex CodeSplitter 源码（分块算法与默认值，自研精简版的蓝本）: https://github.com/run-llama/llama_index/blob/main/llama-index-core/llama_index/core/node_parser/text/code.py
- pgvector-python README（SQLAlchemy VECTOR / asyncpg register 边界 / RRF 混合检索）: https://github.com/pgvector/pgvector-python
- BAAI/bge-m3 模型卡（1024 维 / 8192 token / Normalize 层，经 hf-mirror 核验）: https://hf-mirror.com/BAAI/bge-m3
- Ollama OpenAI 兼容文档（/v1/embeddings 回退链）: https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx

### FEATURES.md（最承重的 5 项）
- DeepWiki（Cognition Labs，wiki 分档成本 + wiki.json 可引导生成 + links-to-source）: https://cognition.com/blog/deepwiki
- CodeWiki（ACL 2026，学术 SOTA，质量分 68.79% vs DeepWiki 64.06%）: https://arxiv.org/abs/2510.24428
- Cursor 现行搜索文档（Instant Grep + 不存 embedding，验证混合检索为增强项）: https://cursor.com/docs/context/codebase-indexing
- SciTools OnBoard（最接近的商业同类，reading paths + Evidence 层，无掌握度）: https://scitools.com/onboard
- Bloop（归档的前车之鉴，纯理解工具无学习闭环）: https://github.com/BloopAI/bloop

### ARCHITECTURE.md（最承重的来源）
- pgvector 官方 Hybrid Search（RRF k=60 双腿融合的权威实现）: https://github.com/pgvector/pgvector
- pgvector-python hybrid_search/rrf.py 示例: https://github.com/pgvector/pgvector-python/blob/master/examples/hybrid_search/rrf.py
- CPython zipfile 文档（extractall 路径净化行为边界）: https://docs.python.org/3/library/zipfile.html
- 本地代码通读（HIGH，集成设计的直接依据）: growth-agent-integrated/backend/app/{learning/service.py, api/routes_qa.py, models/tables.py, harness/reannotation.py}、migrations/009_knowledge_chunks.sql、frontend/src/components/TreeView.jsx

### LEARNING-SCIENCE.md（最承重的 5 项）
- Cowan 2001（4 组块上限，每层 ≤4 概念的依据）: https://doi.org/10.1017/s0140525x01003922
- Sweller 2010（element interactivity，代码 = 高负荷材料的依据）: https://doi.org/10.1007/s10648-010-9128-5
- Roediger & Karpicke 2006（testing effect，checkpoint 设计依据）: https://doi.org/10.1111/j.1467-9280.2006.01693.x
- Kalyuga 2003（expertise reversal，fading 判据依据）: https://doi.org/10.1207/s15326985ep3801_4
- Sillito 2006（程序员四组问题，路线问题类型映射依据）: https://doi.org/10.1145/1181775.1181779
- Novak & Cañas 概念图规范（命题/层级/focus question/cross-links，图视图设计依据）: https://cmap.ihmc.us/docs/theory-of-concept-maps

### PITFALLS.md（最承重的来源）
- pgvector README（HNSW bulk load：先导数后建索引更快）: https://github.com/pgvector/pgvector
- pgvector-python README（asyncpg register_vector 每连接注册）: https://github.com/pgvector/pgvector-python
- Starlette formparsers 源码（文件部分 spool 无大小上限，需自设 200MB 帽）: https://github.com/encode/starlette
- 内部第一手实测记录（HIGH）：growth-agent-integrated/backend/app/learning/service.py:213-231（80s 延迟/thinking leak）、app/inference/backend.py:529-545（OOM 1210）、dev_test_stack.sh:64（硬编码 key）

---
*Research completed: 2026-11-03*
*Ready for roadmap: yes*
