"""Unit tests for Phase 2: Hierarchical (Parent-Child) + Tier 2 Visual Chunker."""

from datetime import date

from src.core.models.manual_document import ManualDocument
from src.retrieval.chunker import chunk_manual_pages
from src.retrieval.document_loader import ExtractedLine, ExtractedPage


def _make_doc() -> ManualDocument:
    return ManualDocument(
        doc_id="isp-test",
        file_name="test_manual.pdf",
        version="v1.0",
        sha256_hash="a" * 64,
        effective_date=date(2026, 1, 1),
        total_pages=1,
    )


def test_visual_heading_detection_and_small_section() -> None:
    """Small sections stay standalone (no parent-child split) and pick up bold/large headings."""
    doc = _make_doc()
    page = ExtractedPage(
        page_number=1,
        text="",
        lines=[
            ExtractedLine("1 INTRODUCTION", font_size=13.0, is_bold=True),
            ExtractedLine("This manual defines information security rules for all staff.", font_size=10.0, is_bold=False),
        ],
    )

    chunks = chunk_manual_pages(doc, [page])

    assert len(chunks) == 1
    assert chunks[0].section_heading == "1 INTRODUCTION"
    assert chunks[0].parent_chunk_id is None
    assert chunks[0].page_number == 1


def test_hierarchical_parent_child_split_for_large_section() -> None:
    """Large sections (>700 chars) create 1 Parent chunk + multiple linked Child chunks."""
    doc = _make_doc()
    long_body = "All vendors must sign an NDA and complete a security review. " * 20
    page = ExtractedPage(
        page_number=2,
        text="",
        lines=[
            ExtractedLine("10 VENDOR MANAGEMENT", font_size=13.0, is_bold=True),
            ExtractedLine(long_body, font_size=10.0, is_bold=False),
        ],
    )

    chunks = chunk_manual_pages(doc, [page], child_max_chars=500)

    parents = [c for c in chunks if "-P" in c.chunk_id and c.parent_chunk_id is None]
    children = [c for c in chunks if c.parent_chunk_id is not None]

    assert len(parents) == 1
    assert len(children) >= 2
    assert all(c.parent_chunk_id == parents[0].chunk_id for c in children)
    assert all(c.section_heading == "10 VENDOR MANAGEMENT" for c in children)


def test_table_preserved_as_intact_markdown_chunk() -> None:
    """Tables are stored intact as Markdown chunks under the active heading."""
    doc = _make_doc()
    page = ExtractedPage(
        page_number=3,
        text="",
        lines=[ExtractedLine("11 ACCESS CONTROL", font_size=13.0, is_bold=True)],
        tables=[[["Role", "Access"], ["Intern", "Read-Only"], ["Admin", "Full"]]],
    )

    chunks = chunk_manual_pages(doc, [page])

    assert len(chunks) == 1
    assert "-t" in chunks[0].chunk_id
    assert chunks[0].section_heading == "11 ACCESS CONTROL (Table)"
    assert "Role | Access" in chunks[0].content
    assert "Intern | Read-Only" in chunks[0].content