"""Reads data/queries.txt, drafts grounded answers, and builds/updates a 4-column Excel."""

import re
from pathlib import Path
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from src.app.config import (
    DB_PATH,
    EMBEDDING_MODEL,
    LLM_MODEL,
    MANUAL_VERSION,
)
from src.app.main import ingest_manual
from src.generation.grounded_drafter import GroundedDrafter
from src.retrieval.hybrid_retriever import HybridRetriever, call_ollama_embed
from src.storage.sqlite_store import SQLiteStore

HEADERS = ["#", "Follow Up Query", "Response", "Evidence Required"]


def _load_queries_from_txt(txt_path: Path) -> list[str]:
    """Reads queries from queries.txt, stripping numbering and stray quotes."""
    if not txt_path.exists():
        raise FileNotFoundError(f"Queries file not found: {txt_path}")

    queries: list[str] = []
    for line in txt_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        q = re.sub(r"^(?:\d+[\.\)]\s*|[-*•]\s*)", "", line).strip()
        q = q.strip('"').strip()
        if q:
            queries.append(q)
    return queries


def _init_or_load_workbook(excel_path: Path):
    """Loads existing Excel for incremental runs, or creates a styled 4-column workbook."""
    if excel_path.exists():
        wb = openpyxl.load_workbook(excel_path)
        return wb, wb.active

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Client Responses"

    header_fill = PatternFill(start_color="4B3F72", end_color="4B3F72", fill_type="solid")
    header_font = Font(name="Arial", size=10, bold=True, color="FFFFFF")

    for col_idx, title in enumerate(HEADERS, start=1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 50
    ws.column_dimensions["C"].width = 62
    ws.column_dimensions["D"].width = 40
    ws.row_dimensions[1].height = 24

    return wb, ws


def run_txt_to_excel(
    queries_txt: str | Path = "data/queries.txt",
    output_xlsx: str | Path = "data/client_responses.xlsx",
    use_embeddings: bool = True,
    top_k: int = 3,
) -> Path:
    """Runs local RAG over queries.txt and writes/appends to a 4-column Excel sheet."""
    txt_path = Path(queries_txt)
    excel_path = Path(output_xlsx)

    queries = _load_queries_from_txt(txt_path)
    if not queries:
        raise ValueError(f"No queries found in '{txt_path}'.")

    # 1. Ensure active ISP manual is ingested (skips in 0.1s if SHA-256 unchanged)
    ingest_manual(save_to_db=True)

    # 2. Load or create Excel & track already-answered queries
    wb, ws = _init_or_load_workbook(excel_path)
    existing_queries: set[str] = set()
    for row_idx in range(2, ws.max_row + 1):
        q_val = ws.cell(row=row_idx, column=2).value
        r_val = ws.cell(row=row_idx, column=3).value
        if q_val and r_val and str(r_val).strip():
            existing_queries.add(" ".join(str(q_val).lower().split()))

    # 3. Initialize RAG pipeline once
    store = SQLiteStore(DB_PATH)
    embed_fn = (lambda text: call_ollama_embed(text, model=EMBEDDING_MODEL)) if use_embeddings else None
    retriever = HybridRetriever(store=store, embed_fn=embed_fn, embed_model_name=EMBEDDING_MODEL)

    if use_embeddings:
        total, newly_added = retriever.build_semantic_index()
        print(f"[EMBED] Ready: {total} chunks ({newly_added} new, {total - newly_added} cached).")

    drafter = GroundedDrafter(store=store, retriever=retriever, model_name=LLM_MODEL)

    body_font = Font(name="Arial", size=10)
    wrap_align = Alignment(horizontal="left", vertical="top", wrap_text=True)

    processed = 0
    skipped = 0

    for q in queries:
        norm_q = " ".join(q.lower().split())
        if norm_q in existing_queries:
            skipped += 1
            continue

        next_row = ws.max_row + 1
        q_num = next_row - 1
        print(f"\n[Q{q_num}] {q[:90]}...")

        res = drafter.draft_answer(q, manual_version=MANUAL_VERSION, top_k=top_k)

        if res.status == "ABSTAINED":
            response_text = f"[MANUAL REVIEW REQUIRED] {res.draft_text}"
            evidence_text = "Insufficient evidence in active ISP manual."
        else:
            response_text = res.draft_text
            if res.citations:
                refs = "; ".join(
                    f"{c.section_heading} (p.{c.page_number})" for c in res.citations[:2]
                )
                evidence_text = f"ISP Manual {MANUAL_VERSION}: {refs}"
            else:
                evidence_text = f"Approved Q&A Cache ({MANUAL_VERSION})"

        row_values = [q_num, q, response_text, evidence_text]
        for col_idx, val in enumerate(row_values, start=1):
            cell = ws.cell(row=next_row, column=col_idx, value=val)
            cell.font = body_font
            cell.alignment = wrap_align

        wb.save(excel_path)
        existing_queries.add(norm_q)
        processed += 1
        print(f"[Q{q_num}] Status: {res.status} -> Saved.")

    print(f"\n[DONE] Processed: {processed} new | Skipped: {skipped} already answered.")
    print(f"[DONE] Output Excel: {excel_path}")
    return excel_path


if __name__ == "__main__":
    run_txt_to_excel(
        queries_txt="data/queries.txt",
        output_xlsx="data/client_responses.xlsx",
        use_embeddings=True,
        top_k=3,
    )
