import pytest

from src.app.config import (
    CHILD_CHUNK_CHARS,
    DATA_DIR,
    MANUAL_DOC_ID,
    MANUAL_EFFECTIVE_DATE,
    MANUAL_PDF_PATH,
    MANUAL_VERSION,
)
from src.retrieval.chunker import chunk_manual_pages
from src.retrieval.document_loader import load_pdf_manual


@pytest.mark.skipif(
    not MANUAL_PDF_PATH.exists(),
    reason="Real ISP PDF not available on this machine",
)
def test_real_isp_manual_end_to_end():
    """Detailed integration test + visual Markdown preview on the actual ISP manual."""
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

    # 2. Strict Assertions
    assert len(doc.sha256_hash) == 64
    assert doc.total_pages == len(pages) > 0
    assert len(chunks) > 0
    assert all(c.content.strip() for c in chunks), "Found an empty chunk!"

    parent_ids = {p.chunk_id for p in parents}
    assert all(c.parent_chunk_id in parent_ids for c in children), "Orphan child chunk found!"
    assert all(len(c.content) <= CHILD_CHUNK_CHARS for c in children), "Child chunk exceeded limit!"

    # 3. Terminal Report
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

    # 4. Export first 40 chunks to Markdown for visual inspection
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    preview_path = DATA_DIR / "chunk_preview.md"

    with preview_path.open("w", encoding="utf-8") as f:
        f.write(f"# Chunk Preview: {doc.file_name} ({doc.version})\n\n")
        for c in chunks[:40]:
            if "-P" in c.chunk_id and c.parent_chunk_id is None:
                kind = "PARENT"
            elif c.parent_chunk_id is not None:
                kind = f"CHILD -> {c.parent_chunk_id}"
            elif "-t" in c.chunk_id:
                kind = "TABLE"
            else:
                kind = "STANDALONE"

            f.write(f"## [{kind}] `{c.chunk_id}`\n")
            f.write(f"**Page:** {c.page_number} | **Heading:** `{c.section_heading}` | **Chars:** {len(c.content)}\n\n")
            f.write(f"{c.content}\n\n---\n\n")

    print(f"\nVisual preview saved to: {preview_path}")
    print("==========================================================")
