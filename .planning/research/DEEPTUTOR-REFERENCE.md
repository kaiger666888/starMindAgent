# DeepTutor 调研：与本工程的关联与借鉴清单

**Date:** 2026-11-04
**Object:** HKUDS/DeepTutor v1.7.1（本地 clone：`C:\Kais_Projects\Git_Projects\Github\DeepTutor`）
**Method:** README/AGENTS.md 全文研读 + 3 个并行子系统代码深查（记忆系统 / 教学法闭环 / RAG 管线），所有结论带 文件:行号 出处。

---

## 1. 定位对比（是否相关）

| | DeepTutor | sMA (本工程) |
|---|---|---|
| 一句话 | agent-native 学习工作台（~20万行，v1.0 起 Tools+Capabilities 插件模型重写） | 概念探索式学习智能体 + 工程导入→概念知识库 |
| 材料对象 | 文档/教材/PDF/视频（**代码文件当纯文本**，无 AST 分块） | **代码工程**（AST 顶层切分，我们独有/超前） |
| 学习组织 | Mastery Path（gate 驱动循环）+ Book + Reading + Practice | 4 层认知路线（LEARNING-SCIENCE R1–R10，理论依据更深） |
| 记忆 | L1 trace / L2 facts / L3 synthesis 纯文件 + Memory Graph | 概念图三态 + 学习画像 + 记忆卡片 |
| 间隔复习 | FSRS 风格对象级调度 + SM-2 题卡级 + Anki 导出 | streak-3 归档 + 到期队列 |
| Agent 接口 | CLI NDJSON / SDK / MCP / Skills 生态 | MCP server（方向一致，规模小） |

**结论：高度相关，但不是竞品抄写对象，而是「学习闭环与数据可靠性工程」的参照实现。**
- 它把我们要在 Phase 5/6 做的「掌握判定→证据→间隔复习→画像」闭环在量产环境里打磨过（6 个月 40+ release，修的全是真实刷分/崩溃/幻觉边角）。
- 它没做代码感知分块——我们的 Phase 2/4 核心管线反而没有直接可抄对象，属于差异化优势。
- 我们的学习科学理论层（LEARNING-SCIENCE.md 30+ 文献 R1–R10）比它的 Mastery Loop 设计更有依据；它强在机制工程实现。

---

## 2. 三大子系统调研结论（浓缩版）

### 2.1 记忆系统（`deeptutor/services/memory/`）

- **纯文件三层**：L1 = `trace/<surface>/<date>.jsonl` append-only（trace.py:35-79）+ snapshot entities（snapshot/entity.py:19-27，adapters.py 从 7 个 surface 读「当前存在什么」）；L2 = 每 surface 一个 Markdown `L2/<surface>.md`，entry = `- text [^1] <!--m_ULID-->` + 文末 footnote 指向 L1 id，**text 硬上限 240 字符**（ops.py:16）；L3 = `recent|profile|scope|preferences` 四 slot，refs 刻意用 surface 名构成三跳链 L3→L2→L1（update.py:466-471）。
- **派生全靠手动触发**（Workbench 按钮，无 session-end hook），增量判定 = meta.json 存 seen-id 集合做 set diff（consolidator/meta.py:10-29），对时间戳/时区/重放鲁棒。
- **chunk-local 引用池硬校验**：LLM 只能引用当前 chunk 文本中出现的 entity marker，越界剔除/拒绝 + 常见幻觉形式归一化（consolidator/references.py:125-163, 313-345）。
- **update / audit / dedup 三模式分离**：audit 把每条 bullet 后拼其全部 refs 完整原文（"no truncation, ever"）让 LLM 按行号核改（modes/audit.py:404-454）；全部走可见 Run（事件 ring buffer + cursor 重放 + 逐写 undo checkpoint，runs.py:205-235）。
- **注入双通道**：默认 read_memory 工具按需读（描述明说 not on every turn）；UI opt-in 后 L3 才进 system prompt；L2 永不注入；挂载门控 fail-closed（无 L3 内容就不挂工具）。
- **bounded tutoring memory**（capabilities/mastery/memory.py）与三层记忆是两回事：结构化 JSON 滚动摘要 `{covered_archive_ids, learner_state[], ...}`，**覆盖率校验**（covered ids 必须精确等于新供 exchange 集合，编造/遗漏整包拒收重试，:182-253）、硬 token 顶、溢出降级为指针消息、常驻提示「摘要是记忆不是证据」。
- L3 无容量上限/衰减；卫生靠写入约束（≤240 字符、delete 必须带 contradicted/superseded/stale/low-signal 理由、偏好幂等去重）。

