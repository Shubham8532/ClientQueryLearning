"""Unit tests for Phase 2 hierarchical chunker and table formatting."""

from datetime import date

from src.core.models.manual_document import ManualDocument
from src.retrieval.chunker import _format_table_as_markdown, chunk_manual_pages
from src.retrieval.document_loader import ExtractedLine, ExtractedPage


def _sample_doc() -> ManualDocument:
    return ManualDocument(
        doc_id="isp-v1.0",
        file_name="ABC_ISP_Manual_v1.0.pdf",
        version="v1.0",
        sha256_hash="a" * 64,
        effective_date=date(2026, 4, 1),
        total_pages=1,
        is_active=True,
    )


def test_table_markdown_formatting() -> None:
    table = [
        ["Log Type", "Total Retention"],
        ["Firewall logs", "1 year"],
        ["Database audit logs", "3 years"],
    ]
    md = _format_table_as_markdown(table)
    assert "| Log Type | Total Retention |" in md
    assert "| --- | --- |" in md
    assert "| Database audit logs | 3 years |" in md


def test_parent_child_and_table_chunking() -> None:
    long_body = ("Logs shall be protected from alteration and retained in India. " * 25).strip()
    page = ExtractedPage(
        page_number=29,
        text=long_body,
        lines=[
            ExtractedLine(text="7.6 Monitoring", font_size=13.0, is_bold=True),
            ExtractedLine(text=long_body, font_size=10.0, is_bold=False),
        ],
        tables=[[["Log Type", "Retention"], ["Firewall", "1 year"]]],
    )

    chunks = chunk_manual_pages(_sample_doc(), [page], child_max_chars=300)

    parents = [c for c in chunks if "-P" in c.chunk_id and "-c" not in c.chunk_id]
    children = [c for c in chunks if c.parent_chunk_id is not None]
    tables = [c for c in chunks if "-t" in c.chunk_id]

    assert len(parents) == 1
    assert len(children) >= 2
    assert all(c.parent_chunk_id == parents[0].chunk_id for c in children)
    assert len(tables) == 1
    assert "| Firewall | 1 year |" in tables[0].content