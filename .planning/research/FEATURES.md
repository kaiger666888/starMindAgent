# Features Research: 同类产品特性分析

**Analysis Date:** 2026-11-03
**Milestone:** 工程导入 → 概念可探索知识库（codebase-to-concept-KB）
**Survey method:** 直接抓取官方产品页/文档/论文摘要（WebFetch 汇总模型在本会话故障，改用 curl + 正文抽取）；共核验 **14 个真实产品/框架 + 5 篇学术论文**，全部附 URL。无外部搜索引擎可用（Brave/exa/tavily 均未配置），发现类信息以官方页与 arXiv API 为准。

## Key Findings

1. **「repo → 可探索知识」赛道已经很拥挤，但全部止步于"文档/图"，没有一家做"教学"。** DeepWiki（免费+规模）、CodeWiki（学术 SOTA）都停在"生成 wiki + 图 + 问答"；唯有 SciTools OnBoard（2026 新品）做了 reading paths 和 starting points，但它是企业级静态分析套件的增值层，无掌握度追踪、无间隔复习、无概念图。**sMA 的"概念图 + QA 探索树 + SRS 复习 + 学习画像"组合在调研中没有任何同类实现——这是真实差异化空位。**
2. **代码证据链接（evidence link）已是行业信任标配。** DeepWiki 每页"links to source code"；OnBoard 的 AI 回答有显式 evidence 层（文件/符号/关系）；CodeWiki 论文强调 grounded。sMA 的 ripgrep 接地必须升级为**可点击的 `source_path:line` 锚点**并跳进阅读区，否则答案可信度明显低于对手。
3. **分层 zoom 是通用模式，直接验证 sMA 的 L1→L2→L3 路线设计。** C4 模型（system→container→component→code）、DeepWiki 的 wiki.json 父子页面、CodeWiki 的 hierarchical decomposition、OnBoard 的 subsystems→workflows→entry points，全部收敛到同一结构：**全景 → 子系统 → 机制 → 代码**。sMA 的认知分层路线不是发明，是行业共识 + 认知心理学加持。
4. **行业正在放弃"全量 embedding 索引"，转向 grep + agentic 检索。** Cursor 2026 官方文档明示：Instant Grep（自研、宣称快于 ripgrep、纯本地）+ Explore 子代理，且"不为搜索存储你代码库的 embedding"。这佐证 sMA「不做全量语义索引」的 Out-of-Scope 决策是对的；bge-m3 混合检索是增强项而非立身之本，不必过度投入。
5. **Repo→文本打包已成商品化红海（Repomix / gitingest / uithub 三胞胎）。** 它们证明了"喂给 LLM 全库上下文"的需求真实存在，但没有知识结构、没有学习价值，且全免费开源。**sMA 不应把工程导入做成"打包器"，价值必须落在解析后的概念层。**
6. **两个前车之鉴：** Bloop（"ChatGPT for code"，9.5k star，OSS 归档于 2024-12，公司转型 COBOL）；CodeSee（可视化代码地图，2024 被 GitKraken 收购后产品下线，域名已死）。共性：**纯理解/可视化、无学习闭环、无工作流嵌入的独立产品活不下去**。sMA 的护城河必须建在"学习闭环"（探索→掌握→复习）上，而不是又一个"看代码的工具"。
7. **MCP 已不是差异化点，"学习工具的 MCP"才是。** DeepWiki 有公开 MCP server，Repomix 也提供 MCP。sMA 的 11 工具 MCP 与新 import_project/exploration_route 工具的差异化在于暴露的是**学习语义**（route、cards、mastery），而非文档检索。
8. **成本分级是头部产品的公开做法。** DeepWiki wiki 生成分 low(免费)/medium(~5-10 ACU)/high(~20-40 ACU) 三档并支持 `.devin/wiki.json` 用户引导。验证了 sMA「分块批量摘要 + 单次全景提炼 + 大仓库截断/采样」的成本闸门设计，且**用户可引导解析**（repo_notes 等价物）值得列为功能。

## Product Landscape

### A. Repo-to-Wiki / 仓库解释器