### 2.2 教学法闭环（`deeptutor/learning/` + `deeptutor/capabilities/mastery/`）

- **知识点 4 类型**（memory/concept/procedure/design，models.py:25-34）→ **双轨 gate**（policy.py:33-51）：MEMORY/PROCEDURE 走量化门 `mastery_levels ≥ 0.9`；CONCEPT/DESIGN 走质性门（服务端 LLM 判 Feynman 讲解，模型传的 `passed` 参数已废弃被忽略，tools.py:1954-2064）。gate 类型随数值一起发布（`gate_kind()`）避免「mastery 1.0 / mastered=false」无解显示。
- **判分**：确定性优先（choice 精确 / short SequenceMatcher≥0.85 / open 关键词≥0.6，grading.py:13-49），答案键存服务端 PendingQuestion 从不经模型转述；LLM 语义判分 verdict **confidence<0.8 一律 ungraded，不计负证据**（semantic_assessment.py:46-56）。
- **掌握分**：近 5 次近因加权（0.5/0.7/0.85/0.95/1.0）+ **置信度封顶**（1 次尝试封顶 0.5、2 次 0.8——防侥幸，mastery.py:24-37）；被 hint/看材料辅助的尝试不计入（`independent` 标志）。
- **流转游标** `next_objective()`（policy.py:281-388）：①未判分挂起问题 → ②到期复习 → ③模块序第一个未过 gate 点（已过直接跳过=test-out）→ ④complete。 LearningStage 7 阶段流水线已是遗留物，被 gate 驱动取代；替代品是**不存储、按证据推导**的 `learning_stage()`（policy.py:110-137，含 teaching_record_unverified 等诚实态）。
- **申诉链**：defer（挂起永不计掌握）/ repair_question（质疑题目作废重判）/ void / 学习者 override 单独标 provenance=learner；skip 不给任何掌握分。
- **LearningEvidence append-only 事件流是唯一事实源**（models.py:173-199）：source/assessment_type/result/quality/hints_used/response_time/turn 溯源；跨表层成绩经 `_is_trusted_linkage` 校验后 apply，乱序事件按时间戳重放，中断补账（assessment.py:301-539）；SRS 状态可 `replay()` 全量重建（scheduler.py:573-600）。
- **调度器**（自述"非 FSRS 拟合"但字段/公式 FSRS 风格）：stability = interval/−ln(retention)；difficulty += 0.12((1−quality)−difficulty) + 0.08×surprise；**反 gaming**：同会话 <0.25 天成功不涨 stability（#1541）、hint 正确 quality 封顶 0.6、重试正确打 0.6 折、desired_retention 调整从调度锚点重算不算复习；策略模板绑定时冻结快照不追溯（review_strategy.py）。
- **Question Bank 单一判题汇**：`(origin_type, origin_ref, turn_id, question_id)` upsert 去重；SQLite 触发器把错题自动种进每日 SM-2 队列（storage.py:61-89）；review 提交三重保护（request_id 幂等 / version 乐观并发 / 事务内重查客观答案——答错评 good 直接拒绝）。
- **mastery_mode 工具门控**：门控在**调用时**执行而非挂载时；拒绝消息必须点名解锁动作（mode.py:20-38, 148-164）。
- **Little Tutor**：子线程 = 独立 session + `parent_session_id` + `tutor_source_message_id`；**每回合从父会话 fresh 读消息树**（"never answers from a stale copy"），selection 必须锚定到权威源消息（多重归一化匹配，锚不上 400）；不读写全局记忆（_turn_runtime_shared.py:1451-1762）。
- **Learning Journal**：mission / session handoff（next_focus）/ ADR 式 records；注入只带 mission+last_session，「回合开销不随历史增长」。

