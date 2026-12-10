from pathlib import Path
import uuid
import pytest

from app.ingestion.pdf_parser import parse_pdf
from app.rag.clinical_terms import expand_layperson_query
from app.rag.qa_service import (
    RawCitation,
    RawClaim,
    RawPolicyAnswer,
    _find_missed_explicit_terms,
    answer_policy_question,
)
from app.rag.retriever import RetrievedChunk
from app.rag.verifier import SpanCoords, VerificationResult, verify_quote_against_page
from tests.fixtures.generate_fixtures import create_synthetic_policy_pdf


@pytest.fixture(scope="module")
def parsed_synthetic(tmp_path_factory: pytest.TempPathFactory):
    path = tmp_path_factory.mktemp("rag_fixtures") / "synthetic_policy_2025.pdf"
    create_synthetic_policy_pdf(path)
    return parse_pdf(path, enable_ocr=False)


def _to_span_coords(page) -> list[SpanCoords]:
    return [
        SpanCoords(
            char_start=sp.char_start,
            char_end=sp.char_end,
            x0=sp.x0,
            y0=sp.y0,
            x1=sp.x1,
            y1=sp.y1,
        )
        for sp in page.spans
    ]


def test_layperson_clinical_query_expansion():
    expanded, added = expand_layperson_query("Am I covered for kidney stones?")
    assert "calculus" in added
    assert "renal" in added
    assert "calculus" in expanded

    expanded_mri, added_mri = expand_layperson_query("Can I get admitted just for an MRI?")
    assert "investigation" in added_mri
    assert "diagnostic" in added_mri

    plain, added_plain = expand_layperson_query("What is the grace period?")
    assert added_plain == []
    assert plain == "What is the grace period?"


def test_verifier_accepts_verbatim_prose_and_resolves_bboxes(parsed_synthetic):
    p3 = parsed_synthetic.pages[2]
    res = verify_quote_against_page(
        source_quote="Initial Waiting Period: 30 days from policy inception except accidental injuries.",
        page_number=3,
        page_normalized_text=p3.normalized_text,
        page_spans=_to_span_coords(p3),
    )
    assert res.verified is True
    assert res.match_score == 100.0
    assert len(res.bboxes) >= 1
    for bx in res.bboxes:
        assert bx["page_number"] == 3
        assert 0.0 <= bx["x0"] < bx["x1"] <= 1.0
        assert 0.0 <= bx["y0"] < bx["y1"] <= 1.0


def test_verifier_accepts_markdown_table_quote_against_pdf_spans(parsed_synthetic):
    p2 = parsed_synthetic.pages[1]
    res = verify_quote_against_page(
        source_quote="| Kidney Stones (Calculus) | Covered up to Sum Insured | 24 months specific illness wait |",
        page_number=2,
        page_normalized_text=p2.normalized_text,
        page_spans=_to_span_coords(p2),
    )
    assert res.verified is True
    assert res.match_score >= 90.0
    assert len(res.bboxes) >= 1


def test_verifier_rejects_fabricated_or_wrong_page_or_short_quotes(parsed_synthetic):
    p3 = parsed_synthetic.pages[2]
    spans = _to_span_coords(p3)

    # Fabricated quote not in PDF
    fab = verify_quote_against_page(
        source_quote="Policy covers cosmetic dental whitening up to Rs. 50,000 per year.",
        page_number=3,
        page_normalized_text=p3.normalized_text,
        page_spans=spans,
    )
    assert fab.verified is False
    assert fab.bboxes == []

    # Real quote from page 4 checked on page 3 (wrong page!)
    wrong_page = verify_quote_against_page(
        source_quote="Admission primarily for evaluation or MRI/CT scans without treatment is excluded.",
        page_number=3,
        page_normalized_text=p3.normalized_text,
        page_spans=spans,
    )
    assert wrong_page.verified is False

    # Too-short generic quote
    short_q = verify_quote_against_page(
        source_quote="Waiting Period",
        page_number=3,
        page_normalized_text=p3.normalized_text,
        page_spans=spans,
    )
    assert short_q.verified is False


async def test_qa_service_fail_closed_drops_hallucinated_quotes(monkeypatch):
    fake_chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        clause_id=None,
        section_path="Section 3. Waiting Periods",
        chunk_text="3.1 Initial Waiting Period: 30 days from policy inception except accidental injuries.",
        page_numbers=[3],
        bboxes=[],
        vector_score=0.85,
        keyword_score=0.5,
        rrf_score=0.03,
    )

    async def fake_retrieve(**_kwargs):
        return [fake_chunk], [], False

    async def fake_verify(_session, _vid, citations):
        out = []
        for p, q in citations:
            if "30 days from policy inception" in q:
                out.append(
                    VerificationResult(
                        verified=True,
                        page_number=p,
                        source_quote=q,
                        matched_text=q,
                        match_score=100.0,
                        bboxes=[{"page_number": p, "x0": 0.1, "y0": 0.2, "x1": 0.8, "y1": 0.23}],
                    )
                )
            else:
                out.append(
                    VerificationResult(
                        verified=False,
                        page_number=p,
                        source_quote=q,
                        matched_text=None,
                        match_score=20.0,
                        bboxes=[],
                        failure_reason="Not found",
                    )
                )
        return out

    monkeypatch.setattr("app.rag.qa_service.retrieve_hybrid_chunks", fake_retrieve)
    monkeypatch.setattr("app.rag.qa_service.verify_citations_in_db", fake_verify)

    class HallucinatingLLM:
        async def embed_texts(self, texts):
            return [[0.0] * 768 for _ in texts]

        async def generate_json(self, _sys, _usr, _schema):
            return RawPolicyAnswer(
                status="ANSWERED",
                direct_answer="Hallucinated dental cover",
                claims=[
                    RawClaim(
                        claim_text="Dental implants are covered.",
                        plain_english_explanation="Teeth implants are paid for.",
                        citations=[RawCitation(page_number=3, source_quote="Dental implants are fully covered.")],
                    )
                ],
            )

    res = await answer_policy_question(None, uuid.uuid4(), "Are dental implants covered?", llm_provider=HallucinatingLLM())
    assert res.status == "NOT_MENTIONED_IN_POLICY"
    assert res.claims == []
    assert res.dropped_unverified_claims == 1
    assert len(res.searched_section_refs) == 1
    assert res.searched_section_refs[0].page_number == 3


def test_reverse_zero_trust_detects_missed_explicit_term():
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        clause_id=None,
        section_path="11. Table of Benefits",
        chunk_text="| Waiting Period for HIV AIDS Cover | Initial waiting period of 30 days |",
        page_numbers=[24],
        bboxes=[],
        vector_score=0.7,
        keyword_score=1.0,
        rrf_score=0.05,
    )
    raw = RawPolicyAnswer(
        status="AMBIGUOUS",
        direct_answer="The policy does not mention HIV by name.",
        claims=[],
    )
    hits = _find_missed_explicit_terms("wait so hiv has separate waiting period?", raw, [chunk])
    assert hits == [("hiv", 1)]
