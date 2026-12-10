from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PolicyChunk
from app.llm.provider import LLMProvider, get_llm_provider
from app.rag.clinical_terms import expand_layperson_query

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]{2,}")
_STOPWORDS = {
    "the", "is", "are", "was", "were", "what", "which", "who", "whom", "whose",
    "when", "where", "why", "how", "can", "could", "will", "would", "should",
    "does", "did", "for", "with", "from", "that", "this", "there", "their",
    "have", "has", "had", "into", "about", "policy", "cover", "covered",
    "coverage", "insurance", "my", "me", "am", "if", "in", "on", "to", "of", "and", "or", "a", "an",
}


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    clause_id: uuid.UUID | None
    section_path: str
    chunk_text: str
    page_numbers: list[int]
    bboxes: list[dict]
    vector_score: float
    keyword_score: float
    rrf_score: float


def _build_or_tsquery(query: str, extra_terms: list[str]) -> str:
    """Build a lenient OR tsquery from meaningful user keywords + clinical synonyms."""
    tokens = [t.lower() for t in _TOKEN_RE.findall(query) if t.lower() not in _STOPWORDS]
    for term in extra_terms:
        for t in _TOKEN_RE.findall(term):
            tl = t.lower()
            if tl not in _STOPWORDS and tl not in tokens:
                tokens.append(tl)
    if not tokens:
        tokens = [t.lower() for t in _TOKEN_RE.findall(query)]
    if not tokens:
        return ""
    return " | ".join(dict.fromkeys(tokens[:18]))


async def retrieve_hybrid_chunks(
    session: AsyncSession,
    version_id: uuid.UUID,
    query: str,
    llm_provider: LLMProvider | None = None,
    top_k: int = 6,
) -> tuple[list[RetrievedChunk], list[str], bool]:
    """Run pgvector + tsvector hybrid retrieval with RRF fusion and low-evidence detection."""
    expanded_query, added_synonyms = expand_layperson_query(query)
    provider = llm_provider or get_llm_provider()
    query_vec = (await provider.embed_texts([expanded_query]))[0]

    # 1. Vector top-20
    distance_expr = PolicyChunk.embedding.cosine_distance(query_vec)
    vec_stmt = (
        select(PolicyChunk, (1.0 - distance_expr).label("sim"))
        .where(PolicyChunk.version_id == version_id, PolicyChunk.embedding.is_not(None))
        .order_by(distance_expr)
        .limit(20)
    )
    vec_rows = (await session.execute(vec_stmt)).all()

    # 2. Keyword top-20 using OR-joined tsquery over clinical synonyms + user tokens
    ts_str = _build_or_tsquery(query, added_synonyms)
    kw_rows = []
    if ts_str:
        ts_query = func.to_tsquery("english", ts_str)
        kw_rank = func.ts_rank_cd(PolicyChunk.tsv, ts_query)
        kw_stmt = (
            select(PolicyChunk, kw_rank.label("rank"))
            .where(PolicyChunk.version_id == version_id, PolicyChunk.tsv.op("@@")(ts_query))
            .order_by(kw_rank.desc())
            .limit(20)
        )
        kw_rows = (await session.execute(kw_stmt)).all()

    # 3. Reciprocal Rank Fusion (k=60) + distinct query-token coverage boost
    #    Prevents generic terms like "period" from outranking exact hits like "hiv".
    query_terms = [
        t.lower() for t in _TOKEN_RE.findall(query) if t.lower() not in _STOPWORDS
    ]
    unique_query_terms = list(dict.fromkeys(query_terms))
    syn_terms = [t.lower() for s in added_synonyms for t in _TOKEN_RE.findall(s) if t.lower() not in _STOPWORDS]

    merged: dict[uuid.UUID, RetrievedChunk] = {}
    for rank_idx, (chunk, sim) in enumerate(vec_rows):
        sim_val = float(sim or 0.0)
        rc = merged.setdefault(
            chunk.id,
            RetrievedChunk(
                chunk_id=chunk.id,
                clause_id=chunk.clause_id,
                section_path=chunk.section_path,
                chunk_text=chunk.chunk_text,
                page_numbers=list(chunk.page_numbers or []),
                bboxes=list(chunk.bboxes or []),
                vector_score=sim_val,
                keyword_score=0.0,
                rrf_score=0.0,
            ),
        )
        rc.vector_score = max(rc.vector_score, sim_val)
        rc.rrf_score += 1.0 / (60.0 + rank_idx + 1)

    for rank_idx, (chunk, rank_val) in enumerate(kw_rows):
        kw_val = float(rank_val or 0.0)
        rc = merged.setdefault(
            chunk.id,
            RetrievedChunk(
                chunk_id=chunk.id,
                clause_id=chunk.clause_id,
                section_path=chunk.section_path,
                chunk_text=chunk.chunk_text,
                page_numbers=list(chunk.page_numbers or []),
                bboxes=list(chunk.bboxes or []),
                vector_score=0.0,
                keyword_score=kw_val,
                rrf_score=0.0,
            ),
        )
        rc.keyword_score = max(rc.keyword_score, kw_val)
        rc.rrf_score += 1.0 / (60.0 + rank_idx + 1)

    # Distinct query-token coverage boost
    for rc in merged.values():
        hay = (rc.section_path + " " + rc.chunk_text).lower()
        if unique_query_terms:
            matched_q = sum(1 for t in unique_query_terms if re.search(rf"\b{re.escape(t)}\b", hay))
            rc.rrf_score += 0.03 * (matched_q / len(unique_query_terms))
        if syn_terms:
            matched_s = sum(1 for t in dict.fromkeys(syn_terms) if re.search(rf"\b{re.escape(t)}\b", hay))
            if matched_s > 0:
                rc.rrf_score += 0.01

    ranked = sorted(merged.values(), key=lambda c: c.rrf_score, reverse=True)[:top_k]

    max_vec = max((c.vector_score for c in ranked), default=0.0)
    max_kw = max((c.keyword_score for c in ranked), default=0.0)
    low_evidence = len(ranked) == 0 or (max_vec < 0.35 and max_kw <= 0.0)

    return ranked, added_synonyms, low_evidence