### 2.3 RAG 管线（`deeptutor/knowledge/` + `deeptutor/services/rag/`）

- 分块：唯一 SentenceSplitter 512/50，**无任何代码/结构感知分块**（.py 在 TEXT_EXTENSIONS）。
- **Embedding 签名**（index_versioning.py:46-64）：binding/model/dimension/base_url/api_version/role_semantics → sha256[:16] 写进每个 version meta.json；读路径只解析匹配签名版本，不匹配返回结构化 `needs_reindex` envelope；切回旧模型自动恢复（manager.py:161-322 对账旗标）。LightRAG 层进一步冻结完整模型身份（reasoning_effort/wire_api 等都进 fingerprint），历史身份未知的索引「可查但拒绝增量写」。
- **断点续传**（llamaindex/storage.py）：按 source 分组，每组完成即全量快照 + fsync + 原子目录换位（`.previous-` 备份 + 崩溃恢复）；恢复要求 4 重一致（signature/源集合/逐源 hash/向量合法性）；**崩溃后 in-flight 一律标 unknown 而非成功**；编排层 `.indexing-run.json` journal + 跨进程文件锁。
- **发布门禁**：verify_persisted_index 四重验证，最后一步**用库内已存向量实际 retrieve 一次**，全过才原子翻 `state=published`（storage.py:635-655）。
- **版本化索引**：re-index 永远写新 `version-(N+1)`，旧版本原地保留到新版本验证发布；失败空目录自动清理。
- **混检可靠性**：BM25 top_k 超语料抛错→钳制（retrievers.py:99-105）；**零分词法命中过滤掉再进 RRF**（_MatchedOnlyRetriever，防 CJK/小库把垃圾排进 top-k，:29-42）；BM25 缺失降级 vector-only 必须 **warning**（#1792 教训：INFO 级等于静默）。
- **批校验**：每批 validate_embedding_batch（数量/逐坐标非 NaN/批内维度）+ 跨批维度守门（首批定 expected）；429 滑动窗口重试 + key 轮换 + 传输退避 + 索引前连通性冒烟（数小时 reindex 不因瞬态 429 报废）。
- **kb eval**（services/rag/eval/）：JSONL `{query, gold}`，**gold=逐字摘录**（跨重建/换 embedding 稳定可比）；runner 直接驱动**生产检索路径**（评分即生产）；metrics 纯函数（hits[i]=第 i 名覆盖的 gold 集合，Recall/MAP 天然正确）；`kb eval-diff` 按 query id 对齐两份报告出逐指标 delta；失败 case 剔除聚合单独报告。
- **引用可追溯**：SourceRef 含 sha256 source_digest + page_index + parser_signature，取页先验 digest；manifest 把文档清单作为权威事实注入 system prompt（检索命中不得推断文档数量）。
- **失败核算**：DocumentIndexResult 强制逐文件 processed/failures（"无异常≠成功"）；异常归类稳定 failure_code（timeout/resource_exhaustion/dependency_missing）；恢复话术作为固定常量写进 journal；错误信息全链路 redact（bearer/api_key/带凭据 URL，尾部截 1600 字符）。
- 卡死防护 stall guard（600s 无进展抛错）；索引 LRU（2 个/10min）；tqdm 仅 tty 开启防 BrokenPipeError 杀索引。
- Skills 导入安全门（对 zip 上传有参考）：path-traversal/entry-count/size/压缩比/suffix/symlink 六检 + 可执行位剥离（README import safety gate）。
- **durable turn runtime**（app/service.py + session/_turn_runtime_shared.py）：client_submission_id + payload digest 幂等、TurnLease 互斥（lease 丢失检测）、重启后 live turn 标 interrupted 固定文案。
- **isolated worker**（runtime/isolated_worker.py）：重解析跑短命子进程（pickle 文件传参）、有界并发槽（默认 2）、超时击杀、取消时 shield 子进程清理（"断开的请求不会留下孤儿解析器"）。

---

## 3. 借鉴行动清单（2026-11-04 二次反思修订版）

