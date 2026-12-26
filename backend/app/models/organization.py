"""Organization ORM model for source registry and impersonation checks."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base, JSONVariant, TimestampMixin, UUIDPrimaryKeyMixin


class Organization(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "organizations"

    canonical_name: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )
    aliases: Mapped[list[str]] = mapped_column(JSONVariant, nullable=False, default=list)
    official_domains: Mapped[list[str]] = mapped_column(
        JSONVariant,
        nullable=False,
        default=list,
    )
    verification_status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="unverified",
    )

    sources: Mapped[list["Source"]] = relationship(back_populates="organization")
