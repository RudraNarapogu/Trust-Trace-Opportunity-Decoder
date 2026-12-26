"""Pydantic schemas for submission creation, reads, status, and listing."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import PaginationMeta
from app.schemas.enums import InputType, JobStage, JobStatus, SubmissionStatus


class ProcessingJobRead(BaseModel):
    """Job execution state."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    submission_id: UUID
    job_status: JobStatus
    current_stage: JobStage
    progress: int = Field(ge=0, le=100)
    attempt_count: int = Field(ge=0)
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SubmissionCreateResponse(BaseModel):
    """HTTP 202 response returned when a submission is accepted."""

    submission_id: UUID
    job_id: UUID
    status: SubmissionStatus
    message: str


class SubmissionRead(BaseModel):
    """Submission metadata returned on GET endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    input_type: InputType
    original_text: str | None = None
    original_url: str | None = None
    has_file: bool = False
    content_hash: str
    status: SubmissionStatus
    created_at: datetime
    updated_at: datetime


class SubmissionListResponse(BaseModel):
    """Paginated submissions listing."""

    items: list[SubmissionRead]
    pagination: PaginationMeta


class SubmissionStatusResponse(BaseModel):
    """Progress and stage status response for a submission."""

    submission_id: UUID
    status: SubmissionStatus
    job_id: UUID | None = None
    job_status: JobStatus | None = None
    current_stage: JobStage | None = None
    progress: int = Field(ge=0, le=100, default=0)
    error_message: str | None = None
