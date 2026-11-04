---
gsd_state_version: '1.0'
status: milestone_complete_pending_review
progress:
  total_phases: 6
  completed_phases: 6
  total_plans: 6
  completed_plans: 6
  percent: 100
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-11-04)

**Core value:** 导入一个工程后，学习者能在概念图中看到该工程的关键概念/架构/技术手段，并沿一条由浅入深的引导路线进行有代码证据支撑的问答式探索。
**Current focus:** 里程碑收尾 — 全部 6 阶段已执行，待人工 key 轮换后的真栈 E2E 复验

**Milestone:** 工程导入 → 概念探索知识库（codebase-to-concept-kb）

## Current Position

Phase: 6 of 6 — **全部完成（2026-11-04）**
Plans: 6 个 PLAN.md 全部执行并各有 SUMMARY（1-01/2-01/3-01/4-01/5-01/6-01）
Status: 代码全部合入 main；全量回归 273 passed / 15 skipped（PG16 opt-in）；真栈零 LLM E2E 全过
Last activity: 2026-11-04 — Phase 6 执行收口 + memory/service.py last_q NameError 修复（7e114a7）

Progress: [██████████] 100% (6/6 phases)

## Phase 执行索引（详见各 phases/<n>-*/n-01-SUMMARY.md）

| Phase | Name | SUMMARY | 关键提交 |
|-------|------|---------|---------|
| 1 | 数据地基与前置加固 | （执行记录在本文件下方） | 90f4a03..c2084f5 |
| 2 | 摄取管线与导入体验（零 LLM） | 2-01-SUMMARY.md（d70ba7f） | 0bf681f..4d36841 |
| 3 | Embedding 与混合检索 | 3-01-SUMMARY.md | 5196776..d3ec8c9 |
| 4 | LLM 分层提炼 | 4-01-SUMMARY.md（6f0d096） | 8a3b78e..e90f889 |
| 5 | 探索路线（由浅入深引导） | 5-01-SUMMARY.md（cec5d5e） | ceca2f7..8bcc572 |
| 6 | 学习闭环与 Agent 接入 | 6-01-SUMMARY.md（b5a44ad） | 56cbe97..34e83c2 |

**测试演进**：31（P1）→ 128（P2∥P3）→ 210 + golden 0%/100%（P4）→ 232（P5）→ 273 + MCP 14 tools 真栈冒烟（P6）。

## Phase List

| Phase | Name | Parallel | Reqs |
|-------|------|----------|------|
| 1 | 数据地基与前置加固 | 首个，解锁一切 | OPS-01, OPS-02 |
| 2 | 摄取管线与导入体验（零 LLM） | after:1，∥ Phase 3 | ING-01..05, CHK-01..03, OPS-03 |
| 3 | Embedding 与混合检索 | after:1，∥ Phase 2 | EMB-01..03 |
| 4 | LLM 分层提炼 | after:2，可与未完的 Phase 3 重叠 | SYN-01..04 |
| 5 | 探索路线（由浅入深引导） | after:4 | RTE-01..03 |
| 6 | 学习闭环与 Agent 接入 | after:5 | RTE-04, RTE-05, CLO-01..02, MCP-01 |

## Performance Metrics

**Velocity:**
- Plans completed: 6（含 2 次中断恢复：P2 中途、P6 中途，均无损续跑）
- 研究阶段：5 维并行研究（STACK/FEATURES/ARCHITECTURE/PITFALLS/LEARNING-SCIENCE，58 引用）
- 并行度兑现：P2∥P3 真并行波、P4/P5 并行规划、5 研究代理/3 规划代理并行

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Roadmap 结构：6 阶段，Phase 2/3 为真并行波（摄取管线 ∥ Embedding+检索），Phase 4 只等 chunks、可与 Phase 3 重叠
- pgvector 绑定选型：pgvector pip 包 ORM 路径（P3 spike --pg 双路实测均 pass；CAST 字面量化为文档化兜底）
- 概念入图 origin='domain_graph'（全库首次有写入方），domain_tag='project:<slug>' 隔离 + 归一化域 guard
- 探索路线 4 层规格固化于 LEARNING-SCIENCE.md R1-R10（≤4 概念/层、3-5 题/级、dependency-first、curiosity-gap、pretest）
- checkpoint 判分【ORCH-1】：引导题前 3 槽 qa_step.checked，understood 归 mastered 态；LLM rubric 判分留 v2
- 迁移 010-012 全幂等；dev_test_stack.sh 门控修复后新迁移总是被应用

### Pending Todos

- PG schema 后续：跨工程同名概念（005 全局唯一索引 uq_concept_canonical_name 限制）→ partial/composite 索引演进（P4 偏差 #7）
- cards.py worker 路径的哨兵 UUID FK 缺陷（与 route_cards 55b9f70 同款，并行工作领地，仅上报）
- R6 完整 LLM rubric 判分、failed_concepts→weak 回流（v2）
- 行号级证据锚点（chunker 加 line_start 列后的单点升级，P3 遗留）

### Blockers/Concerns

- **【人工动作｜高优先】LLM_API_KEY 已泄露进 git 历史**（提交 f590f00/54e0084/f5a9894，`git log -S` 可复核）：
  工作区已移除 + .env.local 机制就位，但**网关侧 rotate 是唯一根治，完成前视为持续暴露**。
  步骤：① higress 控制台作废旧 key、生成新 key；② 新 key 写入仓库根 `.env.local`（已 gitignore，参照 .env.example）；
  ③ 轮换后复跑：`python scripts/embedding_spike.py --json`（回填 Embedder 选型 Outcome）+ P4/P5/P6 SUMMARY 中的真栈 E2E-1 清单。
- 真栈 LLM E2E（真实 key 的导入→全景报告→概念质量）为唯一未完成的验证项，其余全绿

## Session Continuity

Last session: 2026-11-04
Stopped at: 里程碑代码 100% 合入；待人工 rotate key 后做真栈 LLM E2E 复验与里程碑 complete
Resume file: None
