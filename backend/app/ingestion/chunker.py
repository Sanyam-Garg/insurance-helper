from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.ingestion.pdf_parser import BBox, ParsedBlock, ParsedDocument

_CLAUSE_CODE_RE = re.compile(
    r"^(?:(?:Section|Part|Schedule|Annexure|Article)\s+[A-Z0-9]+(?:\.[0-9]+)*|(?:\d+(?:\.\d+)+)|(?:[A-Z]\.\d+(?:\.\d+)*)|(?:\d+\.))\s*(.*)$",
    re.IGNORECASE,
)


@dataclass
class ClauseRecord:
    section_path: str
    clause_code: str | None
    title: str
    content: str
    content_type: str  # PROSE | TABLE | MIXED
    page_start: int
    page_end: int
    bboxes: list[dict] = field(default_factory=list)
    structured_data: dict | None = None


@dataclass
class ChunkRecord:
    chunk_index: int
    clause_index: int
    section_path: str
    chunk_text: str
    page_numbers: list[int]
    bboxes: list[dict]
    token_count: int


def _approx_tokens(text: str) -> int:
    # Conservative token estimate for English insurance prose (~1.3 tokens/word)
    return max(1, int(len(text.split()) * 1.3))


def _heading_level(blk: ParsedBlock) -> int:
    txt = blk.text.strip()
    if re.match(r"^(?:Section|Part|Schedule|Annexure)\s+[A-Z0-9]+", txt, re.IGNORECASE):
        return 1
    if re.match(r"^\d+\.\d+\.\d+", txt):
        return 3
    if re.match(r"^\d+\.\d+", txt):
        return 2
    if re.match(r"^\d+[\.\s]+[A-Z]", txt) and blk.font_size >= 11.0:
        return 1
    if re.match(r"^(?:[a-z]\.|[ivxlcdm]+\.|Note:|Conditions?:|Specific Conditions?:)", txt, re.IGNORECASE):
        return 3
    if blk.font_size >= 13.0:
        return 1
    if blk.font_size >= 11.0:
        return 2
    return 3


def _extract_clause_code(title: str) -> str | None:
    m = re.match(
        r"^((?:Section|Part|Schedule|Annexure)\s+[A-Z0-9]+(?:\.[0-9]+)*|\d+(?:\.\d+)*|[A-Z]\.\d+(?:\.\d+)*)\b",
        title.strip(),
        re.IGNORECASE,
    )
    return m.group(1) if m else None


def _merge_page_bboxes(blocks: list[ParsedBlock]) -> list[dict]:
    """Merge consecutive prose/heading bboxes on the same page into clean compact rects."""
    by_page: dict[int, list[BBox]] = {}
    for b in blocks:
        by_page.setdefault(b.page_number, []).append(b.bbox)
    merged: list[dict] = []
    for page_num in sorted(by_page):
        boxes = by_page[page_num]
        merged.append(
            {
                "page_number": page_num,
                "x0": round(min(bx.x0 for bx in boxes), 5),
                "y0": round(min(bx.y0 for bx in boxes), 5),
                "x1": round(max(bx.x1 for bx in boxes), 5),
                "y1": round(max(bx.y1 for bx in boxes), 5),
            }
        )
    return merged


