"""Claim and ClaimAssessment ORM models."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, Float, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now
from app.schemas.enums import TemporalStatus, TruthStatus


class Claim(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "claims"
    __table_args__ = (
        Index("ix_claims_submission_claim_type", "submission_id", "claim_type"),
    )

    submission_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("submissions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    claim_type: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_value: Mapped[str] = mapped_column(Text, nullable=False)
    structured_value: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant,
        nullable=False,
        default=dict,
    )
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    submission: Mapped["Submission"] = relationship(back_populates="claims")
    assessments: Mapped[list["ClaimAssessment"]] = relationship(
        back_populates="claim",
        cascade="all, delete-orphan",
    )


class ClaimAssessment(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "claim_assessments"

    claim_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("claims.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    report_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("reports.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    truth_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TruthStatus.UNVERIFIED.value,
    )
    temporal_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=TemporalStatus.UNKNOWN.value,
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    risk_flags: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONVariant,
        nullable=False,
        default=list,
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    assessment_method: Mapped[str] = mapped_column(String(64), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    claim: Mapped["Claim"] = relationship(back_populates="assessments")
    report: Mapped["Report | None"] = relationship(back_populates="assessments")
    evidence_links: Mapped[list["AssessmentEvidence"]] = relationship(
        back_populates="assessment",
        cascade="all, delete-orphan",
    )
