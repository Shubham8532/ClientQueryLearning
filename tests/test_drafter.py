"""Unit tests for Phase 4: GroundedDrafter, Strict Abstention, Citations, and Cache."""

from datetime import date
from pathlib import Path

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument
from src.generation.grounded_drafter import ABSTAIN_TOKEN, GroundedDrafter
from src.retrieval.hybrid_retriever import HybridRetriever
from src.storage.sqlite_store import SQLiteStore


def _seed_store(tmp_path: Path) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "drafter_test.db")
    doc = ManualDocument(
        doc_id="isp-v1",
        file_name="isp.pdf",
        version="v1.0",
        sha256_hash="c" * 64,
        effective_date=date(2026, 1, 1),
        total_pages=5,
    )
    chunks = [
        DocumentChunk(
            chunk_id="isp-v1-p4-c1",
            doc_id="isp-v1",
            manual_version="v1.0",
            page_number=4,
            section_heading="10 VENDOR MANAGEMENT",
            content="All third-party vendors must sign a Non-Disclosure Agreement (NDA) prior to onboarding.",
            parent_chunk_id=None,
        )
    ]
    store.save_manual_and_chunks(doc, chunks)
    return store


def test_grounded_draft_returns_answer_and_citations(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    retriever = HybridRetriever(store=store)
    drafter = GroundedDrafter(
        store=store,
        retriever=retriever,
        llm_fn=lambda _: "Dear Client, all vendors must sign an NDA (Section 10 VENDOR MANAGEMENT, Page 4).",
    )

    res = drafter.draft_answer("Do vendors need an NDA?", manual_version="v1.0")

    assert res.status == "ANSWERED"
    assert res.review_status == "PENDING_REVIEW"
    assert len(res.citations) == 1
    assert res.citations[0].page_number == 4


def test_abstain_when_no_evidence_retrieved(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    retriever = HybridRetriever(store=store)
    drafter = GroundedDrafter(store=store, retriever=retriever, llm_fn=lambda _: "Should not be called")

    res = drafter.draft_answer("What is the office cafeteria menu?", manual_version="v1.0")

    assert res.status == "ABSTAINED"
    assert res.review_status == "NEEDS_MANUAL_CHECK"
    assert res.citations == []


def test_abstain_when_llm_flags_insufficient_evidence(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    retriever = HybridRetriever(store=store)
    drafter = GroundedDrafter(store=store, retriever=retriever, llm_fn=lambda _: ABSTAIN_TOKEN)

    res = drafter.draft_answer("What is the NDA penalty amount in INR?", manual_version="v1.0")

    assert res.status == "ABSTAINED"
    assert res.review_status == "NEEDS_MANUAL_CHECK"


def test_cache_hit_bypasses_llm_and_returns_approved_answer(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    store.save_approved_qa(
        question="Do vendors need an NDA?",
        approved_answer="Dear Client, yes — NDA is mandatory (Approved).",
        manual_version="v1.0",
        approved_by="Harshit",
    )
    retriever = HybridRetriever(store=store)

    def _fail_if_called(_: str) -> str:
        raise AssertionError("LLM should not be called on a cache hit!")

    drafter = GroundedDrafter(store=store, retriever=retriever, llm_fn=_fail_if_called)
    res = drafter.draft_answer("  do vendors need an NDA? ", manual_version="v1.0")

    assert res.status == "CACHED_APPROVED"
    assert res.review_status == "APPROVED"
    assert "Approved" in res.draft_text