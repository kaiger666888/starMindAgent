"""应用配置。

阈值与 golden 规则由「数据产品经理」提供，封装为独立服务 (concept.thresholds)，
便于灰度调参不动主链路。这里只持有数据源位置与全局开关。
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    # —— 数据库 ——
    database_url: str = os.getenv(
        "DATABASE_URL", "postgresql+asyncpg://dev:dev@localhost:5432/growth_agent"
    )

    # —— 推理框架 ——
    # 推理框架工程师提供「单次调用流式正文 + 尾部结构化 JSON」协议，
    # Sentinel 由双方约定，这里集中配置。
    concept_sentinel: str = os.getenv("CONCEPT_SENTINEL", "≡≡CONCEPT_BLOCK≡≡")
    inference_timeout_s: float = float(os.getenv("INFERENCE_TIMEOUT_S", "60"))
    first_token_timeout_s: float = float(os.getenv("FIRST_TOKEN_TIMEOUT_S", "5"))
    # 网关 glm-5.3 强制思考模式：非流式 complete_text（概念抽取兜底/层摘要）
    # 首个可见 token 前有长思考期，15s 会 ReadTimeout -> 层有正文但 0 概念
    json_parse_timeout_s: float = float(os.getenv("JSON_PARSE_TIMEOUT_S", "60"))

    # —— 膨胀控制（技术架构文档 第十一节风险表 / 开发要求）——
    max_explore_depth: int = int(os.getenv("MAX_EXPLORE_DEPTH", "6"))
    max_concepts_per_session: int = int(os.getenv("MAX_CONCEPTS_PER_SESSION", "200"))

    # —— 异步补标注 worker ——
    backfill_max_retry: int = int(os.getenv("BACKFILL_MAX_RETRY", "3"))

    # —— 阈值数据源（数据产品经理提供）——
    # 实际从数据库 / 配置中心读取；本地开发用 JSON 文件
    thresholds_path: str = os.getenv(
        "THRESHOLDS_PATH", os.path.join(os.path.dirname(__file__), "thresholds.local.json")
    )

    # —— 工程导入预算（Phase 1 数据地基；worker 全程检查，PITFALLS R1/R16）——
    ingest_max_files: int = int(os.getenv("INGEST_MAX_FILES", "2000"))
    ingest_max_total_bytes: int = int(os.getenv("INGEST_MAX_TOTAL_BYTES", str(256 * 1024 * 1024)))
    ingest_max_file_bytes: int = int(os.getenv("INGEST_MAX_FILE_BYTES", str(256 * 1024)))
    ingest_max_llm_calls: int = int(os.getenv("INGEST_MAX_LLM_CALLS", "50"))
    ingest_llm_concurrency: int = int(os.getenv("INGEST_LLM_CONCURRENCY", "2"))
    ingest_chunk_max_chars: int = int(os.getenv("INGEST_CHUNK_MAX_CHARS", "1600"))
    # P2 chunker 降级参数（P1 未交付，grep 确认缺失后按 P1 模式补）
    ingest_chunk_min_chars: int = int(os.getenv("INGEST_CHUNK_MIN_CHARS", "200"))
    ingest_chunk_line_window: int = int(os.getenv("INGEST_CHUNK_LINE_WINDOW", "80"))
    ingest_chunk_line_overlap: int = int(os.getenv("INGEST_CHUNK_LINE_OVERLAP", "10"))
    ingest_embed_batch: int = int(os.getenv("INGEST_EMBED_BATCH", "32"))
    ingest_summary_timeout_s: float = float(os.getenv("INGEST_SUMMARY_TIMEOUT_S", "120"))
    # P4 追加（LLM 分层提炼）：单工程进 LLM 摘要的文件上限（ARCHITECTURE S4 ≤80）
    ingest_llm_max_files: int = int(os.getenv("INGEST_LLM_MAX_FILES", "80"))
    # 每工程概念配额（PITFALLS R8：建节点前强制，防概念图膨胀）
    ingest_max_concepts: int = int(os.getenv("INGEST_MAX_CONCEPTS", "40"))
    ingest_upload_max_bytes: int = int(os.getenv("INGEST_UPLOAD_MAX_BYTES", str(200 * 1024 * 1024)))
    # P2 补：上传 zip 落盘目录（retry 跨重启重读的持久化位置；grep 确认 P1 未交付后追加）
    ingest_upload_dir: str = os.getenv(
        "INGEST_UPLOAD_DIR",
        os.path.join(os.path.dirname(__file__), "..", "data", "ingest_uploads"),
    )

    # —— 学习数据推送（app/sync；每日定时快照备份 + 可选 webhook 日报）——
    push_enabled: bool = os.getenv("PUSH_ENABLED", "1") == "1"
    # 每日推送时刻（本地时区 HH:MM）；解析失败回退 21:00
    push_time: str = os.getenv("PUSH_TIME", "21:00")
    # 快照落盘目录（gitignore，不进仓库）
    push_snapshot_dir: str = os.getenv(
        "PUSH_SNAPSHOT_DIR",
        os.path.join(os.path.dirname(__file__), "..", "data", "push"),
    )
    # 滚动保留的快照份数，超出自动清理最旧的
    push_snapshot_keep: int = int(os.getenv("PUSH_SNAPSHOT_KEEP", "14"))
    # 分块文本默认不进快照（可由 ingest_uploads 的 zip 原件重导入重建；
    # embedding 向量任何情况下都不进快照——可再生的派生数据，1024 维太占体积）
    push_snapshot_chunks: bool = os.getenv("PUSH_SNAPSHOT_CHUNKS", "0") == "1"
    # webhook 日报通知：未配置则只做本地快照；format: generic | feishu | dingtalk
    push_webhook_url: str = os.getenv("PUSH_WEBHOOK_URL", "")
    push_webhook_format: str = os.getenv("PUSH_WEBHOOK_FORMAT", "generic")

    # —— Embedding（Phase 3 消费；未配置 base_url 时后端退 NullEmbedder，词法检索独立可用）——
    embedding_base_url: str = os.getenv("EMBEDDING_BASE_URL", "")
    embedding_api_key: str = os.getenv("EMBEDDING_API_KEY", "")
    embedding_model: str = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
    embedding_dim: int = int(os.getenv("EMBEDDING_DIM", "1024"))
    # 概念归一化 Embedder 开关（Phase 3）：real=走真实向量，mock=默认桩（行为与历史一致）
    embedding_backend: str = os.getenv("EMBEDDING_BACKEND", "mock")


settings = Settings()
