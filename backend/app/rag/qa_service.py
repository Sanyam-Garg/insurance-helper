from __future__ import annotations

import logging
import re
import uuid
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import LLMProvider, get_llm_provider
from app.rag.retriever import RetrievedChunk, retrieve_hybrid_chunks
from app.rag.verifier import verify_citations_in_db

logger = logging.getLogger(__name__)


# --- LLM Output Schema (Constrained via Ollama JSON Schema) ---

class RawCitation(BaseModel):
    page_number: int
    source_quote: str


class JargonTerm(BaseModel):
    term: str
    category: Literal["MEDICAL", "INSURANCE"]
    plain_english_meaning: str


class RawClaim(BaseModel):
    claim_text: str
    plain_english_explanation: str
    jargon_terms: list[JargonTerm] = Field(default_factory=list)
    citations: list[RawCitation] = Field(default_factory=list)


class RawPolicyAnswer(BaseModel):
    # Put claims FIRST so small local models extract evidence & verbatim quotes
    # before committing to final status or direct_answer.
    claims: list[RawClaim] = Field(default_factory=list)
    direct_answer: str
    status: Literal["ANSWERED", "NOT_MENTIONED_IN_POLICY", "AMBIGUOUS"]
    not_found_reason: str | None = None


# --- Verified API Output Schema ---

class VerifiedCitation(BaseModel):
    page_number: int
    source_quote: str
    matched_text: str
    match_score: float
    verified: bool
    bboxes: list[dict] = Field(default_factory=list)
    failure_reason: str | None = None


class VerifiedClaimOut(BaseModel):
    claim_text: str
    plain_english_explanation: str
    jargon_terms: list[JargonTerm] = Field(default_factory=list)
    citations: list[VerifiedCitation] = Field(default_factory=list)


class SearchedSectionRef(BaseModel):
    section_path: str
    page_number: int
    bboxes: list[dict] = Field(default_factory=list)


class VerifiedPolicyAnswer(BaseModel):
    status: Literal["ANSWERED", "NOT_MENTIONED_IN_POLICY", "AMBIGUOUS"]
    direct_answer: str
    claims: list[VerifiedClaimOut] = Field(default_factory=list)
    not_found_reason: str | None = None
    expanded_terms: list[str] = Field(default_factory=list)
    searched_sections: list[str] = Field(default_factory=list)
    searched_section_refs: list[SearchedSectionRef] = Field(default_factory=list)
    dropped_unverified_claims: int = 0


