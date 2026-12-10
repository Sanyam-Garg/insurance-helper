from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    IngestionJob,
    PolicyChunk,
    PolicyClause,
    PolicyPage,
    PolicySpan,
    PolicyVersion,
)
from app.db.session import AsyncSessionLocal
from app.ingestion.chunker import build_clauses_and_chunks
from app.ingestion.pdf_parser import parse_pdf
from app.llm.provider import LLMProvider, get_llm_provider

logger = logging.getLogger(__name__)


async def ingest_policy_version(
    session: AsyncSession,
    version_id: uuid.UUID,
    llm_provider: LLMProvider | None = None,
    generate_embeddings: bool = True,
) -> PolicyVersion:
    """Parse PDF, extract spans/tables/clauses/chunks, embed via Ollama, and store in Postgres."""
    version = await session.get(PolicyVersion, version_id)
    if version is None:
        raise ValueError(f"PolicyVersion {version_id} not found")

    version.ingestion_status = "PROCESSING"
    version.ingestion_error = None
    await session.commit()

    try:
        parsed_doc = await asyncio.to_thread(parse_pdf, version.file_path, True)
        clauses, chunks = await asyncio.to_thread(build_clauses_and_chunks, parsed_doc)

        embeddings: list[list[float]] | None = None
        if generate_embeddings and chunks:
            provider = llm_provider or get_llm_provider()
            try:
                embeddings = await provider.embed_texts([c.chunk_text for c in chunks])
            except Exception as exc:
                raise RuntimeError(
                    f"Embedding failed via Ollama ({exc}). Ensure Ollama is running and run: ollama pull nomic-embed-text"
                ) from exc

        # Clear any partial prior artifacts for idempotent re-ingestion
        await session.execute(delete(PolicyChunk).where(PolicyChunk.version_id == version_id))
        await session.execute(delete(PolicyClause).where(PolicyClause.version_id == version_id))
        await session.execute(delete(PolicySpan).where(PolicySpan.version_id == version_id))
        await session.execute(delete(PolicyPage).where(PolicyPage.version_id == version_id))

        page_rows = [
            PolicyPage(
                version_id=version_id,
                page_number=pg.page_number,
                width_pt=pg.width_pt,
                height_pt=pg.height_pt,
                raw_text=pg.raw_text,
                normalized_text=pg.normalized_text,
                is_ocr=pg.is_ocr,
            )
            for pg in parsed_doc.pages
        ]
        session.add_all(page_rows)

        span_rows = [
            {
                "id": uuid.uuid4(),
                "version_id": version_id,
                "page_number": pg.page_number,
                "span_index": sp.span_index,
                "text": sp.text,
                "char_start": sp.char_start,
                "char_end": sp.char_end,
                "x0": sp.x0,
                "y0": sp.y0,
                "x1": sp.x1,
                "y1": sp.y1,
            }
            for pg in parsed_doc.pages
            for sp in pg.spans
        ]
        if span_rows:
            # Batch core inserts to stay well below asyncpg 32,767 bind-parameter limit
            batch_size = 2500
            for i in range(0, len(span_rows), batch_size):
                await session.run_sync(lambda sync_s, b=span_rows[i : i + batch_size]: sync_s.bulk_insert_mappings(PolicySpan, b))

        clause_ids: list[uuid.UUID] = []
        clause_models: list[PolicyClause] = []
        for idx, cl in enumerate(clauses):
            cid = uuid.uuid4()
            clause_ids.append(cid)
            clause_models.append(
                PolicyClause(
                    id=cid,
                    version_id=version_id,
                    clause_index=idx,
                    section_path=cl.section_path,
                    clause_code=cl.clause_code,
                    title=cl.title,
                    content=cl.content,
                    content_type=cl.content_type,
                    page_start=cl.page_start,
                    page_end=cl.page_end,
                    bboxes=cl.bboxes,
                    structured_data=cl.structured_data,
                )
            )
        session.add_all(clause_models)
        await session.flush()

        chunk_models: list[PolicyChunk] = []
        for idx, ch in enumerate(chunks):
            chunk_models.append(
                PolicyChunk(
                    version_id=version_id,
                    clause_id=clause_ids[ch.clause_index] if 0 <= ch.clause_index < len(clause_ids) else None,
                    chunk_index=ch.chunk_index,
                    section_path=ch.section_path,
                    chunk_text=ch.chunk_text,
                    page_numbers=ch.page_numbers,
                    bboxes=ch.bboxes,
                    token_count=ch.token_count,
                    embedding=embeddings[idx] if embeddings is not None else None,
                )
            )
        session.add_all(chunk_models)

        version.total_pages = parsed_doc.total_pages
        version.ingestion_status = "READY"
        version.ingestion_error = None
        await session.commit()
        return version
    except Exception as exc:
        await session.rollback()
        await session.execute(
            update(PolicyVersion)
            .where(PolicyVersion.id == version_id)
            .values(ingestion_status="FAILED", ingestion_error=str(exc))
        )
        await session.commit()
        raise


async def run_next_job() -> bool:
    """Claim one PENDING job via SKIP LOCKED and execute it. Returns True if a job ran."""
    async with AsyncSessionLocal() as session:
        stmt = (
            select(IngestionJob)
            .where(IngestionJob.status == "PENDING")
            .order_by(IngestionJob.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        job = (await session.execute(stmt)).scalar_one_or_none()
        if job is None:
            return False

        job.status = "PROCESSING"
        job.attempts += 1
        job.updated_at = datetime.now(timezone.utc)
        await session.commit()
        job_id = job.id
        job_type = job.job_type
        target_id = job.target_id

    try:
        async with AsyncSessionLocal() as work_session:
            if job_type == "POLICY_INGEST":
                await ingest_policy_version(work_session, target_id)
            else:
                raise ValueError(f"Unknown job_type: {job_type}")

        async with AsyncSessionLocal() as done_session:
            await done_session.execute(
                update(IngestionJob)
                .where(IngestionJob.id == job_id)
                .values(status="DONE", last_error=None, updated_at=datetime.now(timezone.utc))
            )
            await done_session.commit()
    except Exception as exc:
        logger.exception("Job %s (%s) failed", job_id, job_type)
        async with AsyncSessionLocal() as err_session:
            await err_session.execute(
                update(IngestionJob)
                .where(IngestionJob.id == job_id)
                .values(status="FAILED", last_error=str(exc), updated_at=datetime.now(timezone.utc))
            )
            await err_session.commit()
    return True


async def worker_loop(stop_event: asyncio.Event) -> None:
    """Lightweight async background worker polling Postgres SKIP LOCKED queue."""
    # Reset any stale PROCESSING jobs left over from an unexpected crash
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("UPDATE ingestion_jobs SET status = 'PENDING' WHERE status = 'PROCESSING'"))
            await session.commit()
    except Exception as exc:
        logger.warning("Worker startup check skipped (DB may not be ready yet): %s", exc)

    last_err_msg: str | None = None
    while not stop_event.is_set():
        try:
            did_work = await run_next_job()
            last_err_msg = None
            if not did_work:
                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=1.5)
                except asyncio.TimeoutError:
                    pass
        except Exception as exc:
            msg = str(exc)
            if msg != last_err_msg:
                logger.warning("Worker loop waiting for DB/services: %s", msg)
                last_err_msg = msg
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass
