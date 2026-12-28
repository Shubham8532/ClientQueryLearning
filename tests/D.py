"""Phase 3: Hybrid Retriever (FTS5 BM25 + Persistent bge-m3 Vectors + RRF + Parent Expansion)."""

import json
import math
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from src.app.config import EMBEDDING_MODEL, EMBED_TIMEOUT_SEC, OLLAMA_EMBED_URL, USE_GPU
from src.core.models.document_chunk import DocumentChunk
from src.storage.sqlite_store import SQLiteStore

EmbedFn = Callable[[str], List[float]]


@dataclass
class RetrievalResult:
    """Ranked evidence unit returned to the GroundedDrafter."""

    chunk: DocumentChunk       # Expanded Parent chunk or Standalone/Table chunk
    matched_snippet: str       # Exact child/standalone snippet that matched
    rrf_score: float           # Combined Reciprocal Rank Fusion score


def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Computes cosine similarity between two equal-length dense vectors."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def call_ollama_embed(
    text: str,
    model: str = EMBEDDING_MODEL,
    base_url: str = OLLAMA_EMBED_URL,
    timeout_sec: int = EMBED_TIMEOUT_SEC,
) -> List[float]:
    """Generates a dense vector embedding via local Ollama HTTP API."""
    payload_dict: dict = {
        "model": model,
        "prompt": text,
    }
    if not USE_GPU:
        payload_dict["options"] = {"num_gpu": 0}

    payload = json.dumps(payload_dict).encode("utf-8")
    req = urllib.request.Request(
        base_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            vec = data.get("embedding")
            if not vec:
                raise ValueError(f"Empty embedding returned by Ollama model '{model}'.")
            return [float(x) for x in vec]
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Ollama embed endpoint unreachable at {base_url}. Run 'ollama serve' and pull '{model}'."
        ) from exc


class HybridRetriever:
    """Combines BM25 keyword search and cached semantic vector search via RRF + Parent Expansion."""

    def __init__(
        self,
        store: SQLiteStore,
        embed_fn: Optional[EmbedFn] = None,
        embed_model_name: str = EMBEDDING_MODEL,
    ) -> None:
        self.store = store
        self.embed_fn = embed_fn
        self.embed_model_name = embed_model_name
        self._vector_cache: Dict[str, List[float]] = {}

    def build_semantic_index(self) -> Tuple[int, int]:
        """Bulk-loads cached vectors from SQLite in 1 query; embeds only missing/changed chunks.

        Returns:
            Tuple of (total_indexed_vectors, newly_embedded_vectors).
        """
        if not self.embed_fn:
            return 0, 0

        chunks = self.store.get_searchable_chunks()
        cached_map = self.store.get_all_embeddings(self.embed_model_name)
        self._vector_cache.clear()
        newly_embedded = 0

        for idx, c in enumerate(chunks, start=1):
            text = f"{c.section_heading}\n{c.content}"
            expected_hash = self.store._embedding_hash(text)
            cached = cached_map.get(c.chunk_id)

            if cached is not None and cached[0] == expected_hash:
                self._vector_cache[c.chunk_id] = cached[1]
            else:
                vec = self.embed_fn(text)
                self.store.save_embedding(c.chunk_id, self.embed_model_name, text, vec)
                self._vector_cache[c.chunk_id] = vec
                newly_embedded += 1
                if newly_embedded % 25 == 0:
                    print(f"[EMBED] {newly_embedded} newly embedded ({idx}/{len(chunks)})...")

        return len(self._vector_cache), newly_embedded

    def _search_semantic(self, query: str, top_k: int = 5) -> List[Tuple[DocumentChunk, float]]:
        """Ranks searchable chunks by cosine similarity against the embedded query."""
        if not self.embed_fn:
            return []
        if not self._vector_cache:
            self.build_semantic_index()

        query_vec = self.embed_fn(query)
        chunks = self.store.get_searchable_chunks()
        scored = [
            (c, _cosine_similarity(query_vec, self._vector_cache[c.chunk_id]))
            for c in chunks
            if c.chunk_id in self._vector_cache
        ]
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        rrf_k: int = 60,
    ) -> List[RetrievalResult]:
        """Executes BM25 + Semantic search, merges via RRF, and expands children to Parents."""
        candidate_k = max(top_k * 3, 10)
        bm25_hits = self.store.search_bm25(query, top_k=candidate_k)
        semantic_hits = self._search_semantic(query, top_k=candidate_k)

        rrf_scores: Dict[str, float] = {}
        chunk_map: Dict[str, DocumentChunk] = {}

        for rank, (chunk, _) in enumerate(bm25_hits, start=1):
            rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
            chunk_map[chunk.chunk_id] = chunk

        for rank, (chunk, _) in enumerate(semantic_hits, start=1):
            rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
            chunk_map[chunk.chunk_id] = chunk

        ranked_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)

        results: List[RetrievalResult] = []
        seen_parent_ids: set[str] = set()

        for cid in ranked_ids:
            child_chunk = chunk_map[cid]
            parent_chunk = self.store.get_parent_chunk(child_chunk)
            if parent_chunk.chunk_id in seen_parent_ids:
                continue
            seen_parent_ids.add(parent_chunk.chunk_id)
            results.append(
                RetrievalResult(
                    chunk=parent_chunk,
                    matched_snippet=child_chunk.content,
                    rrf_score=round(rrf_scores[cid], 6),
                )
            )
            if len(results) >= top_k:
                break

        return results
