"""Hierarchical (Parent-Child) + Contextual chunker for ISP manuals.

- Small section (<= 700 chars) -> Single standalone chunk (parent_chunk_id=None)
- Large section (> 700 chars)  -> 1 Parent chunk (full section) + N Child chunks (linked via parent_chunk_id)
- Tables                       -> Intact Markdown chunks (never split mid-row)
"""

from statistics import median
from typing import List

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument
from src.retrieval.document_loader import ExtractedLine, ExtractedPage

MAX_HEADING_CHARS = 85
MAX_HEADING_WORDS = 10
CHILD_CHUNK_CHARS = 700
CHILD_OVERLAP_CHARS = 120


def _estimate_body_font_size(pages: List[ExtractedPage]) -> float:
    """Finds the document's normal body font size using the median across all lines."""
    sizes = [line.font_size for p in pages for line in p.lines if len(line.text) > 20]
    return median(sizes) if sizes else 10.0


def _is_visual_heading(line: ExtractedLine, body_font_size: float) -> bool:
    """Tier 2: Detects headings by font size or bold style (works on any ISP manual)."""
    text = line.text.strip()
    if not text or len(text) > MAX_HEADING_CHARS or len(text.split()) > MAX_HEADING_WORDS:
        return False
    if text.endswith((",", "-", ";")) or not any(c.isalpha() for c in text):
        return False
    return (line.font_size >= body_font_size + 0.5) or (line.is_bold and not text.endswith("."))


def _format_table_as_markdown(table: List[List[str]]) -> str:
    """Converts a 2D table list into clean Markdown text."""
    if not table or not table[0]:
        return ""
    header = " | ".join(table[0])
    separator = " | ".join(["---"] * len(table[0]))
    rows = [" | ".join(row) for row in table[1:]]
    return "\n".join([header, separator, *rows])


def _split_recursive(
    text: str,
    max_chars: int = CHILD_CHUNK_CHARS,
    overlap_chars: int = CHILD_OVERLAP_CHARS,
) -> List[str]:
    """Tier 3: Recursively splits text at clean boundaries: paragraph -> line -> sentence -> word."""
    if len(text) <= max_chars:
        return [text]

    separators = ["\n\n", "\n", ". ", " "]
    parts: List[str] = []
    start = 0

    while start < len(text):
        end = start + max_chars
        if end < len(text):
            for sep in separators:
                pos = text.rfind(sep, start, end)
                if pos > start + (max_chars // 2):
                    end = pos + len(sep)
                    break
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(0, end - overlap_chars)

    return [p for p in parts if p]


def chunk_manual_pages(
    document: ManualDocument,
    pages: List[ExtractedPage],
    child_max_chars: int = CHILD_CHUNK_CHARS,
) -> List[DocumentChunk]:
    """Creates Hierarchical (Parent-Child) + Contextual DocumentChunks from PDF pages."""
    chunks: List[DocumentChunk] = []
    body_font_size = _estimate_body_font_size(pages)
    current_heading = "General / Front Matter"
    counter = 1

    for page in pages:
        page_lines = page.lines or [
            ExtractedLine(text=ln.strip(), font_size=body_font_size, is_bold=False)
            for ln in page.text.splitlines()
            if ln.strip()
        ]
        buffer: List[str] = []

        def flush_section(heading: str, page_num: int) -> None:
            nonlocal counter
            if not buffer:
                return
            full_text = "\n".join(buffer).strip()
            buffer.clear()

            child_parts = _split_recursive(full_text, max_chars=child_max_chars)

            if len(child_parts) == 1:
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{document.doc_id}-p{page_num}-c{counter}",
                        doc_id=document.doc_id,
                        manual_version=document.version,
                        page_number=page_num,
                        section_heading=heading,
                        content=child_parts[0],
                        parent_chunk_id=None,
                    )
                )
                counter += 1
                return

            parent_id = f"{document.doc_id}-p{page_num}-P{counter}"
            chunks.append(
                DocumentChunk(
                    chunk_id=parent_id,
                    doc_id=document.doc_id,
                    manual_version=document.version,
                    page_number=page_num,
                    section_heading=heading,
                    content=full_text,
                    parent_chunk_id=None,
                )
            )
            counter += 1

            for idx, part in enumerate(child_parts, start=1):
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{parent_id}-c{idx}",
                        doc_id=document.doc_id,
                        manual_version=document.version,
                        page_number=page_num,
                        section_heading=heading,
                        content=part,
                        parent_chunk_id=parent_id,
                    )
                )

        for line in page_lines:
            if _is_visual_heading(line, body_font_size):
                flush_section(current_heading, page.page_number)
                current_heading = line.text
            else:
                buffer.append(line.text)

        flush_section(current_heading, page.page_number)

        for table in page.tables:
            md_table = _format_table_as_markdown(table)
            if md_table:
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{document.doc_id}-p{page.page_number}-t{counter}",
                        doc_id=document.doc_id,
                        manual_version=document.version,
                        page_number=page.page_number,
                        section_heading=f"{current_heading} (Table)",
                        content=md_table,
                        parent_chunk_id=None,
                    )
                )
                counter += 1

    return chunks