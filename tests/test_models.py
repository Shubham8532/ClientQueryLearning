"""Unit tests for Phase 1 domain models and DraftAnswer grounding invariants."""

import pytest
from pydantic import ValidationError

from src.core.models.answer_status import AnswerStatus
from src.core.models.draft_answer import DraftAnswer
from src.core.models.evidence_citation import EvidenceCitation
from src.core.models.review_status import ReviewStatus


def _sample_citation() -> EvidenceCitation:
    return EvidenceCitation(
        chunk_id="isp-v1.0-p29-P1-c1",
        doc_id="isp-v1.0",
        manual_version="v1.0",
        page_number=29,
        section_heading="7.6 Monitoring",
        exact_quote="Logs shall be protected from alteration and retained in India.",
    )


def test_answered_requires_citations() -> None:
    with pytest.raises(ValidationError):
        DraftAnswer(
            query="How long are firewall logs retained?",
            status=AnswerStatus.ANSWERED,
            answer_text="Firewall logs are retained for 1 year.",
            citations=[],
        )


def test_answered_valid_defaults_to_draft_review() -> None:
    draft = DraftAnswer(
        query="How long are firewall logs retained?",
        status=AnswerStatus.ANSWERED,
        answer_text="Firewall logs are retained for 1 year total.",
        citations=[_sample_citation()],
    )
    assert draft.review_status == ReviewStatus.DRAFT


def test_partial_requires_missing_info() -> None:
    with pytest.raises(ValidationError):
        DraftAnswer(
            query="What is log retention and who is the CISO?",
            status=AnswerStatus.PARTIAL,
            answer_text="Firewall logs are retained for 1 year.",
            citations=[_sample_citation()],
            missing_info=None,
        )


def test_insufficient_evidence_requires_missing_info() -> None:
    with pytest.raises(ValidationError):
        DraftAnswer(
            query="What is the BYOD reimbursement limit?",
            status=AnswerStatus.INSUFFICIENT_EVIDENCE,
            missing_info=None,
        )