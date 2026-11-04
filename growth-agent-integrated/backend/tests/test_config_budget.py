"""预算配置契约测试：INGEST_*/EMBEDDING_* 字段默认值与 frozen dataclass 行为。

不触库不触网（Phase 1 全程零 LLM 调用）。
"""
import dataclasses

from app.config import Settings, settings


def test_budget_defaults():
    """默认值即计划锁定值：未配置环境变量时的预算硬上限。"""
    assert settings.ingest_max_files == 2000
    assert settings.ingest_max_total_bytes == 256 * 1024 * 1024
    assert settings.ingest_max_llm_calls == 50
    assert settings.ingest_chunk_max_chars == 1600
    assert settings.ingest_embed_batch == 32
    assert settings.embedding_dim == 1024
    # 未配置 base_url = Phase 3 走 NullEmbedder 降级语义（词法检索独立可用）
    assert settings.embedding_base_url == ""


def test_settings_frozen_field_override():
    """frozen dataclass 加带默认值字段：可显式构造覆盖，类型正确。"""
    s = Settings(ingest_max_files=5)
    assert s.ingest_max_files == 5
    assert isinstance(s.ingest_max_files, int)
    assert isinstance(s.ingest_max_total_bytes, int)
    assert isinstance(s.ingest_summary_timeout_s, float)
    assert isinstance(s.embedding_base_url, str)
    assert isinstance(s.embedding_dim, int)
    # 其余字段仍取默认
    assert s.ingest_max_llm_calls == 50


def test_llm_timeouts_unchanged():
    """防误改：既有推理超时字段保持原值（既有链路零影响）。"""
    assert settings.inference_timeout_s == 60.0
    assert settings.json_parse_timeout_s == 60.0


def test_p4_llm_fields_defaults():
    """P4 追加字段默认值：LLM 摘要文件上限 / 每工程概念配额。"""
    assert settings.ingest_llm_max_files == 80
    assert settings.ingest_max_concepts == 40
    s = Settings(ingest_llm_max_files=8, ingest_max_concepts=3)
    assert s.ingest_llm_max_files == 8
    assert s.ingest_max_concepts == 3
    assert isinstance(s.ingest_llm_max_files, int)
    assert isinstance(s.ingest_max_concepts, int)


def test_settings_still_frozen():
    """frozen 语义未破坏：赋值抛 FrozenInstanceError。"""
    assert dataclasses.is_dataclass(Settings)
    try:
        settings.ingest_max_files = 1  # type: ignore[misc]
    except dataclasses.FrozenInstanceError:
        pass
    else:
        raise AssertionError("Settings 应保持 frozen")
