"""Domain model representing a grounded draft response awaiting human review."""

from datetime import datetime, timezone
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.core.models.answer_status import AnswerStatus
from src.core.models.evidence_citation import EvidenceCitation
from src.core.models.review_status import ReviewStatus


class DraftAnswer(BaseModel):
    """Represents a system-generated draft response with strict grounding rules."""

    model_config = ConfigDict(str_strip_whitespace=True)

    query: str = Field(..., min_length=3, description="Original client question.")
    status: AnswerStatus = Field(..., description="System outcome status.")
    answer_text: Optional[str] = Field(default=None, description="Grounded draft response text.")
    citations: List[EvidenceCitation] = Field(
        default_factory=list,
        description="Verifiable manual quotes supporting the draft answer.",
    )
    missing_info: Optional[str] = Field(
        default=None,
        description="Explanation of missing evidence, conflict, or ambiguity.",
    )
    review_status: ReviewStatus = Field(
        default=ReviewStatus.DRAFT,
        description="Current human approval state; defaults to DRAFT.",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when this draft was generated.",
    )

    @model_validator(mode="after")
    def enforce_grounding_rules(self) -> "DraftAnswer":
        """Guarantees no ungrounded answer or silent abstention can exist."""
        if self.status in (AnswerStatus.ANSWERED, AnswerStatus.PARTIAL):
            if not self.answer_text:
                raise ValueError(
                    f"Status '{self.status.value}' requires non-empty 'answer_text'."
                )
            if len(self.citations) == 0:
                raise ValueError(
                    f"Status '{self.status.value}' requires at least one EvidenceCitation."
                )
        else:
            if not self.missing_info:
                raise ValueError(
                    f"Status '{self.status.value}' requires a 'missing_info' explanation."
                )
        return self
