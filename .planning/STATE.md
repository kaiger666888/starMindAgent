---
gsd_state_version: '1.0'
status: executing
progress:
  total_phases: 6
  completed_phases: 1
  total_plans: 0
  completed_plans: 0
  percent: 17
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-11-03)

**Core value:** 导入一个工程后，学习者能在概念图中看到该工程的关键概念/架构/技术手段，并沿一条由浅入深的引导路线进行有代码证据支撑的问答式探索。
**Current focus:** Phase 1 — 数据地基与前置加固

**Milestone:** 工程导入 → 概念探索知识库（codebase-to-concept-kb）

## Current Position

Phase: 1 of 6 (数据地基与前置加固) — **已执行完成（2026-11-03）**
Plan: 1-PLAN 全部 6 任务完成（Task 6 回归收口全绿，无零星修复故按计划跳过提交）
Status: Phase 1 done，Phase 2/3（真并行波）可解锁
Last activity: 2026-11-03 — Phase 1 执行：migration 010 + 6 ORM + 预算配置 + 运维雷区拆除 + complete_text 加固

Progress: [█░░░░░░░░░] 17% (1/6 phases)

## Phase 1 执行记录（2026-11-03）

**提交链**（main 分支顺序提交）：
- `90f4a03` feat(1): migration 010 工程导入五表 + knowledge_chunk 增列，001/009 幂等化
- `6cde0ea` feat(1): 六个 ORM 模型（sqlite with_variant 向量列）+ pgvector/httpx 依赖
- `b9905bc` feat(1): INGEST_*/EMBEDDING_* 导入与向量预算配置
- `f63e9b8` fix(1): 迁移门控修复（新迁移总是被应用）+ 硬编码 API key 出库
- `2aa704f` fix(1): complete_text raise_for_status + 429/5xx 指数退避 + 显式 temperature

**验证结果**（plan Verification 全序列）：
1. 010 在 growth_agent_test 连跑两次均 exit 0 — PASS
2. information_schema 查得 5 张新表 + knowledge_chunk 2 个新列 — PASS
3. dev_test_stack.sh 连跑两次：日志「迁移已应用(幂等)」20 行（10 文件 × 2 轮）、「迁移失败」0 行 — PASS
4. `grep 4375b0f1 --include="*.sh"` 0 行；`git grep 4375b0f1 -- "*.sh"` 干净 — PASS
5. sqlite create_all 冒烟 OK（OPS-02）— PASS
6. settings.ingest_max_files=2000 / max_llm_calls=50 / embedding_dim=1024 可见 — PASS
7. `pytest -q` 31 passed 全绿（含新增 test_data_models 5 + test_config_budget 4 + test_complete_text_retry 10）— PASS

**执行期偏差**（均已解决，设计未变）：
- growth_agent_test 实际缺 009（门控 bug 从未应用它）——按 001-010 全链幂等补齐后做 010 双跑验证
- 容器 template1 collation 版本失配（2.41 记录 vs 2.36 实际）导致 CREATE DATABASE 报错——已
  `ALTER DATABASE template1 REFRESH COLLATION VERSION`（Rule 3 环境修复，仅模板库，业务库未动）
- KnowledgeChunk.id 需 `BigInteger.with_variant(Integer, sqlite)`（sqlite 非 rowid 别名）；
  PG 生产由 009 BIGSERIAL 接管，ORM 类型不影响 PG
- start_backend.sh ROOT 解析 bug：$0 相对路径时 cd 后再解析必炸——改为 SCRIPT_DIR 绝对化（Rule 1）
- 三个启动脚本中用户既有未提交改动（LLM_MODEL glm→deepseek-v4.1-flash）随 Task 4 commit 一并入库
- plan 中 guard 测试命令 `python start_backend.sh` 为笔误（bash 脚本），实际用 `bash` 执行；
  plan 中 sqlite 冒烟片段 `asyncio.run(main)` 缺调用括号，实际用 `asyncio.run(main())`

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
- Total plans completed: 0
- Average duration: -
- Total execution time: -

*Updated after each plan completion*

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table.
Recent decisions affecting current work:

- Roadmap 结构：6 阶段，Phase 2/3 为真并行波（摄取管线 ∥ Embedding+检索），Phase 4 只等 chunks、可与 Phase 3 重叠
- Embedder 可用性 spike 折叠进 Phase 3 首个 plan，不设独立研究阶段
- pgvector pip 包 vs CAST 字面量 SQL 选型：留待 Phase 3 规划期二选一（两条路均已验证可行）

### Pending Todos

None yet.

### Blockers/Concerns

- **【人工动作｜高优先】LLM_API_KEY 已泄露进 git 历史**（提交 f590f00/54e0084/f5a9894，`git log -S` 可复核）：
  工作区已移除 + .env.local 机制已就位（Task 4），但**网关侧 rotate 是唯一根治，完成前视为持续暴露**。
  步骤：① 用户在 higress 网关控制台作废旧 key 并生成新 key；② 新 key 写入仓库根 `.env.local`
  （已 gitignore，参照 .env.example）；③ 在此之前启动脚本会拒绝起后端（预期 fail-fast，不是回归）。
- dev_test_stack.sh:64 硬编码 LLM_API_KEY：Phase 1 必须 rotate + 移出仓库 + 补根 .gitignore（已移出+gitignore 完成，rotate 待人工）
- SiliconFlow bge-m3 免费额度与批量上限未实测（Phase 3 spike 解决）；实现须按可配置 + 4xx 自适应减半
- L0 全景报告质量需真实仓库试跑验证（Phase 4 验证门）；已有概念合并/撤销机制兜底

## Session Continuity

Last session: 2026-11-03
Stopped at: Phase 1 executed（5 task commits + 全验证绿）；待：人工 rotate 网关 key → .env.local；Phase 2/3 可并行规划执行
Resume file: None
