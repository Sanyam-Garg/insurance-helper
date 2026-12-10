from datetime import date, datetime
from uuid import UUID
from pydantic import BaseModel


class PolicyVersionSummary(BaseModel):
    id: UUID
    policy_id: UUID
    policy_year: int
    effective_from: date | None = None
    effective_to: date | None = None
    original_filename: str
    total_pages: int
    ingestion_status: str
    ingestion_error: str | None = None
    chunk_count: int = 0
    clause_count: int = 0
    created_at: datetime


class PolicyOut(BaseModel):
    id: UUID
    insurer_name: str
    policy_name: str
    policy_number: str | None = None
    created_at: datetime
    versions: list[PolicyVersionSummary] = []


class PolicyUploadResponse(BaseModel):
    policy_id: UUID
    version_id: UUID
    job_id: UUID
    ingestion_status: str


class ClausePreview(BaseModel):
    id: UUID
    section_path: str
    title: str
    content_type: str
    page_start: int
    page_end: int
    content_preview: str
    content: str = ""


class PolicyVersionDetail(PolicyVersionSummary):
    insurer_name: str
    policy_name: str
    extracted_profile: dict
    ocr_pages: int = 0
    table_clauses: int = 0
    sample_clauses: list[ClausePreview] = []


class HealthResponse(BaseModel):
    status: str
    database_ok: bool
    ollama_ok: bool
    ollama_models: list[str] = []
    missing_models: list[str] = []
