from __future__ import annotations

import argparse
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw

from app.ingestion.chunker import build_clauses_and_chunks
from app.ingestion.pdf_parser import parse_pdf

_COLORS = {
    "PROSE": (37, 99, 235),       # blue
    "HEADING": (22, 163, 74),     # green
    "TABLE": (234, 88, 12),       # orange
    "HEADER_FOOTER": (156, 163, 175),  # gray
}


def inspect_pdf_visual(pdf_path: str | Path, out_dir: str | Path, pages_filter: list[int] | None = None) -> list[Path]:
    path = Path(pdf_path)
    out = Path(out_dir) / path.stem
    out.mkdir(parents=True, exist_ok=True)

    parsed = parse_pdf(path, enable_ocr=True)
    clauses, chunks = build_clauses_and_chunks(parsed)

    print(f"File: {path.name} | Pages: {parsed.total_pages} | Clauses: {len(clauses)} | Chunks: {len(chunks)}")
    table_pages = [pg.page_number for pg in parsed.pages if pg.tables]
    ocr_pages = [pg.page_number for pg in parsed.pages if pg.is_ocr]
    print(f"Table pages: {table_pages} | OCR pages: {ocr_pages}")

    if pages_filter is None:
        selected = sorted(set([1, 2] + table_pages[:4] + ocr_pages[:2]))
        selected = [p for p in selected if 1 <= p <= parsed.total_pages]
    else:
        selected = [p for p in pages_filter if 1 <= p <= parsed.total_pages]

    doc = pymupdf.open(path)
    rendered_paths: list[Path] = []
    for pno in selected:
        page = doc[pno - 1]
        parsed_page = parsed.pages[pno - 1]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        draw = ImageDraw.Draw(img)

        for blk in parsed_page.blocks:
            color = _COLORS["HEADER_FOOTER"] if blk.is_header_footer else _COLORS.get(blk.block_type, (37, 99, 235))
            x0 = int(blk.bbox.x0 * pix.width)
            y0 = int(blk.bbox.y0 * pix.height)
            x1 = int(blk.bbox.x1 * pix.width)
            y1 = int(blk.bbox.y1 * pix.height)
            draw.rectangle([x0, y0, x1, y1], outline=color, width=3)

        out_file = out / f"page_{pno:03d}.png"
        img.save(out_file)
        rendered_paths.append(out_file)
        print(f"  Saved {out_file}")

    return rendered_paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect PDF layout, tables, and bounding boxes visually.")
    parser.add_argument("pdf", help="Path to PDF file")
    parser.add_argument("--pages", help="Comma-separated 1-indexed page numbers", default="")
    parser.add_argument("--out", help="Output directory", default="../debug_output")
    args = parser.parse_args()
    pages_filter = [int(p.strip()) for p in args.pages.split(",") if p.strip()] if args.pages else None
    inspect_pdf_visual(args.pdf, args.out, pages_filter)


if __name__ == "__main__":
    main()
