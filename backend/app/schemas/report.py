"""Pydantic schemas for versioned verification reports."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.enums import Verdict


class ReportRead(BaseModel):
    """Full stored verification report response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    submission_id: UUID
    previous_report_id: UUID | None = None
    version: int = Field(ge=1)
    engine_version: str
    risk_score: int = Field(ge=0, le=100)
    evidence_confidence: float = Field(ge=0.0, le=1.0)
    verdict: Verdict
    report_data: dict[str, Any] = Field(default_factory=dict)
    generated_at: datetime


class ReportVersionSummary(BaseModel):
    """Compact summary item for report version history listings."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int = Field(ge=1)
    previous_report_id: UUID | None = None
    engine_version: str
    risk_score: int = Field(ge=0, le=100)
    evidence_confidence: float = Field(ge=0.0, le=1.0)
    verdict: Verdict
    generated_at: datetime


class ReportListResponse(BaseModel):
    """List of report versions belonging to a submission."""

    submission_id: UUID
    items: list[ReportVersionSummary]
