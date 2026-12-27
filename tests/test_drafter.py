"""Unit tests for Phase 4 & 5 GroundedDrafter (citations, abstention, and Q&A cache)."""

from datetime import date
from pathlib import Path

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument
from src.core.prompts.grounded_draft_prompt import ABSTAIN_TOKEN
from src.generation.grounded_drafter import GroundedDrafter
from src.retrieval.hybrid_retriever import HybridRetriever
from src.storage.sqlite_store import SQLiteStore


def _setup_pipeline(tmp_path: Path) -> tuple[SQLiteStore, HybridRetriever]:
    store = SQLiteStore(tmp_path / "drafter.db")
    doc = ManualDocument(
        doc_id="isp-v1.0",
        file_name="ABC_ISP_Manual_v1.0.pdf",
        version="v1.0",
        sha256_hash="c" * 64,
        effective_date=date(2026, 4, 1),
        total_pages=38,
        is_active=True,
    )
    chunk = DocumentChunk(
        chunk_id="isp-v1.0-p38-c1",
        doc_id="isp-v1.0",
        manual_version="v1.0",
        page_number=38,
        section_heading="11.4.1 Password Complexity Matrix",
        content="Privileged Account minimum length is 16 characters and lockout is 3 failed attempts.",
        parent_chunk_id=None,
    )
    store.save_manual_and_chunks(doc, [chunk])
    return store, HybridRetriever(store=store, embed_fn=None)


def test_drafter_returns_answered_with_citations(tmp_path: Path) -> None:
    store, retriever = _setup_pipeline(tmp_path)
    drafter = GroundedDrafter(
        store=store,
        retriever=retriever,
        llm_fn=lambda _: "Dear Client, Privileged accounts require 16 characters (Section 11.4.1, Page 38).",
    )
    res = drafter.draft_answer("What is the privileged password length?", manual_version="v1.0")
    assert res.status == "ANSWERED"
    assert res.review_status == "PENDING_REVIEW"
    assert len(res.citations) == 1
    assert res.citations[0].page_number == 38


def test_drafter_abstains_on_insufficient_evidence(tmp_path: Path) -> None:
    store, retriever = _setup_pipeline(tmp_path)
    drafter = GroundedDrafter(
        store=store,
        retriever=retriever,
        llm_fn=lambda _: ABSTAIN_TOKEN,
    )
    res = drafter.draft_answer("Who is the current CISO?", manual_version="v1.0")
    assert res.status == "ABSTAINED"
    assert res.review_status == "NEEDS_MANUAL_CHECK"


def test_drafter_hits_approved_qa_cache_without_calling_llm(tmp_path: Path) -> None:
    store, retriever = _setup_pipeline(tmp_path)
    store.save_approved_qa(
        question="What is the privileged password length?",
        approved_answer="Approved: 16 characters minimum.",
        manual_version="v1.0",
        approved_by="CISO",
    )

    llm_called = False

    def fail_if_called(_: str) -> str:
        nonlocal llm_called
        llm_called = True
        return "Should not run"

    drafter = GroundedDrafter(store=store, retriever=retriever, llm_fn=fail_if_called)
    res = drafter.draft_answer("  what is the privileged password length? ", manual_version="v1.0")

    assert res.status == "CACHED_APPROVED"
    assert res.review_status == "APPROVED"
    assert res.draft_text == "Approved: 16 characters minimum."
    assert llm_called is False