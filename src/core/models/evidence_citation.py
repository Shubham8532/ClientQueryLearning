"""Domain model representing a verifiable quotation from an ISP manual."""

from pydantic import BaseModel, ConfigDict, Field


class EvidenceCitation(BaseModel):
    """Represents an exact supporting quote tied to a retrieved chunk."""

    model_config = ConfigDict(str_strip_whitespace=True)

    chunk_id: str = Field(..., min_length=1, description="ID of the retrieved DocumentChunk.")
    doc_id: str = Field(..., min_length=1, description="Identifier of the source ManualDocument.")
    manual_version: str = Field(..., min_length=1, description="Version tag of the source manual.")
    page_number: int = Field(..., ge=1, description="Exact 1-based PDF page number.")
    section_heading: str = Field(..., min_length=1, description="Section containing the quote.")
    exact_quote: str = Field(..., min_length=5, description="Verbatim text excerpt from chunk.")
