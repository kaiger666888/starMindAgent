"""ingest 测试夹具（Phase 2 新增，只增不改既有测试行为）。

- mini_repo_dir / mini_repo_zip_bytes: 真实 zip 夹具（现场内存打包，无网络无落盘）
- mem_db: aiosqlite 隔离库 —— 直接 monkeypatch app.db 的 _engine/_SessionLocal/_IS_SQLITE
  三个模块级全局（settings 是 frozen dataclass，不 reload 不改 env）。
  ingest 包的 DB 代码必须走 ORM 语句（select/insert），禁止 PG 方言 text()，
  保证本 fixture 可用（hermetic：sqlite 文件库，多 session 数据可见）。
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

FIXTURES = Path(__file__).parent / "fixtures"
MINI_REPO = FIXTURES / "mini_repo"


@pytest.fixture
def mini_repo_dir() -> Path:
    """mini_repo 夹具目录（真实文件树，含 GBK/CRLF/二进制特殊字节文件）。"""
    return MINI_REPO


@pytest.fixture
def mini_repo_zip_bytes(mini_repo_dir: Path) -> bytes:
    """zipfile 现场打包（内存 BytesIO，不落盘）—— 测试自足、无网络。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(mini_repo_dir.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(mini_repo_dir).as_posix())
    return buf.getvalue()


@pytest.fixture
async def mem_db(monkeypatch, tmp_path):
    """aiosqlite 隔离库：monkeypatch app.db 模块级全局，create_all 后 yield，结束 dispose。

    用文件库（tmp_path）而非 :memory:：runner 跨多个 session_scope() 写读，
    内存库每连接独立会丢数据；文件库 + 单 engine 保证可见性。
    """
    import app.db as appdb
    from app.models.tables import Base

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path/'ingest_test.db'}")

    # 与 db._ensure 同款 FK 语义（sqlite 外键默认关闭）
    from sqlalchemy import event

    @event.listens_for(engine.sync_engine, "connect")
    def _fk_on(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    maker = async_sessionmaker(engine, expire_on_commit=False, class_=appdb.AsyncSession)
    monkeypatch.setattr(appdb, "_engine", engine)
    monkeypatch.setattr(appdb, "_SessionLocal", maker)
    monkeypatch.setattr(appdb, "_IS_SQLITE", True)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


# ---------------------------------------------------------------------------
# P4：按 system 提示词标记路由的罐头 LLM 后端（hermetic，零网络零成本）
# ---------------------------------------------------------------------------

import json as _json
import re as _re

FAKE_REPORT_MD = (
    "# mini-repo 全景报告\n\n"
    "本报告由 fake_llm 生成，用于 hermetic 测试断言（内容为罐头数据）。\n\n"
    "## 技术栈\n\n- fastapi（测试夹具依赖清单）\n- python / typescript / javascript\n\n"
    "## 架构地图\n\nsrc 为核心代码目录，docs 为文档，data 为数据文件；"
    "入口在 src/app.ts，核心引擎在 src/core/engine.py。\n\n"
    "## 关键机制\n\n- 引擎调度：run_pipeline 串联步骤（fake 描述）\n"
    "- 工具函数：fmtName 拼接展示名（fake 描述）\n\n"
    "## 模块清单\n\n| 模块 | 文件数 | 职责 |\n| --- | --- | --- |\n"
    "| src | 6 | fake 模块职责一句话 |\n| docs | 1 | 文档目录 |\n\n"
    "## 阅读建议\n\n先读 README 建立全局认知，再按模块清单逐模块下钻，"
    "最后挑关键机制深入源码。\n"
)

DEFAULT_CONCEPT_ITEMS = [
    {"name": "IngestRunner", "aliases": ["runner"], "confidence": 0.9,
     "related": [{"name": "KnowledgeChunk", "relation": "uses"}]},
    {"name": "KnowledgeChunk", "aliases": ["chunk"], "confidence": 0.85, "related": []},
    {"name": "FileEntry", "aliases": [], "confidence": 0.8, "related": []},
]


class FakeRoutingBackend:
    """按 system 提示词标记路由的罐头后端（P4 各阶段共用）。

    路由表（标记与各阶段 system 提示词约定一致）：
    - 含「模块职责」→ 模块聚合 JSON 对象（self.module_payload）
    - 含「全景报告」→ 五节 markdown（self.report_payload）
    - 含「核心概念」→ 概念 JSON 数组（self.concept_payload）
    - 默认 → 文件批摘要 JSON 数组（从 user 的 `path: ` 行取文件清单）
    fail_next > 0 时接下来 N 次调用抛错（炸弹/部分失败场景）。
    """

    endpoint = "fake-routed"
    model = "fake-routed-llm"

    def __init__(self):
        self.calls = 0
        self.records: list[tuple[str, str]] = []
        self.fail_next = 0
        self.module_payload = {
            "summary": "fake 模块职责一句话",
            "mechanisms": [{"name": "fake 机制", "files": ["src/core/engine.py"]}],
        }
        self.report_payload = FAKE_REPORT_MD
        self.concept_payload = _json.loads(_json.dumps(DEFAULT_CONCEPT_ITEMS))
        self.file_summary_prefix = "fake 摘要"

    async def complete_text(self, system, user, timeout=30.0, max_tokens=None, temperature=None):
        self.calls += 1
        self.records.append((system, user))
        if self.fail_next > 0:
            self.fail_next -= 1
            raise RuntimeError("fake llm bomb")
        if "模块职责" in system:
            return _json.dumps(self.module_payload, ensure_ascii=False)
        if "全景报告" in system:
            return self.report_payload
        if "核心概念" in system:
            return _json.dumps(self.concept_payload, ensure_ascii=False)
        paths = _re.findall(r"^path: (.+)$", user, flags=_re.M)
        return _json.dumps(
            [{"path": p, "summary": f"{self.file_summary_prefix} {p}"} for p in paths],
            ensure_ascii=False,
        )


@pytest.fixture
def fake_llm(monkeypatch):
    """罐头 LLM：monkeypatch app.inference.backend.default_backend（call_llm 惰性 import 可见）。"""
    import app.inference.backend as infb

    backend = FakeRoutingBackend()
    monkeypatch.setattr(infb, "default_backend", lambda: backend)
    return backend


@pytest.fixture
def no_audit(monkeypatch):
    """sqlite mem_db 路径下 no-op 掉归一化审计写入。

    背景：AuditLog.log_id 是 BigInteger PK，sqlite create_all 渲染 BIGINT（非 rowid
    别名）自增失效 —— 与 knowledge_chunk.id 曾遇到的同款 ORM 缺口；tables.py 非 P4
    领地（零 schema 变更契约），故测试侧 no-op。PG 真实审计写入由 test_ingest_db.py
    验证（PG 侧 BIGSERIAL 由迁移接管）。
    """
    from app.concept import normalization as norm_mod

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(norm_mod.ConceptNormalizer, "_audit", _noop)
