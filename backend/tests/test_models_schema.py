"""Schema and relationship tests for portable SQLAlchemy 2.0 ORM models."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database.base import Base
from app.models import (
    AssessmentEvidence,
    Claim,
    ClaimAssessment,
    DomainObservation,
    EvidenceItem,
    Organization,
    Report,
    Source,
    Submission,
)


def test_all_expected_tables_registered() -> None:
    expected = {
        "users",
        "submissions",
        "processing_jobs",
        "organizations",
        "sources",
        "claims",
        "claim_assessments",
        "evidence_items",
        "assessment_evidence",
        "domain_observations",
        "reports",
    }
    assert expected.issubset(set(Base.metadata.tables.keys()))


def test_shared_evidence_across_multiple_claims(
    test_db_factory: sessionmaker[Session],
) -> None:
    db = test_db_factory()
    try:
        org = Organization(
            canonical_name="Example Foundation",
            aliases=["ExampleOrg"],
            official_domains=["example.org"],
            verification_status="verified",
        )
        db.add(org)
        db.flush()

        source = Source(
            organization_id=org.id,
            url="https://example.org/ai-fellowship-2027",
            canonical_url="https://example.org/ai-fellowship-2027",
            domain="example.org",
            source_type="official",
            authority_level="tier_1_official",
        )
        db.add(source)
        db.flush()

        obs = DomainObservation(
            source_id=source.id,
            domain="example.org",
            final_url="https://example.org/ai-fellowship-2027",
            http_status=200,
            redirect_chain=[],
            observation_data={"tls_valid": True},
        )
        evidence = EvidenceItem(
            source_id=source.id,
            excerpt="AI Fellowship 2027 offers INR 20,000/month for 3 months.",
            content_hash="a" * 64,
        )
        submission = Submission(
            input_type="text",
            original_text="AI Fellowship 2027 — INR 30,000/month, 3 months",
            content_hash="b" * 64,
        )
        db.add_all([obs, evidence, submission])
        db.flush()

        c1 = Claim(
            submission_id=submission.id,
            claim_type="stipend",
            claim_value="INR 30,000/month",
            structured_value={"amount": 30000, "currency": "INR", "period": "month"},
            extraction_method="fixture",
            extraction_confidence=0.95,
        )
        c2 = Claim(
            submission_id=submission.id,
            claim_type="duration",
            claim_value="3 months",
            structured_value={"months": 3},
            extraction_method="fixture",
            extraction_confidence=0.95,
        )
        db.add_all([c1, c2])
        db.flush()

        r1 = Report(
            submission_id=submission.id,
            version=1,
            engine_version="0.1.0",
            risk_score=25,
            evidence_confidence=0.8,
            verdict="mixed_evidence",
            report_data={},
        )
        db.add(r1)
        db.flush()

        a1 = ClaimAssessment(
            claim_id=c1.id,
            report_id=r1.id,
            truth_status="contradicted",
            temporal_status="current",
            confidence=0.9,
            risk_flags=[],
            explanation="Stipend differs from official source.",
            assessment_method="fixture",
        )
        a2 = ClaimAssessment(
            claim_id=c2.id,
            report_id=r1.id,
            truth_status="verified",
            temporal_status="current",
            confidence=0.9,
            risk_flags=[],
            explanation="Duration matches official source.",
            assessment_method="fixture",
        )
        db.add_all([a1, a2])
        db.flush()

        db.add_all(
            [
                AssessmentEvidence(
                    assessment_id=a1.id,
                    evidence_id=evidence.id,
                    relation="contradicting",
                    relevance_score=0.95,
                ),
                AssessmentEvidence(
                    assessment_id=a2.id,
                    evidence_id=evidence.id,
                    relation="supporting",
                    relevance_score=0.95,
                ),
            ]
        )
        db.commit()

        db.refresh(evidence)
        assert len(evidence.assessment_links) == 2

        # Duplicate report version for same submission must violate unique constraint.
        dup_report = Report(
            submission_id=submission.id,
            version=1,
            engine_version="0.1.0",
            risk_score=25,
            evidence_confidence=0.8,
            verdict="mixed_evidence",
            report_data={},
        )
        db.add(dup_report)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

        # Cited evidence snapshots cannot be deleted while referenced (ON DELETE RESTRICT).
        db.delete(evidence)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()
    finally:
        db.close()
