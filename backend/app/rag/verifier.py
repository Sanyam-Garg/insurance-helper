from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import PolicyPage, PolicySpan
from app.ingestion.text_norm import normalize_for_quote_match

_MD_SEP_RE = re.compile(r"\|[\s\-:]+\|")
_MD_PIPE_RE = re.compile(r"\|")
_ELLIPSIS_RE = re.compile(r"(?:^\.\.\.+|\.\.\.+$)")


@dataclass
class SpanCoords:
    char_start: int
    char_end: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class VerificationResult:
    verified: bool
    page_number: int
    source_quote: str
    matched_text: str | None
    match_score: float
    bboxes: list[dict]
    failure_reason: str | None = None


def clean_quote_for_matching(quote: str) -> str:
    """Strip Markdown table formatting and normalize ligatures/whitespace for PDF verification."""
    cleaned = _MD_SEP_RE.sub(" ", quote)
    cleaned = _MD_PIPE_RE.sub(" ", cleaned)
    cleaned = _ELLIPSIS_RE.sub("", cleaned).strip()
    return normalize_for_quote_match(cleaned)


def _merge_spans_by_line(spans: list[SpanCoords], page_number: int) -> list[dict]:
    """Merge word spans on the same visual line into crisp highlight rectangles."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (round(s.y0, 3), s.x0))
    lines: list[dict] = []

    curr = {
        "page_number": page_number,
        "x0": ordered[0].x0,
        "y0": ordered[0].y0,
        "x1": ordered[0].x1,
        "y1": ordered[0].y1,
    }
    for sp in ordered[1:]:
        same_line = abs(sp.y0 - curr["y0"]) <= 0.014 and abs(sp.y1 - curr["y1"]) <= 0.018
        close_horizontally = sp.x0 <= curr["x1"] + 0.08 and sp.x0 >= curr["x0"] - 0.02
        if same_line and close_horizontally:
            curr["x0"] = min(curr["x0"], sp.x0)
            curr["y0"] = min(curr["y0"], sp.y0)
            curr["x1"] = max(curr["x1"], sp.x1)
            curr["y1"] = max(curr["y1"], sp.y1)
        else:
            lines.append({k: round(v, 5) if isinstance(v, float) else v for k, v in curr.items()})
            curr = {
                "page_number": page_number,
                "x0": sp.x0,
                "y0": sp.y0,
                "x1": sp.x1,
                "y1": sp.y1,
            }
    lines.append({k: round(v, 5) if isinstance(v, float) else v for k, v in curr.items()})
    return lines


def verify_quote_against_page(
    source_quote: str,
    page_number: int,
    page_normalized_text: str,
    page_spans: list[SpanCoords],
    min_score: float = 90.0,
) -> VerificationResult:
    """Programmatically verify that source_quote exists on page_number and resolve exact bboxes."""
    cleaned_quote = clean_quote_for_matching(source_quote)
    if len(cleaned_quote) < 12 or len(cleaned_quote.split()) < 3:
        return VerificationResult(
            verified=False,
            page_number=page_number,
            source_quote=source_quote,
            matched_text=None,
            match_score=0.0,
            bboxes=[],
            failure_reason="Quote too short to verify unambiguously (need >= 3 words and >= 12 chars).",
        )

    norm_page = normalize_for_quote_match(page_normalized_text)
    if not norm_page:
        return VerificationResult(
            verified=False,
            page_number=page_number,
            source_quote=source_quote,
            matched_text=None,
            match_score=0.0,
            bboxes=[],
            failure_reason=f"Page {page_number} has no extracted text.",
        )

    # 1. Exact substring match (case-insensitive)
    q_low = cleaned_quote.lower()
    p_low = norm_page.lower()
    raw_low = page_normalized_text.lower()

    match_start = -1
    match_end = -1
    score = 0.0

    idx_raw = raw_low.find(q_low)
    if idx_raw != -1:
        match_start = idx_raw
        match_end = idx_raw + len(cleaned_quote)
        score = 100.0
    else:
        # 2. Fuzzy alignment on normalized page text, then map back to raw spans
        alignment = fuzz.partial_ratio_alignment(q_low, raw_low)
        if alignment is not None:
            score = max(score, float(alignment.score))
        if alignment is not None and alignment.score >= min_score:
            match_start = alignment.dest_start
            match_end = alignment.dest_end
        else:
            # Also try against hyphen-healed norm_page in case line break split a word
            alignment_healed = fuzz.partial_ratio_alignment(q_low, p_low)
            if alignment_healed is not None:
                score = max(score, float(alignment_healed.score))
            if alignment_healed is not None and alignment_healed.score >= min_score:
                ratio = len(raw_low) / max(1, len(p_low))
                match_start = int(alignment_healed.dest_start * ratio)
                match_end = int(alignment_healed.dest_end * ratio)

    if match_start < 0 or score < min_score:
        return VerificationResult(
            verified=False,
            page_number=page_number,
            source_quote=source_quote,
            matched_text=None,
            match_score=round(score, 2),
            bboxes=[],
            failure_reason=f"Quote could not be verified on page {page_number} (best score {score:.1f}% < {min_score}%).",
        )

    matched_spans = [
        sp for sp in page_spans if sp.char_end > match_start and sp.char_start < match_end
    ]
    bboxes = _merge_spans_by_line(matched_spans, page_number=page_number)
    matched_text = page_normalized_text[match_start:match_end].strip() or cleaned_quote

    return VerificationResult(
        verified=True,
        page_number=page_number,
        source_quote=source_quote,
        matched_text=matched_text,
        match_score=round(score, 2),
        bboxes=bboxes,
    )


async def verify_citations_in_db(
    session: AsyncSession,
    version_id: uuid.UUID,
    citations: list[tuple[int, str]],
) -> list[VerificationResult]:
    """Batch-verify (page_number, source_quote) pairs against stored pages & spans."""
    if not citations:
        return []

    pages_needed = sorted({p for p, _ in citations if p >= 1})
    pages_rows = (
        await session.execute(
            select(PolicyPage).where(PolicyPage.version_id == version_id, PolicyPage.page_number.in_(pages_needed))
        )
    ).scalars().all()
    page_map = {pg.page_number: pg for pg in pages_rows}

    spans_rows = (
        await session.execute(
            select(PolicySpan)
            .where(PolicySpan.version_id == version_id, PolicySpan.page_number.in_(pages_needed))
            .order_by(PolicySpan.page_number, PolicySpan.span_index)
        )
    ).scalars().all()
    spans_by_page: dict[int, list[SpanCoords]] = {}
    for sp in spans_rows:
        spans_by_page.setdefault(sp.page_number, []).append(
            SpanCoords(
                char_start=sp.char_start,
                char_end=sp.char_end,
                x0=sp.x0,
                y0=sp.y0,
                x1=sp.x1,
                y1=sp.y1,
            )
        )

    results: list[VerificationResult] = []
    for page_num, quote in citations:
        pg = page_map.get(page_num)
        if pg is None:
            results.append(
                VerificationResult(
                    verified=False,
                    page_number=page_num,
                    source_quote=quote,
                    matched_text=None,
                    match_score=0.0,
                    bboxes=[],
                    failure_reason=f"Page {page_num} does not exist in this policy document.",
                )
            )
            continue
        results.append(
            verify_quote_against_page(
                source_quote=quote,
                page_number=page_num,
                page_normalized_text=pg.normalized_text,
                page_spans=spans_by_page.get(page_num, []),
            )
        )
    return results
