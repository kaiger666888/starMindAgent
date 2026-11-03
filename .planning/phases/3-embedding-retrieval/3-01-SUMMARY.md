---
phase: 3-embedding-retrieval
plan: 01
subsystem: learning-retrieval
tags: [embedding, hybrid-retrieval, pgvector, rrf, evidence-prefix]
requires:
  - phase-1: KnowledgeChunk ORM（sqlite with_variant）、EMBEDDING_* 配置、010 迁移
  - phase-2(并行): knowledge_chunk 行数据源（chunker 填充）
provides:
  - EmbeddingClient（批量/L2/维度守门/退避/减半）+ embed_missing_chunks 公共契约（P2 runner 调用）
  - 混合检索 context_from_chunks（词法腿 + 向量腿 RRF k=60，可降级，返回形状不变）
  - RealConceptEmbedder（EMBEDDING_BACKEND=real 时接入概念归一化，默认 mock）
  - evidence_prefix 文件级证据锚点 + ContextBlock 等宽渲染
affects:
  - phase-2: ingest runner 接 embed_missing_chunks
  - phase-4: chunks 消费（QA 上下文注入质量）
tech-stack:
  added: [httpx(MockTransport 测试注入), pgvector.sqlalchemy.VECTOR ORM 绑定（实测确认）]
  patterns: [惰性单例 client, RRF 纯函数融合, opt-in DB 集成测试（P3_DB_TESTS=1）, 降级门控（NullEmbedder/空腿）]
key-files:
  created:
    - growth-agent-integrated/backend/app/learning/embedder.py
    - growth-agent-integrated/backend/app/learning/retrieval.py
    - growth-agent-integrated/backend/scripts/embedding_spike.py
    - growth-agent-integrated/backend/tests/test_embedding_client.py
    - growth-agent-integrated/backend/tests/test_embedding_contract.py
    - growth-agent-integrated/backend/tests/test_retrieval_logic.py
    - growth-agent-integrated/backend/tests/test_retrieval_db.py
  modified:
    - growth-agent-integrated/backend/app/learning/service.py（仅 dispatch 5 行）
    - growth-agent-integrated/backend/app/config.py（+1 字段 embedding_backend）
    - growth-agent-integrated/backend/app/concept/normalization.py（:306 wiring + _default_concept_embedder 工厂）
    - growth-agent-integrated/frontend/src/components/ReadingPane.jsx（仅 ContextBlock 函数体 + 1 样式）
    - .planning/PROJECT.md（Key Decisions Outcome 回填 2 行）
decisions:
  - 向量绑定选型定 pgvector ORM 路径（Spike --pg 双路实测均 pass，ORM 为主、CAST 文档化兜底）
  - 端点本地不可用（网关 /embeddings 404、key 轮换中）→ NullEmbedder 降级为合法结论，检索退纯词法
  - 检索向量腿独立 retrieval_embedder（max_retries=1/timeout 15s），写路径保持 3 次/60s（风险表缓解落地）
  - 契约测试对 mock/real 参数化结构契约；严格 1024 维 float 校验仅对 real 侧（MockEmbedder 的 [len,text] 塞文本技巧属历史设计）
metrics:
  duration: 47min
  completed: 2026-11-03
actuals:
  tokens: 20963   # chars/4 over realized diff (10 files, 不含 P2 交错改动)
  tasks: 6
  commits: 7      # 5196776, 70c9213, 180c2d7, 558cdbd, 421153e, a896996, d3ec8c9（仅本 plan 的 commit，P2 并行 commit 未计入）
status: complete
---

# Phase 3 Plan 01: Embedding 与混合检索 Summary

bge-m3 批量嵌入客户端（切批/L2/维度守门/退避重试/自适应减半）+ jieba 词法腿与 pgvector 向量腿 RRF k=60 混合检索（可降级、签名与返回形状不变、routes_qa 三调用点零改动），QA 证据片段携带 module_path/symbol_name/source_path 文件级锚点前缀并在前端等宽渲染。

## Tasks Delivered

| Task | 内容 | Commit | 结果 |
|------|------|--------|------|
| 1 | Spike 探针脚本 + pgvector 绑定实测 + PROJECT.md 回填 | 5196776 | 端点不可用（降级合法 exit 0）；pg 双路绑定 pass → ORM 选型 |
| 2 | EmbeddingClient/NullEmbedder/embed_missing_chunks + 14 hermetic 测试 | 70c9213 | 全绿 |
| 3 | retrieval.py 混合检索 + service.py dispatch + 17 hermetic + 6 DB(opt-in) | 180c2d7 | 全绿（含 PG16 集成） |
| 4 | RealConceptEmbedder + EMBEDDING_BACKEND（默认 mock）+ 契约测试 | 558cdbd | 全绿（wiring 未破坏 test_normalization） |
| 5 | ContextBlock 证据前缀等宽渲染 | 421153e | npm run build 成功 |
| 6 | 收口验证（下述 Verification 全表） | —（修复走 a896996/d3ec8c9） | 全 pass |

