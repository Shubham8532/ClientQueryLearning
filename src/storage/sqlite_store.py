"""Local SQLite storage with FTS5 BM25 search, Parent lookup, and Approved Q&A cache."""

import sqlite3
from pathlib import Path
from typing import List, Optional, Tuple

from src.core.models.document_chunk import DocumentChunk
from src.core.models.manual_document import ManualDocument


class SQLiteStore:
    """Manages local persistence, BM25 keyword search, and approved answer caching."""

    def __init__(self, db_path: str | Path = "demo_data/client_query.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        """Creates documents, chunks, FTS5 index, and approved_qa cache tables."""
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

                CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    section_heading,
                    content
                );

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
        return DocumentChunk(
            chunk_id=row["chunk_id"],
            doc_id=row["doc_id"],
            manual_version=row["manual_version"],
            page_number=row["page_number"],
            section_heading=row["section_heading"],
            content=row["content"],
            parent_chunk_id=row["parent_chunk_id"],
        )

    def save_manual_and_chunks(
        self,
        document: ManualDocument,
        chunks: List[DocumentChunk],
    ) -> None:
        """Saves a manual and its hierarchical chunks in a single transaction."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO documents
                (doc_id, file_name, version, sha256_hash, effective_date, total_pages, is_active)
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

            conn.execute(
                "DELETE FROM chunks_fts WHERE chunk_id IN (SELECT chunk_id FROM chunks WHERE doc_id = ?)",
                (document.doc_id,),
            )
            conn.execute("DELETE FROM chunks WHERE doc_id = ?", (document.doc_id,))

            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO chunks
                    (chunk_id, doc_id, manual_version, page_number, section_heading, content, parent_chunk_id)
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
                if "-P" not in chunk.chunk_id or "-c" in chunk.chunk_id:
                    conn.execute(
                        "INSERT INTO chunks_fts (chunk_id, section_heading, content) VALUES (?, ?, ?)",
                        (chunk.chunk_id, chunk.section_heading, chunk.content),
                    )

    def search_bm25(self, query: str, top_k: int = 5) -> List[Tuple[DocumentChunk, float]]:
        """Searches active manuals using SQLite FTS5 BM25 keyword ranking."""
        tokens = [t.strip() for t in query.replace('"', "").split() if t.strip()]
        if not tokens:
            return []
        fts_query = " OR ".join(f'"{t}"' for t in tokens)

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
        """Hierarchical expansion: returns the full Parent chunk if this is a Child chunk."""
        if not chunk.parent_chunk_id:
            return chunk
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM chunks WHERE chunk_id = ?",
                (chunk.parent_chunk_id,),
            ).fetchone()
        return self._row_to_chunk(row) if row else chunk

    def get_searchable_chunks(self) -> List[DocumentChunk]:
        """Returns active standalone + child chunks (used for semantic vector search)."""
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
            self._row_to_chunk(r)
            for r in rows
            if "-P" not in r["chunk_id"] or "-c" in r["chunk_id"]
        ]

    @staticmethod
    def _normalize_question(question: str) -> str:
        return " ".join(question.lower().strip().split())

    def save_approved_qa(
        self,
        question: str,
        approved_answer: str,
        manual_version: str,
        approved_by: str,
    ) -> None:
        """Saves a human-approved answer for instant reuse on identical future queries."""
        norm_q = self._normalize_question(question)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO approved_qa
                (normalized_question, original_question, approved_answer, manual_version, approved_by)
                VALUES (?, ?, ?, ?, ?)
                """,
                (norm_q, question.strip(), approved_answer.strip(), manual_version, approved_by),
            )

    def get_cached_answer(self, question: str, manual_version: str) -> Optional[str]:
        """Returns the cached approved answer if the exact question was already approved."""
        norm_q = self._normalize_question(question)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT approved_answer FROM approved_qa
                WHERE normalized_question = ? AND manual_version = ?
                """,
                (norm_q, manual_version),
            ).fetchone()
        return str(row["approved_answer"]) if row else None