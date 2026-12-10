from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pdfplumber
import pymupdf

from app.ingestion.text_norm import mask_digits, normalize_text

logger = logging.getLogger(__name__)

_OCR_ENGINE = None
_BARE_MARKER_RE = re.compile(r"^(?:[a-z]{1,2}|[ivxlcdm]{1,5}|\d{1,3})[.)]?$", re.IGNORECASE)


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


@dataclass
class BBox:
    page_number: int
    x0: float
    y0: float
    x1: float
    y1: float

    def to_dict(self) -> dict:
        return {
            "page_number": self.page_number,
            "x0": round(self.x0, 5),
            "y0": round(self.y0, 5),
            "x1": round(self.x1, 5),
            "y1": round(self.y1, 5),
        }

    def contains_point(self, cx: float, cy: float, pad: float = 0.005) -> bool:
        return (self.x0 - pad) <= cx <= (self.x1 + pad) and (self.y0 - pad) <= cy <= (self.y1 + pad)


@dataclass
class SpanRecord:
    span_index: int
    text: str
    char_start: int
    char_end: int
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class TableBlock:
    page_number: int
    bbox: BBox
    headers: list[str]
    rows: list[list[str]]
    markdown: str


@dataclass
class ParsedBlock:
    block_type: str  # HEADING | PROSE | TABLE
    text: str
    page_number: int
    bbox: BBox
    font_size: float = 10.0
    is_bold: bool = False
    is_header_footer: bool = False
    table_data: TableBlock | None = None


@dataclass
class ParsedPage:
    page_number: int
    width_pt: float
    height_pt: float
    raw_text: str
    normalized_text: str
    is_ocr: bool
    spans: list[SpanRecord] = field(default_factory=list)
    blocks: list[ParsedBlock] = field(default_factory=list)
    tables: list[TableBlock] = field(default_factory=list)


@dataclass
class ParsedDocument:
    total_pages: int
    pages: list[ParsedPage]


def _table_to_markdown(raw_rows: list[list[str | None]]) -> tuple[list[str], list[list[str]], str]:
    cleaned_rows: list[list[str]] = []
    for row in raw_rows:
        cleaned = [normalize_text(cell or "").replace("|", "\\|") for cell in row]
        if any(cleaned):
            cleaned_rows.append(cleaned)
    if not cleaned_rows:
        return [], [], ""

    max_cols = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in cleaned_rows]
    headers = padded[0]
    body = padded[1:] if len(padded) > 1 else []

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    for row in body:
        lines.append("| " + " | ".join(row) + " |")
    return headers, body, "\n".join(lines)


def _extract_tables_for_page(plumber_page, page_number: int, width_pt: float, height_pt: float) -> list[TableBlock]:
    tables: list[TableBlock] = []
    try:
        found = plumber_page.find_tables()
    except Exception as exc:  # pragma: no cover - defensive around malformed PDFs
        logger.warning("pdfplumber find_tables failed on page %d: %s", page_number, exc)
        return tables

    for tbl in found:
        raw_rows = tbl.extract() or []
        non_empty_rows = [r for r in raw_rows if r and any((c or "").strip() for c in r)]
        if not non_empty_rows:
            continue
        col_count = max(len(r) for r in non_empty_rows)
        # Skip 1-column bordered prose callout boxes (common in insurer wordings)
        if col_count < 2 or len(non_empty_rows) < 2:
            continue

        x0, top, x1, bottom = tbl.bbox
        headers, rows, markdown = _table_to_markdown(non_empty_rows)
        if not markdown:
            continue

        bbox = BBox(
            page_number=page_number,
            x0=_clamp01(x0 / width_pt),
            y0=_clamp01(top / height_pt),
            x1=_clamp01(x1 / width_pt),
            y1=_clamp01(bottom / height_pt),
        )
        tables.append(TableBlock(page_number=page_number, bbox=bbox, headers=headers, rows=rows, markdown=markdown))
    return tables


