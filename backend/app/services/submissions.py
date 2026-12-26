"""Data-access and business logic for submissions, reports, and sources."""

from uuid import UUID

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import TrustTraceError
from app.models.claim import Claim, ClaimAssessment
from app.models.evidence import AssessmentEvidence, EvidenceItem
from app.models.job import ProcessingJob
from app.models.report import Report
from app.models.source import Source
from app.models.submission import Submission
from app.schemas.claim import ClaimAssessmentRead, ClaimRead, EvidenceRead, RiskFlag
from app.schemas.enums import (
    AuthorityLevel,
    EvidenceRelation,
    InputType,
    JobStage,
    JobStatus,
    SourceType,
    SubmissionStatus,
    TemporalStatus,
    TruthStatus,
)
from app.schemas.submission import SubmissionRead


def to_submission_read(submission: Submission) -> SubmissionRead:
    """Map a Submission ORM model to SubmissionRead without exposing disk paths."""
    return SubmissionRead(
        id=submission.id,
        input_type=InputType(submission.input_type),
        original_text=submission.original_text,
        original_url=submission.original_url,
        has_file=bool(submission.file_path),
        content_hash=submission.content_hash,
        status=SubmissionStatus(submission.status),
        created_at=submission.created_at,
        updated_at=submission.updated_at,
    )


def create_submission_with_job(
    db: Session,
    *,
    input_type: InputType,
    content_hash: str,
    original_text: str | None = None,
    original_url: str | None = None,
    file_path: str | None = None,
) -> tuple[Submission, ProcessingJob]:
    """Persist a new Submission and its initial pending ProcessingJob."""
    submission = Submission(
        input_type=input_type.value,
        original_text=original_text,
        original_url=original_url,
        file_path=file_path,
        content_hash=content_hash,
        status=SubmissionStatus.QUEUED.value,
    )
    db.add(submission)
    db.flush()

    job = ProcessingJob(
        submission_id=submission.id,
        job_status=JobStatus.PENDING.value,
        current_stage=JobStage.INGESTION.value,
        progress=0,
        attempt_count=0,
    )
    db.add(job)
    db.commit()
    db.refresh(submission)
    db.refresh(job)
    return submission, job


def get_submission_or_404(db: Session, submission_id: UUID) -> Submission:
    submission = db.get(Submission, submission_id)
    if submission is None:
        raise TrustTraceError(
            code="SUBMISSION_NOT_FOUND",
            message="No submission exists with the given ID.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"submission_id": str(submission_id)},
        )
    return submission


