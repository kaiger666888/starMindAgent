"""ORM 模型，严格对齐 migrations/001_init.sql 与技术架构文档第四节。

注意：
- ConceptNode 是唯一一等公民，同概念多层出现只存引用不存副本，
  explore_count 跨问答轮次累计。
- ConceptEdge 单表 + origin 派生三状态视图，不在 ORM 维护三份图谱。
- QAStep 自引用 parent_qa_id 挂出探索树；version 为乐观锁。
- Audit log 只追加；payload 存合并前快照支持 undo 反向回放。
"""
from __future__ import annotations
import uuid
from datetime import datetime
from sqlalchemy import (
    String, Text, Integer, Float, DateTime, ForeignKey, CheckConstraint, Index, func,
    BigInteger, Boolean, JSON, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# sqlite 兼容：JSONB/UUID 是 PG 方言类型，sqlite 编译不了 create_all
_JSONB = JSONB().with_variant(JSON(), "sqlite")
_UUID = UUID(as_uuid=False).with_variant(String(36), "sqlite")
# 向量列变体（PITFALLS R14）：pgvector VECTOR 是 PG 方言类型，sqlite 下
# create_all 编译为 JSON 不崩。有意偏离 ARCHITECTURE.md「embedding 不进 ORM」
# 注记——roadmap 成功标准 3 与 Phase 1 计划锁定 with_variant 方案。
# pgvector 的 bind_processor 直接序列化 Python list（asyncpg 下无需 register_vector）。
from pgvector.sqlalchemy import VECTOR  # noqa: E402
_VECTOR = VECTOR(1024).with_variant(JSON(), "sqlite")


class Base(DeclarativeBase):
    pass


def _uuid() -> str:
    return str(uuid.uuid4())


class ConceptNode(Base):
    __tablename__ = "concept_node"
    concept_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    canonical_name: Mapped[str] = mapped_column(Text, nullable=False)
    aliases: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    domain_tag: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str] = mapped_column(Text, nullable=False, default="llm_extracted")
    explore_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 004 增强：双计数 + 成熟度（红色语义区分）
    drill_down_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 主动下钻
    visit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 回访
    understood: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_explored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("source IN ('preset','llm_extracted')", name="ck_concept_source"),
    )


class ConceptEdge(Base):
    __tablename__ = "concept_edge"
    edge_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(_UUID, nullable=False)
    source_id: Mapped[str] = mapped_column(ForeignKey("concept_node.concept_id", ondelete="CASCADE"))
    target_id: Mapped[str] = mapped_column(ForeignKey("concept_node.concept_id", ondelete="CASCADE"))
    relation_type: Mapped[str] = mapped_column(Text, nullable=False, default="related")
    origin: Mapped[str] = mapped_column(Text, nullable=False, default="user_click")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint(
            "origin IN ('user_click','co_occurrence','domain_graph')", name="ck_edge_origin"
        ),
        Index("idx_edge_session_origin", "session_id", "origin"),
    )


class QASession(Base):
    __tablename__ = "qa_session"
    session_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    user_id: Mapped[str | None] = mapped_column(Text)
    domain_tag: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QAStep(Base):
    __tablename__ = "qa_step"
    qa_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("qa_session.session_id", ondelete="CASCADE"))
    parent_qa_id: Mapped[str | None] = mapped_column(ForeignKey("qa_step.qa_id", ondelete="CASCADE"))
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str | None] = mapped_column(Text)
    answer_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extracted_concept_ids: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="generating")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 乐观锁
    # 埋点字段
    model: Mapped[str | None] = mapped_column(Text)
    prompt_hash: Mapped[str | None] = mapped_column(Text)
    raw_output: Mapped[str | None] = mapped_column(Text)
    parsed_concepts: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    aliases: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    confidence: Mapped[float | None] = mapped_column(Float)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # 004 增强：层摘要 / 放弃标记 / 上次看的概念
    layer_summary: Mapped[str | None] = mapped_column(Text)
    browsed_not_drilled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_viewed_concept_id: Mapped[str | None] = mapped_column(
        ForeignKey("concept_node.concept_id", ondelete="SET NULL")
    )
    # 006: 关联学习材料（根层=导入的 md，子层继承用于上下文注入）
    material_id: Mapped[str | None] = mapped_column(
        ForeignKey("learning_material.material_id", ondelete="SET NULL")
    )
    # 007: 学习完成度手动勾选（左边栏 check 框 -> 深绿背景）
    checked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('generating','extracting','waiting')", name="ck_qastep_status"),
        Index("idx_qastep_session", "session_id"),
        Index("idx_qastep_parent", "parent_qa_id"),
    )


