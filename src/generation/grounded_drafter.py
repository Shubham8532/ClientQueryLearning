"""Phase 4: Local Ollama Grounded Drafter with Strict No-Outside-Fact Guardrails & Q&A Cache."""

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from src.app.config import LLM_MODEL, LLM_TIMEOUT_SEC, OLLAMA_GENERATE_URL
from src.retrieval.hybrid_retriever import HybridRetriever, RetrievalResult
from src.storage.sqlite_store import SQLiteStore

LlmFn = Callable[[str], str]
ABSTAIN_TOKEN = "INSUFFICIENT_EVIDENCE"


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
    status: str          # "ANSWERED" | "ABSTAINED" | "CACHED_APPROVED"
    review_status: str   # "PENDING_REVIEW" | "APPROVED" | "NEEDS_MANUAL_CHECK"
    draft_text: str
    citations: List[DraftCitation] = field(default_factory=list)


def call_local_ollama(
    prompt: str,
    model: str = LLM_MODEL,
    base_url: str = OLLAMA_GENERATE_URL,
    timeout_sec: int = LLM_TIMEOUT_SEC,
) -> str:
    """Calls a locally running Ollama instance via HTTP (100% offline, low temperature)."""
    payload = json.dumps(
        {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": 0.1},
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
    """Constructs a strict corporate drafting prompt that blocks outside hallucinations."""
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
        "1. Answer ONLY using the provided EVIDENCE blocks below. Do NOT invent or assume facts.\n"
        f"2. If the evidence does not clearly answer the question, reply with ONLY: {ABSTAIN_TOKEN}\n"
        "3. Write in a polite, concise corporate email tone (start with 'Dear Client,').\n"
        "4. Cite the exact Section and Page number from the evidence.\n"
        "5. Do NOT mention any control numbers, Annexes, frameworks, MFA, or hashing algorithms unless they appear verbatim in EVIDENCE.\n"
        f"6. If the question asks about named individuals, external tools, or dates not stated in EVIDENCE, reply with ONLY: {ABSTAIN_TOKEN}\n\n"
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
        model_name: str = LLM_MODEL,
    ) -> None:
        self.store = store
        self.retriever = retriever
        self.model_name = model_name
        self.llm_fn = llm_fn or (lambda p: call_local_ollama(p, model=self.model_name))

    def draft_answer(
        self,
        question: str,
        manual_version: str,
        top_k: int = 3,
    ) -> DraftResponse:
        """Generates a grounded draft or safely abstains when evidence is insufficient."""
        # Step 1: Approved Q&A Cache check
        cached = self.store.get_cached_answer(question, manual_version=manual_version)
        if cached:
            return DraftResponse(
                question=question,
                status="CACHED_APPROVED",
                review_status="APPROVED",
                draft_text=cached,
                citations=[],
            )

        # Step 2: Hybrid Retrieval + Parent Expansion
        results = self.retriever.retrieve(question, top_k=top_k)
        if not results:
            return DraftResponse(
                question=question,
                status="ABSTAINED",
                review_status="NEEDS_MANUAL_CHECK",
                draft_text="Insufficient evidence in the active ISP manual to answer this query safely.",
                citations=[],
            )

        # Step 3: Build citations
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

        # Step 4: Draft via local LLM
        prompt = _build_grounded_prompt(question, results)
        raw_output = self.llm_fn(prompt).strip()

        # Step 5: Strict abstention gate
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