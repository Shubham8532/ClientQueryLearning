"""Domain model representing a section-aware chunk from an ISP manual."""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DocumentChunk(BaseModel):
    """Represents a retrievable text or table unit with full source lineage."""

    model_config = ConfigDict(str_strip_whitespace=True)

    chunk_id: str = Field(..., min_length=1, description="Unique identifier for this chunk.")
    doc_id: str = Field(..., min_length=1, description="Identifier of the parent ManualDocument.")
    manual_version: str = Field(..., min_length=1, description="Version tag inherited from parent.")
    page_number: int = Field(..., ge=1, description="1-based PDF page number.")
    section_heading: str = Field(..., min_length=1, description="Section or heading title.")
    content: str = Field(..., min_length=1, description="Extracted text or table content.")
    parent_chunk_id: Optional[str] = Field(
        default=None,
        description="Optional ID of the larger parent section chunk.",
    )
