"""Immutable evidence snapshots and their links to claim assessments."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UUIDPrimaryKeyMixin, utc_now


class EvidenceItem(UUIDPrimaryKeyMixin, Base):
    """Append-only evidence excerpt captured from an external source."""

    __tablename__ = "evidence_items"
    __table_args__ = (
        Index("ix_evidence_items_source_hash", "source_id", "content_hash"),
    )

    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_snapshot_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    source: Mapped["Source"] = relationship(back_populates="evidence_items")
    assessment_links: Mapped[list["AssessmentEvidence"]] = relationship(
        back_populates="evidence",
    )


class AssessmentEvidence(UUIDPrimaryKeyMixin, Base):
    """Many-to-many link allowing one snapshot to evaluate multiple claims."""

    __tablename__ = "assessment_evidence"
    __table_args__ = (
        UniqueConstraint(
            "assessment_id",
            "evidence_id",
            "relation",
            name="uq_assessment_evidence_relation",
        ),
    )

    assessment_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("claim_assessments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evidence_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("evidence_items.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    relation: Mapped[str] = mapped_column(String(32), nullable=False)
    relevance_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)

    assessment: Mapped["ClaimAssessment"] = relationship(back_populates="evidence_links")
    evidence: Mapped["EvidenceItem"] = relationship(back_populates="assessment_links")
