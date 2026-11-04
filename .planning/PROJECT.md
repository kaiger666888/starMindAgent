# sMA 工程导入概念知识库 (starMindAgent — Codebase-to-Concept-KB)

## What This Is

starMindAgent (sMA) 是一个「概念探索式学习智能体」：用户提问 → 流式回答 → 自动抽取概念 → 概念图可视化 → 下钻/回滚/新树三出口探索，配合材料导入、记忆卡片间隔复习和学习画像。本里程碑为其增加核心能力：**将一个工程项目（代码库）导入，自动解析成可概念探索的知识库**——用户能通过由浅入深的探索路线，快速掌握该工程的关键技术手段、关键架构与关键概念。

## Core Value

导入一个工程后，学习者能在概念图中看到该工程的关键概念/架构/技术手段，并沿一条**由浅入深的引导路线**进行问答式探索，每一步都有代码证据支撑。

## Requirements

### Validated

<!-- 已有能力（来自 growth-agent-integrated 现状盘点，2026-11-03） -->

- ✓ QAStep 探索树（start/SSE 流式/drilldown fork/rollback/reask/checked）— existing
- ✓ 概念抽取管线（jieba 候选 → LLM 精炼 → normalizer 三级归一）— existing
- ✓ 概念图三态视图（user_click / co_occurrence / domain_graph，origin 单表派生）— existing
- ✓ 概念合并/撤销（audit-log 快照回放）— existing
- ✓ markdown 材料导入（L0 根层存原文 + 概念抽取 + 词汇检索 context）— existing
- ✓ 记忆卡片间隔复习（streak 3 天归档、到期队列）— existing
- ✓ 学习画像（LLM 生成 mastered/weak/interests/recommendation）— existing
- ✓ MCP server（starmind 工具集：ask/drilldown/import_material/concept_graph 等 11 个工具）— existing
- ✓ ripgrep 代码接地（code_query 工具 + CODEBASE_DIR 预检索）— existing
- ✓ 阅读区（行内概念 chip、选段追问、KaTeX/Mermaid 渲染）— existing
- ✓ knowledge_chunk 表（pgvector HNSW 1024 维、chunk_type/source_path/language 字段，migration 009）— schema 就绪但无读写代码

### Validated (本里程碑交付，2026-11-04)

- ✓ 工程导入（zip/目录 → 过滤/redact → AST 分块 → 可检索 chunks，断点续传/取消/孤儿回收）— Phase 2
- ✓ 代码感知分块（Python/JS/TS AST 级 + 行级降级，函数/类不切断）— Phase 2
- ✓ 真实 Embedding 检索（bge-m3 客户端 + RRF 混合检索 + 词法降级 + source_path 证据）— Phase 3
- ✓ 工程级理解提炼（文件/模块摘要 → 五节全景报告 → L0 底座，硬预算 + 非 LLM 兜底）— Phase 4
- ✓ 工程概念图（origin='domain_graph' 首次落地，domain_tag 隔离 + 配额）— Phase 4
- ✓ 由浅入深探索路线（4 层 L1 全景→L4 细节，认知心理学规格 R1-R10，LLM 挂掉退模板）— Phase 5
- ✓ 学习闭环（checkpoint 3题≥2对、remediation、fading、路线卡片、画像 route_mastery、概念图路线视图 ≤30 节点）— Phase 6
- ✓ MCP 4 新工具（import_project/get_import_status/get_project_route/start_route_level，stdio 冒烟过）— Phase 6
- ✓ 运维加固（迁移 010-012 幂等、门控修复、密钥出库、sqlite 回退保留）— Phase 1

### Active

<!-- 当前无（里程碑代码交付完成；待人工 rotate key 后做真栈 LLM E2E 复验） -->

(暂无 — 下一里程碑待定)

### Out of Scope