def build_clauses_and_chunks(
    parsed_doc: ParsedDocument,
    max_chunk_tokens: int = 450,
) -> tuple[list[ClauseRecord], list[ChunkRecord]]:
    """Group parsed blocks by section hierarchy into clauses and table-safe chunks."""
    section_stack: dict[int, str] = {}
    clauses: list[ClauseRecord] = []

    current_blocks: list[ParsedBlock] = []
    current_title = "Document Preamble"
    current_path = "Document Preamble"
    current_code: str | None = None

    def flush_clause() -> None:
        nonlocal current_blocks
        if not current_blocks:
            return
        types = {b.block_type for b in current_blocks if b.block_type != "HEADING"}
        if not types:
            current_blocks = []
            return
        if types == {"TABLE"}:
            ctype = "TABLE"
        elif "TABLE" in types:
            ctype = "MIXED"
        else:
            ctype = "PROSE"

        content = "\n\n".join(b.text for b in current_blocks)
        tables_json = [
            {"headers": b.table_data.headers, "rows": b.table_data.rows}
            for b in current_blocks
            if b.table_data is not None
        ]
        clauses.append(
            ClauseRecord(
                section_path=current_path,
                clause_code=current_code,
                title=current_title,
                content=content,
                content_type=ctype,
                page_start=min(b.page_number for b in current_blocks),
                page_end=max(b.page_number for b in current_blocks),
                bboxes=_merge_page_bboxes(current_blocks),
                structured_data={"tables": tables_json} if tables_json else None,
            )
        )
        current_blocks = []

    for page in parsed_doc.pages:
        for blk in page.blocks:
            if blk.is_header_footer:
                continue
            if blk.block_type == "HEADING":
                flush_clause()
                lvl = _heading_level(blk)
                section_stack = {k: v for k, v in section_stack.items() if k < lvl}
                section_stack[lvl] = blk.text
                current_title = blk.text
                current_code = _extract_clause_code(blk.text)
                current_path = " > ".join(section_stack[k] for k in sorted(section_stack))
                current_blocks.append(blk)
            else:
                current_blocks.append(blk)
    flush_clause()

    # Now split clauses into table-preserving chunks
    chunks: list[ChunkRecord] = []
    for clause_idx, clause in enumerate(clauses):
        # Split into paragraphs/tables preserving Markdown tables intact where possible
        segments = _split_clause_segments(clause.content, max_chunk_tokens=max_chunk_tokens)
        for seg in segments:
            chunk_text = f"[{clause.section_path}]\n{seg}"
            page_nums = sorted({b["page_number"] for b in clause.bboxes})
            chunks.append(
                ChunkRecord(
                    chunk_index=len(chunks),
                    clause_index=clause_idx,
                    section_path=clause.section_path,
                    chunk_text=chunk_text,
                    page_numbers=page_nums,
                    bboxes=clause.bboxes,
                    token_count=_approx_tokens(chunk_text),
                )
            )
    return clauses, chunks


def _split_clause_segments(content: str, max_chunk_tokens: int) -> list[str]:
    paragraphs = [p.strip() for p in content.split("\n\n") if p.strip()]
    if not paragraphs:
        return []

    segments: list[str] = []
    buf: list[str] = []
    buf_tokens = 0

    for para in paragraphs:
        is_table = para.startswith("| ") and "\n| ---" in para
        para_tokens = _approx_tokens(para)

        if is_table and para_tokens > max_chunk_tokens:
            if buf:
                segments.append("\n\n".join(buf))
                buf, buf_tokens = [], 0
            segments.extend(_split_large_markdown_table(para, max_chunk_tokens))
            continue

        if buf and buf_tokens + para_tokens > max_chunk_tokens:
            segments.append("\n\n".join(buf))
            buf, buf_tokens = [], 0

        if para_tokens > max_chunk_tokens:
            # Split long prose paragraph by sentence boundaries
            sentences = re.split(r"(?<=[.!?])\s+", para)
            s_buf: list[str] = []
            s_tokens = 0
            for sent in sentences:
                st = _approx_tokens(sent)
                if s_buf and s_tokens + st > max_chunk_tokens:
                    segments.append(" ".join(s_buf))
                    s_buf, s_tokens = [], 0
                s_buf.append(sent)
                s_tokens += st
            if s_buf:
                segments.append(" ".join(s_buf))
        else:
            buf.append(para)
            buf_tokens += para_tokens

    if buf:
        segments.append("\n\n".join(buf))
    return segments


def _split_large_markdown_table(table_md: str, max_chunk_tokens: int) -> list[str]:
    """Split a large multi-row Markdown table while repeating its header on every chunk."""
    lines = [ln for ln in table_md.splitlines() if ln.strip()]
    if len(lines) <= 3:
        return [table_md]

    header_block = lines[:2]
    header_tokens = _approx_tokens("\n".join(header_block))
    body_rows = lines[2:]

    chunks: list[str] = []
    curr_rows: list[str] = []
    curr_tokens = header_tokens

    for row in body_rows:
        rt = _approx_tokens(row)
        if curr_rows and curr_tokens + rt > max_chunk_tokens:
            chunks.append("\n".join(header_block + curr_rows))
            curr_rows = []
            curr_tokens = header_tokens
        curr_rows.append(row)
        curr_tokens += rt

    if curr_rows:
        chunks.append("\n".join(header_block + curr_rows))
    return chunks
