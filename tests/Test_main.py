"""Clean end-to-end entry point for ClientQuery Assistant (Phases 1-4)."""

from src.app.config import (
    DATA_DIR,
    MANUAL_DOC_ID,
    MANUAL_EFFECTIVE_DATE,
    MANUAL_PDF_PATH,
    MANUAL_VERSION,
)
from src.generation.grounded_drafter import GroundedDrafter
from src.retrieval.chunker import chunk_manual_pages
from src.retrieval.document_loader import load_pdf_manual
from src.retrieval.hybrid_retriever import HybridRetriever, call_ollama_embed
from src.storage.sqlite_store import SQLiteStore

DB_PATH = DATA_DIR / "client_query.db"
LLM_MODEL = "qwen2.5:3b"          # Change to "qwen2.5:7b" if RAM allows
EMBED_MODEL = "nomic-embed-text"  # Change to "bge-m3" for max accuracy


def ingest_manual(save_to_db: bool = True):
    """Phase 2 + 3: Loads PDF, chunks hierarchically, and saves to SQLite."""
    doc, pages = load_pdf_manual(
        file_path=MANUAL_PDF_PATH,
        doc_id=MANUAL_DOC_ID,
        version=MANUAL_VERSION,
        effective_date=MANUAL_EFFECTIVE_DATE,
    )
    chunks = chunk_manual_pages(doc, pages)

    if save_to_db:
        store = SQLiteStore(DB_PATH)
        store.save_manual_and_chunks(doc, chunks)
        print(f"[INGEST] Saved {len(chunks)} chunks to {DB_PATH}")

    return doc, chunks


def ask_question(
    question: str,
    use_embeddings: bool = False,
    top_k: int = 3,
) -> None:
    """Runs Phase 3 + 4 with full trace: what went in, why, and what came out."""
    store = SQLiteStore(DB_PATH)
    embed_fn = (lambda text: call_ollama_embed(text, model=EMBED_MODEL)) if use_embeddings else None
    retriever = HybridRetriever(store=store, embed_fn=embed_fn)

    if use_embeddings:
        print(f"[EMBED] Building semantic index with '{EMBED_MODEL}' (CPU par thoda time lagega)...")
        count = retriever.build_semantic_index()
        print(f"[EMBED] Indexed {count} searchable chunks (Parents excluded).")

    # 1. Inspect Retrieval (Kya gaya aur kyu gaya)
    results = retriever.retrieve(question, top_k=top_k)
    print(f"\n================ 1. RETRIEVAL TRACE ({len(results)} hits) ================")
    print(f"Query: {question}")
    for i, r in enumerate(results, start=1):
        kind = "EXPANDED PARENT" if "-P" in r.chunk.chunk_id else "STANDALONE/TABLE"
        print(f"\n[{i}] {kind} | Chunk: {r.chunk.chunk_id} | Page: {r.chunk.page_number} | RRF: {r.rrf_score}")
        print(f"    Heading: {r.chunk.section_heading}")
        print(f"    Matched Child Snippet: {r.matched_snippet[:180].replace(chr(10), ' ')}...")
        print(f"    Full Context Sent to LLM: {len(r.chunk.content)} chars")

    # 2. Run Grounded Drafter (Ollama se kya aaya)
    drafter = GroundedDrafter(store=store, retriever=retriever, model_name=LLM_MODEL)
    response = drafter.draft_answer(question, manual_version=MANUAL_VERSION, top_k=top_k)

    print("\n================ 2. OLLAMA RESPONSE ================")
    print(f"Status: {response.status} | Review: {response.review_status}")
    print("\n--- Draft Text ---")
    print(response.draft_text)

    if response.citations:
        print("\n--- Citations ---")
        for c in response.citations:
            print(f" - Page {c.page_number} | {c.section_heading} ({c.chunk_id})")
    print("====================================================")


if __name__ == "__main__":
    # Pehli baar DB banane ke liye (baad mein comment kar sakte ho)
    if not DB_PATH.exists():
        ingest_manual(save_to_db=True)

    # Test 1: Fast BM25 + Ollama LLM (use_embeddings=True kar dena full Hybrid ke liye)
    ask_question("What is the password policy for systems and databases?", use_embeddings=False)
