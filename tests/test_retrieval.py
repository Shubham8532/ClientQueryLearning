"""Unit tests for Phase 3: SQLiteStore, BM25, Hybrid RRF, Parent Expansion, and Q&A Cache."""

from datetime import date
from pathlib import Path
from typing import List

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument
from src.retrieval.hybrid_retriever import HybridRetriever
from src.storage.sqlite_store import SQLiteStore


def _dummy_embed(text: str) -> List[float]:
    """Deterministic 3D toy embedder for fast offline testing."""
    t = text.lower()
    return [
        1.0 if any(w in t for w in ("vendor", "nda", "third-party")) else 0.0,
        1.0 if any(w in t for w in ("password", "mfa", "login")) else 0.0,
        1.0 if any(w in t for w in ("backup", "recovery", "bcp")) else 0.0,
    ]


def _seed_store(tmp_path: Path) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "test.db")
    doc = ManualDocument(
        doc_id="isp-v1",
        file_name="isp.pdf",
        version="v1.0",
        sha256_hash="b" * 64,
        effective_date=date(2026, 1, 1),
        total_pages=10,
    )
    chunks = [
        DocumentChunk(
            chunk_id="isp-v1-p4-P1",
            doc_id="isp-v1",
            manual_version="v1.0",
            page_number=4,
            section_heading="10 VENDOR MANAGEMENT",
            content="FULL PARENT: All third-party vendors must sign an NDA. Exception: public utilities.",
            parent_chunk_id=None,
        ),
        DocumentChunk(
            chunk_id="isp-v1-p4-P1-c1",
            doc_id="isp-v1",
            manual_version="v1.0",
            page_number=4,
            section_heading="10 VENDOR MANAGEMENT",
            content="All third-party vendors must sign an NDA.",
            parent_chunk_id="isp-v1-p4-P1",
        ),
        DocumentChunk(
            chunk_id="isp-v1-p7-c2",
            doc_id="isp-v1",
            manual_version="v1.0",
            page_number=7,
            section_heading="11 ACCESS CONTROL",
            content="Multi-factor authentication (MFA) is mandatory for remote login.",
            parent_chunk_id=None,
        ),
    ]
    store.save_manual_and_chunks(doc, chunks)
    return store


def test_hybrid_search_and_parent_expansion(tmp_path: Path) -> None:
    """Child match expands to full Parent chunk with exception context preserved."""
    store = _seed_store(tmp_path)
    retriever = HybridRetriever(store=store, embed_fn=_dummy_embed)

    results = retriever.retrieve("Do third-party vendors need NDA?", top_k=2)

    assert len(results) >= 1
    top = results[0]
    assert top.chunk.chunk_id == "isp-v1-p4-P1"
    assert "Exception: public utilities" in top.chunk.content
    assert top.chunk.page_number == 4


def test_approved_qa_cache_returns_identical_response(tmp_path: Path) -> None:
    """Repeated questions return the exact human-approved response from SQLite cache."""
    store = _seed_store(tmp_path)
    store.save_approved_qa(
        question="  Do vendors need   an NDA? ",
        approved_answer="Dear Client, yes, all vendors must sign an NDA (Section 10, Page 4).",
        manual_version="v1.0",
        approved_by="Harshit",
    )

    cached = store.get_cached_answer("do vendors need an nda?", manual_version="v1.0")
    assert cached == "Dear Client, yes, all vendors must sign an NDA (Section 10, Page 4)."
    assert store.get_cached_answer("do vendors need an nda?", manual_version="v2.0") is None