def list_submissions(
    db: Session,
    *,
    limit: int = 20,
    offset: int = 0,
    submission_status: SubmissionStatus | None = None,
) -> tuple[list[Submission], int]:
    filters = []
    if submission_status is not None:
        filters.append(Submission.status == submission_status.value)

    count_stmt = select(func.count()).select_from(Submission).where(*filters)
    total = int(db.execute(count_stmt).scalar_one())

    items_stmt = (
        select(Submission)
        .where(*filters)
        .order_by(Submission.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list(db.execute(items_stmt).scalars().all())
    return items, total


def get_latest_job(db: Session, submission_id: UUID) -> ProcessingJob | None:
    stmt = (
        select(ProcessingJob)
        .where(ProcessingJob.submission_id == submission_id)
        .order_by(ProcessingJob.created_at.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def queue_reverify_job(db: Session, submission_id: UUID) -> tuple[Submission, ProcessingJob]:
    submission = get_submission_or_404(db, submission_id)
    latest_job = get_latest_job(db, submission_id)
    if latest_job is not None and latest_job.job_status == JobStatus.RUNNING.value:
        raise TrustTraceError(
            code="SUBMISSION_ALREADY_PROCESSING",
            message="Submission already has a running verification job.",
            status_code=status.HTTP_409_CONFLICT,
            details={"submission_id": str(submission_id), "job_id": str(latest_job.id)},
        )

    submission.status = SubmissionStatus.QUEUED.value
    job = ProcessingJob(
        submission_id=submission.id,
        job_status=JobStatus.PENDING.value,
        current_stage=JobStage.INGESTION.value,
        progress=0,
        attempt_count=0,
    )
    db.add(job)
    db.commit()
    db.refresh(submission)
    db.refresh(job)
    return submission, job


def get_submission_claims(db: Session, submission_id: UUID) -> list[ClaimRead]:
    get_submission_or_404(db, submission_id)
    stmt = (
        select(Claim)
        .where(Claim.submission_id == submission_id)
        .options(
            selectinload(Claim.assessments)
            .selectinload(ClaimAssessment.evidence_links)
            .selectinload(AssessmentEvidence.evidence)
            .selectinload(EvidenceItem.source)
        )
        .order_by(Claim.created_at.asc())
    )
    claims = list(db.execute(stmt).scalars().all())
    results: list[ClaimRead] = []

    for claim in claims:
        latest_read: ClaimAssessmentRead | None = None
        if claim.assessments:
            latest = max(claim.assessments, key=lambda a: a.assessed_at)
            evidence_reads = [
                EvidenceRead(
                    evidence_id=link.evidence.id,
                    source_id=link.evidence.source.id,
                    source_type=SourceType(link.evidence.source.source_type),
                    authority_level=AuthorityLevel(link.evidence.source.authority_level),
                    url=link.evidence.source.url,
                    excerpt=link.evidence.excerpt,
                    relation=EvidenceRelation(link.relation),
                    relevance_score=link.relevance_score,
                    page_number=link.evidence.page_number,
                    retrieved_at=link.evidence.retrieved_at,
                )
                for link in latest.evidence_links
            ]
            risk_flags = [RiskFlag(**flag) for flag in (latest.risk_flags or [])]
            latest_read = ClaimAssessmentRead(
                id=latest.id,
                claim_id=latest.claim_id,
                report_id=latest.report_id,
                truth_status=TruthStatus(latest.truth_status),
                temporal_status=TemporalStatus(latest.temporal_status),
                confidence=latest.confidence,
                risk_flags=risk_flags,
                explanation=latest.explanation,
                assessment_method=latest.assessment_method,
                assessed_at=latest.assessed_at,
                evidence=evidence_reads,
            )

        results.append(
            ClaimRead(
                id=claim.id,
                submission_id=claim.submission_id,
                claim_type=claim.claim_type,
                claim_value=claim.claim_value,
                structured_value=claim.structured_value or {},
                extraction_method=claim.extraction_method,
                extraction_confidence=claim.extraction_confidence,
                created_at=claim.created_at,
                latest_assessment=latest_read,
            )
        )

    return results


def get_latest_report_or_error(db: Session, submission_id: UUID) -> Report:
    submission = get_submission_or_404(db, submission_id)
    stmt = (
        select(Report)
        .where(Report.submission_id == submission_id)
        .order_by(Report.version.desc())
        .limit(1)
    )
    report = db.execute(stmt).scalar_one_or_none()
    if report is None:
        if submission.status in {
            SubmissionStatus.QUEUED.value,
            SubmissionStatus.PROCESSING.value,
        }:
            raise TrustTraceError(
                code="REPORT_NOT_READY",
                message="Verification is still in progress; no report is available yet.",
                status_code=status.HTTP_409_CONFLICT,
                details={"submission_id": str(submission_id), "status": submission.status},
            )
        raise TrustTraceError(
            code="REPORT_NOT_FOUND",
            message="No verification report exists for this submission.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"submission_id": str(submission_id)},
        )
    return report


def list_reports_for_submission(db: Session, submission_id: UUID) -> list[Report]:
    get_submission_or_404(db, submission_id)
    stmt = (
        select(Report)
        .where(Report.submission_id == submission_id)
        .order_by(Report.version.desc())
    )
    return list(db.execute(stmt).scalars().all())


def get_report_or_404(db: Session, report_id: UUID) -> Report:
    report = db.get(Report, report_id)
    if report is None:
        raise TrustTraceError(
            code="REPORT_NOT_FOUND",
            message="No report exists with the given ID.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"report_id": str(report_id)},
        )
    return report


def get_source_or_404(db: Session, source_id: UUID) -> Source:
    stmt = (
        select(Source)
        .where(Source.id == source_id)
        .options(selectinload(Source.domain_observations))
    )
    source = db.execute(stmt).scalar_one_or_none()
    if source is None:
        raise TrustTraceError(
            code="SOURCE_NOT_FOUND",
            message="No source exists with the given ID.",
            status_code=status.HTTP_404_NOT_FOUND,
            details={"source_id": str(source_id)},
        )
    return source