class AuditLog(Base):
    """归一化决策 + merge/undo 动作，同一通道只追加。

    评测可按 qa_id 回放全部决策，并与 golden set 比对。
    """
    __tablename__ = "audit_log"
    log_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    qa_id: Mapped[str | None] = mapped_column(ForeignKey("qa_step.qa_id", ondelete="SET NULL"))
    session_id: Mapped[str | None] = mapped_column(ForeignKey("qa_session.session_id", ondelete="CASCADE"))
    # 归一化决策字段
    candidate_name: Mapped[str | None] = mapped_column(Text)
    matched_alias: Mapped[str | None] = mapped_column(Text)
    similarity_score: Mapped[float | None] = mapped_column(Float)
    action: Mapped[str] = mapped_column(Text, nullable=False)  # merge / keep / undo
    llm_verdict: Mapped[str | None] = mapped_column(Text)
    # merge/undo 动作字段
    merge_id: Mapped[str] = mapped_column(_UUID, default=_uuid)
    survivor_id: Mapped[str | None] = mapped_column(ForeignKey("concept_node.concept_id", ondelete="CASCADE"))
    absorbed_id: Mapped[str | None] = mapped_column(ForeignKey("concept_node.concept_id", ondelete="CASCADE"))
    payload: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("action IN ('merge','keep','undo')", name="ck_audit_action"),
        Index("idx_audit_qa", "qa_id"),
        Index("idx_audit_merge", "merge_id"),
        Index("idx_audit_session", "session_id", "created_at"),
    )


class BackfillTask(Base):
    """异步补标注任务，持久化由 worker 池消费，不进内存队列。"""
    __tablename__ = "backfill_task"
    task_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    qa_id: Mapped[str] = mapped_column(ForeignKey("qa_step.qa_id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('pending','running','done','dead')", name="ck_backfill_status"),
        Index(
            "idx_backfill_pending", "status", "created_at",
            postgresql_where="status = 'pending'",
        ),
    )


# ---------------------------------------------------------------------------
# 学习记忆层（对应 migrations/003_memory.sql）
# - app_user: 轻量用户主表（外部传入 user_id，免登录）
# - user_profile: LLM 周期性总结的学习画像（JSONB）
# 原始学习数据在 qa_session/qa_step/concept_node，画像在此聚合。
# ---------------------------------------------------------------------------
class AppUser(Base):
    __tablename__ = "app_user"
    user_id: Mapped[str] = mapped_column(Text, primary_key=True)
    display_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserProfile(Base):
    __tablename__ = "user_profile"
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("app_user.user_id", ondelete="CASCADE"), primary_key=True)
    # LLM 总结的画像：{mastered:[], weak:[], interests:[], recommendation:str, summary:str}
    profile: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)
    qa_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    concept_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_summary_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary_model: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


# ---------------------------------------------------------------------------
# 学习材料导入（006 迁移）：导入 markdown 作探索根 + 上下文注入
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 记忆卡片（008 迁移）：LLM 周期总结 QA 成卡片，盲 check 复习
# - streak 连续「理解」天数，≥3 归档（status=archived）
# - due_at 到期时间：忘记/明天再试 → 次日；理解 → 次日（streak+1）
# ---------------------------------------------------------------------------
class MemoryCard(Base):
    __tablename__ = "memory_card"
    card_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("app_user.user_id", ondelete="CASCADE"), nullable=False)
    concept_id: Mapped[str | None] = mapped_column(
        ForeignKey("concept_node.concept_id", ondelete="CASCADE")
    )
    qa_id: Mapped[str | None] = mapped_column(
        ForeignKey("qa_step.qa_id", ondelete="SET NULL")
    )
    session_id: Mapped[str | None] = mapped_column(_UUID)  # 无 FK，与 concept_edge 同约定
    concept_name: Mapped[str] = mapped_column(Text, nullable=False)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    answer: Mapped[str] = mapped_column(Text, nullable=False)
    source_answer: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="active")
    streak: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=func.now())
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_grade: Mapped[str | None] = mapped_column(Text)
    generator_model: Mapped[str | None] = mapped_column(Text)
    # 012 增列（P6 路线记忆卡片，R10 明文授权「复用现有卡片表 + 新增字段」）：
    # 全部可空加性列，普通卡（worker/选段建卡）不读不写恒 NULL，路线卡才赋值。
    card_type: Mapped[str | None] = mapped_column(Text)          # locate|module|why|trace|tradeoff|what_if
    source_level: Mapped[int | None] = mapped_column(Integer)    # 来源路线级 1..4
    evidence_pointer: Mapped[str | None] = mapped_column(Text)   # "path#symbol" 代码证据指针
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("status IN ('active','archived')", name="ck_card_status"),
        CheckConstraint(
            "last_grade IN ('understood','forgot','retry') OR last_grade IS NULL",
            name="ck_card_grade",
        ),
        Index("idx_card_user_due", "user_id", "status", "due_at"),
        Index("idx_card_user_created", "user_id", "created_at"),
        UniqueConstraint("user_id", "qa_id", "concept_id", name="uq_card_user_qa_concept"),
    )