中途修复：a896996（spike 探针 127.0.0.1 绕开 Windows localhost IPv6 超时，21s→0.05s/连接）；d3ec8c9（P2 补齐 ORM module_path/symbol_name 列后，证据前缀按计划预留的单点升级接通 mp/sym 完整退化链）。

## Verification（逐项实测输出）

| # | 验证项 | 结果 | 输出摘录 |
|---|--------|------|---------|
| 0 | P1 产物契约 | PASS(带偏离) | settings.embedding_model=BAAI/bge-m3、embedding_backend=mock 不抛错；ORM 列断言原计划期望含 module_path/symbol_name，实测缺 → P2 执行中已 fix(6ce4fb7) 补齐，最终含两列 |
| 1 | Hermetic 三套件 | PASS | `42 passed in 3.49s` |
| 1b | 全量回归（默认） | PASS | `110 passed, 6 skipped in 6.89s`（6 = opt-in DB 测试） |
| 1c | 全量回归（P3_DB_TESTS=1） | PASS | `116 passed in 8.24s` |
| 2 | 签名/调用点门禁 | PASS | service.py:275 签名原样；routes_qa.py 恰 3 处（:105/:172/:242）；`git diff --stat -- app/api/routes_qa.py` 为空 |
| 3 | P2 领地门禁 | PASS | app/ingest、routes_learning.py 零改动（现存 2 个 untracked 文件系 P2 执行中在写，未触碰）；requirements.txt diff 无删除行 |
| 4 | Spike 复跑 | PASS | exit 0；`available:false, fallback:none`（判定程序第二种合法结论）；`pg: {orm_bind: pass, cast_literal: pass}`；PROJECT.md Key Decisions 无 Pending 遗留 |
| 5 | PG16 集成套件 | PASS | `P3_DB_TESTS=1 pytest tests/test_retrieval_db.py` → `6 passed in 3.09s` |
| 6 | 前端构建 | PASS | `npm run build` → `✓ built in 21.99s`（chunk>500kB 警告系存量，非本阶段引入） |
| 7 | 端到端冒烟 | SKIP（等价替代） | 需真实栈 + LLM key（本地 key 轮换中不可用）；以 PG16 全链路测试 `test_pg_full_chain_shape` 等价覆盖 drilldown payload 形状（五键齐全、' — ' 前缀、mp/sym 优先）与降级路径（门控矩阵测试 ×4 + 重试减半测试） |

## Deviations from Plan

1. **[Mechanical] KnowledgeChunk ORM 缺 module_path/symbol_name（计划现状锚点错误）**
   - 计划前置断言 ORM 含两列，实际 P1 只在 010 迁移加了 DB 列、ORM 未映射。
   - 处理：检索/前缀按计划预留的退化链先落 source_path 兜底（Task 3 commit 180c2d7）；P2 执行者以 Rule 1 补齐 ORM 列（6ce4fb7）后，本计划声明过的「单点升级」立即接通（d3ec8c9），前缀现为 mp/sym 优先 → source_path 兜底。最终状态与计划一致，无 schema 改动。
2. **[Mechanical] EMB-03 行号边界**：按计划 Must-have 备注诚实落地为文件级锚点（module_path↔目录、source_path↔文件），无行号列、无 schema 改动；行号精度记录为 Phase 2 chunker 加 line 列后的单点升级。
3. **[Mechanical] 端点不可用**：LLM_API_KEY 轮换中 + higress 网关无 /embeddings 路由（404 实测）+ Ollama 未启动 → Spike 按计划判定程序以 `{available:false, fallback:none}` exit 0 收敛；EMB-01 的真实向量写入路径由 hermetic（MockTransport）+ PG16（手工向量直插 + FakePGEmbedder）双层测试覆盖，端点接入后复跑 `python scripts/embedding_spike.py --json` 即可实测维度/批量。
4. **[Mechanical] requirements.txt 零改动**：P1 已含 httpx/pgvector（计划 Task 2 第 1 步按协调方指令跳过）。
5. **[Rule 1] Spike 空认证头崩溃**：`Bearer `（空 key）在 httpx 为 Illegal header value —— 改为无 key 不发 Authorization 头，网关真实 404 得以记录。

## Known Stubs

None.（NullEmbedder 为计划明确设计的降级信号桩，非未完成功能；grep 全部新建文件无 TODO/FIXME/placeholder。）

## Deferred Items

- **真实端点实测**（维度/批量上限/L2 归一化）：待 LLM_API_KEY 轮换完成或 SiliconFlow/Ollama 端点接入后，复跑 `python scripts/embedding_spike.py --json` 回填 PROJECT.md 的 Embedder 行 Outcome（当前已诚实标注「待复跑」）。
- **行号级锚点**：P2 chunker 增加 line_start 列后，evidence_prefix 单点升级。
- **端到端栈冒烟**（验证节第 7 条可选命令）：需 LLM key 可用后的真实 :8100 栈。

## Self-Check: PASSED

- 7 个 commit 均在 main 可查（5196776/70c9213/180c2d7/558cdbd/421153e/a896996/d3ec8c9）。
- 7 个新建文件 + 5 个修改文件均存在且已提交；工作区无本计划遗留未提交内容（P2 的 untracked 文件除外，属并行领地）。
