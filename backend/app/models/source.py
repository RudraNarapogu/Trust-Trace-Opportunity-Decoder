"""Source ORM model storing independent external information sources."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, UUIDPrimaryKeyMixin, utc_now
from app.schemas.enums import AuthorityLevel, SourceType


class Source(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "sources"

    organization_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_url: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    domain: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SourceType.UNKNOWN.value,
    )
    authority_level: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=AuthorityLevel.TIER_5_UNKNOWN.value,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    organization: Mapped["Organization | None"] = relationship(back_populates="sources")
    evidence_items: Mapped[list["EvidenceItem"]] = relationship(back_populates="source")
    domain_observations: Mapped[list["DomainObservation"]] = relationship(
        back_populates="source"
    )
