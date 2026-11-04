---
phase: 2-ingest-pipeline
plan: 01
subsystem: ingest-pipeline
tags: [ingest, walker, redact, tree-sitter, chunker, sha1-resume, cooperative-cancel, orphan-sweep, zero-llm]
requires:
  - phase-1: CodeProject/ProjectFile/KnowledgeChunk ORM（010 迁移列含 module_path/symbol_name）、INGEST_* 配置、data/ingest_uploads
  - phase-3(并行): embed_missing_chunks(material_id) 公共契约（P2 embedding 阶段调用）
provides:
  - app/ingest 包全量：walker（zip/本地安全遍历+过滤+解码+归一化）、redact（内容级密钥行替换）、chunker（AST 分块+行级/md 降级）、jobs（DB 持久化阶段机）、runner（IngestRunner 单例：协作取消/sha1 续传/孤儿回收）
  - API：POST /learning/import-project（413 帽+PK 魔数门+落盘）、/import-project-local、GET /projects、GET /projects/{id}/status（非终态202/终态200）、POST cancel/retry
  - main.py lifespan 孤儿回收钩子（启动 sweep 非终态→failed[interrupted]）
  - 前端：TreeView「导入工程(zip)」+ ProjectImportPanel（轮询/进度条/取消/重试/完成统计）
affects:
  - phase-3: knowledge_chunk 行数据源（chunk 行 embedding IS NULL、embed_model 走默认，P3 补向量腿）
  - phase-4: 综合报告/概念抽取接管 S4..S7 桩（stage_progress skipped_phase4 标记）
tech-stack:
  added: [tree-sitter-language-pack>=1.23, pathspec>=1.0]
  patterns: [DB 持久化阶段机（进度只读 DB 不读内存）, 协作取消（文件边界滞后≤1，不 task.cancel）, sha1+chunk_count 双条件续传, 全 ORM 方言中立（mem_db sqlite 可测）, 测试 monkeypatch 注入点（runner.chunk_file）]
key-files:
  created:
    - growth-agent-integrated/backend/app/ingest/jobs.py
    - growth-agent-integrated/backend/app/ingest/runner.py
    - growth-agent-integrated/backend/tests/test_ingest_runner.py
    - growth-agent-integrated/backend/tests/test_ingest_api.py
  modified:
    - growth-agent-integrated/backend/app/api/routes_learning.py（只追加 project 路由段）
    - growth-agent-integrated/backend/app/main.py（lifespan +孤儿回收 5 行）
    - growth-agent-integrated/backend/app/config.py（+ingest_upload_dir 一字段，grep 确认 P1 未交付）
    - growth-agent-integrated/frontend/src/api/client.js（+6 个 project 包装函数）
    - growth-agent-integrated/frontend/src/components/TreeView.jsx（导入区第二按钮 + ProjectImportPanel + 5 样式）
decisions:
  - 直接在 main 分支提交（coordinator 指示续作 + .planning/config.json branching_strategy:"none" + 本阶段前 9 个 commit 均在 main 的既成惯例）
  - walking 续传判据取 upsert 前快照（修复 fresh 导入 files_done 被计为 files_total 的双重计数——E2E 前由测试暴露）
  - embedding 阶段接通 P3 embed_missing_chunks（orchestrator 指示）：惰性导入、no-op-safe（NullEmbedder→0→skipped_phase3；异常→log 降级不 failed）
  - 续传测试注入点改为 DB 进度层 stage 级失败（计划原案「chunker 第 3 文件抛异常」与 ARCHITECTURE 失败表「单文件异常→skip 不中止」互斥，以失败表为准）
  - E2E 取消/杀进程用合成 1200 文件 zip（本仓 158 文件 ~1s 跑完，取消窗口不足）
  - E2E-4 泄漏探针排除 redact.py 自身模式定义源（扫描器自举悖论：探针命中的 2 行是检测器正则字面量，非密钥）
metrics:
  duration: 75min
  completed: 2026-11-04
actuals:
  tokens: 16625   # chars/4 over realized diff (66502 chars, 9 files)
  tasks: 5
  commits: 4      # b0a5eb5, ce3326e, 19e408a, 4d36841（gsd-plan-head-before-2-01=3dd1a46 起 measure）
  plan_head_before: 3dd1a464014f89a003edc032047d8352c18a9a07
  plan_head_after: 4d36841
status: complete
---

# Phase 2 Plan 01: 摄取管线与导入体验（零 LLM） Summary