- 多用户/鉴权体系 — 单租户本地部署定位，沿用现有 user_id 约定
- 全量代码语义索引（如完整 AST 数据流分析）— 成本高、收益边际，LLM 摘要 + 关键符号抽取足够支撑概念学习
- 非 Python/JS/TS/Go/Java/md 语言的深度解析 — 优先主流语言，其他语言降级为纯文本分块
- IDE 插件 — Web + MCP 已覆盖使用场景

## Context

- 主工程为 `growth-agent-integrated/`（FastAPI :8000 + React/Vite :5166 + MCP stdio server）；`growth-agent/` 等其他目录为早期变体，不在本里程碑范围内
- `knowledge_chunk` 表（migration 009）已含 pgvector HNSW 索引，但**无 ORM 模型、无读写代码**——是本功能的地基空壳，需要补齐
- 概念归一化目前用 `MockEmbedder`（字符串相似度）；真实 Embedder 落地后可同时升级归一化第二级
- 已有 `scripts/ingest_repo.sh`（claude -p 生成工程分析 md 再走材料导入）是「工程→材料」的雏形，但无文件级分块、无结构化概念、无学习路线
- LLM：OpenAI 兼容网关（higress，deepseek-v4.1-flash），流式 + sentinel 分隔 + ConceptBlock JSON 协议
- 评测资产：`golden_concept_clusters.json`（108 对标注概念）可复用于评估工程概念抽取质量
- 认知心理学调研要求（用户明确提出）：基于认知负荷理论、图式构建、最近发展区、间隔重复等，设计「由浅入深」的探索路线结构与分层粒度

## Constraints

- **Tech stack**: 沿用 FastAPI + SQLAlchemy async + PostgreSQL(pgvector) + React/Vite + Cytoscape；不引入重型服务（如独立向量库、消息队列）
- **成本**: 工程解析的 LLM 调用须可控（分块批量摘要 + 单次全景提炼），大仓库要能截断/采样
- **兼容性**: 不破坏现有 md 材料导入与 QA 探索流程；knowledge_chunk.material_id 复用 learning_material 或建 project 扩展表，迁移向后兼容
- **并发**: 后端单进程 asyncio；工程解析是长任务，需后台任务 + 进度上报（复用 backfill/worker 模式）
- **本地运行**: 一键脚本（start_all.sh / dev_test_stack.sh）须仍然可用

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| 复用 knowledge_chunk 表 + 新增 project 维度，而非另起向量库 | pgvector HNSW 已就绪；learning_material 已承载材料语义 | — Pending |
| 工程解析 = 静态分块 + LLM 分层摘要 两段式 | 静态分块确定性、可测试；LLM 只做提炼，控制成本 | — Pending |
| 探索路线按认知心理学分层（全景→子系统→机制→细节） | 符合图式构建自顶向下 + ZPD 渐进 | — Pending |
| 概念以 origin='domain_graph' 或新 origin 落入现有概念图 | 复用三态视图/合并/探索计数全套机制 | — Pending |
| 真实 Embedder（bge-m3 或 OpenAI 兼容 embedding 接口） | 一次性升级检索 + 归一化两处 | Spike 实测（P3, 2026-11-03）：本地无可用端点——EMBEDDING_BASE_URL 未配置、higress 网关 /embeddings 返回 404（无 embeddings 路由）、LLM_API_KEY 轮换中不可用、Ollama 未启动 → `available:false, fallback:none`（降级合法，NullEmbedder 纯词法常驻）；维度/批量上限待端点接入后复跑 `python scripts/embedding_spike.py --json` 实测 |
| 向量绑定选型：pgvector pip 包（ORM） vs 裸 SQL `CAST(:v AS vector)` | STACK.md §4 预判 ORM 路径可行；asyncpg 无需 register_vector | Spike --pg 实测（PG16 growth_agent_test）：`orm_bind: pass`（VECTOR bind_processor 写入 + cosine_distance 查询，自距离 0.0）且 `cast_literal: pass`（双双可行）→ **选 ORM 路径**为主链路，CAST 仅作文档化兜底；探针事务回滚零残留 |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd:complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-11-04 after milestone code-complete (all 6 phases executed)*