class LearningMaterial(Base):
    __tablename__ = "learning_material"
    material_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(Text, ForeignKey("app_user.user_id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_plain: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------------------------------------------------------------------------
# 代码工程导入（010 迁移）：project = 1 份特殊 learning_material（content=综合报告）
#   + code_project 元数据行；文件级分块落 knowledge_chunk（module_path/symbol_name 定位）。
# 列与 migrations/010_code_project.sql 逐列一一对应。
# ---------------------------------------------------------------------------
class CodeProject(Base):
    __tablename__ = "code_project"
    project_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    material_id: Mapped[str] = mapped_column(
        ForeignKey("learning_material.material_id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        Text, ForeignKey("app_user.user_id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False, default="zip")
    source_ref: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, default="pending")
    # 导入任务进度（PITFALLS R3：进度读 DB 不读内存，--reload 重启可恢复）
    stage_progress: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)
    stats: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    session_id: Mapped[str | None] = mapped_column(_UUID)  # 无 FK，与 concept_edge 同约定
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','walking','chunking','embedding','summarizing',"
            "'synthesizing','extracting','planning','done','failed','cancelled')",
            name="ck_project_status",
        ),
        Index("idx_code_project_material", "material_id", unique=True),
        Index("idx_code_project_user", "user_id", "created_at"),
    )


class ProjectFile(Base):
    __tablename__ = "project_file"
    file_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("code_project.project_id", ondelete="CASCADE"), nullable=False
    )
    rel_path: Mapped[str] = mapped_column(Text, nullable=False)
    module_path: Mapped[str] = mapped_column(Text, nullable=False, default=".")
    language: Mapped[str | None] = mapped_column(String(32))
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha1: Mapped[str] = mapped_column(String(40), nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[str | None] = mapped_column(Text)
    is_summarized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("project_id", "rel_path", name="uq_project_file"),
        Index("idx_project_file_module", "project_id", "module_path"),
    )


class ProjectModule(Base):
    __tablename__ = "project_module"
    module_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("code_project.project_id", ondelete="CASCADE"), nullable=False
    )
    module_path: Mapped[str] = mapped_column(Text, nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[str | None] = mapped_column(Text)
    # 命中机制清单：[{name, files, evidence}]，map-reduce 的 map 层产物
    mechanisms: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("project_id", "module_path", name="uq_project_module"),
    )


class ExploreRoute(Base):
    __tablename__ = "explore_route"
    route_id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    project_id: Mapped[str] = mapped_column(
        ForeignKey("code_project.project_id", ondelete="CASCADE"), nullable=False
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    rationale: Mapped[str | None] = mapped_column(Text)
    # 011：路线来源（'llm' | 'template'）——LLM 失败模板兜底的可验证判据（MH-2）
    planner: Mapped[str] = mapped_column(Text, nullable=False, default="llm")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("project_id", name="uq_route_project"),
    )


class ExploreRouteLevel(Base):
    __tablename__ = "explore_route_level"
    id: Mapped[str] = mapped_column(_UUID, primary_key=True, default=_uuid)
    route_id: Mapped[str] = mapped_column(
        ForeignKey("explore_route.route_id", ondelete="CASCADE"), nullable=False
    )
    level_index: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    guiding_question: Mapped[str] = mapped_column(Text, nullable=False)
    target_concept_ids: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    target_concept_names: Mapped[list] = mapped_column(_JSONB, nullable=False, default=list)
    root_qa_id: Mapped[str | None] = mapped_column(_UUID)  # 无 FK，路线层点击后才挂 QA 树
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # 011：R1–R5 扩展载荷（questions/teaser/pretest/answer_len_cap/started_qa），
    # 形状见 .planning/phases/5-exploration-route/PLAN.md「payload 形状」节
    payload: Mapped[dict] = mapped_column(_JSONB, nullable=False, default=dict)

    __table_args__ = (
        UniqueConstraint("route_id", "level_index", name="uq_route_level"),
    )


class KnowledgeChunk(Base):
    """knowledge_chunk ORM（009 迁移 + 010 增列）：首个向量列模型。

    embedding 用 _VECTOR 变体：PG 下 vector(1024)，sqlite 下 JSON（create_all 不崩）。
    写入路径（Phase 3）直接绑定 Python list，pgvector bind_processor 序列化。
    """
    __tablename__ = "knowledge_chunk"
    id: Mapped[int] = mapped_column(
        # BigInteger 在 sqlite 非 rowid 别名（NOT NULL 失败）：sqlite 降级 Integer 自增，
        # PG 生产由 009 迁移的 BIGSERIAL 接管，ORM 类型不影响 PG。
        BigInteger().with_variant(Integer(), "sqlite"),
        primary_key=True, autoincrement=True,
    )
    material_id: Mapped[str] = mapped_column(
        ForeignKey("learning_material.material_id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    chunk_type: Mapped[str] = mapped_column(String(32), nullable=False, default="doc")
    source_path: Mapped[str | None] = mapped_column(String(512))
    language: Mapped[str | None] = mapped_column(String(32))
    # 010 增列（P1 ORM 遗漏补齐：迁移 DDL 有 module_path/symbol_name 两列、ORM 未映射，
    # sqlite create_all 测试路径与 ORM 写入都需要；列定义逐字对齐 010 迁移）
    module_path: Mapped[str | None] = mapped_column(String(512))
    symbol_name: Mapped[str | None] = mapped_column(String(256))
    embedding: Mapped[list | None] = mapped_column(_VECTOR)
    embed_model: Mapped[str] = mapped_column(String(64), nullable=False, default="bge-m3")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("material_id", "chunk_index"),  # 009 已有，同形状
    )
