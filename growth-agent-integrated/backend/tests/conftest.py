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