_SYSTEM_PROMPT = """You are a careful, plain-English health insurance explainer helping someone with ZERO medical or insurance background.

HOW TO ANSWER:
1. Scan EVERY line and EVERY table row in POLICY EXCERPTS carefully before concluding anything is missing! Users ask in everyday words (e.g., "MRI scan", "kidney stones", "cataract", "HIV", "heart stents").
   - Check Markdown table rows carefully (for example, `Waiting Period and specific Sublimits for HIV AIDS Cover | For HIV/AIDS cover: a. Initial waiting period of 30 days...`).
   - Match everyday words to policy terms ("MRI scan" -> "diagnostics and evaluation" / "Investigation & Evaluation"; "kidney stones" -> "Calculi in urinary system").
   If ANY excerpt covers, caps, puts a waiting period on, OR excludes the user's topic, extract it into `claims` and set `status = "ANSWERED"`. If the question has multiple parts (such as coverage AND waiting period or sub-limits), include a separate claim with its own citation for each part found.
2. SPECIFIC SURGERIES OR DEVICES NOT NAMED INDIVIDUALLY:
   ONLY when you have confirmed that the user's specific surgery/device (like "heart stents" or "appendix removal") does NOT appear anywhere in ANY excerpt AND is not explicitly excluded, check whether general **Inpatient Care** (hospitalization, surgeon fees, operation theatre, surgical appliances, ICU/ICCU) or **Day Care Treatments** applies:
   - Set `status = "AMBIGUOUS"`.
   - Start `direct_answer` honestly saying the policy does not list that specific procedure by name, and explain the general hospitalization/surgery rules that apply.
   - Cite the verbatim Inpatient Care / Surgeon / Surgical Appliances / Day Care / Waiting Period excerpts.
   NEVER claim a term is not mentioned if that term (like HIV, AIDS, Cataract, Disability) actually appears in ANY excerpt!
3. ONLY set `status = "NOT_MENTIONED_IN_POLICY"` and `claims = []` when the question is completely outside the policy or unrelated to medical hospitalization covered in the excerpts (for example, pet veterinary bills or cosmetic teeth whitening). State clearly in `direct_answer` that the uploaded policy does not mention the topic.
4. For EVERY claim in `claims`, include at least 1 citation with:
   - `page_number`: an integer page number from that excerpt's `Pages: [...]` header.
   - `source_quote`: an EXACT, VERBATIM substring (at least 5 words) copied character-for-character from that excerpt. Never paraphrase, abbreviate with "...", or alter numbers inside `source_quote`.
5. PLAIN-LANGUAGE REQUIREMENT:
   - Keep responses concise (at most 3 claims and at most 3 jargon_terms per claim).
   - Write `direct_answer` and `plain_english_explanation` in warm, simple 6th-grade English.
   - Whenever ANY medical term (e.g., Cataract, Calculi, ICCU, HIV/AIDS, Surgical Appliances, Investigation & Evaluation, Day Care, PED) or insurance term (e.g., Sub-limit, Waiting Period, Proportionate Deduction, Co-payment, Indemnify) appears, add an entry to `jargon_terms` explaining it clearly."""


def _build_searched_section_refs(chunks: list[RetrievedChunk]) -> list[SearchedSectionRef]:
    refs: list[SearchedSectionRef] = []
    seen: set[tuple[str, int]] = set()
    for ch in chunks:
        page_num = ch.page_numbers[0] if ch.page_numbers else 1
        key = (ch.section_path, page_num)
        if key in seen:
            continue
        seen.add(key)
        page_boxes = [b for b in ch.bboxes if b.get("page_number") == page_num]
        refs.append(SearchedSectionRef(section_path=ch.section_path, page_number=page_num, bboxes=page_boxes))
    return refs


def _format_context(chunks: list[RetrievedChunk]) -> str:
    parts = []
    for i, ch in enumerate(chunks, start=1):
        pages_str = ", ".join(str(p) for p in ch.page_numbers)
        parts.append(f"--- EXCERPT {i} | Pages: [{pages_str}] | Section: {ch.section_path} ---\n{ch.chunk_text}")
    return "\n\n".join(parts)


async def _verify_raw_answer(
    session: AsyncSession,
    version_id: uuid.UUID,
    raw: RawPolicyAnswer,
    allowed_pages: list[int],
) -> tuple[list[VerifiedClaimOut], list[str], int]:
    """Verify every citation; checks nearby retrieved pages if an excerpt spans pages."""
    verified_claims: list[VerifiedClaimOut] = []
    failed_quotes: list[str] = []
    dropped_count = 0

    for cl in raw.claims:
        if not cl.citations:
            dropped_count += 1
            failed_quotes.append(f"Missing citation for claim: {cl.claim_text}")
            continue

        pairs = [(c.page_number, c.source_quote) for c in cl.citations]
        results = await verify_citations_in_db(session, version_id, pairs)

        # Fallback: if a quote came from a multi-page chunk and the model picked the wrong page of that chunk,
        # verify against the other retrieved chunk pages before failing.
        resolved_citations: list[VerifiedCitation] = []
        for cit, res in zip(cl.citations, results):
            if not res.verified and allowed_pages:
                alt_pages = [p for p in allowed_pages if p != cit.page_number]
                if alt_pages:
                    alt_results = await verify_citations_in_db(
                        session, version_id, [(p, cit.source_quote) for p in alt_pages]
                    )
                    best_alt = next((r for r in alt_results if r.verified), None)
                    if best_alt is not None:
                        res = best_alt

            if res.verified:
                resolved_citations.append(
                    VerifiedCitation(
                        page_number=res.page_number,
                        source_quote=res.source_quote,
                        matched_text=res.matched_text or res.source_quote,
                        match_score=res.match_score,
                        verified=True,
                        bboxes=res.bboxes,
                    )
                )
            else:
                failed_quotes.append(f'p.{cit.page_number}: "{cit.source_quote}" ({res.failure_reason})')

        if resolved_citations:
            verified_claims.append(
                VerifiedClaimOut(
                    claim_text=cl.claim_text,
                    plain_english_explanation=cl.plain_english_explanation,
                    jargon_terms=cl.jargon_terms,
                    citations=resolved_citations,
                )
            )
        else:
            dropped_count += 1

    return verified_claims, failed_quotes, dropped_count


