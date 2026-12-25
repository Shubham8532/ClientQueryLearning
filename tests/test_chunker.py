import pytest

from src.app.config import (
    MANUAL_DOC_ID,
    MANUAL_EFFECTIVE_DATE,
    MANUAL_PDF_PATH,
    MANUAL_VERSION,
)
from src.retrieval.chunker import CHILD_CHUNK_CHARS, chunk_manual_pages
from src.retrieval.document_loader import load_pdf_manual


@pytest.mark.skipif(
    not MANUAL_PDF_PATH.exists(),
    reason="Real ISP PDF not available on this machine",
)
def test_real_isp_manual_end_to_end():
    """Detailed integration test on the actual 176-page ISP manual."""
    doc, pages = load_pdf_manual(
        file_path=MANUAL_PDF_PATH,
        doc_id=MANUAL_DOC_ID,
        version=MANUAL_VERSION,
        effective_date=MANUAL_EFFECTIVE_DATE,
    )
    chunks = chunk_manual_pages(doc, pages)

    # 1. Categorize chunks
    parents = [c for c in chunks if "-P" in c.chunk_id and c.parent_chunk_id is None]
    children = [c for c in chunks if c.parent_chunk_id is not None]
    standalone = [c for c in chunks if "-c" in c.chunk_id and c.parent_chunk_id is None]
    tables = [c for c in chunks if "-t" in c.chunk_id]
    headings = sorted(set(c.section_heading for c in chunks if "-t" not in c.chunk_id))

    # 2. Strict Assertions (Data Integrity)
    assert len(doc.sha256_hash) == 64
    assert doc.total_pages == len(pages) > 0
    assert len(chunks) > 0
    assert all(c.content.strip() for c in chunks), "Found an empty chunk!"

    # Every child must point to a real parent chunk
    parent_ids = {p.chunk_id for p in parents}
    assert all(c.parent_chunk_id in parent_ids for c in children), "Orphan child chunk found!"

    # Every child chunk must respect max size limit
    assert all(len(c.content) <= CHILD_CHUNK_CHARS for c in children), "Child chunk exceeded limit!"

    # 3. Detailed Report (visible with pytest -s)
    print("\n================ REAL PDF DETAILED REPORT ================")
    print(f"File:       {doc.file_name} ({doc.version})")
    print(f"SHA-256:    {doc.sha256_hash[:16]}... | Total Pages: {doc.total_pages}")
    print(f"Total:      {len(chunks)} chunks")
    print(f"  Parents:    {len(parents)}")
    print(f"  Children:   {len(children)}")
    print(f"  Standalone: {len(standalone)}")
    print(f"  Tables:     {len(tables)}")
    print(f"Headings:   {len(headings)} unique")

    print("\n--- First 15 Detected Headings ---")
    for h in headings[:15]:
        print(" -", h)

    if children:
        sample_c = children[0]
        print(f"\n--- Sample Child Chunk ({sample_c.chunk_id} -> Parent: {sample_c.parent_chunk_id}) ---")
        print(f"Page {sample_c.page_number} | Heading: {sample_c.section_heading}")
        print(sample_c.content[:250], "...")

    if tables:
        sample_t = tables[0]
        print(f"\n--- Sample Table Chunk ({sample_t.chunk_id}) ---")
        print(f"Page {sample_t.page_number} | Heading: {sample_t.section_heading}")
        print(sample_t.content[:250], "...")
    print("==========================================================")
