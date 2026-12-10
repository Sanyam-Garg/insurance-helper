from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import IngestionJob, Policy, PolicyChunk, PolicyClause, PolicyPage, PolicyVersion
from app.db.session import get_db
from app.schemas import (
    ClausePreview,
    PolicyOut,
    PolicyUploadResponse,
    PolicyVersionDetail,
    PolicyVersionSummary,
)

router = APIRouter(prefix="/api/policies", tags=["policies"])


@router.get("", response_model=list[PolicyOut])
async def list_policies(db: AsyncSession = Depends(get_db)) -> list[PolicyOut]:
    policies = (await db.execute(select(Policy).order_by(Policy.created_at.desc()))).scalars().all()
    if not policies:
        return []

    versions = (
        await db.execute(select(PolicyVersion).order_by(PolicyVersion.policy_year.desc(), PolicyVersion.created_at.desc()))
    ).scalars().all()

    chunk_counts = dict(
        (await db.execute(select(PolicyChunk.version_id, func.count(PolicyChunk.id)).group_by(PolicyChunk.version_id))).all()
    )
    clause_counts = dict(
        (await db.execute(select(PolicyClause.version_id, func.count(PolicyClause.id)).group_by(PolicyClause.version_id))).all()
    )

    by_policy: dict[uuid.UUID, list[PolicyVersionSummary]] = {}
    for v in versions:
        by_policy.setdefault(v.policy_id, []).append(
            PolicyVersionSummary(
                id=v.id,
                policy_id=v.policy_id,
                policy_year=v.policy_year,
                effective_from=v.effective_from,
                effective_to=v.effective_to,
                original_filename=v.original_filename,
                total_pages=v.total_pages,
                ingestion_status=v.ingestion_status,
                ingestion_error=v.ingestion_error,
                chunk_count=int(chunk_counts.get(v.id, 0)),
                clause_count=int(clause_counts.get(v.id, 0)),
                created_at=v.created_at,
            )
        )

    return [
        PolicyOut(
            id=p.id,
            insurer_name=p.insurer_name,
            policy_name=p.policy_name,
            policy_number=p.policy_number,
            created_at=p.created_at,
            versions=by_policy.get(p.id, []),
        )
        for p in policies
    ]


@router.post("/upload", response_model=PolicyUploadResponse)
async def upload_policy(
    file: UploadFile = File(...),
    insurer_name: str = Form(...),
    policy_name: str = Form(...),
    policy_year: int = Form(...),
    policy_number: str | None = Form(None),
    policy_id: uuid.UUID | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> PolicyUploadResponse:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF is empty.")

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    settings = get_settings()
    stored_path = settings.pdf_storage_dir / f"{sha256}.pdf"
    if not stored_path.exists():
        stored_path.write_bytes(raw_bytes)

    if policy_id is not None:
        policy = await db.get(Policy, policy_id)
        if policy is None:
            raise HTTPException(status_code=404, detail="Target policy_id not found.")
    else:
        policy = Policy(
            insurer_name=insurer_name.strip(),
            policy_name=policy_name.strip(),
            policy_number=policy_number.strip() if policy_number else None,
        )
        db.add(policy)
        await db.flush()

    existing = (
        await db.execute(
            select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
                PolicyVersion.policy_year == policy_year,
                PolicyVersion.file_sha256 == sha256,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="This exact policy PDF has already been uploaded for that year.")

    version = PolicyVersion(
        policy_id=policy.id,
        policy_year=policy_year,
        file_path=str(stored_path),
        original_filename=Path(file.filename).name,
        file_sha256=sha256,
        ingestion_status="PENDING",
    )
    db.add(version)
    await db.flush()

    job = IngestionJob(job_type="POLICY_INGEST", target_id=version.id, status="PENDING")
    db.add(job)
    await db.commit()

    return PolicyUploadResponse(
        policy_id=policy.id,
        version_id=version.id,
        job_id=job.id,
        ingestion_status=version.ingestion_status,
    )


@router.get("/versions/{version_id}", response_model=PolicyVersionDetail)
async def get_version_detail(version_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> PolicyVersionDetail:
    version = await db.get(PolicyVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    policy = await db.get(Policy, version.policy_id)

    chunk_count = (await db.execute(select(func.count(PolicyChunk.id)).where(PolicyChunk.version_id == version_id))).scalar_one()
    clause_count = (await db.execute(select(func.count(PolicyClause.id)).where(PolicyClause.version_id == version_id))).scalar_one()
    ocr_pages = (
        await db.execute(
            select(func.count(PolicyPage.id)).where(PolicyPage.version_id == version_id, PolicyPage.is_ocr.is_(True))
        )
    ).scalar_one()
    table_clauses = (
        await db.execute(
            select(func.count(PolicyClause.id)).where(
                PolicyClause.version_id == version_id, PolicyClause.content_type.in_(["TABLE", "MIXED"])
            )
        )
    ).scalar_one()

    clauses = (
        await db.execute(
            select(PolicyClause)
            .where(PolicyClause.version_id == version_id)
            .order_by(PolicyClause.clause_index.asc().nullslast(), PolicyClause.page_start, PolicyClause.page_end)
        )
    ).scalars().all()
    clauses = sorted(
        clauses,
        key=lambda c: (
            c.clause_index if c.clause_index is not None else 10**9,
            c.page_start,
            float(c.bboxes[0]["y0"]) if c.bboxes else 0.0,
            float(c.bboxes[0]["x0"]) if c.bboxes else 0.0,
        ),
    )

    return PolicyVersionDetail(
        id=version.id,
        policy_id=version.policy_id,
        insurer_name=policy.insurer_name if policy else "",
        policy_name=policy.policy_name if policy else "",
        policy_year=version.policy_year,
        effective_from=version.effective_from,
        effective_to=version.effective_to,
        original_filename=version.original_filename,
        total_pages=version.total_pages,
        ingestion_status=version.ingestion_status,
        ingestion_error=version.ingestion_error,
        chunk_count=int(chunk_count),
        clause_count=int(clause_count),
        ocr_pages=int(ocr_pages),
        table_clauses=int(table_clauses),
        extracted_profile=version.extracted_profile,
        created_at=version.created_at,
        sample_clauses=[
            ClausePreview(
                id=c.id,
                section_path=c.section_path,
                title=c.title,
                content_type=c.content_type,
                page_start=c.page_start,
                page_end=c.page_end,
                content_preview=c.content[:280] + ("..." if len(c.content) > 280 else ""),
                content=c.content,
            )
            for c in clauses
        ],
    )


@router.get("/versions/{version_id}/pdf")
async def download_version_pdf(version_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    version = await db.get(PolicyVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    path = Path(version.file_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="PDF file missing from local storage.")
    return FileResponse(path, media_type="application/pdf", filename=version.original_filename)


@router.delete("/versions/{version_id}")
async def delete_version(version_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    version = await db.get(PolicyVersion, version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="Policy version not found.")
    policy_id = version.policy_id
    await db.delete(version)
    await db.flush()
    remaining = (
        await db.execute(select(func.count(PolicyVersion.id)).where(PolicyVersion.policy_id == policy_id))
    ).scalar_one()
    if remaining == 0:
        policy = await db.get(Policy, policy_id)
        if policy is not None:
            await db.delete(policy)
    await db.commit()
    return {"deleted": True}
