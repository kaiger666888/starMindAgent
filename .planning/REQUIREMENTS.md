# Requirements: sMA 工程导入概念知识库 (codebase-to-concept-kb)

**Defined:** 2026-11-03
**Core Value:** 导入一个工程后，学习者能看到该工程的关键概念/架构/技术手段，并沿一条由浅入深的引导路线进行有代码证据支撑的问答式探索。

## v1 Requirements

### 工程导入 (INGEST)

- [x] **ING-01**: 用户可上传一个工程 zip（或指定本地目录路径）发起导入，系统校验大小/类型并创建工程记录
- [x] **ING-02**: 导入运行中用户可看到实时阶段进度（当前阶段名、各阶段状态、可取消），进度查询接口即时返回
- [x] **ING-03**: 导入中断后可从断点续传（已完成阶段/已处理文件不重复执行，sha 断点）
- [x] **ING-04**: 导入自动过滤依赖目录/二进制/锁定文件（.git/node_modules/venv/dist 等），并对疑似密钥文件内容做 redact 后再入库
- [x] **ING-05**: 导入失败时用户看到明确的失败阶段与原因，可一键重试

### 代码分块 (CHUNK)

- [x] **CHK-01**: 工程源文件被切分为 knowledge_chunk（chunk_type='code'/'doc'，含 source_path/language），孤立函数/类符号可被定位
- [x] **CHK-02**: 函数/类保持完整不被切断（AST 感知分块，超长块二分降级）
- [x] **CHK-03**: 语言分层支持：Python/JS/TS AST 级分块，其余主流语言行级降级，全部文件可分块可检索

### 向量检索 (EMBED)

- [x] **EMB-01**: 知识分块写入 1024 维 embedding（bge-m3 或 OpenAI 兼容端点），批量调用，embed_model 一致性守门（查询过滤混模型行）
- [x] **EMB-02**: 材料上下文检索升级为混合检索（jieba 词法 + 向量 RRF 融合），向量腿不可用时自动纯词法降级，接口签名不变
- [x] **EMB-03**: QA 回答注入的工程上下文携带 source_path 证据（可跳转到文件:行）

### LLM 提炼 (SYNTH)

- [x] **SYN-01**: 每个源文件生成短摘要（归属模块），存 project_file；模块级汇总存 project_module
- [x] **SYN-02**: 生成工程全景报告（技术栈/架构地图/关键机制/模块清单/阅读建议），作为工程 L0 层答案与后续探索的上下文底座
- [x] **SYN-03**: 关键概念/技术手段/架构组件抽取进入概念图（origin='domain_graph'，domain_tag=工程名），受概念配额约束且跨工程不误合并
- [x] **SYN-04**: LLM 调用受每工程硬预算上限约束，超限按文件重要性采样降级，全部 LLM 阶段有非 LLM 兜底

### 探索路线 (ROUTE)

- [x] **RTE-01**: 导入完成后自动生成 4 层探索路线（L1 全景鸟瞰→L2 架构地图→L3 关键机制→L4 细节精通），每层含引导问题、目标概念、掌握检查点（基于 LEARNING-SCIENCE 路线规格）
- [x] **RTE-02**: 用户在路线面板可查看每层状态（未开始/进行中/已通过）与整体进度
- [x] **RTE-03**: 点击路线层引导问题即发起对应 QA 探索（复用 drilldown/SSE 流式），回答计入路线进度
- [x] **RTE-04**: 每层设掌握检查点（如 3 题对 2），通过后解锁下一层；连续首轮通过触发引导淡化（提示减少）
- [x] **RTE-05**: 路线探索中抽取的概念可生成记忆卡片进入既有复习系统（每路线 12-17 张，问题先行、附代码证据指针）

### 学习闭环 (CLOSE)

- [x] **CLO-01**: 学习画像反映工程路线掌握度（route_mastery 分层状态）
- [x] **CLO-02**: 概念图可视化路线进度（路线触及/已掌握节点态），单视图节点数有性能护栏（≤30 路由节点）

### Agent 接入 (MCP)

- [x] **MCP-01**: MCP 暴露 import_project / get_import_status / exploration_route 工具，agent 可导入工程并按路线引导探索

### 运维加固 (OPS)

- [x] **OPS-01**: 新迁移幂等；修复 dev_test_stack.sh 迁移门控（新迁移总是被应用）
- [x] **OPS-02**: sqlite 回退保留（vector 列 with_variant 处理），现有测试全绿
- [x] **OPS-03**: 导入长任务 DB 持久化 + 202 即返回 + 进度查询，重启后孤儿任务可被识别

## v2 Requirements

### 增强项

- **EMB-11**: HNSW 索引按批量导入优化（先载后建/定期重建）
- **RTE-11**: 路线自定义（用户调整层数/问题/目标）
- **ING-11**: 本地目录监视自动重导入（文件变更增量更新）
- **SYN-11**: Mermaid 依赖图/架构图渲染进全景报告
- **MCP-11**: mastery 查询与卡片生成 MCP 工具

## Out of Scope

| Feature | Reason |
|---------|--------|
| 多用户/鉴权体系 | 单租户本地部署定位（PROJECT.md 约束） |
| 全量 AST 语义索引/数据流分析 | 成本高收益边际；Cursor 2026 也弃 embedding 存储转 grep-first（FEATURES.md） |
| repo 打包/摘要类功能自研 | Repomix/gitingest/uithub 已商品化，导入自有管线足够 |
| IDE 插件 | Web + MCP 已覆盖场景 |
| C/C++/Rust 等 AST 级分块 | 行级降级已可检索，AST 只保 Python/JS/TS |

## Traceability

| Requirement | Phase | Status |
|-------------|-------|--------|
| ING-01 | Phase 2 | Complete |
| ING-02 | Phase 2 | Complete |
| ING-03 | Phase 2 | Complete |
| ING-04 | Phase 2 | Complete |
| ING-05 | Phase 2 | Complete |
| CHK-01 | Phase 2 | Complete |
| CHK-02 | Phase 2 | Complete |
| CHK-03 | Phase 2 | Complete |
| EMB-01 | Phase 3 | Complete |
| EMB-02 | Phase 3 | Complete |
| EMB-03 | Phase 3 | Complete |
| SYN-01 | Phase 4 | Complete |
| SYN-02 | Phase 4 | Complete |
| SYN-03 | Phase 4 | Complete |
| SYN-04 | Phase 4 | Complete |
| RTE-01 | Phase 5 | Complete |
| RTE-02 | Phase 5 | Complete |
| RTE-03 | Phase 5 | Complete |
| RTE-04 | Phase 6 | Complete |
| RTE-05 | Phase 6 | Complete |
| CLO-01 | Phase 6 | Complete |
| CLO-02 | Phase 6 | Complete |
| MCP-01 | Phase 6 | Complete |
| OPS-01 | Phase 1 | Complete |
| OPS-02 | Phase 1 | Complete |
| OPS-03 | Phase 2 | Complete |

**Coverage:**
- v1 requirements: 26 total
- Mapped to phases: 26
- Unmapped: 0 ✓

---
*Requirements defined: 2026-11-03*
*Last updated: 2026-11-03 after roadmap phase mapping (6 phases, 26/26 mapped)*