def _extract_ocr_words(page: pymupdf.Page, page_number: int) -> tuple[list[tuple[float, float, float, float, str]], list[ParsedBlock]]:
    """Run RapidOCR on a 250 DPI render of a scanned page and return normalized word boxes & prose blocks."""
    scale = 250.0 / 72.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    img_np = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)

    ocr = _get_ocr_engine()
    result = ocr(img_np)

    words: list[tuple[float, float, float, float, str]] = []
    blocks: list[ParsedBlock] = []
    if result is None or result.boxes is None or len(result.boxes) == 0 or not result.txts:
        return words, blocks

    items = []
    for poly, txt in zip(result.boxes, result.txts):
        clean_line = normalize_text(txt)
        if not clean_line:
            continue
        xs = [float(pt[0]) / pix.width for pt in poly]
        ys = [float(pt[1]) / pix.height for pt in poly]
        x0, y0, x1, y1 = _clamp01(min(xs)), _clamp01(min(ys)), _clamp01(max(xs)), _clamp01(max(ys))
        items.append((y0, x0, x1, y1, clean_line))

    items.sort(key=lambda it: (round(it[0], 2), it[1]))
    for y0, x0, x1, y1, line_text in items:
        blocks.append(
            ParsedBlock(
                block_type="PROSE",
                text=line_text,
                page_number=page_number,
                bbox=BBox(page_number=page_number, x0=x0, y0=y0, x1=x1, y1=y1),
            )
        )
        tokens = line_text.split(" ")
        total_chars = max(1, sum(len(t) for t in tokens))
        line_w = max(0.001, x1 - x0)
        cursor_x = x0
        for tok in tokens:
            frac = len(tok) / total_chars
            tok_x1 = _clamp01(cursor_x + line_w * frac)
            words.append((cursor_x, y0, tok_x1, y1, tok))
            cursor_x = tok_x1
    return words, blocks


def _sort_reading_order(blocks: list[ParsedBlock]) -> list[ParsedBlock]:
    """Order blocks cleanly across single-column, two-column, and mixed-width regions."""
    if len(blocks) <= 2:
        return sorted(blocks, key=lambda b: (b.bbox.y0, b.bbox.x0))

    # Partition into vertical bands separated by wide full-width blocks
    sorted_y = sorted(blocks, key=lambda b: (b.bbox.y0, b.bbox.x0))
    bands: list[list[ParsedBlock]] = []
    current_band: list[ParsedBlock] = []

    for blk in sorted_y:
        width = blk.bbox.x1 - blk.bbox.x0
        if width > 0.62:
            if current_band:
                bands.append(current_band)
                current_band = []
            bands.append([blk])
        else:
            current_band.append(blk)
    if current_band:
        bands.append(current_band)

    ordered: list[ParsedBlock] = []
    for band in bands:
        if len(band) == 1:
            ordered.extend(band)
            continue
        left = [b for b in band if b.bbox.x1 <= 0.53]
        right = [b for b in band if b.bbox.x0 >= 0.47 and b not in left]
        center = [b for b in band if b not in left and b not in right]
        if len(left) >= 2 and len(right) >= 2 and not center:
            ordered.extend(sorted(left, key=lambda b: b.bbox.y0))
            ordered.extend(sorted(right, key=lambda b: b.bbox.y0))
        else:
            ordered.extend(sorted(band, key=lambda b: (b.bbox.y0, b.bbox.x0)))
    return ordered


def _build_spans(norm_words: list[tuple[float, float, float, float, str]]) -> tuple[str, list[SpanRecord]]:
    """Build canonical normalized_text and exact char-offset SpanRecords atomically."""
    spans: list[SpanRecord] = []
    text_parts: list[str] = []
    cursor = 0
    for idx, (x0, y0, x1, y1, word_text) in enumerate(norm_words):
        clean_word = normalize_text(word_text)
        if not clean_word:
            continue
        if text_parts:
            text_parts.append(" ")
            cursor += 1
        char_start = cursor
        char_end = cursor + len(clean_word)
        text_parts.append(clean_word)
        cursor = char_end
        spans.append(
            SpanRecord(
                span_index=len(spans),
                text=clean_word,
                char_start=char_start,
                char_end=char_end,
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
            )
        )
    return "".join(text_parts), spans


def _detect_body_font_size(doc: pymupdf.Document) -> float:
    sizes: Counter[float] = Counter()
    for page in doc[: min(15, len(doc))]:
        page_dict = page.get_text("dict")
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "").strip()
                    if text:
                        sizes[round(float(span.get("size", 10.0)), 1)] += len(text)
    return sizes.most_common(1)[0][0] if sizes else 10.0


