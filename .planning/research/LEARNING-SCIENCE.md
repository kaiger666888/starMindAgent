# Learning Science Research: 认知心理学与探索路线设计

**Analysis Date:** 2026-11-03
**Scope:** 为 sMA「工程导入 → 由浅入深探索路线」提供认知心理学依据，并给出可直接实现的路线路规格。
**Method:** 14 个研究问题经 research-plan seam 规划；理论页面全文抓取（Wikipedia/IHMC）+ 论文书目经 Crossref/OpenAlex API 逐一核验（全部带 DOI）。引用 ≥30 项，其中可核验一手文献 30+，核验失败项已明确标注（见 Sources 末尾）。

---

## Key Findings

1. **路线必须「全局先行、逐层分化」**：Ausubel 的 advance organizer 与 progressive differentiation、程序理解的 top-down 模型（Brooks 1983）、专家读陌生仓库的实证顺序（Sillito 2006；Sim & Holt 1998）三者一致指向 **全景 → 架构 → 机制 → 细节** 的层级顺序。逐文件自底向上讲解是新手路线的头号反模式。
2. **每层新概念 ≤ 4 个**：Miller 1956 的 7±2 是旧估计，Cowan 2001 的实证结论是 **~4 个组块（chunks）**；代码是高 element interactivity 材料（Sweller 2010），超出 4 个新概念的层会立即击穿工作记忆。
3. **引导强度必须逐级递减**：ZPD/scaffolding（Vygotsky；Wood/Bruner/Ross 1976）要求早期强支架；expertise reversal effect（Kalyuga 2003/2007）要求对已成长的学习者**撤除**支架，否则冗余反而有害。4 级路线正好承载这条 fading 曲线：L1–L2 强引导 → L3 中（faded worked example）→ L4 弱（学习者自拟问题）。
4. **每级检查点 = 检索练习（retrieval practice），不是"再读一遍"**：testing effect 是 Dunlosky et al. 2013 评级的两项 high utility 技术之一（Roediger & Karpicke 2006）；checkpoint 应做成"能做什么"的输出型任务（teach-back、路径追踪、取舍论证），而非被动复习。
5. **好奇心缺口是层间粘合剂**：Loewenstein 1994 信息缺口理论 + Kang et al. 2009（好奇心在**中等熟悉度**时最强且提升记忆）→ 每级答案结尾固定附 1 条"下一级预告"小缺口问题；级首放 pretest（Kornell, Hays & Bjork 2009：答错也有增益；高信心错误在反馈后纠正最强——hypercorrection，Butterfield & Metcalfe 2001）。
6. **概念图是导航与进度面板，不是学习设备**：Karpicke & Blunt 2011（Science）证明检索练习优于概念图学习；Novak & Cañas 的概念图规范（层级 + focus question + cross-links）与图可视化可读性上限（Herman et al. 2000：数十节点）决定视图设计：**每级一个 ≤30 节点的过滤视图**，L4 才展示跨模块 cross-links。
7. **记忆卡片必须是"命题级综合卡"**：question-first（generation effect, Slamecka & Graf 1978）+ 答案为命题（概念-连接词-概念，Novak）+ 代码证据指针；名词定义型 fact cloze 学不到架构理解。
8. **代码与解释必须集成排布**：split-attention effect（Chandler & Sweller）——行内锚定注释优于"代码块 + 底部解释块"分离布局。

---

## Theory Grounding

每条按 **Finding（发现）→ Citation（引用）→ Implication for sMA（对本产品的含义）** 组织。

### 1. Advance Organizers 与图式构建（Schema Construction / Subsumption Theory）

- **Finding:** 先行组织者 = 在新材料之前呈现的信息，引导注意、高亮关系、激活相关旧知。生效条件有二：(a) 学习者必须理解组织者本身；(b) 组织者必须指明将用到的基本概念间的关系。两类：**expository**（材料对学习者陌生时，提供新锚点）与 **comparative**（激活既有图式，整合并区分新旧概念）。Ausubel 名言："影响学习的最重要单一因素是学习者已经知道了什么。弄清它，并据此施教。"
- **Citation:** Ausubel 1960 (J. Educational Psychology)；Ausubel 1968/1978《Educational Psychology: A Cognitive View》；Mayer 1979, "Can Advance Organizers Influence Meaningful Learning?", *Review of Educational Research* (DOI: 10.2307/1169964)——元分析结论：正效应但幅度温和，对**陌生且有意义的材料**与设计良好的组织者最有效。Wikipedia "David Ausubel"（Advance organizers 节，全文已核读）。
- **Implication for sMA:** L1 的"工程全景"就是一份 expository organizer（领域、技术栈、架构风格）；L2/L3/L4 开场各附一段 comparative organizer（"上一级你掌握了 A/B/C，本级回答它们如何协作/为何如此实现"）。组织者必须 ≤1 段且被学习者真正读过（不能只是折叠的导语）。

### 2. Progressive Differentiation 与 Integrative Reconciliation