零 LLM 工程摄取管线全链路：zip/本地目录 → 安全遍历（目录/后缀/lock/密钥文件名 denylist + zip 炸弹/slip/符号链接防护 + GBK/CRLF 解码链）→ 内容级密钥 redact → tree-sitter AST 分块（行级/md 标题降级）→ knowledge_chunk 落库（sha1 断点续传 + 协作取消 + 孤儿回收），配 202/进度/取消/重试 API 与前端导入面板；全程零推理调用（运行时计数炸弹 + 静态扫描双断言）。

## Tasks Delivered

| Task | 内容 | Commit | 结果 |
|------|------|--------|------|
| 1（前序执行者已完成） | mini_repo 夹具 + walker + redact | 0bf681f | 全绿（本计划验证复核通过） |
| 2（前序执行者已完成） | AST-aware chunker | 3e065e0 | 全绿（本计划验证复核通过） |
| 3（本次续完） | jobs + runner（阶段机/协作取消/sha1 续传/孤儿回收）+ 修复续传判据次序 bug | b0a5eb5 | 10 例全绿；双计数 bug 根因修复 |
| 4 | project API 路由 + main.py 孤儿回收钩子 + ingest_upload_dir 配置 | ce3326e | 8 例全绿 |
| 5 | 前端 zip 导入按钮 + 进度/取消/重试面板 + client.js 包装 | 19e408a | vite build 无错；grep 门达标 |
| 修 | sweep_orphans error 记录真实末阶段（E2E-3 实测发现） | 4d36841 | 测试复核通过 |

## Verification

| 项 | 命令/方法 | 结果 |
|----|----------|------|
| 单元/集成全量 | `python -m pytest tests/ -q` | **128 passed, 6 skipped**（6 skip 为 P3 的 opt-in DB 集成测试，P3_DB_TESTS 门控） |
| MH-4 静态零 LLM | `grep -rn "complete_text\|default_backend" app/ingest/ \| wc -l` | **0** |
| MH-4 运行时零 LLM | test_full_ingest_zero_llm（monkeypatch default_backend 计数炸弹） | **炸弹计数 0** |
| E2E-1 真栈 zip 全链路 | mini_repo.zip → :8100 import | **202 → done 200**；13 文件 → 19 chunks（code 12 + doc 7）；symbol_name ∈ {greet, run_pipeline, Engine} count=**3**（≥3 达标）；walking/chunking=done、S3..S7=skipped_phase3/4 |
| E2E-2 取消 | 1200 文件合成 zip → 202 → cancel | **202 运行中确认 → {"status":"cancelled"} → 终态 cancelled**；已写行保留 |
| E2E-3 kill→孤儿回收→续传 | 895/1200 时 tree-kill 后端 → 重启 | **"orphan ingest jobs marked failed: 1"**；status=failed，error 含 interrupted；retry → **done 1200/1200**；`count == count(DISTINCT (source_path, chunk_index))` = **6000 == 6000**（零重复） |
| E2E-4 零密钥泄漏 | 本仓库自举导入 + psql LIKE 探针 | 夹具密钥 sk-fake…78 **0** 命中；`%BEGIN%PRIVATE KEY%` 2 命中全部为 redact.py 自身模式定义行（探针修正后 **0**，见偏差 7）；skipped 清单可见（9 条：.env/.npmrc/secret_file、package-lock lock_file 等） |
| E2E-5 前端手动验收 | dev_test_stack.sh → :5266 三态观察 | **未执行**（浏览器手动验收留给用户；vite build ✓、grep 门 ✓、面板逻辑经代码走查） |
| MH-8 grep 门 | client.js 6-name / TreeView pattern | **6**（≥6）/ **3**（≥3）✓；MH-8 行内 4-name 子检查=4（<5，见偏差 8） |
| 010 迁移 | dev_test_stack.sh 幂等重放 | 迁移已应用(幂等): 010_code_project.sql ✓ |

## Deviations from Plan

1. **[Rule 1 - Bug] walking 续传判据次序错误（files_done 双重计数）**
   - **Found during:** Task 3 测试收尾（test_full_ingest_zero_llm / test_cancel_mid_chunking 失败）
   - **Issue:** `_stage_walking` 在 project_file upsert **之后**才查 resume_state，fresh 导入把本轮刚写的 13 行误判为「上轮已完成」→ files_done=13，chunking 再 +1/文件 → 26；取消测试也因轮询读到 walking 阶段的假 files_done 而误判时序
   - **Fix:** 续传判据取 upsert 前快照（pre_rows）；files_done 初值 = sha1 未变且 chunk_count>0 的文件数
   - **Commit:** b0a5eb5
