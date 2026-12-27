"""Unit tests for Phase 3 SQLiteStore and HybridRetriever."""

from datetime import date
from pathlib import Path

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument
from src.retrieval.hybrid_retriever import HybridRetriever
from src.storage.sqlite_store import SQLiteStore


def _seed_store(tmp_path: Path) -> SQLiteStore:
    store = SQLiteStore(tmp_path / "test.db")
    doc = ManualDocument(
        doc_id="isp-v1.0",
        file_name="ABC_ISP_Manual_v1.0.pdf",
        version="v1.0",
        sha256_hash="b" * 64,
        effective_date=date(2026, 4, 1),
        total_pages=29,
        is_active=True,
    )
    chunks = [
        DocumentChunk(
            chunk_id="isp-v1.0-p29-P1",
            doc_id="isp-v1.0",
            manual_version="v1.0",
            page_number=29,
            section_heading="7.6 Monitoring",
            content="FULL PARENT: Firewall logs 1 year. Database audit logs 3 years.",
            parent_chunk_id=None,
        ),
        DocumentChunk(
            chunk_id="isp-v1.0-p29-P1-c1",
            doc_id="isp-v1.0",
            manual_version="v1.0",
            page_number=29,
            section_heading="7.6 Monitoring",
            content="Firewall logs are retained for 1 year total.",
            parent_chunk_id="isp-v1.0-p29-P1",
        ),
        DocumentChunk(
            chunk_id="isp-v1.0-p29-P1-c2",
            doc_id="isp-v1.0",
            manual_version="v1.0",
            page_number=29,
            section_heading="7.6 Monitoring",
            content="Database audit logs are retained for 3 years total.",
            parent_chunk_id="isp-v1.0-p29-P1",
        ),
    ]
    store.save_manual_and_chunks(doc, chunks)
    return store


def test_parents_excluded_from_searchable_chunks(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    searchable_ids = [c.chunk_id for c in store.get_searchable_chunks()]
    assert "isp-v1.0-p29-P1" not in searchable_ids
    assert set(searchable_ids) == {"isp-v1.0-p29-P1-c1", "isp-v1.0-p29-P1-c2"}


def test_bm25_handles_special_characters_safely(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    hits = store.search_bm25("Firewall logs: (1 year)?", top_k=3)
    assert len(hits) >= 1


def test_persistent_embedding_cache_and_parent_expansion(tmp_path: Path) -> None:
    store = _seed_store(tmp_path)
    embed_calls = 0

    def fake_embed(text: str) -> list[float]:
        nonlocal embed_calls
        embed_calls += 1
        return [1.0, 0.0] if "Firewall" in text else [0.0, 1.0]

    retriever = HybridRetriever(store=store, embed_fn=fake_embed, embed_model_name="bge-m3")

    # Run 1: embeds both child chunks
    total_1, new_1 = retriever.build_semantic_index()
    assert (total_1, new_1) == (2, 2)
    assert embed_calls == 2

    # Run 2: loads from SQLite cache with zero new embed calls
    retriever_2 = HybridRetriever(store=store, embed_fn=fake_embed, embed_model_name="bge-m3")
    total_2, new_2 = retriever_2.build_semantic_index()
    assert (total_2, new_2) == (2, 0)
    assert embed_calls == 2

    # Both children map to same parent -> deduplicated to 1 expanded parent
    results = retriever_2.retrieve("Firewall and Database logs", top_k=3)
    assert len(results) == 1
    assert results[0].chunk.chunk_id == "isp-v1.0-p29-P1"
    assert "FULL PARENT" in results[0].chunk.content