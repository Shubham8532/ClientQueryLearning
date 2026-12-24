"""Phase 4: Local Ollama Grounded Drafter with Strict Abstention & Q&A Cache.

Pipeline:
  1. Check SQLite Approved Q&A cache -> instant identical answer if already approved.
  2. Run HybridRetriever (BM25 + Semantic + RRF + Parent Expansion).
  3. Abstain safely if no evidence is found.
  4. Send evidence-only prompt to local Ollama (e.g., qwen2.5:3b).
  5. Abstain if LLM returns INSUFFICIENT_EVIDENCE; otherwise return draft + citations.
"""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from src.retrieval.hybrid_retriever import HybridRetriever, RetrievalResult
from src.storage.sqlite_store import SQLiteStore

LlmFn = Callable[[str], str]

ABSTAIN_TOKEN = "INSUFFICIENT_EVIDENCE"
DEFAULT_OLLAMA_MODEL = "qwen2.5:3b"
DEFAULT_OLLAMA_URL = "http://localhost:11434/api/generate"


@dataclass
class DraftCitation:
    """Traceable evidence pointer back to the exact manual page and section."""

    chunk_id: str
    manual_version: str
    page_number: int
    section_heading: str
    verbatim_quote: str


@dataclass
class DraftResponse:
    """Final output sent to the human reviewer (never auto-emailed to clients)."""

    question: str
    status: str                  # "ANSWERED" | "ABSTAINED" | "CACHED_APPROVED"
    review_status: str           # "PENDING_REVIEW" | "APPROVED" | "NEEDS_MANUAL_CHECK"
    draft_text: str
    citations: List[DraftCitation] = field(default_factory=list)


def call_local_ollama(
    prompt: str,
    model: str = DEFAULT_OLLAMA_MODEL,
    base_url: str = DEFAULT_OLLAMA_URL,
    timeout_sec: int = 120,
) -> str:
    """Calls a locally running Ollama instance via HTTP (100% offline, zero external APIs)."""
    payload = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.1},  # Low temp = factual, consistent corporate tone
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        base_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return str(data.get("response", "")).strip()
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Local Ollama unreachable at {base_url}. Run 'ollama serve' and pull '{model}'."
        ) from exc


def _build_grounded_prompt(question: str, results: List[RetrievalResult]) -> str:
    """Constructs a strict corporate drafting prompt that forbids outside knowledge."""
    evidence_blocks = []
    for idx, res in enumerate(results, start=1):
        c = res.chunk
        evidence_blocks.append(
            f"[Evidence {idx} | Section: {c.section_heading} | Page: {c.page_number}]\n{c.content}"
        )

    evidence_text = "\n\n".join(evidence_blocks)
    return (
        "You are an internal IT/Compliance assistant drafting a professional client response.\n"
        "STRICT RULES:\n"
        "1. Answer ONLY using the provided Evidence blocks below. Do NOT invent or assume facts.\n"
        f"2. If the evidence does not clearly answer the question, reply with ONLY: {ABSTAIN_TOKEN}\n"
        "3. Write in a polite, concise corporate email tone (start with 'Dear Client,').\n"
        "4. Cite the exact Section and Page number from the evidence.\n\n"
        f"EVIDENCE:\n{evidence_text}\n\n"
        f"CLIENT QUESTION:\n{question}\n\n"
        "DRAFT RESPONSE:"
    )


class GroundedDrafter:
    """Orchestrates cache lookup, hybrid retrieval, grounded drafting, and safe abstention."""

    def __init__(
        self,
        store: SQLiteStore,
        retriever: HybridRetriever,
        llm_fn: Optional[LlmFn] = None,
        model_name: str = DEFAULT_OLLAMA_MODEL,
    ) -> None:
        self.store = store
        self.retriever = retriever
        self.model_name = model_name
        # Allow injecting a mock LLM for fast offline unit tests
        self.llm_fn = llm_fn or (lambda p: call_local_ollama(p, model=self.model_name))

    def draft_answer(
        self,
        question: str,
        manual_version: str,
        top_k: int = 3,
    ) -> DraftResponse:
        """Generates a grounded draft or safely abstains when evidence is insufficient."""
        # Step 1: Check Approved Q&A Cache first (guarantees identical answers for repeat queries)
        cached = self.store.get_cached_answer(question, manual_version=manual_version)
        if cached:
            return DraftResponse(
                question=question,
                status="CACHED_APPROVED",
                review_status="APPROVED",
                draft_text=cached,
                citations=[],
            )

        # Step 2: Retrieve top-K evidence via Hybrid Search + Parent Expansion
        results = self.retriever.retrieve(question, top_k=top_k)
        if not results:
            return DraftResponse(
                question=question,
                status="ABSTAINED",
                review_status="NEEDS_MANUAL_CHECK",
                draft_text="Insufficient evidence in the active ISP manual to answer this query safely.",
                citations=[],
            )

        # Step 3: Build citations from retrieved evidence
        citations = [
            DraftCitation(
                chunk_id=r.chunk.chunk_id,
                manual_version=r.chunk.manual_version,
                page_number=r.chunk.page_number,
                section_heading=r.chunk.section_heading,
                verbatim_quote=r.matched_snippet[:280],
            )
            for r in results
        ]

        # Step 4: Draft response using local LLM
        prompt = _build_grounded_prompt(question, results)
        raw_output = self.llm_fn(prompt).strip()

        # Step 5: Enforce strict abstention if LLM signals insufficient evidence
        if not raw_output or ABSTAIN_TOKEN in raw_output:
            return DraftResponse(
                question=question,
                status="ABSTAINED",
                review_status="NEEDS_MANUAL_CHECK",
                draft_text="The retrieved manual sections do not contain enough evidence to answer safely.",
                citations=citations,
            )

        return DraftResponse(
            question=question,
            status="ANSWERED",
            review_status="PENDING_REVIEW",
            draft_text=raw_output,
            citations=citations,
        )