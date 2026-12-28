"""Phase 3: Local SQLite store for manuals, FTS5 BM25, persistent vector cache, and Approved Q&A."""

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument


class SQLiteStore:
    """Manages local persistence for ISP manuals, hierarchical chunks, vectors, and Q&A cache."""

    def __init__(
        self,
        db_path: str | Path = "data/client_query.db",
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        """Opens a SQLite connection with dict-like Row access."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        """Initializes all tables (documents, chunks, FTS5, chunk_embeddings, approved_qa)."""
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS documents (
                    doc_id TEXT PRIMARY KEY,
                    file_name TEXT NOT NULL,
                    version TEXT NOT NULL,
                    sha256_hash TEXT NOT NULL,
                    effective_date TEXT NOT NULL,
                    total_pages INTEGER NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1
                );

                CREATE TABLE IF NOT EXISTS chunks (
                    chunk_id TEXT PRIMARY KEY,
                    doc_id TEXT NOT NULL,
                    manual_version TEXT NOT NULL,
                    page_number INTEGER NOT NULL,
                    section_heading TEXT NOT NULL,
                    content TEXT NOT NULL,
                    parent_chunk_id TEXT,
                    FOREIGN KEY (doc_id) REFERENCES documents(doc_id)
                );

                -- FTS5 keyword index (Parents excluded; sirf child/standalone/table chunks)
                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    section_heading,
                    content
                );

                -- Persistent local Vector Store (content_hash detects changed chunks)
                CREATE TABLE IF NOT EXISTS chunk_embeddings (
                    chunk_id TEXT NOT NULL,
                    model_name TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    embedding_json TEXT NOT NULL,
                    PRIMARY KEY (chunk_id, model_name),
                    FOREIGN KEY (chunk_id) REFERENCES chunks(chunk_id)
                );

                -- Approved Q&A Cache for instant verified repeat answers
                CREATE TABLE IF NOT EXISTS approved_qa (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    normalized_question TEXT UNIQUE NOT NULL,
                    original_question TEXT NOT NULL,
                    approved_answer TEXT NOT NULL,
                    manual_version TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def _row_to_chunk(self, row: sqlite3.Row) -> DocumentChunk:
        """Converts a SQLite Row into a validated DocumentChunk model."""
        return DocumentChunk(
            chunk_id=row["chunk_id"],
            doc_id=row["doc_id"],
            manual_version=row["manual_version"],
            page_number=row["page_number"],
            section_heading=row["section_heading"],
            content=row["content"],
            parent_chunk_id=row["parent_chunk_id"],
        )

    @staticmethod
    def _is_searchable_chunk(chunk: DocumentChunk) -> bool:
        """Returns True for standalone, table, and child chunks; False for Parent containers."""
        return "-P" not in chunk.chunk_id or "-c" in chunk.chunk_id

    @staticmethod
    def _embedding_hash(text: str) -> str:
        """Computes SHA-256 hash of embedded text to invalidate stale cached vectors."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def get_document_hash(self, doc_id: str) -> Optional[str]:
        """Returns the stored SHA-256 hash for a document, or None if not ingested."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT sha256_hash FROM documents WHERE doc_id = ?",
                (doc_id,),
            ).fetchone()
            return str(row["sha256_hash"]) if row else None

    def save_manual_and_chunks(
        self,
        document: ManualDocument,
        chunks: List[DocumentChunk],
    ) -> None:
        """Saves manual metadata and chunks while preserving unchanged cached embeddings."""
        incoming_hashes = {
            chunk.chunk_id: self._embedding_hash(
                f"{chunk.section_heading}\n{chunk.content}"
            )
            for chunk in chunks
        }

        with self._connect() as conn:
            # Ensure only one active manual exists at a time so old/new manuals never mix
            if document.is_active:
                conn.execute(
                    "UPDATE documents SET is_active = 0 WHERE doc_id != ?",
                    (document.doc_id,),
                )

            conn.execute(
                """
                INSERT OR REPLACE INTO documents
                (doc_id, file_name, version, sha256_hash,
                 effective_date, total_pages, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document.doc_id,
                    document.file_name,
                    document.version,
                    document.sha256_hash,
                    document.effective_date.isoformat(),
                    document.total_pages,
                    1 if document.is_active else 0,
                ),
            )

            # Preserve vectors for chunks whose content hash has not changed
            existing_embeddings = conn.execute(
                """
                SELECT e.chunk_id, e.model_name, e.content_hash, e.embedding_json
                FROM chunk_embeddings e
                JOIN chunks c ON e.chunk_id = c.chunk_id
                WHERE c.doc_id = ?
                """,
                (document.doc_id,),
            ).fetchall()

            reusable_vectors = [
                (
                    row["chunk_id"],
                    row["model_name"],
                    row["content_hash"],
                    row["embedding_json"],
                )
                for row in existing_embeddings
                if incoming_hashes.get(row["chunk_id"]) == row["content_hash"]
            ]

            conn.execute(
                "DELETE FROM chunks_fts WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id = ?)",
                (document.doc_id,),
            )
            conn.execute(
                "DELETE FROM chunk_embeddings WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id = ?)",
                (document.doc_id,),
            )
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (document.doc_id,))

            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO chunks
                    (chunk_id, doc_id, manual_version, page_number,
                     section_heading, content, parent_chunk_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.chunk_id,
                        chunk.doc_id,
                        chunk.manual_version,
                        chunk.page_number,
                        chunk.section_heading,
                        chunk.content,
                        chunk.parent_chunk_id,
                    ),
                )

                if self._is_searchable_chunk(chunk):
                    conn.execute(
                        "INSERT INTO chunks_fts (chunk_id, section_heading, content) VALUES (?, ?, ?)",
                        (chunk.chunk_id, chunk.section_heading, chunk.content),
                    )

            for vector in reusable_vectors:
                conn.execute(
                    """
                    INSERT INTO chunk_embeddings
                    (chunk_id, model_name, content_hash, embedding_json)
                    VALUES (?, ?, ?, ?)
                    """,
                    vector,
                )

    def search_bm25(
        self,
        query: str,
        top_k: int = 5,
    ) -> List[Tuple[DocumentChunk, float]]:
        """Runs sanitized SQLite FTS5 BM25 search on active manuals."""
        tokens = re.findall(r"[A-Za-z0-9_]+", query)
        if not tokens:
            return []

        fts_query = " OR ".join(f'"{token}"' for token in tokens)

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*, -bm25(chunks_fts) AS score
                FROM chunks_fts
                JOIN chunks c ON chunks_fts.chunk_id = c.chunk_id
                JOIN documents d ON c.doc_id = d.doc_id
                WHERE chunks_fts MATCH ? AND d.is_active = 1
                ORDER BY score DESC
                LIMIT ?
                """,
                (fts_query, top_k),
            ).fetchall()

        return [(self._row_to_chunk(row), float(row["score"])) for row in rows]

    def get_parent_chunk(self, chunk: DocumentChunk) -> DocumentChunk:
        """Expands a matched child chunk to its full Parent section chunk if available."""
        if not chunk.parent_chunk_id:
            return chunk

        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chunks WHERE chunk_id = ?",
                (chunk.parent_chunk_id,),
            ).fetchone()

        return self._row_to_chunk(row) if row else chunk

    def get_searchable_chunks(self) -> List[DocumentChunk]:
        """Returns all non-parent chunks from active manuals for semantic indexing."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.*
                FROM chunks c
                JOIN documents d ON c.doc_id = d.doc_id
                WHERE d.is_active = 1
                """
            ).fetchall()

        return [
            self._row_to_chunk(row)
            for row in rows
            if "-P" not in row["chunk_id"] or "-c" in row["chunk_id"]
        ]

    def save_embedding(
        self,
        chunk_id: str,
        model_name: str,
        text: str,
        embedding: List[float],
    ) -> None:
        """Persists a single chunk embedding immediately (crash-safe for long CPU runs)."""
        if not embedding:
            raise ValueError("Cannot save an empty embedding.")

        content_hash = self._embedding_hash(text)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO chunk_embeddings
                (chunk_id, model_name, content_hash, embedding_json)
                VALUES (?, ?, ?, ?)
                """,
                (chunk_id, model_name, content_hash, json.dumps(embedding)),
            )

    def get_embedding(
        self,
        chunk_id: str,
        model_name: str,
        text: str,
    ) -> Optional[List[float]]:
        """Fetches a cached vector from SQLite if its content hash still matches."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT content_hash, embedding_json
                FROM chunk_embeddings
                WHERE chunk_id = ? AND model_name = ?
                """,
                (chunk_id, model_name),
            ).fetchone()

        if not row or row["content_hash"] != self._embedding_hash(text):
            return None

        return [float(v) for v in json.loads(row["embedding_json"])]

    def get_all_embeddings(self, model_name: str) -> Dict[str, Tuple[str, List[float]]]:
        """Bulk-loads all cached (content_hash, vector) pairs for a model in 1 SQLite query."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT chunk_id, content_hash, embedding_json
                FROM chunk_embeddings
                WHERE model_name = ?
                """,
                (model_name,),
            ).fetchall()

        return {
            row["chunk_id"]: (
                row["content_hash"],
                [float(v) for v in json.loads(row["embedding_json"])],
            )
            for row in rows
        }

    @staticmethod
    def _normalize_question(question: str) -> str:
        """Normalizes whitespace and case for deterministic Approved Q&A lookup."""
        return " ".join(question.lower().strip().split())

    def save_approved_qa(
        self,
        question: str,
        approved_answer: str,
        manual_version: str,
        approved_by: str,
    ) -> None:
        """Stores a human-approved answer in the Q&A cache."""
        normalized_question = self._normalize_question(question)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO approved_qa
                (normalized_question, original_question,
                 approved_answer, manual_version, approved_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    normalized_question,
                    question.strip(),
                    approved_answer.strip(),
                    manual_version,
                    approved_by,
                ),
            )

    def get_cached_answer(
        self,
        question: str,
        manual_version: str,
    ) -> Optional[str]:
        """Returns an approved answer if the normalized question exists for this manual version."""
        normalized_question = self._normalize_question(question)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT approved_answer
                FROM approved_qa
                WHERE normalized_question = ? AND manual_version = ?
                """,
                (normalized_question, manual_version),
            ).fetchone()

        return str(row["approved_answer"]) if row else None
