"""Submission creation, inspection, status, history, and reverify endpoints."""

from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Query,
    UploadFile,
    status,
)
from sqlalchemy.orm import Session

from app.core.exceptions import TrustTraceError
from app.database.session import get_db
from app.schemas.claim import ClaimRead
from app.schemas.common import PaginationMeta
from app.schemas.enums import InputType, JobStage, JobStatus, SubmissionStatus
from app.schemas.report import ReportListResponse, ReportRead, ReportVersionSummary
from app.schemas.submission import (
    SubmissionCreateResponse,
    SubmissionListResponse,
    SubmissionRead,
    SubmissionStatusResponse,
)
from app.services import submissions as submission_service
from app.services.ingestion.service import (
    save_upload_safely,
    sha256_text,
    validate_submission_url,
)
from app.workers.runner import JobRunner, get_job_runner

router = APIRouter(prefix="/submissions")


@router.post(
    "",
    response_model=SubmissionCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit an opportunity for verification",
)
async def create_submission(
    background_tasks: BackgroundTasks,
    input_type: InputType = Form(...),
    text: str | None = Form(default=None),
    url: str | None = Form(default=None),
    file: UploadFile | None = File(default=None),
    db: Session = Depends(get_db),
    job_runner: JobRunner = Depends(get_job_runner),
) -> SubmissionCreateResponse:
    original_text: str | None = None
    original_url: str | None = None
    file_path: str | None = None

    if input_type == InputType.TEXT:
        if not text or not text.strip():
            raise TrustTraceError(
                code="MISSING_TEXT",
                message="Field 'text' is required when input_type is 'text'.",
                status_code=422,
            )
        original_text = text.strip()
        content_hash = sha256_text(original_text)

    elif input_type == InputType.URL:
        if not url or not url.strip():
            raise TrustTraceError(
                code="MISSING_URL",
                message="Field 'url' is required when input_type is 'url'.",
                status_code=422,
            )
        original_url = validate_submission_url(url)
        content_hash = sha256_text(original_url)

    elif input_type in {InputType.PDF, InputType.IMAGE}:
        if file is None:
            raise TrustTraceError(
                code="MISSING_FILE",
                message=f"Field 'file' is required when input_type is '{input_type.value}'.",
                status_code=422,
            )
        file_path, content_hash = await save_upload_safely(file, input_type)

    else:
        raise TrustTraceError(
            code="UNSUPPORTED_INPUT_TYPE",
            message=f"Unsupported input_type '{input_type}'.",
            status_code=422,
        )

    submission, job = submission_service.create_submission_with_job(
        db,
        input_type=input_type,
        content_hash=content_hash,
        original_text=original_text,
        original_url=original_url,
        file_path=file_path,
    )
    job_runner.enqueue(
        submission_id=submission.id,
        job_id=job.id,
        background_tasks=background_tasks,
    )

    return SubmissionCreateResponse(
        submission_id=submission.id,
        job_id=job.id,
        status=SubmissionStatus(submission.status),
        message="Submission received successfully",
    )


@router.get(
    "",
    response_model=SubmissionListResponse,
    summary="List submissions with pagination",
)
def list_submissions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    status_filter: SubmissionStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> SubmissionListResponse:
    items, total = submission_service.list_submissions(
        db,
        limit=limit,
        offset=offset,
        submission_status=status_filter,
    )
    return SubmissionListResponse(
        items=[submission_service.to_submission_read(item) for item in items],
        pagination=PaginationMeta(total=total, limit=limit, offset=offset),
    )


@router.get(
    "/{submission_id}",
    response_model=SubmissionRead,
    summary="Retrieve a single submission",
)
def get_submission(
    submission_id: UUID,
    db: Session = Depends(get_db),
) -> SubmissionRead:
    submission = submission_service.get_submission_or_404(db, submission_id)
    return submission_service.to_submission_read(submission)


@router.get(
    "/{submission_id}/status",
    response_model=SubmissionStatusResponse,
    summary="Check processing status of a submission",
)
def get_submission_status(
    submission_id: UUID,
    db: Session = Depends(get_db),
) -> SubmissionStatusResponse:
    submission = submission_service.get_submission_or_404(db, submission_id)
    job = submission_service.get_latest_job(db, submission_id)
    return SubmissionStatusResponse(
        submission_id=submission.id,
        status=SubmissionStatus(submission.status),
        job_id=job.id if job else None,
        job_status=JobStatus(job.job_status) if job else None,
        current_stage=JobStage(job.current_stage) if job else None,
        progress=job.progress if job else 0,
        error_message=job.error_message if job else None,
    )


@router.get(
    "/{submission_id}/claims",
    response_model=list[ClaimRead],
    summary="List extracted claims and latest assessments",
)
def get_submission_claims(
    submission_id: UUID,
    db: Session = Depends(get_db),
) -> list[ClaimRead]:
    return submission_service.get_submission_claims(db, submission_id)


@router.get(
    "/{submission_id}/report",
    response_model=ReportRead,
    summary="Retrieve the latest verification report for a submission",
)
def get_submission_report(
    submission_id: UUID,
    db: Session = Depends(get_db),
) -> ReportRead:
    report = submission_service.get_latest_report_or_error(db, submission_id)
    return ReportRead.model_validate(report)


@router.get(
    "/{submission_id}/reports",
    response_model=ReportListResponse,
    summary="List all versioned verification reports for a submission",
)
def list_submission_reports(
    submission_id: UUID,
    db: Session = Depends(get_db),
) -> ReportListResponse:
    reports = submission_service.list_reports_for_submission(db, submission_id)
    return ReportListResponse(
        submission_id=submission_id,
        items=[ReportVersionSummary.model_validate(r) for r in reports],
    )


@router.post(
    "/{submission_id}/reverify",
    response_model=SubmissionCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger a fresh verification run and report version",
)
def reverify_submission(
    submission_id: UUID,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    job_runner: JobRunner = Depends(get_job_runner),
) -> SubmissionCreateResponse:
    submission, job = submission_service.queue_reverify_job(db, submission_id)
    job_runner.enqueue(
        submission_id=submission.id,
        job_id=job.id,
        background_tasks=background_tasks,
    )
    return SubmissionCreateResponse(
        submission_id=submission.id,
        job_id=job.id,
        status=SubmissionStatus(submission.status),
        message="Re-verification job queued successfully",
    )
