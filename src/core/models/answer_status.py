"""Defines the system's evidence outcome status for a client query."""

from enum import Enum


class AnswerStatus(str, Enum):
    """Fixed outcome states produced by generation and verification."""

    ANSWERED = "answered"
    PARTIAL = "partial"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    CONFLICT = "conflict"
    NEEDS_CLARIFICATION = "needs_clarification"