> 初版提出 19 条；当日以 5 个并发审查 agent 对照真实代码与已承诺计划逐条反思（如无必要勿增实体），结论：**19 条 → 采纳 4 条最小动作 + 1 条推迟 + 1 条可选**，其余 14 条删除。判定依据逐条见本节与 §5；原建议编号保留以便追溯。

### 采纳（进对应 Phase plan 的最小动作）

| # | 动作 | 落点 | 规模 |
|---|------|------|------|
| A1 | 词法腿打分改大小写不敏感（`t in r[1]` → 大小写不敏感比较），对齐 ILIKE 召回口径；修复零分行拿 lex rank 进 RRF、污染 matched_chunks 的真实回归（旧路径 service.py:328 承诺过 score≥1 语义） | retrieval.py:132（Phase 3 收尾） | 1 行 |
| A2 | checkpoint 判分一句话规格：识别/追踪题用落库参考答案确定性判分；自解释题 LLM 判分输出 confidence，**<0.8 该题不计对、也不写 failed_concepts**（ungraded 走既有换题重测，无新表无新状态机） | Phase 6 checkpoint plan（R6/R10 落点不变） | 1 句规格 |
| A3 | 卡片复习间隔 D1→D2→D4：due_at 由硬编码 `tomorrow` 改为按 streak 查 `[1,2,4][streak]` 天；与 LEARNING-SCIENCE R7 一致，顺手修「forgot/retry 也次日到期」缺陷 | routes_cards.py:178（Phase 6 卡片 plan） | ~5 行 |
| A4 | 画像生成三件套：① 修复喂给 LLM 的是裸 UUID 的断链（注入 canonical_name 映射——现存真 bug）；② 输出逐条校验概念可解析，坏条丢弃不整包重试；③ prompt 加「画像是记忆不是证据」 | Phase 6 画像 plan（CLO-01） | 1 小函数+prompt |

> **落实状态（2026-11-04 当日完成）**：A1 → retrieval.py:137-139（`terms_lower` 双侧 lower）+ test_retrieval_logic.py 新增 `test_lexical_leg_scoring_case_insensitive`；A2 → LEARNING-SCIENCE.md R6 增补「判分机制」条目（ungraded 语义已入规格权威）；A3 → routes_cards.py 新增 `_UNDERSTOOD_INTERVALS_DAYS=[1,2,4]`（understood 按 pre-streak 取档，forgot/retry 保持 +1，归档语义零改动）+ 新建 tests/test_cards_schedule.py 5 例；A4 → memory/service.py（`_collect_user_qa` 概念名注入 + `_validate_profile` 逐条校验（含 alias 归一）+ `_SYSTEM` prompt 行）+ 新建 tests/test_profile_service.py 5 例。合并目标测试 42 passed；全量回归 207 passed, 10 skipped。改动均在工作区未提交（与用户 Phase 4 WIP 分开存放）。

### 推迟 / 可选

- **检索评测集**（原 #4）：推迟到真实 embedding 端点跑通且有真实工程语料之后；届时最小版本 = 10–20 条手工中文 query、gold=期望命中的 source_path、一个 pytest 断言 top-3 含 gold path。不建 JSONL/eval-diff 工具链（golden_concept_clusters.json 是概念归一化评测资产，与检索评测无关，勿混用）。
- **`_parse_validate` 补逐坐标 NaN 检查**（原 #2 残留，约 5 行）：可不做——PG 路径 pgvector 拒收 NaN → INSERT 报错 → 单事务回滚（响亮失败非静默污染）；sqlite 向量腿整体禁用。

### 删除（14 条，按删除原因归类）

