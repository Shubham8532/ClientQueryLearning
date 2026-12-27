"""Phase 2: Evidence-preserving PDF ingestion with visual line metadata and table extraction."""

import hashlib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List, Tuple

import pdfplumber

from src.core.models.manual_document import ManualDocument


@dataclass
class ExtractedLine:
    """Single visual line from a PDF page with font metadata for heading detection."""

    text: str
    font_size: float
    is_bold: bool


@dataclass
class ExtractedPage:
    """Raw extracted content from a single PDF page with exact 1-based page lineage."""

    page_number: int
    text: str
    lines: List[ExtractedLine] = field(default_factory=list)
    tables: List[List[List[str]]] = field(default_factory=list)
    has_images: bool = False


def compute_sha256(file_path: Path) -> str:
    """Computes the 64-character hex SHA-256 fingerprint of a file."""
    sha256 = hashlib.sha256()
    with file_path.open("rb") as f:
        for block in iter(lambda: f.read(8192), b""):
            sha256.update(block)
    return sha256.hexdigest()


def _extract_visual_lines(page: pdfplumber.page.Page) -> List[ExtractedLine]:
    """Groups PDF words into visual lines and captures average font size and bold status."""
    words = page.extract_words(extra_attrs=["size", "fontname"]) or []
    if not words:
        return []

    line_groups: dict[int, list] = {}
    for w in words:
        y_bucket = round(w["top"] / 3) * 3
        line_groups.setdefault(y_bucket, []).append(w)

    extracted_lines: List[ExtractedLine] = []
    for y_bucket in sorted(line_groups.keys()):
        row_words = sorted(line_groups[y_bucket], key=lambda w: w["x0"])
        line_text = " ".join(w["text"] for w in row_words).strip()
        if not line_text:
            continue

        avg_size = round(sum(float(w["size"]) for w in row_words) / len(row_words), 1)
        bold_words = sum(1 for w in row_words if "bold" in str(w["fontname"]).lower())
        is_bold = bold_words >= (len(row_words) / 2)

        extracted_lines.append(
            ExtractedLine(text=line_text, font_size=avg_size, is_bold=is_bold)
        )

    return extracted_lines


def load_pdf_manual(
    file_path: str | Path,
    doc_id: str,
    version: str,
    effective_date: date,
) -> Tuple[ManualDocument, List[ExtractedPage]]:
    """Loads a PDF manual and returns its ManualDocument metadata and extracted pages."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF manual not found: {path}")

    file_hash = compute_sha256(path)
    extracted_pages: List[ExtractedPage] = []

    with pdfplumber.open(path) as pdf:
        total_pages = len(pdf.pages)
        if total_pages == 0:
            raise ValueError(f"PDF has no pages: {path.name}")

        for idx, page in enumerate(pdf.pages, start=1):
            raw_text = (page.extract_text() or "").strip()
            visual_lines = _extract_visual_lines(page)
            raw_tables = page.extract_tables() or []

            # Preserve 3D structure: List[Table] -> List[Row] -> List[Cell]
            cleaned_tables = [
                [[cell.strip() if cell else "" for cell in row] for row in table]
                for table in raw_tables
                if table
            ]
            has_images = len(page.images) > 0

            extracted_pages.append(
                ExtractedPage(
                    page_number=idx,
                    text=raw_text,
                    lines=visual_lines,
                    tables=cleaned_tables,
                    has_images=has_images,
                )
            )

    document = ManualDocument(
        doc_id=doc_id,
        file_name=path.name,
        version=version,
        sha256_hash=file_hash,
        effective_date=effective_date,
        total_pages=total_pages,
        is_active=True,
    )

    return document, extracted_pages