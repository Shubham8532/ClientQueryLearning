"""Interactive local CLI for ingesting an ISP manual and drafting cited client responses."""

from datetime import date
from pathlib import Path

from src.generation.grounded_drafter import GroundedDrafter
from src.retrieval.chunker import chunk_manual_pages
from src.retrieval.document_loader import load_pdf_manual
from src.retrieval.hybrid_retriever import HybridRetriever
from src.storage.sqlite_store import SQLiteStore


def run_cli(pdf_path: str, version: str = "v1.0", db_path: str = "demo_data/client_query.db") -> None:
    """Ingests a PDF manual into SQLite and starts an interactive Q&A drafting loop."""
    store = SQLiteStore(db_path)

    if Path(pdf_path).exists():
        print(f"Loading manual: {pdf_path} ...")
        doc, pages = load_pdf_manual(pdf_path, doc_id=f"isp-{version}", version=version, effective_date=date.today())
        chunks = chunk_manual_pages(doc, pages)
        store.save_manual_and_chunks(doc, chunks)
        print(f"Indexed {len(chunks)} hierarchical chunks from {doc.total_pages} pages.\n")
    else:
        print(f"PDF not found at {pdf_path}. Using existing SQLite index at {db_path}.\n")

    retriever = HybridRetriever(store=store, embed_fn=None)  # BM25-first; plug Ollama embedder in V1.1
    drafter = GroundedDrafter(store=store, retriever=retriever)

    print("ClientQuery Assistant (Local-First) — type 'exit' to quit.")
    while True:
        question = input("\nClient Question > ").strip()
        if not question or question.lower() in {"exit", "quit"}:
            break

        response = drafter.draft_answer(question, manual_version=version)
        print(f"\nStatus: {response.status} | Review: {response.review_status}")
        print("-" * 60)
        print(response.draft_text)
        print("-" * 60)

        if response.citations:
            print("Evidence Citations:")
            for c in response.citations:
                print(f"  - [{c.section_heading}, Page {c.page_number}] {c.verbatim_quote[:120]}...")

        if response.status == "ANSWERED":
            approve = input("\nApprove & save to Q&A cache? (y/n) > ").strip().lower()
            if approve == "y":
                reviewer = input("Reviewer name > ").strip() or "Analyst"
                store.save_approved_qa(question, response.draft_text, version, reviewer)
                print("Saved to Approved Q&A cache.")


if __name__ == "__main__":
    manual_file = input("Enter path to ISP PDF manual (or press Enter to use existing DB): ").strip()
    run_cli(manual_file)