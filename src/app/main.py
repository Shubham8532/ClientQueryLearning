"""Clean end-to-end entry point for ClientQuery Assistant (Phases 1-5)."""

import time

from src.app.config import (
    DB_PATH,
    EMBEDDING_MODEL,
    LLM_MODEL,
    MANUAL_DOC_ID,
    MANUAL_EFFECTIVE_DATE,
    MANUAL_PDF_PATH,
    MANUAL_VERSION,
)
from src.generation.grounded_drafter import GroundedDrafter
from src.retrieval.chunker import chunk_manual_pages
from src.retrieval.document_loader import compute_sha256, load_pdf_manual
from src.retrieval.hybrid_retriever import HybridRetriever, call_ollama_embed
from src.storage.sqlite_store import SQLiteStore


def ingest_manual(save_to_db: bool = True, force: bool = False):
    """Phase 2 + 3: Loads PDF, chunks hierarchically, and saves to SQLite only if PDF changed."""
    store = SQLiteStore(DB_PATH)
    current_hash = compute_sha256(MANUAL_PDF_PATH)

    if save_to_db and not force and store.get_document_hash(MANUAL_DOC_ID) == current_hash:
        print(f"[INGEST] PDF unchanged (SHA-256: {current_hash[:12]}...). Skipping ingest.")
        return None, []

    t0 = time.perf_counter()
    doc, pages = load_pdf_manual(
        file_path=MANUAL_PDF_PATH,
        doc_id=MANUAL_DOC_ID,
        version=MANUAL_VERSION,
        effective_date=MANUAL_EFFECTIVE_DATE,
    )
    chunks = chunk_manual_pages(doc, pages)

    if save_to_db:
        store.save_manual_and_chunks(doc, chunks)
        ms = int((time.perf_counter() - t0) * 1000)
        print(f"[INGEST] Saved {len(chunks)} chunks from {doc.total_pages} pages to {DB_PATH} ({ms} ms)")

    return doc, chunks


def ask_question(
    question: str,
    use_embeddings: bool = True,
    top_k: int = 3,
) -> None:
    """Runs Phase 3-5 with full trace: retrieval hits, LLM draft, citations, and Q&A approval."""
    t0 = time.perf_counter()
    store = SQLiteStore(DB_PATH)
    embed_fn = (lambda text: call_ollama_embed(text, model=EMBEDDING_MODEL)) if use_embeddings else None
    retriever = HybridRetriever(store=store, embed_fn=embed_fn, embed_model_name=EMBEDDING_MODEL)

    if use_embeddings:
        print(f"[EMBED] Loading/building semantic index with '{EMBEDDING_MODEL}'...")
        total, newly_added = retriever.build_semantic_index()
        print(
            f"[EMBED] Ready: {total} searchable chunks "
            f"({newly_added} newly embedded, {total - newly_added} from SQLite cache)."
        )

    # 1. Inspect Retrieval
    results = retriever.retrieve(question, top_k=top_k)
    print(f"\n========== 1. RETRIEVAL TRACE ({len(results)} hits) ==========")
    print(f"Query: {question}")
    for i, r in enumerate(results, start=1):
        kind = "EXPANDED PARENT" if ("-P" in r.chunk.chunk_id and "-c" not in r.chunk.chunk_id) else "STANDALONE/TABLE"
        print(f"\n[{i}] {kind} | Chunk: {r.chunk.chunk_id} | Page: {r.chunk.page_number} | RRF: {r.rrf_score}")
        print(f"    Heading: {r.chunk.section_heading}")
        print(f"    Matched Child Snippet: {r.matched_snippet[:180].replace(chr(10), ' ')}...")
        print(f"    Full Context Sent to LLM: {len(r.chunk.content)} chars")

    # 2. Run Grounded Drafter
    drafter = GroundedDrafter(store=store, retriever=retriever, model_name=LLM_MODEL)
    response = drafter.draft_answer(question, manual_version=MANUAL_VERSION, top_k=top_k)
    ms = int((time.perf_counter() - t0) * 1000)

    print(f"\n========== 2. OLLAMA RESPONSE ({LLM_MODEL} | {ms} ms) ==========")
    print(f"Status: {response.status} | Review: {response.review_status}")
    print("\n--- Draft Text ---")
    print(response.draft_text)

    if response.citations:
        print("\n--- Citations ---")
        for c in response.citations:
            print(f" - Page {c.page_number} | {c.section_heading} ({c.chunk_id})")
    print("========================================")

    # 3. Phase 5: Human Review & Approved Q&A Cache
    if response.status == "ANSWERED":
        approve = input("\nApprove & save to Q&A cache? (y/n) > ").strip().lower()
        if approve == "y":
            reviewer = input("Reviewer name > ").strip() or "Analyst"
            store.save_approved_qa(question, response.draft_text, MANUAL_VERSION, reviewer)
            print("[CACHE] Saved to Approved Q&A cache.")


if __name__ == "__main__":
    ingest_manual(save_to_db=True)

    ask_question(
        "Please elaborate on the log access controls and how long logs are retained",
        use_embeddings=True,
        top_k=3,
    )