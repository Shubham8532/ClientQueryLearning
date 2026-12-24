"""Hybrid Retriever: BM25 (SQLite FTS5) + Semantic Cosine + RRF + Parent Expansion."""

import math
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

from src.core.models.document_chunk import DocumentChunk
from src.storage.sqlite_store import SQLiteStore

EmbedFn = Callable[[str], List[float]]


@dataclass
class RetrievalResult:
    """Final evidence item passed to the LLM drafter."""

    chunk: DocumentChunk       # Expanded Parent chunk (or standalone chunk) for full context
    matched_snippet: str       # Exact Child chunk text that triggered the match
    rrf_score: float           # Combined BM25 + Semantic RRF score


def _cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    """Computes cosine similarity between two embedding vectors (pure Python, zero bloat)."""
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class HybridRetriever:
    """Combines keyword (BM25) and semantic search with hierarchical parent expansion."""

    def __init__(
        self,
        store: SQLiteStore,
        embed_fn: Optional[EmbedFn] = None,
    ) -> None:
        self.store = store
        self.embed_fn = embed_fn
        self._vector_cache: Dict[str, List[float]] = {}

    def build_semantic_index(self) -> int:
        """Pre-computes embeddings in memory for all active searchable chunks."""
        if not self.embed_fn:
            return 0
        chunks = self.store.get_searchable_chunks()
        self._vector_cache = {
            c.chunk_id: self.embed_fn(f"{c.section_heading}\n{c.content}")
            for c in chunks
        }
        return len(self._vector_cache)

    def _search_semantic(self, query: str, top_k: int) -> List[Tuple[DocumentChunk, float]]:
        """Ranks active chunks by cosine similarity against the query embedding."""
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
        """Runs Hybrid Search (BM25 + Semantic), merges via RRF, and expands to Parent chunks."""
        candidate_k = top_k * 2
        bm25_hits = self.store.search_bm25(query, top_k=candidate_k)
        semantic_hits = self._search_semantic(query, top_k=candidate_k)

        # Reciprocal Rank Fusion (RRF): score = sum(1 / (rrf_k + rank))
        rrf_scores: Dict[str, float] = {}
        chunk_map: Dict[str, DocumentChunk] = {}

        for rank, (chunk, _) in enumerate(bm25_hits, start=1):
            rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
            chunk_map[chunk.chunk_id] = chunk

        for rank, (chunk, _) in enumerate(semantic_hits, start=1):
            rrf_scores[chunk.chunk_id] = rrf_scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
            chunk_map[chunk.chunk_id] = chunk

        ranked_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)

        # Hierarchical Parent Expansion + Deduplication
        results: List[RetrievalResult] = []
        seen_parent_ids: set[str] = set()

        for cid in ranked_ids:
            child_chunk = chunk_map[cid]
            parent_chunk = self.store.get_parent_chunk(child_chunk)

            # Skip if two children from the same parent both matched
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