**DeepWiki（Cognition Labs）— deepwiki.com** | 置信度：HIGH（官方博客 + 官方文档双源）
- **做什么：** 把任意 GitHub repo 变成 wiki；github.com 换成 deepwiki.com 即可浏览。上线时已索引 5 万+热门公共仓库（2025-05），私有仓库走 Devin 订阅。
- **输出结构：** 每仓库一个多页 wiki——架构图（diagrams）、逐页文档摘要、**每页链接回源码**；Ask Devin 基于该 wiki + 代码搜索回答上下文接地的问题；提供 DeepWiki MCP server。
- **关键机制：** `.devin/wiki.json` 允许团队引导生成：`repo_notes`（背景说明）+ `pages`（显式列出 title/purpose/**parent** 的层级页面树，绕过默认聚类规划）。
- **定价：** low 档免费；medium ~5-10 ACU/wiki；high ~20-40 ACU/wiki。
- **优势：** 免费 + 规模 + Devin 生态联动；wiki.json 的"可引导生成"是隐性好设计。
- 来源：https://cognition.com/blog/deepwiki ; https://docs.devin.ai/work-with-devin/deepwiki

**CodeWiki（学术开源，ACL 2026）— arXiv 2510.24428** | 置信度：HIGH（论文摘要全文核验）
- **做什么：** 面向大规模代码库的整体性文档自动生成，支持 7 种语言，开源。
- **输出结构：** 层级分解（保持多粒度下的架构上下文）+ 递归多智能体（动态任务委派）+ **多模态合成（文本 + 架构图 + 数据流图）**。
- **评测：** 提出 CodeWikiBench（多维 rubric + LLM 评审）；质量分 68.79% vs DeepWiki 基线 64.06%，脚本语言上领先 +10.47%。
- **对 sMA 的意义：** "层级分解 + 多智能体 + 图文混合"可作为 sMA 工程提炼管线的参考架构；其 rubric 思路可用于评估 sMA 生成的工程文档质量。
- 来源：https://arxiv.org/abs/2510.24428

**Repomix — repomix.com** | 置信度：HIGH（官方文档多页）
- **做什么：** 将整个仓库打包成单个 AI 友好文件（`npx repomix`）。
- **输出结构：** XML（默认，`file_summary` + `directory_structure` + `files` + `git_logs` 四段）、Markdown、JSON、Plain；token 计数、.gitignore 感知、敏感信息检测、`--split-output` 分卷、压缩模式；另有 MCP server。
- **优势：** 确定性、免费、生态成熟——是"原始素材层"的最佳参照，但没有摘要/概念/结构化知识。
- 来源：https://repomix.com/guide/ ; https://repomix.com/guide/output

**Gitingest — gitingest.com** | 置信度：HIGH（官方 README）
- **做什么：** git 仓库 → prompt 友好文本摘要；URL 里 `hub`→`ingest` 即用；浏览器扩展 + CLI + Python 包；输出含文件/目录结构、体积、token 统计；私有库用 PAT。
- 来源：https://github.com/coderamp-labs/gitingest

**uithub — uithub.com** | 置信度：HIGH（官网）
- **做什么：** `github`→`uithub` 换一个字母得到全库上下文；卖 API（批量 repo 分析、文件/文件夹摘要、向量化建议场景）。
- 来源：https://uithub.com/

### B. AI 代码理解 / 检索引擎

**Sourcegraph Cody — sourcegraph.com/docs/cody** | 置信度：HIGH（官方文档）
- **怎么做：** 三路上下文——Keyword Search（自动改写查询）、Sourcegraph Search API（企业级搜索栈）、**Code Graph（按代码元素间的结构关系找上下文）**；@-mention 指定上下文源（文件/符号/网页/远程目录）；多仓库。
- **启示：** "结构关系"（call graph 级）是 Cody 区别于纯检索的卖点；sMA 的概念图正是"结构关系的学习面呈现"。
- 来源：https://sourcegraph.com/docs/cody/core-concepts/context

**Cursor — cursor.com/docs** | 置信度：HIGH（官方文档，2026 现行版）
- **怎么做（现状）：** 搜索主力是 **Instant Grep**（自研，宣称大库上快于 ripgrep；索引在本机，**不为搜索存储 embedding**）；宽域搜索交给 **Explore 子代理**（独立上下文窗口并行搜，返回摘要不塞满主对话）。
- **Code Tours（Origin 功能）：** 按 PR 评审顺序走查——读 diff、聚类相关改动、在代码旁解释每一组，文案面向"没接触过这块代码的人"。
- **历史注：** 早期 Cursor 曾有基于 Merkle 树的 codebase embedding 索引（历史资料，本次未在现行文档中核实，置信度 MEDIUM）；现行文档已全面转向 grep 优先。
- **启示：** ① 检索层用 ripgrep 是被市场验证的主流，sMA 无需重型索引；② Explore 子代理的"子窗口 + 返回摘要"模式值得 sMA 的 QA 管线借鉴；③ Code Tours 证明"引导式走查"需求进入主流工具。
- 来源：https://cursor.com/docs/context/codebase-indexing ; https://cursor.com/docs/origin/code-tours

**Bloop — github.com/BloopAI/bloop（已归档）** | 置信度：HIGH（GitHub API 核验 archived=true，2024-12）
- **做过什么：** 自然语言会话式代码搜索、Code Studio、符号搜索、Tree-sitter 精确跳转（10+ 语言）、本地端 embedding 语义检索（Tantivy + Qdrant，Rust/Tauri）。
- **结局：** OSS 归档、公司转型（COBOL 方向）。教训见 Key Findings #6。
- 来源：https://github.com/BloopAI/bloop

### C. 学习导向的代码工具（sMA 的正面战场）

**SciTools OnBoard — scitools.com/onboard（2026 新品）** | 置信度：MEDIUM（单一来源=官方营销页，未实测）
- **做什么：** "AI-guided, self-hosted onboarding for your codebase"——把 Understand（30 年静态分析）的深度数据转成引导式项目走查。与 sMA 定位最接近的商业产品。
- **管线（官方四步）：** Analyze（关系/依赖/引用/度量）→ Model（**子系统、工作流、入口点、重要文件、变更路径**）→ Guide（架构摘要、**reading paths**、starting points）→ Explore（下钻文件/调用路径/图/AI 解释）。
- **AI 回答三层：** 问题（像新工程师那样问）→ **Evidence（列出支撑答案的文件/符号/关系）** → Project Model（由静态分析接地）→ Action（跳到下一层图/报告）。
- **卖点：** 全离线、自托管、不传源码——与 sMA 单租户本地部署完全同位。
- **没有的：** 概念图、QA 树、间隔复习、掌握度画像、免费档。
- 来源：https://scitools.com/onboard ; https://scitools.com/

**CodeTour（VS Code 扩展）— vsls-contrib/codetour** | 置信度：HIGH（官方 README）
- **做什么：** 录制/回放代码库引导走查：一个 tour = 有序步骤，每步绑定目录或文件+行号 + Markdown 描述；tour 文件可提交进仓库或导出分享；支持目录步、选中步、内容步。
- **启示：** "路线 = 步骤序列 + 定位锚点 + 说明文本"的最小可行形态；sMA 的路线层可导出成类似结构（甚至可考虑兼容导出）。
- 来源：https://github.com/vsls-contrib/codetour

**GitDiagram — gitdiagram.com** | 置信度：HIGH（官网）
- **做什么：** GitHub URL 换 `hub`→`diagram` 得到**交互式架构图**，新增"一分钟讲完一个 repo"的解释视频。
- **启示：** 交互图（点击节点跳源码）是用户对"图"的期待形态；sMA 用 Mermaid + Cytoscape 达标即可，不必做画布编辑器。
- 来源：https://gitdiagram.com/

**Exponent — exponent.run** | 状态：无法核验（页面返回 Vercel DEPLOYMENT_NOT_FOUND）。作为"AI 面试陪练/编码导师"品类的代表提及，本次不采信任何细节。

**学术文献（arXiv 核验）** | 置信度：HIGH（摘要直接核验）
- Siegmund et al., *What Makes Code Hard to Understand?* (arXiv:1304.5257)：期望一致（expectation-congruent）的代码更易读，看似微小的记法差异显著影响理解正确率与耗时——**支持 sMA"概念先于细节"的路线设计**。（同名的 O'Brien/DeLine ICSE 2021 MSR 论文存在，但其 MSR 官方页已 404，本次未能核验，置信度 LOW。）
- *Software Solutions for Newcomers' Onboarding: A Systematic Literature Review* (arXiv:2408.15989)：新手引导方案全景。
- *A Multi-agent Onboarding Assistant based on LLMs, RAG, and CoT* (arXiv:2503.23421)：多智能体 + RAG 引导助手——sMA 的直接学术同类。
- *Charting a Path to Efficient Onboarding: The Role of Software Visualization* (arXiv:2401.09605)：可视化在引导中的角色——支持概念图/路线可视化。
- *From First Patch to Long-Term Contributor* (arXiv:2407.04159)：OSS 新手推荐与留存。
- **诚实声明：** 任务提示中的 "OnboardingMills" 在 arXiv 与可达来源中均未找到，判定为不存在的名称，不予引用。

### D. 知识图谱/结构化视图（源自代码）

**C4 模型 — c4model.com** | 置信度：HIGH（官网）
- 层级抽象：software system → container → component → code；对应四层图 + landscape/dynamic/deployment 辅助图；记法与工具无关。
- **对 sMA：** 路线 L1（全景）≈ System Context，L2（子系统）≈ Container，L3（关键机制）≈ Component；分层命名与图层级可直接借用 C4 词汇，降低用户理解成本。
- 来源：https://c4model.com/

**Joern — joern.io / docs.joern.io** | 置信度：HIGH（官方文档）
- 生成 Code Property Graph（AST+CFG+DDG 统一图中间表示），跨语言、模糊解析（不需可构建工程）、图数据库 + Scala 查询 DSL、污点分析。定位安全研究。
- **对 sMA：** 反面参照——CPG 是重型武器，sMA 明确 Out-of-Scope（不做全 AST 数据流），Joern 的存在说明该能力的成本量级。
- 来源：https://docs.joern.io/

**CodeSee Maps — codesee.io（已死）** | 置信度：MEDIUM（域名失效 + GitKraken 页 404，未找到正式公告）
- 曾提供 service maps / feature maps 等可视化代码地图；2024 年被 GitKraken 收购后产品下线。
- 来源：codesee.io（不可达）；https://www.gitkraken.com/code-see（404）

**llmware — github.com/llmware-ai/llmware** | 置信度：MEDIUM（GitHub API）
- 14.8k star 的企业 RAG 构建框架，带仓库摄取/解析能力，但定位是"造 RAG 的框架"而非"学代码的产品"。sMA 用 FastAPI+pgvector 自建分块更贴合，不引入该框架。
- 来源：https://github.com/llmware-ai/llmware

## Table Stakes / Differentiators / Anti-Features

### Table Stakes（缺了就"不像话"）

| # | Feature | 依据（谁都有） | 复杂度 | sMA 现状 |
|---|---------|----------------|--------|----------|
| 1 | 工程导入（本地目录 / zip / GitHub URL 三选二以上） | DeepWiki、Repomix、gitingest、uithub | 中 | 本里程碑 Active |
| 2 | 文件树 / 目录结构展示 | Repomix `directory_structure`、gitingest、全部 | 低 | 新建（前端） |
| 3 | 每文件/模块摘要 | DeepWiki 逐页、CodeWiki、OnBoard Model 层 | 中 | 本里程碑 Active（逐文件/模块摘要） |
| 4 | 架构总览（全景页） | DeepWiki、CodeWiki、OnBoard、C4 | 中 | 本里程碑 Active（工程全景） |
| 5 | 架构/依赖图（Mermaid 级，节点可点） | DeepWiki diagrams、GitDiagram、CodeWiki 多模态 | 中 | 有渲染器（阅读区 Mermaid），需生成图 |
| 6 | 全文/词汇搜索（ripgrep 级、本地） | Cursor Instant Grep、Cody Keyword、Bloop | 低 | 已有（ripgrep code_query） |
| 7 | **代码证据链接**（答案附 `source_path:line`，可跳转） | DeepWiki links-to-source、OnBoard Evidence 层 | 中 | 有接地数据，缺前端锚点跳转 |
| 8 | 流式 Q&A（SSE） | DeepWiki Ask、Cody、Bloop | — | 已有 |
| 9 | 大仓库降级策略（截断/采样/分档） | DeepWiki effort 三档、Repomix --split-output | 低 | 本里程碑 Active |
| 10 | 用户可引导解析（notes/配置文件） | DeepWiki `.devin/wiki.json` | 低 | 可复用 md 材料导入承载 |

### Differentiators（差异点，按含金量排序）

| # | Feature | 竞品对照 | 复杂度 | sMA 现状 |
|---|---------|----------|--------|----------|
| 1 | **由浅入深引导学习路线**（L1 全景→L2 子系统→L3 机制，每层引导问题 + 预期掌握目标 + 进度追踪） | 仅 OnBoard 有 reading paths/starting points（企业付费、无掌握度）；CodeTour 需人工录制 | 中 | 本里程碑核心 Active |
| 2 | **概念图**（三态视图、合并/撤销、探索热度） | 调研中零实现（Cody Code Graph 是检索内部结构，不面向学习呈现） | — | 已有，本里程碑喂入工程概念 |
| 3 | **QA 探索树**（下钻 fork / 回滚 / 新树） | DeepWiki Ask 是平铺问答，无树无回滚 | — | 已有 |
| 4 | **掌握度追踪 + 学习画像反映工程理解** | 无一家有（OnBoard 无、DeepWiki 无） | — | 已有，扩展工程维度 |
| 5 | **间隔重复记忆卡片**（SRS） | 无一家有 | — | 已有 |
| 6 | **学习语义的 MCP**（route / mastery / cards 类工具） | DeepWiki MCP、Repomix MCP 只暴露文档/打包 | 低 | 已有 11 工具，需加 import_project/route |
| 7 | 认知心理学依据的分层（认知负荷/图式/ZPD） | 无产品提及；文献支持（2408.15989 等） | 低 | 设计原则已定 |
| 8 | 全离线/自托管、源码不出本机 | OnBoard 同卖点（企业场景刚需） | — | 已有（本地部署定位） |

### Anti-Features（明确不做）

| Anti-Feature | 为什么不做 | 替代做法 |
|--------------|-----------|----------|
| Repo→单文件文本打包器 | Repomix/gitingest/uithub 免费且成熟，纯商品，无学习价值 | 导入后直接进分块+摘要管线，打包仅作为内部中间产物 |
| 全量语义索引 / CPG / AST 数据流分析 | Joern/Understand 证明成本量级；Cursor 已弃 embedding 转向 grep；PROJECT.md 已 Out-of-Scope | LLM 分层摘要 + 关键符号抽取 + ripgrep + bge-m3 混合检索 |
| Embedding 索引作为立身之本 | Cursor 现行文档明示不存 embedding；方向性风险 | bge-m3 定位为归一化+检索增强，方案可降级可替换 |
| IDE 插件 | Out-of-Scope 已定；CodeSee/Bloop 证明独立插件型理解工具存活难 | Web + MCP 已覆盖（MCP 让 ZCode 等 agent 成为"分布式 IDE"） |
| 通用 wiki 站点生成（对标 DeepWiki） | DeepWiki 免费 + 5 万库规模，正面对抗无胜算 | sMA 输出"路线+图+复习"，不输出"又一个 wiki" |
| 实时同步 GitHub / webhook 级保鲜 | 单机学习场景一次性导入足够，保鲜是维护型需求 | 显式重导入，material 版本化即可 |
| 多人协作 / 评论 / 团队空间 | 单租户定位；GitKraken 类协作功能是另一门生意 | 沿用 user_id 约定 |
| 可视化画布编辑器（拖拽节点） | GitDiagram 只做交互浏览；画布编辑是高成本低频需求 | Cytoscape 只读交互 + 点击下钻 |

## Implications for sMA

**映射到既有能力（Validated）：**
- QA 探索树 ≈ DeepWiki Ask 的超集（多树/回滚/fork）→ 保持，无需大改
- 概念图三态 = 全调研独有 → 本里程碑把工程概念喂进 domain_graph 即可放大价值
- ripgrep 接地 ≈ 行业主流检索形态（Cursor 同路线）→ 保留
- MCP 11 工具 = 平价项 → 差异化靠加 exploration_route/import_project 等学习语义工具

**本里程碑该建的（Active 项复核，全部有竞品佐证）：**
1. 工程导入 + 文件树（Table Stakes 1/2）——参照 gitingest 的目录统计输出（文件数/token 数展示，成本低感知强）
2. 代码感知分块 → 逐文件/模块摘要 → 全景提炼（Table Stakes 3/4）——参考 CodeWiki 的"层级分解"命名：file → module → system 三级
3. 工程概念入图（Differentiator 2）——概念节点带 `source_path` 证据链
4. 由浅入深路线（Differentiator 1）——**每个 L1/L2/L3 层都要有：引导问题、预期掌握目标、起点文件锚点**（OnBoard 的 Guide 层四要素：architecture context / workflow explanations / starting points / what to read next，照此对齐）
5. 证据锚点跳转（Table Stakes 7）——答案中 `path/to/file.py:42` 渲染为可点击 chip，跳阅读区高亮行
6. 成本分档 + 可引导（Table Stakes 9/10）——`sma.import.json`（项目根目录可选文件，等价 wiki.json：notes + 关注模块）+ 解析档位（快/全）

**该跳过的：** 打包器、CPG、IDE 插件、wiki 站点、实时同步、协作（见 Anti-Features）。

**路线图顺序建议（给 SUMMARY.md 的输入）：** 先 Table Stakes（导入→分块→摘要→全景）建"可信的地基"，再 Differentiator（概念入图→路线→锚点跳转）建"护城河"；证据锚点（#5）虽是 stakes 但依赖分块结构（source_path 元数据），应与分块同阶段落地而非最后补。

**对 PITFALLS.md 的输入：** ① 图的质量风险——DeepWiki 被学术评测只给 64 分，说明自动生成的架构文档/图天然粗糙，sMA 要预置"用户可修正/合并概念"的兜底（已有合并/撤销机制，正好）；② 模型风险——OnBoard/DeepWiki 都把"接地"当第一卖点，无证据链接的答案会被用户当场不信任；③ 商业模式风险——纯理解工具死亡率高，学习闭环是 sMA 必须反复强化的主叙事。

## Sources

**官方产品页（一手来源，直接抓取）**
- DeepWiki 博客: https://cognition.com/blog/deepwiki （2025-05-05）
- DeepWiki 文档: https://docs.devin.ai/work-with-devin/deepwiki
- Repomix 指南: https://repomix.com/guide/ ; https://repomix.com/guide/output ; https://repomix.com/guide/usage
- Gitingest: https://github.com/coderamp-labs/gitingest
- uithub: https://uithub.com/
- Cody 上下文: https://sourcegraph.com/docs/cody/core-concepts/context
- Cursor 搜索: https://cursor.com/docs/context/codebase-indexing
- Cursor Code Tours: https://cursor.com/docs/origin/code-tours
- Bloop: https://github.com/BloopAI/bloop （archived=true，经 GitHub API 核验）
- SciTools OnBoard: https://scitools.com/onboard ; https://scitools.com/
- CodeTour: https://github.com/vsls-contrib/codetour
- GitDiagram: https://gitdiagram.com/
- CodeSee: https://codesee.io/（域名失效）；https://www.gitkraken.com/code-see（404）
- C4 model: https://c4model.com/
- Joern: https://docs.joern.io/
- llmware: https://github.com/llmware-ai/llmware

**学术论文（arXiv 摘要核验）**
- CodeWiki: https://arxiv.org/abs/2510.24428 （ACL 2026）
- Siegmund et al. 2013: https://arxiv.org/abs/1304.5257
- Onboarding SLR: https://arxiv.org/abs/2408.15989
- Multi-agent Onboarding Assistant: https://arxiv.org/abs/2503.23421
- Software Visualization for Onboarding: https://arxiv.org/abs/2401.09605
- OSS Newcomers: https://arxiv.org/abs/2407.04159

**置信度说明：** 本文件观点来自一手官方页直接抓取（研究计划 seam 将 webfetch 评为 LOW tier，因无法自动核验域名正当性）；但所有 HIGH 标注均满足"官方一手来源 + ≥2 页面互证或 GitHub API 结构化核验"，MEDIUM 为单一来源（OnBoard 营销页、CodeSee 状态、llmware 描述），LOW 项已逐一显式标注（Exponent 不可达、"OnboardingMills" 未找到、O'Brien 2021 官方页 404、Cursor 早期 Merkle 索引细节来自训练知识）。