_GENERIC_QUERY_TERMS = {
    "what", "about", "wait", "waiting", "period", "periods", "policy", "cover", "covered",
    "coverage", "does", "have", "separate", "special", "mention", "specific", "surgery",
    "treatment", "claim", "claims", "limit", "limits", "expense", "expenses", "there", "with",
}


def _find_missed_explicit_terms(question: str, raw: RawPolicyAnswer, chunks: list[RetrievedChunk]) -> list[tuple[str, int]]:
    """Detect if the model claimed a topic isn't named even though a specific query keyword appears in chunks."""
    denied = raw.status == "NOT_MENTIONED_IN_POLICY" or bool(
        re.search(r"does not (?:mention|list|specify)|not mention(?:ed)? .* by name", raw.direct_answer, re.I)
    )
    if not denied:
        return []
    tokens = [
        t.lower()
        for t in re.findall(r"[a-zA-Z0-9]{3,}", question)
        if t.lower() not in _GENERIC_QUERY_TERMS
    ]
    hits: list[tuple[str, int]] = []
    for tok in dict.fromkeys(tokens):
        for idx, ch in enumerate(chunks, start=1):
            if re.search(rf"\b{re.escape(tok)}\b", ch.chunk_text, re.I):
                hits.append((tok, idx))
                break
    return hits


