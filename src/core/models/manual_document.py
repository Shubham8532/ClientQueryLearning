"""Domain model representing a versioned ISP manual document."""

from datetime import date

from pydantic import BaseModel, ConfigDict, Field


class ManualDocument(BaseModel):
    """Represents a single versioned ISP manual ingested into the system."""

    model_config = ConfigDict(str_strip_whitespace=True)

    doc_id: str = Field(..., min_length=1, description="Unique identifier for the manual.")
    file_name: str = Field(..., min_length=1, description="Original PDF file name.")
    version: str = Field(..., min_length=1, description="Version tag (e.g., 'v1.0').")
    sha256_hash: str = Field(
        ...,
        pattern=r"^[a-fA-F0-9]{64}$",
        description="64-character hex SHA-256 hash verifying file integrity.",
    )
    effective_date: date = Field(..., description="Date from which this version is valid.")
    total_pages: int = Field(..., ge=1, description="Total number of pages in the PDF.")
    is_active: bool = Field(default=True, description="Whether this version is active.")