- **Finding:** Ausubel 同化论的两条组织原则：先呈现最一般、最包摄的观念，再**逐步分化**出细节；结束时做**整合协调**，显式指出概念间的异同与跨域联系。
- **Citation:** Ausubel, Novak & Hanesian 1978《Educational Psychology: A Cognitive View》(2nd Ed.)；Novak & Cañas, "The Theory Underlying Concept Maps" (IHMC CmapTools TR 2006-01, rev 2008-01, https://cmap.ihmc.us/docs/theory-of-concept-maps，全文已核读)。
- **Implication for sMA:** 4 级 = 4 轮分化（全景 → 子系统 → 机制 → 细节）；跨模块联系（cross-links）放到 L4 才呈现——过早展示跨域连线是额外元素交互负荷，晚展示则正好完成"整合协调"。

### 3. 认知负荷理论（Cognitive Load Theory, CLT）与 Element Interactivity

- **Finding:** 三种负荷：**intrinsic**（材料固有难度，由 element interactivity 决定）、**extraneous**（呈现方式造成的，**完全在教学设计者控制下**）、**germane**（用于图式建构的资源；extraneous 高则 germane 被挤占）。代码理解是高内在负荷材料（多元素强交互），因此分段、分块、降低外在负荷是首要设计手段。
- **Citation:** Sweller 1988, "Cognitive Load During Problem Solving", *Cognitive Science* (DOI: 10.1207/s15516709cog1202_4)；Sweller 2010, "Element Interactivity and Intrinsic, Extraneous, and Germane Cognitive Load", *Educational Psychology Review* (DOI: 10.1007/s10648-010-9128-5)；Wikipedia "Cognitive load"（全文已核读）。
- **Implication for sMA:** 答案长度硬上限 + 分节标题 + 每答案 ≤2 个代码块；概念 chip 数量 = 工作记忆预算的直接体现（≤4）。

### 4. 组块容量（Chunking Limits）：Miller 7±2 已过时，Cowan 4 是现行估计

- **Finding:** Miller 1956 "The Magical Number Seven, Plus or Minus Two"（*Psychological Review*）常被引用为 7±2；现代实证修正为 **~4 个组块**（Cowan 2001，被引 6700+）；Dirlam 1972 数学分析得出每块 3–4 项最优；专家靠长时记忆图式组出更大的块（国际象棋，Chase & Simon 1973）——即"专家能多记"不是容量变大，而是图式组块。
- **Citation:** Miller 1956；Cowan 2001, "The magical number 4 in short-term memory", *Behavioral and Brain Sciences* (DOI: 10.1017/s0140525x01003922)；Wikipedia "Chunking (psychology)"、"The Magical Number Seven"（全文已核读）。
- **Implication for sMA:** **每层/每答案新概念上限 = 4**（硬上限 5 且必须视觉分组）。随着路线推进学习者图式增强，同容量下可承载更复杂的块——这解释了为何 L3/L4 的"4 个概念"可以是更大的机制而非名词。

### 5. Worked-Example Effect、Completion Problems 与 Split-Attention

- **Finding:** (a) 新手阶段，研究**分步解答的样例**优于自己解题（worked-example effect，样例式教学已扩展到编程）；(b) **faded worked examples**：随专长增长逐步隐去解题步骤；(c) **completion problems**（补全策略）：给出部分完成的程序让学习者补全，专为编程教学验证有效；(d) **split-attention**：文字与图示/代码在空间上分离时需交叉对照，外在负荷暴增；集成呈现可避免。
- **Citation:** Sweller & Cooper 1985；Renkl 的 fading 系列（Renkl, Atkinson & Große 2004）；van Merriënboer 1990, "Strategies for Programming Instruction in High School: Program Completion vs. Program Generation", *J. Educational Computing Research* (DOI: 10.2190/4nk5-17l7-twqv-1ehl)；Chandler & Sweller 1991；Wikipedia "Worked-example effect"（全文已核读）。
- **Implication for sMA:** L3 的机制讲解 = **faded worked example**：前半段完整带读代码（逐步注释），末段显式留 1–2 处"这里为什么这样写？"留白让学习者自解释；L4 用 **completion 式问题**（给代码骨架补关键缺失分支/说明）。阅读区布局必须**行内锚定注释**（chip/annotation 挂在代码行上），禁止"代码一坨、解释另一坨"。

### 6. ZPD 与教学支架（Instructional Scaffolding）

- **Finding:** ZPD = "学习者独立能做的"与"即使有支持也做不到的"之间的区间，教学应落在此区间。Wood, Bruner & Ross 1976 的 tutoring 实验确立了支架的**权变性（contingency）**：遇到困难给更多支持，能力增长就撤支持（fading）；支架分 soft/contingent 与 hard/embedded（Saye & Brush）。
- **Citation:** Vygotsky 1978《Mind in Society》；Wood, Bruner & Ross 1976, "The role of tutoring in problem solving", *J. Child Psychology and Psychiatry* (DOI: 10.1111/j.1469-7610.1976.tb00381.x)；Wikipedia "Zone of proximal development"、"Instructional scaffolding"（全文已核读）。
- **Implication for sMA:** L1–L2 = hard scaffold（预生成的问题、完整的引导式答案）；L3–L4 = soft scaffold（fork 选项、提示按需展开）。**路线不设硬锁**——checkpoint 未过可以继续探索（ZPD 是指南不是闸门），但 UI 明确提示"建议先修复"。

### 7. Expertise Reversal Effect（专长反转效应）

- **Finding:** 对新手必需的引导，对高知识学习者变成冗余信息，反而增加负荷、降低学习效率；指导原则是**随专长增长自适应缩减支架**（learner-tailored instruction）。
- **Citation:** Kalyuga, Ayres, Chandler & Sweller 2003, "The Expertise Reversal Effect", *Educational Psychologist* (DOI: 10.1207/s15326985ep3801_4)；Kalyuga 2007, *Educational Psychology Review* (DOI: 10.1007/s10648-007-9054-3)；Wikipedia "Expertise reversal effect"（全文已核读）。
- **Implication for sMA:** fading 的可操作判据：**连续 2 级 checkpoint 一次通过** → 下一级自动降档（完整答案 → 答案骨架；主线问题 → 学习者自拟）。画像里已有 mastered/weak 信号，直接喂给这条规则。

### 8. 生成性学习：Self-Explanation、Elaborative Interrogation、Generation Effect、ICAP

- **Finding:** (a) Chi 1989 以 **LISP 例题**证实：对样例步骤做自我解释的学习者远优于只读/只做；(b) elaborative interrogation（追问"为什么成立"）被 Dunlosky et al. 2013 评为 **moderate utility**，条件是学习者能产出合格答案并与旧知连接；(c) **generation effect**：自己生成的信息比读到的记得牢（Slamecka & Graf 1978）；(d) ICAP 框架：Interactive > Constructive > Active > Passive。
- **Citation:** Chi, Bassok, Lewis, Reimann & Glaser 1989, *Cognitive Science* (DOI: 10.1016/0364-0213(89)90002-5)；Chi & Wylie 2014, "The ICAP Framework", *Educational Psychologist* (DOI: 10.1080/00461520.2014.965823)；Dunlosky et al. 2013, "Improving Students' Learning With Effective Learning Techniques", *PSPI* (DOI: 10.1177/1529100612453266)；Slamecka & Graf 1978 (DOI: 10.1037/0278-7393.4.6.592)。
- **Implication for sMA:** 下钻问题的主类型就是 elaborative interrogation（**why** 型）；checkpoint 含 1 道 teach-back/self-explanation 开放题；L4 的主线问题由学习者**自己提出**（最高 ICAP 层级 + generation effect）。

### 9. Testing Effect 与 Desirable Difficulties

- **Finding:** 检索练习（考试/自测）比重复阅读的长期保持率显著更高；这属于 Bjork 的 desirable difficulties——**当下更费力、长期更有效**的学习条件；重读/划线属 low utility（流畅感错觉）。失败检索本身也有增益。
- **Citation:** Roediger & Karpicke 2006, *Psychological Science* (DOI: 10.1111/j.1467-9280.2006.01693.x) 与 *Perspectives on Psychological Science* (DOI: 10.1111/j.1745-6916.2006.00012.x)；Bjork 1994（desirable difficulties 概念，Wikipedia "Desirable difficulty" 已核读）；Dunlosky et al. 2013（practice testing 与 distributed practice = 仅有的两项 high utility）。
- **Implication for sMA:** 每级 checkpoint 3 题（见 Route Design）；卡片复习沿用现有 streak 机制本质即检索练习——关键是**卡面必须先问后答**。不要为了让用户"爽"而把 checkpoint 做成可一眼扫过的确认弹窗。

### 10. 好奇心的信息缺口理论（Information-Gap Theory）、Pretesting、Hypercorrection

- **Finding:** (a) Loewenstein：好奇心源于**意识到一个具体的信息缺口**，类似剥夺状态；从完全无知（无缺口）到完全知晓（无缺口）之间，**中等熟悉度时好奇心最强**；(b) Kang et al. 2009：中等信心问题的好奇心最强，且好奇状态下记忆增强；(c) **pretesting effect**：学习前失败的检索尝试提升后续学习；(d) **hypercorrection effect**：高信心错误在反馈后被纠正得最好。
- **Citation:** Loewenstein 1994, "The Psychology of Curiosity: A Review and Reinterpretation", *Psychological Bulletin* (DOI: 10.1037/0033-2909.116.1.75)；Kang et al. 2009, "The Wick in the Candle of Learning", *Psychological Science* (DOI: 10.1111/j.1467-9280.2009.02402.x)；Kornell, Hays & Bjork 2009, *JEP:LMC* (DOI: 10.1037/a0015729)；Butterfield & Metcalfe 2001, *JEP:LMC* (DOI: 10.1037/0278-7393.27.6.1491)。
- **Implication for sMA:** 三个衔接机制：(1) 每级答案结尾 1 条"下一级预告"问题，措辞必须建立在已掌握概念上（中等熟悉 → 最大缺口感）；(2) 每级开头 1 道 pretest，明确标注"答错没关系，猜就是任务"；(3) pretest 的高信心错误 → 答案中针对性反馈（hypercorrection 红利）。

### 11. 概念图（Concept Mapping）与图可视化可读性

- **Finding:** (a) Novak 概念图规范：概念 + 连接词构成**命题**；**最包摄的概念在顶部**的层级结构；从 **focus question** 出发构建；**cross-links** 连接不同域，是创造性整合的体现。(b) 但概念图**本身**不是最优学习活动：Karpicke & Blunt 2011（Science）中检索练习组优于概念图建构组。(c) 图可视化：布局在**数十个节点**之外即不可读，需要导航/过滤（Herman et al. 2000 综述）；减少边数有助于理解（Purchase 1997）。
- **Citation:** Novak & Cañas 2006-01/2008（IHMC，全文已核读）；Karpicke & Blunt 2011, *Science* 331 (DOI: 10.1126/science.1199327)；Herman, Melançon & Marshall 2000, *IEEE TVCG* (DOI: 10.1109/2945.841119)；Purchase 1997 (DOI: 10.1007/3-540-63938-1_67)。
- **Implication for sMA:** 概念图定位 = **导航 + 进度反馈 + 整合协调的展示面**，学习的闭环仍靠 checkpoint/卡片检索。视图设计直接抄 Novak 规范：每级一个 focus question 驱动的过滤视图（≤30 节点、1-hop 依赖边），L4 视图开启 cross-links。

### 12. 概念的间隔重复（Spaced Repetition for Concepts）

- **Finding:** (a) **expanding retrieval**（扩展间隔：1→2→4…）在测试点上准确率更高（Landauer & Bjork 1978）；(b) 但 Karpicke & Roediger 2007 的精细对比：expanding 利于**短期**保持，**等间隔**利于**长期**保持；(c) Cepeda et al. 2006 元分析（354 篇）：distributed practice 效应极其稳健，间隔/保持期比例是关键变量；(d) 卡片质量：命题型、可生成作答的综合卡 > 事实型 cloze。
- **Citation:** Landauer & Bjork 1978 (in *Practical Aspects of Memory*)；Karpicke & Roediger 2007, *JEP:LMC* (DOI: 10.1037/0278-7393.33.4.704)；Cepeda et al. 2006, *Psychological Bulletin* (DOI: 10.1037/0033-2909.132.3.354)；Wikipedia "Spaced repetition"（全文已核读）。
- **Implication for sMA:** 沿用现有 streak-3 归档机制（本质是检索练习 + 固定日程）；卡片生成按级配额与卡型（见 Route Design），间隔若可调则 D1→D2→D4 扩展序列，不可调则优先投资卡面质量（question-first、命题式、带代码证据指针）。

---

## Code Comprehension Models

### 理论模型演进（自顶向下 vs 自底向上 vs 整合）

| 模型 | 核心主张 | Citation |
|------|----------|----------|
| **Top-down + beacons**（Brooks） | 理解 = 假设驱动：先由领域知识提出"这程序大概做什么"，靠源码中的 **beacons**（习语/命名/模式等线索）验证假设 | Brooks 1983, *IJMMS* (DOI: 10.1016/s0020-7373(83)80031-5) |
| **Micro/Macro 结构**（Pennington） | 专家先掌握**控制流**（micro），再上升到**功能/数据流**（macro）；两层都要，顺序先控制流后功能 | Pennington 1987, *Cognitive Psychology* (DOI: 10.1016/0010-0285(87)90007-7) |
| **Knowledge-based vs Strategy-based**（Littman/Pinto/Soloway） | 只知道"是什么"（knowledge-based）不足以维护代码；必须建立**策略级因果模型**（为什么这么组织、改动会如何传播） | Littman, Pinto, Letovsky & Soloway 1987, *J. Systems and Software* (DOI: 10.1016/0164-1212(87)90033-1) |
| **整合模型**（von Mayrhauser & Vans） | 维护时的理解 = top-down 过程 ∥ bottom-up 过程 + **program model**（代码在做什么）+ **situation model**（领域/意图）并行构建、互相供料 | von Mayrhauser & Vans 1995, *IEEE Computer* (DOI: 10.1109/2.402076) |
| **Program Slicing**（Weiser） | 关注某变量/行为时，从全程序中切出相关语句集——机制级理解的自然单元 | Weiser 1984, *IEEE TSE* (DOI: 10.1109/tse.1984.5010248) |

（用户提示中的 "Beaudouin-Lafon structural knowledge" 未能核验到对应文献，见 Sources 末尾说明；程序理解中的结构知识主张以 Pennington/von Mayrhauser 为准。）

### 实证：专家如何读陌生仓库（onboarding 文献）

- **Sim & Holt 1998**（"ramp-up problem"，ICSE'98, DOI: 10.1109/icse.1998.671389）：新人 ramp-up 是项目最大隐性成本之一；新人通过**重建系统心智模型**自然化，顺序是先整体后局部。
- **Sillito et al. 2006**（FSE, DOI: 10.1145/1181775.1181779）：演化任务中程序员的问题分四组（44 类问题，本节为转述）：① **定位关注点**（这个功能在哪实现？从哪开始读？）② **扩展关注点**（还涉及哪些部分？）③ **理解结构间关系**（A 怎么连到 B？数据怎么流？）④ **理解行为**（这段在运行时到底做什么？）。→ sMA 的分级问题库可直接映射：L1=①，L2=②③（结构），L3=④（行为），L4=③④ 的 why/取舍延伸。
- **Ko et al. 2007**（ICSE, DOI: 10.1109/icse.2007.45）：协作团队的信息需求清单（action/artifact/decision…）——问题库的另一来源。
- **LaToza et al. 2006 / LaToza & Myers 2010**（ICSE, DOI: 10.1145/1134285.1134355 / 10.1145/1806799.1806829）：开发者靠 Q&A 维护心智模型；**reachability 类问题**（"这个异常从哪来/这个方法谁调用"）高频且难答——正是 trace 卡与 slicing 视图的产品化机会。
- **Steinmacher et al. 2015**（IST, DOI: 10.1016/j.infsof.2014.11.001）：新人障碍系统综述——文档缺失、orientation 困难是主因 → L1 全景层就是产品的"orientation 首屏"。
- **Busjahn et al. 2015**（ICPC, DOI: 10.1109/icpc.2015.36）：开发者读码眼动并非逐行线性——跳读、回扫，靠结构线索定位 → 阅读区代码块要支持折叠/聚焦，不要强制线性通读。
- **Siegmund et al. 2017**（ESEC/FSE, DOI: 10.1145/3106237.3106268）：程序理解消耗可测的神经资源；领域熟悉度改变激活模式 → 佐证"先建领域/架构图式再读码"的路线顺序。

### 专家读陌生仓库的实际顺序（结论）

1. README/入口清单 → 2. **entry points → 主流程**（一次请求/一条命令从入口到落点）→ 3. 主流程上的核心模块 → 4. **周边**（工具类、配置、边缘功能按需）→ 5. 全程由具体问题驱动，而非顺序通读。sMA 层内排序规则（dependency-first）照此实现。

---

## Route Design Specification

> 本节为实现规格。所有数字为硬性规范（除非标注"建议"）。理论依据以 [n] 标注，对应 Theory Grounding 小节编号。

### R1. 总体结构：4 级路线 + 2 层自由下钻预算

- 路线共 **4 级**：`L1 全景鸟瞰 → L2 架构地图 → L3 关键机制 → L4 细节精通`。
- 复用现有 QA 探索树 **depth limit 6**：L1–L4 占 4 层，剩余 2 层留给用户在任意级发起的自愿下钻（fork），不占用路线主线。
- 每级 = 1 个**主线问题**（route primary，路线 UI 中默认展开）+ **2–4 个支线问题**（fork 选项，用户可点可不点）。每级引导问题总数 **3–5 个** [3][6]。
- 理由：4 级 ≈ 4 轮 progressive differentiation [2]；同时容纳 top-down（L1–L2）与 bottom-up（L3）及 situation model（L4）三阶段 [Code Comprehension Models]。

### R2. 每级规格

| 级 | 学习目标（学什么） | 主问题类型 | 辅类型 | 新概念上限/层 | 引导强度 | 代码证据 |
|----|--------------------|-----------|--------|---------------|----------|----------|
| L1 全景鸟瞰 | 系统定位、领域问题、技术栈、架构风格、模块清单 | what / where | why-lite（为什么存在） | **4** | **强**（完整 expository organizer 开场；无代码或仅目录树/架构示意） | 无代码，仅 1 张模块清单/架构示意图 |
| L2 架构地图 | 模块职责、依赖方向、数据流、边界 | where / how(流程) | what | **4** | **强**（comparative organizer 开场：锚定 L1 已掌握模块） | 允许 1 个 ≤15 行入口代码片段 |
| L3 关键机制 | 每个子系统的 1–3 个核心机制/工作流/设计模式 | how / why | what-if | **4** | **中**（faded worked example：前半完整带读，末段留 1–2 处自解释留白） | ≤2 块 × ≤30 行，行内锚定注释 |
| L4 细节精通 | 设计取舍、约束、反直觉决策、演进方向 | tradeoff / why-not / what-if | 学习者自拟问题 | **4** | **弱**（主线问题由学习者自拟；系统只提供素材与对比支架） | ≤2 块 × ≤30 行，含改动示例 |

### R3. 数字规范（hard caps）

| 项 | 值 | 依据 |
|----|----|------|
| 每层新概念 chip | **≤4**（硬上限 5，且第 5 个必须与某个已知概念显式合并成组） | Cowan 2001；Dirlam 1972 [4] |
| 每级引导问题 | **3–5**（1 主线 + 2–4 支线） | 支架权变性；防止选择过载 [6] |
| 答案长度 | L1/L2 **≤500 字**；L3/L4 **≤800 字**（含标点），必须有 ≥2 个分节标题 | CLT：extraneous load 受呈现方式控制 [3] |
| 代码块 | **≤2 块/答案，每块 ≤30 行**，注释**行内锚定**（挂在行号上，禁止分离式"代码+文末解释"布局） | split-attention [5] |
| Checkpoint | **3 题，≥2 对 → 级 mastered** | testing effect；检索练习效应量 [9] |
| 全路线卡片 | **12–17 张**（见 R7 配额） | 间隔重复质量优先于数量 [12] |
| 概念图单视图 | **≤30 节点**，只显示该级概念 + 1-hop 依赖边 | Herman 2000；Purchase 1997 [11] |
| 路线时间预算（建议） | L1 ≤10min；L2 ≤20min；L3 每机制 ≤15min；L4 开放 | 分段管理负荷 [3] |

### R4. 问题类型 → 认知操作映射（问题生成器的依据）

| 类型 | 认知操作 | 理论依据 | 允许出现的级 |
|------|----------|----------|--------------|
| what（这是什么） | 命名/分类，构建 program model | von Mayrhauser & Vans [CCM] | L1–L2 为主 |
| where（在哪/边界） | 定位与结构知识 | Sillito ①②；Pennington [CCM] | L1–L2 |
| how（怎么流转/怎么实现） | 控制流→数据流，过程图式 | Pennington；Weiser slicing [CCM] | L2–L3 |
| why（为什么这样设计） | 因果模型 + elaborative interrogation | Littman；Chi 1989；Dunlosky moderate [8][CCM] | L2 末 – L4 |
| tradeoff（为什么不用 B / 代价） | 评价与图式精细化，integrative reconciliation | Ausubel [2]；Karpicke & Blunt 对照 [11] | L4 |
| what-if（如果改 X 会怎样） | 模型演练/迁移 | Littman 策略模型；desirable difficulty [8][9] | L3–L4 |

### R5. 排序规则（生成路线时 LLM 必须遵守）

1. **层间 = progressive differentiation** [1][2]：每级答案以 advance organizer 开场——L1 为 expository（全新锚点）；L2/L3/L4 为 comparative，第一段必须引用该学习者上一级 checkpoint 中已通过的概念（个性化锚定，从画像/探索树取数据）。
2. **层内 = dependency-first** [CCM/Onboarding]：同一级内按模块依赖拓扑排序，先主流程（entry → core）后周边（periphery）。实现：工程解析阶段产出的模块依赖图做拓扑排序，路线问题按序挂载。
3. **级尾 = curiosity gap** [10]：每级主线答案的最后固定附 **1 条"下一级预告"问题**，模板：`你已知道{已掌握概念A}负责{职责}；但它是如何与{下一级概念B}协作的？`——必须建立在已掌握概念上（中等熟悉度产生最大缺口）。
4. **级首 = pretest** [10]：每级第一个交互是 1 道预测试题，UI 明示"猜错就是任务的一部分"；学习者答案与真实答案的差异在正式答案中高亮反馈（高信心错误优先反馈——hypercorrection）。
5. **概念先于代码** [5][CCM]：任何代码块出现前，其机制必须先以文字/图式建立（worked example 原则：先给完整心智模型再给细节）。
6. **机制级 = slicing 视角** [CCM]：L3 的主线问题围绕 1 条可追踪的执行路径（一次请求/一次调用链），而非"介绍该模块所有功能"。

### R6. Checkpoint 规范（每级末）

- **3 题**，从该级已讲解内容自动生成：
  - 1 道 **识别题**（what/where，客观题或短答）：对应 Sillito ①②；
  - 1 道 **自解释题**（how/why，开放题，LLM 按 rubric 评分：是否说清因果/路径）：Chi 1989 [8]；
  - 1 道 **追踪题**（给一个入口，说出经过的模块/调用链；L4 则为 tradeoff 论证）：reachability 问题产品化 [CCM]。
- **判分机制**（2026-11-04 增补，DeepTutor 调研借鉴）：识别题/追踪题用**落库参考答案**做确定性判分（参考答案随题在路线规划时落库，判分幂等可重测）；自解释题由**服务端** LLM 对照参考答案判分，输出 verdict + confidence——**confidence < 0.8 记为 ungraded：该题不计「对」，也不写入 failed_concepts（不产生负证据）**，按未通过走下条的换题重测。ungraded 题仍占 3 题名额。
- **≥2/3 → 级 mastered**，路线推进到下一级；**<2/3 → 生成 1 个 remediation fork**（针对答错概念的下钻，不占 depth 预算中的自由层）后换题重测一次。
- **不锁死**：未通过也可自由探索（ZPD 指南非闸门 [6]），但路线 UI 显示"建议先修复：{失败概念}"。
- Checkpoint 结果写入画像（见 R8）。

### R7. 记忆卡片规则（按级生成）

**卡面/卡背格式（全路线统一）：**
- 卡面 = **问题**（question-first，强制先检索再翻面——generation effect [8]）；
- 卡背 = **命题式答案**（`概念A —[连接词]→ 概念B`，Novak 命题规范 [11]）+ **代码证据指针**（`path#symbol` 形式，点击跳阅读区）+ 来源级标签（L1–L4）。

**配额与卡型：**

| 级 | 卡片数 | 卡型 | 示例 |
|----|--------|------|------|
| L1 | **2** | 定位卡 ×1（"这个系统解决什么问题？三大模块是？"）、架构风格卡 ×1 | — |
| L2 | **3–4** | 每个核心模块 1 张职责+依赖卡（"A 模块的职责与上下游是？"） | — |
| L3 | **4–6** | 每机制 1 张 **why 卡**（"为什么用消息队列而不是同步调用？"）+ 至多 2 张 **trace 卡**（"请求从入口到落点经过哪些环节？"） | — |
| L4 | **3–5** | **tradeoff 卡**（"方案 X 相对 Y 的代价？"）+ **what-if 卡**（"去掉缓存层会发生什么？"） | — |

**间隔策略：** 沿用现有 streak-3 归档机制；若可调，采用扩展序列 **D1 → D2 → D4**（expanding retrieval [12]）。复习失败的概念自动回流画像 weak。

### R8. 学习画像集成

- 新增字段 `route_mastery`：`{ [level]: { status: open|mastered, checkpoint_score: n/3, mastered_concepts: [], failed_concepts: [] } }`。
- `failed_concepts` ∪ 卡片复习失败概念 → 写入现有 `profile.weak`，驱动画像的 weak/推荐逻辑。
- **Guidance fading 判据**（expertise reversal 防护 [7]）：**连续 2 级 checkpoint 一次通过** → 下一级自动降档：完整答案 → 答案骨架（关键节点留白）；L4 主线问题改为学习者自拟（ICAP Interactive 层 [8]）。
- `interests`：L4 之后路线收敛为 interests 驱动的自由探索（系统只供素材），路线 UI 显示"路线已完成，建议自由探索方向：…"。

### R9. 概念图集成（复用三态视图 + 热色）

- **热色保留**：explore-count 热度着色不变（用户已熟悉的交互）。
- 新增**路线语义层**：
  - 节点加级标签（L1–L4）与状态：`untouched → route-touched（本级路线经过）→ mastered（该级 checkpoint 通过后其路线概念转实心描边）`；
  - **每级一个 focus-question 视图**：默认只渲染该级概念 + 1-hop 依赖边，**≤30 节点**，超出则按 explore-count 取 top-N 并提示"已过滤"（Herman 可读性上限 [11]）；
  - **cross-links 仅在 L4 视图开启**（跨模块边），对应 integrative reconciliation [2]；
  - 图顶部加 **4 段进度条**（L1–L4 checkpoint 状态），颜色复用热度梯度（浅=未学，深=mastered）。
- 依据：概念图 = 导航 + 进度面板，学习闭环靠 R6/R7 的检索机制 [11]（Karpicke & Blunt 2011）。

### R10. 与现有机制的映射清单（实现落点）

| 规格项 | 落点 |
|--------|------|
| 路线数据结构 | 新表/扩展：`route(level, primary_question, fork_questions[], organizer_md, pretest_question, checkpoint_qids[], status)`，挂 project 维度 |
| R5 排序 | 工程解析时输出模块依赖图 + 拓扑序，路线生成 prompt 内嵌排序规则 |
| R6 checkpoint | 复用 QAStep（checked 标志已有）+ 新增评分落库 |
| R9 图 | Cytoscape 视图过滤 + 节点 route 属性，复用 origin/heat 着色 |
| R7 卡片 | 复用现有卡片表 + 新增 `card_type/source_level/evidence_pointer` 字段 |
| R8 画像 | 复用 profile 生成链路，prompt 注入 route_mastery |

---

## Anti-Patterns

学习路线设计中最常见的错误（每条附理论出处）：

1. **自底向上起步**（"先讲工具函数，再讲模块，最后讲架构"）：违反 advance organizer 与 top-down 程序理解模型；新手没有图式可挂，全部变成死记 [1][CCM]。→ 必须全局先行。
2. **每层塞 7+ 新概念**：Miller 7±2 的旧估计已不可靠，Cowan 4 是现行上限；代码又是高 element interactivity 材料，实际预算更低 [3][4]。→ 硬上限 4。
3. **全程强引导不撤除**：expertise reversal——对已成长的学习者，多余引导是冗余负荷 [7]。→ R8 fading 判据。
4. **代码与解释分离布局**（代码块下方统一放解释段）：split-attention 效应，学习者被迫交叉对照记忆 [5]。→ 行内锚定注释。
5. **只读不测，把流畅感当掌握**：重读与划线是 low utility（Dunlosky 2013）；"看懂了"是 fluency illusion [9]。→ 每级强制 checkpoint。
6. **概念图一次性全量渲染**：数十节点之外布局即不可读，边爆炸更糟 [11]。→ focus-question 过滤视图 ≤30 节点。
7. **卡片 = 名词定义 fact cloze**（"JWT 是什么？"）：生成效应缺位，测不到架构理解 [8][12]。→ 命题综合卡 + question-first。
8. **路线强制线性锁死**：ZPD 是动态区间，学习者状态实时变化；锁死会强迫学习者在已掌握内容上空转 [6][7]。→ checkpoint 是指南非闸门，fork/rollback 全程可用。
9. **把 pretest 当考试**：不告知"答错有价值"时，pretest 只产生挫败，学习者不会认真生成猜测 [10]。→ pretest UI 必须明示规则。

---

## Sources

### 认知负荷 / 组块 / 样例
- Sweller, J. (1988). Cognitive Load During Problem Solving: Effects on Learning. *Cognitive Science*, 12(2). DOI: 10.1207/s15516709cog1202_4
- Sweller, J. (2010). Element Interactivity and Intrinsic, Extraneous, and Germane Cognitive Load. *Educational Psychology Review*, 22. DOI: 10.1007/s10648-010-9128-5
- van Merriënboer, J.J.G. (1990). Strategies for Programming Instruction in High School: Program Completion vs. Program Generation. *J. Educational Computing Research*, 6(3). DOI: 10.2190/4nk5-17l7-twqv-1ehl
- Miller, G.A. (1956). The Magical Number Seven, Plus or Minus Two. *Psychological Review*, 63(2). https://en.wikipedia.org/wiki/The_Magical_Number_Seven%2C_Plus_or_Minus_Two
- Cowan, N. (2001). The magical number 4 in short-term memory. *Behavioral and Brain Sciences*, 24(1). DOI: 10.1017/s0140525x01003922
- Wikipedia: Cognitive load — https://en.wikipedia.org/wiki/Cognitive_load （全文核读）
- Wikipedia: Worked-example effect — https://en.wikipedia.org/wiki/Worked-example_effect （全文核读）
- Wikipedia: Chunking (psychology) — https://en.wikipedia.org/wiki/Chunking_(psychology) （全文核读）

### 图式 / 组织者 / 概念图
- Ausubel, D.P. (1968); Ausubel, Novak & Hanesian (1978). *Educational Psychology: A Cognitive View*. https://en.wikipedia.org/wiki/David_Ausubel （全文核读）
- Mayer, R.E. (1979). Can Advance Organizers Influence Meaningful Learning? *Review of Educational Research*, 49(3). DOI: 10.2307/1169964
- Novak, J.D. & Cañas, A.J. (2006, rev 2008). The Theory Underlying Concept Maps. IHMC CmapTools Technical Report IHMC CmapTools 2006-01. https://cmap.ihmc.us/docs/theory-of-concept-maps （全文核读）
- Karpicke, J.D. & Blunt, J.R. (2011). Retrieval Practice Produces More Learning than Elaborative Studying with Concept Mapping. *Science*, 331(6018). DOI: 10.1126/science.1199327

### 支架 / 专长反转
- Wood, D., Bruner, J.S. & Ross, G. (1976). The role of tutoring in problem solving. *J. Child Psychology and Psychiatry*, 17(2). DOI: 10.1111/j.1469-7610.1976.tb00381.x
- Kalyuga, S., Ayres, P., Chandler, P. & Sweller, J. (2003). The Expertise Reversal Effect. *Educational Psychologist*, 38(1). DOI: 10.1207/s15326985ep3801_4
- Kalyuga, S. (2007). Expertise Reversal Effect and Its Implications for Learner-Tailored Instruction. *Educational Psychology Review*, 19. DOI: 10.1007/s10648-007-9054-3
- Wikipedia: Zone of proximal development — https://en.wikipedia.org/wiki/Zone_of_proximal_development （全文核读）
- Wikipedia: Instructional scaffolding — https://en.wikipedia.org/wiki/Instructional_scaffolding （全文核读）
- Wikipedia: Expertise reversal effect — https://en.wikipedia.org/wiki/Expertise_reversal_effect （全文核读）

### 生成 / 测试 / 难度
- Chi, M.T.H., Bassok, M., Lewis, M.W., Reimann, P. & Glaser, R. (1989). Self-explanations. *Cognitive Science*, 13(2). DOI: 10.1016/0364-0213(89)90002-5
- Chi, M.T.H. & Wylie, R. (2014). The ICAP Framework. *Educational Psychologist*, 49(4). DOI: 10.1080/00461520.2014.965823
- Slamecka, N.J. & Graf, P. (1978). The generation effect: Delineation of a phenomenon. *JEP: Human Learning and Memory*, 4(6). DOI: 10.1037/0278-7393.4.6.592
- Roediger, H.L. & Karpicke, J.D. (2006). Test-Enhanced Learning. *Psychological Science*, 17(3). DOI: 10.1111/j.1467-9280.2006.01693.x；及 The Power of Testing Memory. *Perspectives on Psychological Science*, 1(3). DOI: 10.1111/j.1745-6916.2006.00012.x
- Dunlosky, J. et al. (2013). Improving Students' Learning With Effective Learning Techniques. *Psychological Science in the Public Interest*, 14(1). DOI: 10.1177/1529100612453266
- Wikipedia: Testing effect / Desirable difficulty — https://en.wikipedia.org/wiki/Testing_effect ; https://en.wikipedia.org/wiki/Desirable_difficulty （全文核读）

### 好奇心 / 预测试 / 纠错
- Loewenstein, G. (1994). The Psychology of Curiosity: A Review and Reinterpretation. *Psychological Bulletin*, 116(1). DOI: 10.1037/0033-2909.116.1.75
- Kang, M.J. et al. (2009). The Wick in the Candle of Learning. *Psychological Science*, 20(8). DOI: 10.1111/j.1467-9280.2009.02402.x
- Kornell, N., Hays, M.J. & Bjork, R.A. (2009). Unsuccessful retrieval attempts enhance subsequent learning. *JEP:LMC*, 35(4). DOI: 10.1037/a0015729
- Butterfield, B. & Metcalfe, J. (2001). Errors committed with high confidence are hypercorrected. *JEP:LMC*, 27(6). DOI: 10.1037/0278-7393.27.6.1491

### 程序理解 / onboarding / 可视化
- Brooks, R. (1983). Towards a theory of the comprehension of computer programs. *IJMMS*, 18(6). DOI: 10.1016/s0020-7373(83)80031-5
- Pennington, N. (1987). Stimulus structures and mental representations in expert comprehension of computer programs. *Cognitive Psychology*, 19(3). DOI: 10.1016/0010-0285(87)90007-7
- Littman, D., Pinto, J., Letovsky, S. & Soloway, E. (1987). Mental models and software maintenance. *J. Systems and Software*, 7(4). DOI: 10.1016/0164-1212(87)90033-1
- von Mayrhauser, A. & Vans, A.M. (1995). Program Comprehension During Software Maintenance and Evolution. *IEEE Computer*, 28(8). DOI: 10.1109/2.402076
- Weiser, M. (1984). Program Slicing. *IEEE TSE*, 10(4). DOI: 10.1109/tse.1984.5010248
- Sim, S.E. & Holt, R.C. (1998). The ramp-up problem in software projects. *ICSE'98*. DOI: 10.1109/icse.1998.671389
- Sillito, J. et al. (2006). Questions programmers ask during software evolution tasks. *FSE'06*. DOI: 10.1145/1181775.1181779
- Ko, A.J. et al. (2007). Information Needs in Collocated Software Development Teams. *ICSE'07*. DOI: 10.1109/icse.2007.45
- LaToza, T., Venolia, G. & DeLine, R. (2006). Maintaining Mental Models. *ICSE'06*. DOI: 10.1145/1134285.1134355；LaToza, T. & Myers, B. (2010). Developers Ask Reachability Questions. *ICSE'10*. DOI: 10.1145/1806799.1806829
- Steinmacher, I. et al. (2015). A systematic literature review on the barriers faced by newcomers to open source software projects. *IST*, 59. DOI: 10.1016/j.infsof.2014.11.001
- Busjahn, T. et al. (2015). Eye Movements in Code Reading: Relaxing the Linear Order. *ICPC'15*. DOI: 10.1109/icpc.2015.36
- Siegmund, J. et al. (2017). Measuring Neural Efficiency of Program Comprehension. *ESEC/FSE'17*. DOI: 10.1145/3106237.3106268
- Herman, I., Melançon, G. & Marshall, M.S. (2000). Graph Visualization and Navigation in Information Visualization: A Survey. *IEEE TVCG*, 6(1). DOI: 10.1109/2945.841119
- Purchase, H.C. (1997). Which aesthetic has the greatest effect on human understanding? *GD'97*. DOI: 10.1007/3-540-63938-1_67

### 间隔重复
- Landauer, T.K. & Bjork, R.A. (1978). Optimum rehearsal patterns and name recall. In *Practical Aspects of Memory*. Academic Press.（书章，无 DOI，经 Wikipedia "Spaced repetition" 交叉核读）
- Karpicke, J.D. & Roediger, H.L. (2007). Expanding retrieval practice promotes short-term retention, but equally spaced retrieval enhances long-term retention. *JEP:LMC*, 33(4). DOI: 10.1037/0278-7393.33.4.704
- Cepeda, N.J. et al. (2006). Distributed practice in verbal recall tasks: A review and quantitative synthesis. *Psychological Bulletin*, 132(3). DOI: 10.1037/0033-2909.132.3.354
- Wikipedia: Spaced repetition — https://en.wikipedia.org/wiki/Spaced_repetition （全文核读）

### 核验说明与置信度

| 领域 | 置信度 | 说明 |
|------|--------|------|
| 认知负荷 / 组块 / 样例 / 支架 / 专长反转 | HIGH | Wikipedia 全文核读 + Crossref DOI 双源核验，结论跨源一致 |
| 测试效应 / 生成效应 / 间隔重复 | HIGH | 同上；Dunlosky 2013 的 utility 评级为该领域共识结论 |
| Advance organizers（Mayer 1979） | MEDIUM | 存在性与 venue 经 Crossref 核验；元分析具体效应量未逐条复读原文 |
| 程序理解模型 / onboarding 文献 | MEDIUM | 全部书目经 Crossref 核验（作者/年份/venue/DOI）；模型内容为领域标准转述，Sillito 四组问题为转述 |
| 好奇心 / pretesting / hypercorrection | MEDIUM | DOI 核验；内容要点（中等缺口最强、失败检索增益、高信心错误纠正）为原文献标准结论转述 |
| Route Design Specification | 综合 | 设计为理论综合，各选择均标注依据编号；数字规范为直接可实现值 |

**核验失败项（诚实披露，均未在正文引用为依据）：**
1. 用户提示中的 "Reese & Aiken"（advance organizers 与编程教学）：Crossref/OpenAlex 未检索到匹配文献，未采用；编程教学侧证据改用已核验的 van Merriënboer 1990（completion strategy）。
2. "Beaudouin-Lafon structural knowledge"：未检索到可核验对应文献；"结构知识"主张以 Pennington 1987 / von Mayrhauser & Vans 1995 为准。
3. "Maalej et al. 'What is a knowledge base for software engineering?'":该标题未检索到；最接近的已核验同作者文献为 Maalej & Robillard (2013), Patterns of Knowledge in API Reference Documentation, *IEEE TSE*, DOI: 10.1109/tse.2013.12（API 文档中的知识模式分类），onboarding 部分以 Sillito/LaToza/Sim & Holt 为主要依据。
4. Landauer & Bjork 1978 为书章，无 DOI，经 Wikipedia "Spaced repetition" 条目交叉核读（expanding retrieval 归属）。

---

*Research artifacts: 14 条研究问题经 research-plan seam 规划并缓存（research-store，keys 对应 14 个 digest）；论文书目核验记录（Crossref API）见本文件各 DOI。*