async def answer_policy_question(
    session: AsyncSession,
    version_id: uuid.UUID,
    question: str,
    llm_provider: LLMProvider | None = None,
    previous_question: str | None = None,
) -> VerifiedPolicyAnswer:
    """Run hybrid retrieval, structured LLM generation, and fail-closed quote verification."""
    provider = llm_provider or get_llm_provider()
    retrieval_query = question
    if previous_question and len(question.split()) <= 7 and any(w in question.lower().split() for w in ("it", "its", "this", "that", "they", "them")):
        retrieval_query = f"{previous_question} {question}"

    chunks, expanded_terms, low_evidence = await retrieve_hybrid_chunks(
        session=session,
        version_id=version_id,
        query=retrieval_query,
        llm_provider=provider,
        top_k=6,
    )
    searched_sections = list(dict.fromkeys(ch.section_path for ch in chunks))
    searched_section_refs = _build_searched_section_refs(chunks)

    if not chunks or low_evidence:
        return VerifiedPolicyAnswer(
            status="NOT_MENTIONED_IN_POLICY",
            direct_answer="Your uploaded policy document does not appear to mention this topic.",
            claims=[],
            not_found_reason="No sufficiently matching clauses were found in the uploaded policy text.",
            expanded_terms=expanded_terms,
            searched_sections=searched_sections,
            searched_section_refs=searched_section_refs,
        )

    context_str = _format_context(chunks)
    allowed_pages = sorted({p for ch in chunks for p in ch.page_numbers})
    history_note = f"PREVIOUS USER QUESTION IN THREAD: {previous_question}\n" if previous_question else ""
    user_prompt = (
        f"{history_note}"
        f"USER QUESTION: {question}\n\n"
        f"POLICY EXCERPTS:\n{context_str}\n\n"
        "Remember: Only state facts explicitly present in POLICY EXCERPTS, copy verbatim source_quote strings, "
        "and translate all medical and insurance jargon into plain everyday English."
    )

    raw = await provider.generate_json(_SYSTEM_PROMPT, user_prompt, RawPolicyAnswer)

    # Reverse zero-trust consistency check: catch false negatives when query terms appear verbatim in excerpts
    missed_hits = _find_missed_explicit_terms(question, raw, chunks)
    if missed_hits:
        hint_lines = [f"- Term '{tok}' appears verbatim in EXCERPT {idx}" for tok, idx in missed_hits]
        correction_prompt = (
            f"{user_prompt}\n\n"
            "CORRECTION REQUIRED:\n"
            "You claimed the policy does not mention the topic, yet these query terms appear verbatim in the excerpts:\n"
            + "\n".join(hint_lines)
            + "\nRe-read those exact excerpts (including Markdown table rows) and answer using their verbatim source_quote strings with status='ANSWERED'."
        )
        raw = await provider.generate_json(_SYSTEM_PROMPT, correction_prompt, RawPolicyAnswer)
    if raw.status == "NOT_MENTIONED_IN_POLICY":
        return VerifiedPolicyAnswer(
            status="NOT_MENTIONED_IN_POLICY",
            direct_answer=raw.direct_answer or "Your uploaded policy does not mention this.",
            claims=[],
            not_found_reason=raw.not_found_reason or "Not found in the retrieved policy excerpts.",
            expanded_terms=expanded_terms,
            searched_sections=searched_sections,
            searched_section_refs=searched_section_refs,
        )

    verified_claims, failed_quotes, dropped_count = await _verify_raw_answer(
        session, version_id, raw, allowed_pages
    )

    # One automated fail-closed retry ONLY when zero claims passed verbatim verification
    if not verified_claims and raw.claims:
        retry_prompt = (
            f"{user_prompt}\n\n"
            "VERIFICATION ERROR FROM PREVIOUS ATTEMPT:\n"
            "The following quotes were NOT found verbatim in the PDF:\n- "
            + "\n- ".join(failed_quotes[:5])
            + "\nFix them by copying exact character-for-character substrings from POLICY EXCERPTS, "
            'or set status="NOT_MENTIONED_IN_POLICY" if the policy does not say it.'
        )
        raw_retry = await provider.generate_json(_SYSTEM_PROMPT, retry_prompt, RawPolicyAnswer)
        if raw_retry.status == "NOT_MENTIONED_IN_POLICY":
            return VerifiedPolicyAnswer(
                status="NOT_MENTIONED_IN_POLICY",
                direct_answer=raw_retry.direct_answer or "Your uploaded policy does not state this.",
                claims=[],
                not_found_reason=raw_retry.not_found_reason,
                expanded_terms=expanded_terms,
                searched_sections=searched_sections,
                searched_section_refs=searched_section_refs,
            )
        verified_claims, _, dropped_count = await _verify_raw_answer(
            session, version_id, raw_retry, allowed_pages
        )
        raw = raw_retry

    # Fail-closed final gate: never show unverified factual claims
    if not verified_claims:
        return VerifiedPolicyAnswer(
            status="NOT_MENTIONED_IN_POLICY",
            direct_answer=(
                "I could not verify an exact quote in your uploaded policy PDF to support an answer for this question."
            ),
            claims=[],
            not_found_reason=(
                "Zero-Trust Check: The candidate statements did not match verbatim wording in the PDF."
            ),
            expanded_terms=expanded_terms,
            searched_sections=searched_sections,
            searched_section_refs=searched_section_refs,
            dropped_unverified_claims=dropped_count,
        )

    return VerifiedPolicyAnswer(
        status=raw.status,
        direct_answer=raw.direct_answer,
        claims=verified_claims,
        not_found_reason=raw.not_found_reason,
        expanded_terms=expanded_terms,
        searched_sections=searched_sections,
        searched_section_refs=searched_section_refs,
        dropped_unverified_claims=dropped_count,
    )