**已实现或已被更简机制覆盖**（多带有测试锁定）：
- #3 embedding 签名/needs_reindex：行级 embed_model 过滤已交付已测试（retrieval.py:162 + embedder.py:280-284 写侧自愈 + test_retrieval_db.py:143-153）；签名唯一多覆盖的「换端点不换名」场景由运维约定解决（复跑导入即幂等自愈），不值得新协议面。
- #7 seen-id 集合增量：文件级 sha1 + is_summarized + 阶段 done 三层断点在位；提炼单元是文件不是 chunk；chunk 级集合在「sha1 变更→chunk 全删重切」语义下反而会整批失效。
- #8 failure_code 枚举+固定恢复话术：ING-05/OPS-03 已达成且有测试（error 列存阶段+原因、逐文件 skip+`chunk_error:` 稳定前缀、orphan sweep、一键重试）；枚举的目标故障类（LLM 超时类）按 Phase 4 设计永不进 failed 通道，枚举无消费方。
- #1 的 top_k 钳制与降级 warning 两点：词法腿是 SQL+Python 切片天然不抛错；异常降级已 log.warning（retrieval.py:172-174），门控降级（NullEmbedder）是设计合法态，每次查询 warning 只会刷屏。
- #16b 卡片导出 GUID：导出功能不在 ROADMAP；建卡幂等已由 `uq_card_user_qa_concept` 唯一索引承担（cards.py 冲突静默跳过）。
- #18 zip 安全六检：5/6 已实现（entry-count/size×4 帽/suffix DENYLIST/symlink 拒绝/path-traversal 由「全程 zf.read 零落盘」结构性消除）；压缩比与可执行位剥离在零落盘架构下是仪式性防御，零新增代码。
- #19 runner journal/跨进程锁/stall guard：orphan sweep 已有且语义更强（单进程重启即死亡确定，failed+末阶段 > unknown）；并发写者枚举后无「双实例共库」真实拓扑；LLM 逐调用超时+预算帽已覆盖慢阶段。

**场景错配**（DeepTutor=多用户长周期防刷分产品；本工程=单租户一次性管线，学习者=开发者本人）：
- #5 chunk-local 引用池：LLM 输出协议从不含引用 id，概念候选由 jieba 从输入构造、天然 ⊆ 输入；摘要侧 path 锚定已在制品实现（LLM 返回 path 与输入 batch 精确匹配，未知丢弃）；证据指针已由 EMB-03（检索层）与 RTE-05（卡片层）承担，问题形状不存在。
- #6 三模式分离：一次性管线无「反复 consolidate/audit」场景；变更语义=删旧重来（sha1 变更→重置重跑）；去重已由 SYN-03 承诺（pre_dedup+normalizer 三级+golden 复测门）。
- #10 近因加权+置信度封顶：与「进度由 checked/understood 派生、无新写路径」（RTE-02）冲突；每级最多 2 次尝试，近 5 次加权窗口数学上填不满；防刷分是错套场景（fading 判据只需「一次通过」布尔，已有）。
- #11 申诉链：换题重测即申诉出口；质疑题目走既有 reask / 重规划（plan_version 已预留）；单租户质疑频率≈0。
- #12 工具调用时门控：无门控对象（MCP server 是无状态代理，无模式状态机）；与「路线是导轨非围栏」「checkpoint 是指南非闸门」（Anti-Pattern 8）直接矛盾。
- #14 LearningEvidence 事件流：画像已从 qa_step 原始行全量重算再 upsert（事件推导性质隐式成立）；「replay 重建」唯一潜在消费者是 FSRS——与 #15 互为成本理由，一起砍则两个都不欠；checkpoint 评分落库本就是 R10/Phase 6 首个 plan 的既定动作，无需以「事件流」名义提前到更早阶段（「migration 010 之后尽早定」是虚假依赖）。
- #15 的 FSRS 字段与反 gaming 细节：与 LEARNING-SCIENCE R7「沿用现有 streak 机制、优先投资卡面质量」直接冲突（本文档 §4 自己声明 LEARNING-SCIENCE 为规格权威，初版行动清单却违反了它）；单租户无刷分动机；间隔升级缩窄为 A3 的 D1→D2→D4。
- #16a 错题自动进复习队列：突破 RTE-05 的 12–17 张硬配额（卡型表里没有错题卡来源）；失败概念处置已有 remediation fork + failed_concepts→profile.weak + 「建议先修复」三重承诺。若 Phase 6 实测缺覆盖，正确形态是「该概念在配额内优先占一个命题卡名额」。

