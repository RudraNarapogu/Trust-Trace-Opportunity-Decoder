"""Pydantic schemas for claims, evidence excerpts, and assessments."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import (
    AuthorityLevel,
    EvidenceRelation,
    SourceType,
    TemporalStatus,
    TruthStatus,
)


class RiskFlag(BaseModel):
    """Explainable risk indicator attached to a claim or report."""

    code: str
    severity: str
    weight: int = Field(ge=0, le=100)
    explanation: str


class EvidenceRead(BaseModel):
    """Evidence citation returned inside claim assessments and reports."""

    evidence_id: UUID
    source_id: UUID
    source_type: SourceType
    authority_level: AuthorityLevel
    url: str
    excerpt: str
    relation: EvidenceRelation
    relevance_score: float = Field(ge=0.0, le=1.0)
    page_number: int | None = None
    retrieved_at: datetime


class ClaimAssessmentRead(BaseModel):
    """Single claim assessment snapshot."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    claim_id: UUID
    report_id: UUID | None = None
    truth_status: TruthStatus
    temporal_status: TemporalStatus
    confidence: float = Field(ge=0.0, le=1.0)
    risk_flags: list[RiskFlag] = Field(default_factory=list)
    explanation: str
    assessment_method: str
    assessed_at: datetime
    evidence: list[EvidenceRead] = Field(default_factory=list)


class ClaimRead(BaseModel):
    """Extracted claim with optional latest assessment."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    submission_id: UUID
    claim_type: str
    claim_value: str
    structured_value: dict[str, Any] = Field(default_factory=dict)
    extraction_method: str
    extraction_confidence: float = Field(ge=0.0, le=1.0)
    created_at: datetime
    latest_assessment: ClaimAssessmentRead | None = None
