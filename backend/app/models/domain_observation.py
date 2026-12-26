"""DomainObservation ORM model storing DNS/TLS/redirect/similarity observations."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, JSONVariant, UUIDPrimaryKeyMixin, utc_now


class DomainObservation(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "domain_observations"
    __table_args__ = (
        Index("ix_domain_observations_domain_checked", "domain", "checked_at"),
    )

    source_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("sources.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    final_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    redirect_chain: Mapped[list[str]] = mapped_column(
        JSONVariant,
        nullable=False,
        default=list,
    )
    observation_data: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant,
        nullable=False,
        default=dict,
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )

    source: Mapped["Source"] = relationship(back_populates="domain_observations")