**非行动项**：
- #13 drilldown 保持现设计：结论成立（fork 子 QAStep 节点级锚定优于 Little Tutor 消息流重锚定）但不含动作，性质属 §4；Phase 5 本就承诺复用 fork_child/SSE。

### 阶段映射勘误
初版把 checkpoint/判分类（#9–#12）归入「Phase 5」；按 ROADMAP 实际 Phase 5 只有路线生成，checkpoint/卡片/画像/工具暴露全在 Phase 6。采纳项 A2–A4 已按 Phase 6 标注。

---

## 4. 明确不抄的部分
- 多引擎 RAG 矩阵（GraphRAG/LightRAG/PageIndex…）、Partners/IM 15 渠道、Book/Visualize/Math Animator——产品广度，与定位无关。
- SentenceSplitter 纯文本分块——比我们的 AST 分块弱。
- 三层记忆的纯文件存储——我们用 PG，但「Markdown+footnote 证据链」可作画像/概念的**导出与展示格式**。
- 它的 Mastery Loop 无认知科学文献支撑；我们 LEARNING-SCIENCE R1–R10 保留为规格权威，只吸收其工程机制。
- （2026-11-04 补）#13 drilldown「保持现设计」的结论亦归本节：fork 子 QAStep 节点级锚定优于 Little Tutor 的消息流每回合重锚定，不改。

---

## 5. 二次反思记录（2026-11-04）

**方法**：5 个并发审查 agent 分别对照本工程真实代码与已承诺计划（ROADMAP / 各 Phase PLAN / 测试 / 实际实现），以「如无必要勿增实体」逐条判定初版 19 条建议；两处 agent 结论相左（#1 零分命中是否真实存在、#2 NaN 是否真缝隙）由主会话读源码裁决——均确认：#1 为真实回归（retrieval.py:120 ILIKE 大小写不敏感召回 vs :132 大小写敏感打分），#2 有 pgvector 拒收 + 事务回滚兜底故可删。

**结果**：19 → 4 采纳（A1–A4）+ 1 推迟 + 1 可选；14 条删除。净代码量：1 行（A1）+ ~5 行（A3）+ 1 个校验小函数 + prompt 一句话（A4）+ 1 句规格（A2）。

**反复出现的错配模式**（供未来引用外部经验时自查）：
1. **多用户长周期 → 单租户一次性**：防刷分、申诉链、置信度封顶、事件流 replay 全部服务于「多用户、跨月课程、有 gaming 动机」的产品形态；本工程单租户、单工程 4 级路线、学习者=开发者本人，这些防御防的是不存在的威胁。
2. **持续记忆文档 → 一次性导入管线**：三模式分离、seen-id 增量、bounded 滚动摘要服务于「被反复 consolidate 的记忆文档」；本工程提炼导入时一次跑完，变更语义是删旧重来。
3. **对已有机制的重复发明**：行级过滤 vs 签名、唯一索引 vs GUID、orphan sweep vs unknown journal、构造性 ⊆ 输入 vs 引用池校验——多数场景「更简单的已有机制已在位且带测试」，引用外部经验前先盘点自家库存。
4. **外部机制覆盖自家规格**：初版 #15 与 LEARNING-SCIENCE R7、#14 与 R10 冲突——外部机制不得推翻自家规格权威（§4 自己声明过，初版行动清单却违反了它）。

**反思过程的意外收获**（两个真实 bug，均不在原建议范围内）：
- retrieval.py 词法腿 ILIKE 召回（大小写不敏感）与打分（大小写敏感）口径不一致：ILIKE 命中的行可能打 0 分仍拿 lex rank 进 RRF，且 matched_chunks 计入零分行，违反旧路径承诺的 score≥1 语义（= 采纳项 A1）。
- 画像生成把 `extracted_concept_ids` 裸 UUID 直接拼进 LLM prompt、未解析 canonical_name（memory/service.py:178-187, 262），mastered/weak 输出大概率是 UUID 回显或编造名（= 采纳项 A4①）。

**附带发现**：`.planning/STATE.md` 已过期（仍写 Phase 1 done / 17%，git log 显示 Phase 2/3 已交付、Phase 4 进行中）——引用本文档做 Phase 排期前先刷新 STATE.md。