2. **[Orchestrator 指示] embedding 阶段接通 P3 契约**：计划原文为 no-op 桩；按 orchestrator 要求改为调用 `embed_missing_chunks`（惰性导入、no-op-safe：返回 0/异常均 log 降级标 skipped_phase3，不置 failed）。E2E 证实 NullEmbedder 路径 embedded=0 正常。
3. **[Task 3] 续传测试失败注入点重设计**：计划「monkeypatch chunker 第 3 文件抛异常→failed」与 ARCHITECTURE 失败表（单文件异常→skip 不中止）互斥；改为 DB 进度层 stage 级失败（update_progress 第 3 次调用抛 RuntimeError，属失败表认定的 fatal 类别）。该文件 chunk 已先提交，断言由 [:2] 修正为 [:3]。
4. **[Task 3] 阶段完成标记补齐**：walking/chunking 完成后 stage_progress 记 "done"（取消中途不标），满足 MH-1 的「七阶段可观测」。
5. **[Task 4] config.py 追加 `ingest_upload_dir`**（计划授权的 grep-确认-缺失-追加路径；P1 仅有 ingest_upload_max_bytes）。
6. **[Task 5] 轮询用 setTimeout 链式替代计划字面的 setInterval**：请求慢于周期时不重叠，卸载/终态双清理语义不变。
7. **[E2E-4] 泄漏探针修正**：`%BEGIN%PRIVATE KEY%` 命中的 2 行是 redact.py 自己的正则字面量（`r"-----BEGIN [A-Z ]*PRIVATE KEY-----"`，redact.py:19）——扫描器扫描含检测器源码的仓库必有的自举悖论，非泄漏。修正探针排除 `app/ingest/redact.py` 后为 0；夹具密钥独立探针本来就为 0。
8. **[MH-8] client.js 4-name 子 grep = 4 < 5**：4 个函数名在 client.js 各出现一次（无内部调用点，前端调用点在 TreeView.jsx）；Task-5 的 6-name 检查 = 6 ≥ 6 达标，判定为计划侧子集口径误标。
9. **[E2E] 取消/杀进程窗口**：本仓 zip（158 文件）~1s 跑完，取消窗口不足；E2E-2/3 改用合成 1200 文件 zip（计划 E2E-2 的 `zip -qr` 自举等价替换）。
10. **[E2E-3 衍生 fix] sweep_orphans error 文案先覆写后取值** → `last stage=failed` 恒真；改为先取原状态（4d36841）。

## Known Stubs

无功能性 stub。S4..S7（summarizing/synthesizing/extracting/planning）为**计划内**的 no-op 桩（Phase 4 接管），stage_progress 如实标注 `skipped_phase4`，前端对应阶段显示「即将可用」副标——阶段边界如实呈现，非静默假装完成。embedding 桩已按 P3 契约接线（无端点时 NullEmbedder→0→skipped_phase3，合法降级）。

## Deferred Items

- **E2E-5 前端三态手动验收**：需浏览器上传 mini_repo.zip 观察 进度/取消/失败 三态（后端 API 三态均已由 curl E2E 覆盖；前端 vite build + grep 门通过）。
- PG16 E2E 数据残留：growth_agent_test 库留下 5 个测试 project（mini_repo ×1、本仓自举 ×3、合成大仓 ×2 中 1 cancelled）——测试库约定可随便删，如需干净可 `TRUNCATE knowledge_chunk, project_file, code_project, learning_material CASCADE`。
- dev_test_stack.sh 的 uvicorn --reload 树杀语义：reloader 父进程死亡后 worker 可短暂存活并持 inherited socket（Windows multiprocessing 特性），E2E-3 首次 kill 因此漏杀；测试/运维杀进程建议 `taskkill //F //T` 树杀。
- `.planning/research/DEEPTUTOR-REFERENCE.md` 为工作区既有未跟踪文件（非本计划产物），未处置。

## Self-Check: PASSED

- [x] app/ingest/{jobs,runner}.py、tests/{test_ingest_runner,test_ingest_api}.py 在盘且已提交
- [x] 4 个 commit（b0a5eb5 / ce3326e / 19e408a / 4d36841）均在 git log（base 3dd1a46）
- [x] `git rev-list --count 3dd1a46..HEAD` = 4，与 actuals.commits 一致
- [x] 前端两文件改动已提交（19e408a），vite build 通过
- [x] 测试栈已停止（:8100/:5266 零监听），mcp-server 等无关进程未受影响