def parse_pdf(pdf_path: str | Path, enable_ocr: bool = True) -> ParsedDocument:
    """Parse a digital or scanned PDF into pages, exact word spans/bboxes, tables, and ordered blocks."""
    path = Path(pdf_path)
    doc = pymupdf.open(path)
    body_font_size = _detect_body_font_size(doc)

    parsed_pages: list[ParsedPage] = []

    with pdfplumber.open(path) as plumber_pdf:
        for page_idx, page in enumerate(doc):
            page_number = page_idx + 1
            width_pt = float(page.rect.width) or 1.0
            height_pt = float(page.rect.height) or 1.0

            raw_text = page.get_text("text") or ""
            raw_words = page.get_text("words", sort=True) or []
            is_ocr = False

            tables = _extract_tables_for_page(plumber_pdf.pages[page_idx], page_number, width_pt, height_pt)

            if enable_ocr and len(raw_text.strip()) < 40 and len(page.get_images()) > 0:
                is_ocr = True
                norm_words, blocks = _extract_ocr_words(page, page_number)
                raw_text = "\n".join(b.text for b in blocks)
            else:
                norm_words = [
                    (
                        _clamp01(w[0] / width_pt),
                        _clamp01(w[1] / height_pt),
                        _clamp01(w[2] / width_pt),
                        _clamp01(w[3] / height_pt),
                        str(w[4]),
                    )
                    for w in raw_words
                ]
                blocks = []
                page_dict = page.get_text("dict")
                for blk in page_dict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    bx0, by0, bx1, by1 = blk["bbox"]
                    nb = BBox(
                        page_number=page_number,
                        x0=_clamp01(bx0 / width_pt),
                        y0=_clamp01(by0 / height_pt),
                        x1=_clamp01(bx1 / width_pt),
                        y1=_clamp01(by1 / height_pt),
                    )
                    cx = (nb.x0 + nb.x1) / 2.0
                    cy = (nb.y0 + nb.y1) / 2.0
                    # Avoid duplicating text already captured cleanly in multi-column tables
                    if any(tbl.bbox.contains_point(cx, cy) for tbl in tables):
                        continue

                    line_texts: list[str] = []
                    font_sizes: list[float] = []
                    bold_chars = 0
                    total_chars = 0
                    for line in blk.get("lines", []):
                        span_strs = []
                        for sp in line.get("spans", []):
                            st = sp.get("text", "")
                            if st.strip():
                                span_strs.append(st)
                                font_sizes.append(float(sp.get("size", body_font_size)))
                                is_b = bool(sp.get("flags", 0) & 16) or ("bold" in sp.get("font", "").lower())
                                total_chars += len(st.strip())
                                if is_b:
                                    bold_chars += len(st.strip())
                        if span_strs:
                            line_texts.append("".join(span_strs))
                    block_text = normalize_text("\n".join(line_texts))
                    if not block_text:
                        continue

                    avg_font = sum(font_sizes) / len(font_sizes) if font_sizes else body_font_size
                    mostly_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.7
                    is_bare_marker = bool(_BARE_MARKER_RE.match(block_text))
                    is_heading = (
                        not is_bare_marker
                        and len(block_text) <= 140
                        and (avg_font >= body_font_size + 1.2 or (mostly_bold and len(block_text.split()) <= 16))
                    )
                    blocks.append(
                        ParsedBlock(
                            block_type="HEADING" if is_heading else "PROSE",
                            text=block_text,
                            page_number=page_number,
                            bbox=nb,
                            font_size=avg_font,
                            is_bold=mostly_bold,
                        )
                    )

            for tbl in tables:
                blocks.append(
                    ParsedBlock(
                        block_type="TABLE",
                        text=tbl.markdown,
                        page_number=page_number,
                        bbox=tbl.bbox,
                        table_data=tbl,
                    )
                )

            blocks = _sort_reading_order(blocks)
            normalized_text, spans = _build_spans(norm_words)

            parsed_pages.append(
                ParsedPage(
                    page_number=page_number,
                    width_pt=width_pt,
                    height_pt=height_pt,
                    raw_text=raw_text,
                    normalized_text=normalized_text,
                    is_ocr=is_ocr,
                    spans=spans,
                    blocks=blocks,
                    tables=tables,
                )
            )

    _mark_repeating_headers_footers(parsed_pages)
    return ParsedDocument(total_pages=len(parsed_pages), pages=parsed_pages)


def _mark_repeating_headers_footers(pages: list[ParsedPage]) -> None:
    """Tag recurring top/bottom band text appearing across >= 40% of pages."""
    if len(pages) < 3:
        return
    threshold = max(3, int(len(pages) * 0.4))
    counts: Counter[str] = Counter()

    for page in pages:
        seen_on_page: set[str] = set()
        for blk in page.blocks:
            if blk.block_type == "TABLE":
                continue
            if blk.bbox.y1 <= 0.14 or blk.bbox.y0 >= 0.86:
                sig = mask_digits(blk.text)
                if sig and len(sig) >= 4:
                    seen_on_page.add(sig)
        for sig in seen_on_page:
            counts[sig] += 1

    recurring = {sig for sig, cnt in counts.items() if cnt >= threshold}
    if not recurring:
        return

    for page in pages:
        for blk in page.blocks:
            if blk.block_type == "TABLE":
                continue
            if blk.bbox.y1 <= 0.14 or blk.bbox.y0 >= 0.86:
                stripped = blk.text.strip()
                if (stripped.isdigit() and len(stripped) <= 4) or mask_digits(blk.text) in recurring:
                    blk.is_header_footer = True
