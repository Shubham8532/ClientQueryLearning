"""Defines the human review lifecycle states for a draft answer."""

from enum import Enum


class ReviewStatus(str, Enum):
    """Fixed lifecycle states for human approval of a draft response."""

    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CLARIFICATION = "needs_clarification"
    ESCALATED = "escalated"
