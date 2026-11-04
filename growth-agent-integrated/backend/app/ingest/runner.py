"""runner：IngestRunner 单例 —— 7 阶段状态机 / 协作取消 / sha1 续传 / 孤儿回收。

设计（ARCHITECTURE §运行时载体）：
- get_harness() 同款单例模式；_jobs 强引用（asyncio 官方：弱引用会被 GC）。
- submit 立即返回（asyncio.create_task），绝不在请求内 await 整个流程（PITFALLS R3）。
- 协作式取消：cancel 只置 _cancel 集合，阶段边界与文件循环间检查 —— 最多滞后一个文件，
  已写入的行保留（与 sha1 续传语义一致）；不 task.cancel()，避免打断 DB 写。
- 失败语义照 ARCHITECTURE 失败表：单文件读/切异常 → skip + 记 skipped 不中止；
  只有 walker 级防护（ZipBombError 等）与 DB 错误才置 failed，error 列存「阶段名 + 原因」（ING-05）。
- CPU 密集段（遍历/切分/候选生成）一律 asyncio.to_thread（PITFALLS R2）。
- 零 LLM 契约（P4 收窄）：walker/chunker/redact/jobs 四文件不触推理模块；
  S4-S6 经 llm_gateway（全包唯一 app.inference 引用方）走预算内 LLM，全兜底永不置 failed；
  S7 planning 由 P5 接管（route_planner.plan_route，失败降级不炸导入）。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy import select

from app.config import settings
from app.db import session_scope
from app.ingest import jobs
from app.ingest import llm_gateway
from app.ingest.chunker import ChunkerConfig, chunk_file
from app.ingest.redact import redact_content
from app.ingest.walker import FileEntry, IngestLimits, walk_local, walk_zip

log = logging.getLogger(__name__)

# 测试 monkeypatch 点：app.ingest.runner.chunk_file
BATCH_SIZE = 500  # knowledge_chunk 批量 insert（PITFALLS R1 批量帽）


@dataclass
class ZipSource:
    """上传 zip 的字节。上传时已落盘 backend/data/ingest_uploads/{project_id}.zip，
    retry 跨重启由路由层从磁盘重读 —— 内存不持久，落盘才可续传（ING-03）。"""
    data: bytes


@dataclass
class LocalSource:
    root: str


class IngestRunner:
    def __init__(self) -> None:
        self._jobs: dict[str, asyncio.Task] = {}   # 强引用（防 GC 丢任务）
        self._cancel: set[str] = set()

    # —— 生命周期 ——

    def submit(self, project_id: str, source: "ZipSource | LocalSource") -> asyncio.Task:
        """提交导入任务；已在跑（pid in _jobs 且未完成）→ 返回现有 task 不重复提交（幂等护栏）。"""
        existing = self._jobs.get(project_id)
        if existing is not None and not existing.done():
            return existing
        task = asyncio.create_task(self._run(project_id, source))
        self._jobs[project_id] = task
        return task

    async def cancel(self, project_id: str) -> bool:
        """协作取消。True=有活任务已置取消标记；False=无任务（调用方直接落 cancelled）。"""
        task = self._jobs.get(project_id)
        if task is not None and not task.done():
            self._cancel.add(project_id)
            return True
        return False

    def is_running(self, project_id: str) -> bool:
        task = self._jobs.get(project_id)
        return task is not None and not task.done()

    # —— 状态机 ——

    async def _run(self, project_id: str, source: "ZipSource | LocalSource") -> None:
        stage = "pending"
        ctx: dict = {}
        try:
            # P4 装配：预算账本 + LLM 并发门（每工程一次，跨阶段共享）
            ctx["ledger"] = llm_gateway.BudgetLedger.from_settings()
            ctx["sem"] = asyncio.Semaphore(int(getattr(settings, "ingest_llm_concurrency", 2)))
            for stage in jobs.STAGES:
                if self._is_cancelled(project_id):
                    await jobs.set_cancelled(project_id)
                    return
                await jobs.set_stage(project_id, stage)
                if stage == "walking":
                    await self._stage_walking(project_id, source, ctx)
                elif stage == "chunking":
                    await self._stage_chunking(project_id, ctx)
                elif stage == "embedding":
                    await self._stage_embedding(project_id)
                elif stage == "summarizing":
                    await self._stage_summarizing(project_id, ctx)
                elif stage == "synthesizing":
                    await self._stage_synthesizing(project_id, ctx)
                elif stage == "extracting":
                    await self._stage_extracting(project_id, ctx)
                elif stage == "planning":
                    await self._stage_planning(project_id)
                else:
                    await self._stage_stub(project_id, stage, tag="skipped_phase5")
                if self._is_cancelled(project_id):
                    # 取消发生在阶段中途：该阶段不标 done，直接落 cancelled
                    await jobs.set_cancelled(project_id)
                    return
                # 真实阶段完成标记 done（桩阶段由 _stage_stub/_stage_embedding 自标）
                if stage in ("walking", "chunking", "summarizing",
                             "synthesizing", "extracting"):
                    await jobs.set_progress(project_id, **{stage: "done"})
            await jobs.finish(project_id, stats=self._collect_stats(ctx))
        except asyncio.CancelledError:
            # 外部 task 硬取消（如关停）：落 cancelled，行保留
            await jobs.set_cancelled(project_id)
        except Exception as e:  # noqa: BLE001 —— 兜底：一切异常转 failed（error=阶段名+原因）
            await jobs.set_failed(project_id, f"{stage}: {type(e).__name__}: {e}")
        finally:
            self._jobs.pop(project_id, None)
            self._cancel.discard(project_id)

    def _is_cancelled(self, project_id: str) -> bool:
        return project_id in self._cancel

    @staticmethod
    def _collect_stats(ctx: dict) -> dict:
        return {
            "files_total": ctx.get("files_total", 0),
            "files_done": ctx.get("files_done", 0),
            "chunks": ctx.get("chunks", 0),
            "skipped": len(ctx.get("skipped", [])),
            # P4 扩展：摘要文件数 / LLM 调用实耗 / 概念入图数
            "summary_files": int(ctx.get("summary_files", 0) or 0),
            "llm_calls_used": int(ctx.get("llm_calls_used", 0) or 0),
            "concept_count": int(ctx.get("concept_count", 0) or 0),
        }

    # —— S1 walking ——

    async def _stage_walking(self, project_id: str, source, ctx: dict) -> None:
        """遍历 + project_file upsert（同 rel_path 且 sha1 同 → 跳过；sha1 变 → 删旧 chunk 再更新行）。"""
        cfg = IngestLimits.from_settings()
        if isinstance(source, ZipSource):
            entries, skipped = await asyncio.to_thread(walk_zip, source.data, cfg=cfg)
        elif isinstance(source, LocalSource):
            entries, skipped = await asyncio.to_thread(walk_local, source.root, cfg=cfg)
        else:
            raise TypeError(f"unknown source type: {type(source)!r}")

        # 与内存 zip 顺序解耦：按 rel_path 稳定排序（重试/注入断言都需要确定性）
        entries.sort(key=lambda e: e.rel_path)
        ctx["entries"] = entries
        ctx["skipped"] = skipped
        await jobs.record_skips(project_id, skipped)

        from sqlalchemy import delete, select

        from app.models.tables import KnowledgeChunk, ProjectFile

        # 续传判据取「upsert 前」的文件行 —— 本轮刚 upsert 的行不能算上轮成果
        # （fresh 导入时为空 → resumed=0；retry 时上一轮的行在此可见）
        pre_rows = await jobs.load_file_rows(project_id)
        material_id = await self._material_id(project_id)
        async with session_scope() as s:
            for e in entries:
                existing = (await s.execute(
                    select(ProjectFile).where(
                        ProjectFile.project_id == project_id,
                        ProjectFile.rel_path == e.rel_path,
                    )
                )).scalar_one_or_none()
                if existing is None:
                    s.add(ProjectFile(
                        project_id=project_id, rel_path=e.rel_path, module_path=e.module_path,
                        language=e.language, size_bytes=e.size_bytes, sha1=e.sha1,
                    ))
                elif existing.sha1 != e.sha1:
                    # 内容变更：删旧 chunk 行再更新文件行（chunk_count 归零，等待重切）
                    await s.execute(
                        delete(KnowledgeChunk).where(
                            KnowledgeChunk.material_id == material_id,
                            KnowledgeChunk.source_path == e.rel_path,
                        )
                    )
                    existing.sha1 = e.sha1
                    existing.size_bytes = e.size_bytes
                    existing.language = e.language
                    existing.module_path = e.module_path
                    existing.chunk_count = 0
                    existing.is_summarized = False

        todo, _sha1_kept = jobs.resume_plan(
            entries, {rel: meta["sha1"] for rel, meta in pre_rows.items()})
        ctx["todo"] = todo
        # files_done 初值 = sha1 未变 且 上轮已切完（chunk_count>0）的文件数。
        # 有行无 chunk（取消/崩溃中断）的文件不算完成 —— chunking 会对其重切（+1 回真相）。
        sha1_kept = {e.rel_path for e in entries} - {e.rel_path for e in todo}
        start_done = sum(
            1 for rel in sha1_kept if (pre_rows.get(rel) or {}).get("chunk_count", 0) > 0
        )
        ctx["files_total"] = len(entries)
        ctx["files_done"] = start_done
        ctx["chunks"] = 0
        await jobs.set_progress(
            project_id, files_total=len(entries), files_done=start_done,
            chunks=0, skipped_count=len(skipped),
        )

    async def _material_id(self, project_id: str) -> str:
        row = await jobs.get_project(project_id)
        if row is None:
            raise ValueError(f"code_project not found: {project_id}")
        return row.material_id

    # —— S2 chunking ——

    async def _stage_chunking(self, project_id: str, ctx: dict) -> None:
        """逐文件 redact → chunk_file（to_thread）→ 批量 insert knowledge_chunk。

        - sha1 命中 resume_state 且该文件已有 chunk（chunk_count>0）→ 跳过（断点续传，MH-2）；
        - 重切前删该文件已有 chunk 行（部分写入崩溃后重试的幂等保障）；
        - chunk_index 项目内全局递增，resume 从 max+1 续（唯一约束 (material_id, chunk_index)）；
        - embedding 不写、embed_model 不写（ORM NOT NULL 默认兜底）—— P3 补向量腿（P2 欠 P3 契约）。
        """
        cfg = ChunkerConfig.from_settings()
        # 续传判据（计划 runner 节）：遍历全部 entries，跳过「sha1 命中 resume_state
        # 且该文件已有 chunk（chunk_count>0）」。取消/崩溃后全部文件都有 walking 行，
        # 仅按 sha1 过滤会把未切文件也跳掉 —— 必须以 chunk_count 双条件判定。
        entries: list[FileEntry] = ctx.get("entries") or []
        material_id = await self._material_id(project_id)
        file_rows = await jobs.load_file_rows(project_id)
        chunked = {p for p, meta in file_rows.items() if meta["chunk_count"] > 0}

        chunk_index = await jobs.next_chunk_index(material_id)
        pending: list[dict] = []
        chunks_done = 0

        for entry in entries:
            if self._is_cancelled(project_id):
                return
            if entry.rel_path in chunked:
                continue  # 已切过（sha1 同）：断点续传跳过
            try:
                redacted, _hits = redact_content(entry.content)
                drafts = await asyncio.to_thread(chunk_file, entry.rel_path, redacted, entry.language, cfg)
            except Exception as fe:  # noqa: BLE001 —— 单文件切分异常：skip 不中止（失败表）
                await jobs.record_skips(project_id, [
                    {"path": entry.rel_path, "reason": f"chunk_error: {type(fe).__name__}: {fe}"}
                ])
                ctx["files_done"] = ctx.get("files_done", 0) + 1
                await jobs.update_progress(project_id, files_done=1)
                continue

            # 重切幂等：清掉该文件可能存在的不完整 chunk 行
            await jobs.delete_file_chunks(material_id, entry.rel_path)
            for draft in drafts:
                pending.append({
                    "material_id": material_id,
                    "chunk_index": chunk_index,
                    "content": draft.content,
                    "chunk_type": draft.chunk_type,
                    "source_path": entry.rel_path,
                    "language": entry.language,
                    "module_path": entry.module_path,
                    "symbol_name": draft.symbol_name,
                })
                chunk_index += 1
                if len(pending) >= BATCH_SIZE:
                    await self._flush_chunks(pending)
                    pending.clear()
            # 文件级提交点：flush 完才回写 chunk_count（cancel/crash 后两者永远一致）
            if pending:
                await self._flush_chunks(pending)
                pending.clear()
            await jobs.bump_file_chunk_count(project_id, entry.rel_path, len(drafts))
            chunks_done += len(drafts)
            ctx["files_done"] = ctx.get("files_done", 0) + 1
            await jobs.update_progress(project_id, files_done=1)
        if pending:  # 理论不可达（文件尾已 flush）；防御保留
            await self._flush_chunks(pending)
        # chunk 计数以 DB 为准（续传/重切后不累加错账）
        total = await jobs.count_chunks(material_id)
        ctx["chunks"] = total
        await jobs.set_progress(project_id, chunks=total)

    async def _flush_chunks(self, rows: list[dict]) -> None:
        from app.models.tables import KnowledgeChunk

        async with session_scope() as s:
            s.add_all([KnowledgeChunk(**r) for r in rows])

    # —— S3 embedding（P3 契约调用，no-op-safe） ——

    async def _stage_embedding(self, project_id: str) -> None:
        """调用 P3 公共契约 embed_missing_chunks（EMB-01：补嵌 embedding IS NULL 的行）。

        no-op-safe（embedding 缺席是合法状态）：
        - 未配置端点 → NullEmbedder 返回 0 → 标 skipped_phase3；
        - 契约调用抛异常（EmbeddingUnavailable/DimError/网络）→ log 降级，标 skipped_phase3，不置 failed；
        - n > 0 → 标 done + embedded=n。
        零 LLM 契约不变：embedder 自带 embedding 客户端，不触 app.inference（MH-4）。
        """
        material_id = await self._material_id(project_id)
        embedded = 0
        try:
            from app.learning.embedder import embed_missing_chunks  # 惰性导入：ingest 包不硬依赖 P3

            embedded = int(await embed_missing_chunks(material_id))
        except Exception as e:  # noqa: BLE001 —— 降级合法：embedding 缺席不阻断导入
            log.warning("embedding stage degraded (P3 contract call failed): %s: %s",
                        type(e).__name__, e)
            embedded = 0
        async with session_scope() as s:
            from app.models.tables import CodeProject

            row = (await s.execute(
                select(CodeProject).where(CodeProject.project_id == project_id)
            )).scalar_one_or_none()
            if row is not None:
                progress = dict(row.stage_progress or {})
                progress["embedding"] = "done" if embedded > 0 else "skipped_phase3"
                progress["embedded"] = embedded
                row.stage_progress = progress

    # —— S4..S6 LLM 分层提炼（P4；阶段内部全兜底永不抛 LLM 异常，DB 异常走外层 set_failed） ——

    async def _stage_summarizing(self, project_id: str, ctx: dict) -> None:
        """S4：文件/模块摘要（summarizer.summarize_stage）+ 进度/账本收口。"""
        from app.ingest import summarizer

        result = await summarizer.summarize_stage(
            project_id, ctx,
            cancel_check=lambda: self._is_cancelled(project_id),
            ledger=ctx["ledger"], sem=ctx["sem"], progress_cb=None)
        await jobs.set_progress(project_id, **result, llm_calls_used=ctx["ledger"].used)
        ctx["llm_calls_used"] = ctx["ledger"].used

    async def _stage_synthesizing(self, project_id: str, ctx: dict) -> None:
        """S5：全景报告 + material/session/L0 落库（synthesizer.synth_stage）。"""
        from app.ingest import synthesizer

        result = await synthesizer.synth_stage(
            project_id, ctx,
            cancel_check=lambda: self._is_cancelled(project_id),
            ledger=ctx["ledger"], sem=ctx["sem"], progress_cb=None)
        await jobs.set_progress(project_id, **result, llm_calls_used=ctx["ledger"].used)
        ctx["llm_calls_used"] = ctx["ledger"].used

    async def _stage_extracting(self, project_id: str, ctx: dict) -> None:
        """S6：概念入图（extractor.extract_stage）+ 概念计数收口。"""
        from app.ingest import extractor

        result = await extractor.extract_stage(
            project_id, ctx,
            cancel_check=lambda: self._is_cancelled(project_id),
            ledger=ctx["ledger"], sem=ctx["sem"], progress_cb=None)
        await jobs.set_progress(project_id, **result, llm_calls_used=ctx["ledger"].used)
        ctx["llm_calls_used"] = ctx["ledger"].used

    # —— S7 planning（P5 接管 P4 的 skipped_phase5 桩位） ——

    async def _stage_planning(self, project_id: str) -> None:
        """S7：探索路线规划（route_planner.plan_route，四层 R1–R5）。

        - 惰性导入：runner 模块级不 import route_planner（无路线功能时 runner 可独立导入）；
        - planner=='cancelled' → 直接 return（外层循环的阶段后取消检查会落 cancelled）；
        - 异常不 re-raise（MH-4：最后一阶段失败不炸导入；progress 落 `failed:` 可观测，
          route GET 404 → 用户可 retry 重入 planning）。
        """
        try:
            from app.ingest.route_planner import plan_route  # 惰性导入

            planner = await plan_route(
                project_id, cancel_check=lambda: self._is_cancelled(project_id))
        except Exception as e:  # noqa: BLE001 —— plan 失败可观测且不传染（MH-4）
            log.warning("planning stage degraded (route not generated): %s: %s",
                        type(e).__name__, e)
            await jobs.set_progress(project_id, planning=f"failed: {type(e).__name__}: {e}")
            return
        if planner == "cancelled":
            return
        await jobs.set_progress(project_id, planning=f"done({planner})")

    # —— 兜底桩（新阶段未接线时的占位） ——

    async def _stage_stub(self, project_id: str, stage: str, tag: str = "skipped_phase4") -> None:
        """仅 set_stage（外层已做）+ stage_progress 标记，零推理调用。"""
        async with session_scope() as s:
            from app.models.tables import CodeProject

            row = (await s.execute(
                select(CodeProject).where(CodeProject.project_id == project_id)
            )).scalar_one_or_none()
            if row is not None:
                progress = dict(row.stage_progress or {})
                progress[stage] = tag
                row.stage_progress = progress


_runner: IngestRunner | None = None


def get_ingest_runner() -> IngestRunner:
    """get_harness() 同款单例模式。"""
    global _runner
    if _runner is None:
        _runner = IngestRunner()
    return _runner
