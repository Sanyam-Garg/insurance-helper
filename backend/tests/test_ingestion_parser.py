from pathlib import Path
import pytest

from app.ingestion.chunker import build_clauses_and_chunks
from app.ingestion.pdf_parser import parse_pdf
from app.ingestion.text_norm import normalize_for_quote_match, normalize_text
from tests.fixtures.generate_fixtures import create_synthetic_policy_pdf


@pytest.fixture(scope="module")
def synthetic_pdf(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("fixtures") / "synthetic_policy_2025.pdf"
    return create_synthetic_policy_pdf(path)


def test_text_normalization_handles_ligatures_and_hyphens():
    assert normalize_text("speci\ufb01ed   period \u201cgrace\u201d") == 'specified period "grace"'
    assert normalize_for_quote_match("re-\nimbursement") == "reimbursement"


def test_parse_synthetic_digital_and_tables(synthetic_pdf: Path):
    doc = parse_pdf(synthetic_pdf, enable_ocr=False)
    assert doc.total_pages == 5

    # Every word span must align with normalized_text
    for page in doc.pages[:4]:
        assert not page.is_ocr
        for sp in page.spans:
            assert page.normalized_text[sp.char_start : sp.char_end] == sp.text
            assert 0.0 <= sp.x0 <= sp.x1 <= 1.0
            assert 0.0 <= sp.y0 <= sp.y1 <= 1.0

    # Repeating headers/footers detected on pages 1..4
    hf_blocks = [b for p in doc.pages[:4] for b in p.blocks if b.is_header_footer]
    assert len(hf_blocks) >= 4

    # Table extracted cleanly on page 2
    p2_tables = doc.pages[1].tables
    assert len(p2_tables) == 1
    assert "Room Rent Limit" in p2_tables[0].markdown
    assert "Kidney Stones (Calculus)" in p2_tables[0].markdown

    # Ligature normalized on page 3
    assert "Specified Diseases" in doc.pages[2].normalized_text


def test_parse_synthetic_ocr_page(synthetic_pdf: Path):
    doc = parse_pdf(synthetic_pdf, enable_ocr=True)
    p5 = doc.pages[4]
    assert p5.is_ocr is True
    assert "moratorium" in p5.normalized_text.lower()
    assert len(p5.spans) > 0
    for sp in p5.spans:
        assert p5.normalized_text[sp.char_start : sp.char_end] == sp.text


def test_chunker_preserves_hierarchy_and_tables(synthetic_pdf: Path):
    doc = parse_pdf(synthetic_pdf, enable_ocr=False)
    clauses, chunks = build_clauses_and_chunks(doc, max_chunk_tokens=120)
    assert len(clauses) >= 4
    assert len(chunks) >= 4

    # Header/footer boilerplate should not leak into chunks
    assert all("APEXHLIP25001" not in ch.chunk_text for ch in chunks)

    # Split Markdown tables should repeat headers
    table_chunks = [ch for ch in chunks if "| Benefit Item |" in ch.chunk_text]
    assert len(table_chunks) >= 1
    for tc in table_chunks:
        assert "| --- |" in tc.chunk_text


def test_real_policies_parse_when_present():
    real_dir = Path(__file__).resolve().parents[2] / "real-policies"
    pdfs = sorted(real_dir.glob("*.pdf"))
    if not pdfs:
        pytest.skip("No real-policies PDFs present locally")
    for pdf in pdfs:
        doc = parse_pdf(pdf, enable_ocr=False)
        assert doc.total_pages > 0
        clauses, chunks = build_clauses_and_chunks(doc)
        assert len(clauses) > 5
        assert len(chunks) > 10

    # Real policy ligature normalization check on aditya-birla.pdf page 3
    if any(p.name == "aditya-birla.pdf" for p in pdfs):
        ab = parse_pdf(real_dir / "aditya-birla.pdf", enable_ocr=False)
        assert "specified period" in ab.pages[2].normalized_text.lower()
