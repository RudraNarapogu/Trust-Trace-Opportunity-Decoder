"""Pydantic schemas for sources and domain observations."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import AuthorityLevel, SourceType


class DomainObservationRead(BaseModel):
    """Recorded DNS/TLS/redirect/similarity observation for a source domain."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    domain: str
    final_url: str | None = None
    http_status: int | None = None
    redirect_chain: list[str] = Field(default_factory=list)
    observation_data: dict[str, Any] = Field(default_factory=dict)
    checked_at: datetime


class SourceRead(BaseModel):
    """Source record with recent domain observations."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID | None = None
    url: str
    canonical_url: str
    domain: str
    source_type: SourceType
    authority_level: AuthorityLevel
    first_seen_at: datetime
    last_seen_at: datetime
    domain_observations: list[DomainObservationRead] = Field(default_factory=list)
