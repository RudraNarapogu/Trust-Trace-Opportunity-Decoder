"""Lightweight JobRunner resolving all 4 input types and persisting versioned reports."""

import logging
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import BackgroundTasks
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database.base import utc_now
from app.database.session import SessionLocal
from app.models.claim import Claim, ClaimAssessment
from app.models.domain_observation import DomainObservation
from app.models.evidence import AssessmentEvidence, EvidenceItem
from app.models.job import ProcessingJob
from app.models.report import Report
from app.models.source import Source
from app.models.submission import Submission
from app.schemas.enums import ClaimType, InputType, JobStage, JobStatus, SubmissionStatus
from app.services.discovery.brave import build_search_provider_from_settings
from app.services.discovery.providers import SearchProvider
from app.services.extraction.claims import claims_by_type, extract_claims
from app.services.ingestion.fetcher import SafeURLFetcher
from app.services.ingestion.resolver import (
    ExtractionFailedError,
    OCRExtractor,
    PDFExtractor,
    ResolvedSubmissionContent,
    resolve_submission_content,
)
from app.services.normalization.text import canonicalize_url, extract_registrable_domain_hint
from app.services.pipeline import verify_announcement
from app.services.reporting.generator import ENGINE_VERSION
from app.services.source_registry.registry import build_default_registry

logger = logging.getLogger(__name__)


class JobRunner(Protocol):
    """Contract for scheduling asynchronous verification jobs."""

    def enqueue(
        self,
        *,
        submission_id: UUID,
        job_id: UUID,
        background_tasks: BackgroundTasks,
    ) -> None: ...


def _persist_report_graph(
    db: Session,
    submission: Submission,
    report_payload: dict[str, object],
    resolved: ResolvedSubmissionContent,
) -> Report:
    prev_report = db.execute(
        select(Report)
        .where(Report.submission_id == submission.id)
        .order_by(Report.version.desc())
        .limit(1)
    ).scalar_one_or_none()

    next_version = (prev_report.version + 1) if prev_report else 1
    report = Report(
        submission_id=submission.id,
        previous_report_id=prev_report.id if prev_report else None,
        version=next_version,
        engine_version=str(report_payload.get("engine_version", ENGINE_VERSION)),
        risk_score=int(report_payload["risk_score"]),
        evidence_confidence=float(report_payload["evidence_confidence"]),
        verdict=str(report_payload["verdict"]),
        report_data=report_payload,
    )
    db.add(report)
    db.flush()

    source_cache: dict[str, Source] = {}

    def get_or_create_source(url: str, source_type: str, authority_level: str) -> Source:
        canon = canonicalize_url(url)
        if canon in source_cache:
            return source_cache[canon]
        existing = db.execute(
            select(Source).where(Source.canonical_url == canon).limit(1)
        ).scalar_one_or_none()
        if existing is not None:
            source_cache[canon] = existing
            return existing
        domain = extract_registrable_domain_hint(urlsplit(url).hostname or "")
        src = Source(
            url=url,
            canonical_url=canon,
            domain=domain,
            source_type=source_type,
            authority_level=authority_level,
        )
        db.add(src)
        db.flush()
        source_cache[canon] = src
        return src

    # Persist domain observation (with live fetch metadata when URL submission was fetched)
    dom = report_payload.get("domain_observation")
    fetched = resolved.fetched_page
    if fetched is not None:
        src = get_or_create_source(fetched.final_url, "unknown", "tier_5_unknown")
        db.add(
            DomainObservation(
                source_id=src.id,
                domain=fetched.domain,
                final_url=fetched.final_url,
                http_status=fetched.http_status,
                redirect_chain=list(fetched.redirect_chain),
                observation_data=dom if isinstance(dom, dict) else {},
            )
        )
    elif isinstance(dom, dict) and dom.get("url"):
        src = get_or_create_source(str(dom["url"]), "unknown", "tier_5_unknown")
        db.add(
            DomainObservation(
                source_id=src.id,
                domain=str(dom.get("registrable_domain", "")),
                final_url=str(dom.get("url")),
                http_status=None,
                redirect_chain=[],
                observation_data=dom,
            )
        )

    # Reuse matching Claim rows across re-verifications so report versions share claim history.
    existing_claims = db.execute(
        select(Claim).where(Claim.submission_id == submission.id)
    ).scalars().all()
    claim_index: dict[tuple[str, str], Claim] = {
        (c.claim_type, c.claim_value): c for c in existing_claims
    }

    observed_source_ids: set[UUID] = set()
    for item in report_payload.get("claims", []):  # type: ignore[union-attr]
        key = (str(item["type"]), str(item["submitted_value"]))
        claim = claim_index.get(key)
        if claim is None:
            claim = Claim(
                submission_id=submission.id,
                claim_type=key[0],
                claim_value=key[1],
                structured_value=dict(item.get("structured_value", {})),
                extraction_method=resolved.method,
                extraction_confidence=0.9,
            )
            db.add(claim)
            db.flush()
            claim_index[key] = claim

        assessment = ClaimAssessment(
            claim_id=claim.id,
            report_id=report.id,
            truth_status=str(item["truth_status"]),
            temporal_status=str(item["temporal_status"]),
            confidence=float(item["confidence"]),
            risk_flags=[],
            explanation=str(item["explanation"]),
            assessment_method="rule_based_v1",
        )
        db.add(assessment)
        db.flush()

        # Persist one DomainObservation per discovered source fetched via SafeURLFetcher
        for ev in item.get("evidence", []):
            src = get_or_create_source(
                str(ev["url"]),
                str(ev.get("source_type", "unknown")),
                str(ev.get("authority_level", "tier_5_unknown")),
            )
            if (
                ev.get("fetched_via_safe_layer")
                and ev.get("http_status") is not None
                and src.id not in observed_source_ids
            ):
                observed_source_ids.add(src.id)
                db.add(
                    DomainObservation(
                        source_id=src.id,
                        domain=src.domain,
                        final_url=str(ev.get("final_url") or ev["url"]),
                        http_status=int(ev["http_status"]),
                        redirect_chain=list(ev.get("redirect_chain", [])),
                        observation_data={
                            "provider_name": ev.get("provider_name"),
                            "query_category": ev.get("query_category"),
                            "rank_score": ev.get("rank_score"),
                            "is_stale": ev.get("is_stale"),
                        },
                    )
                )
            content_hash = str(ev["content_hash"])
            evidence_row = db.execute(
                select(EvidenceItem)
                .where(
                    EvidenceItem.source_id == src.id,
                    EvidenceItem.content_hash == content_hash,
                )
                .limit(1)
            ).scalar_one_or_none()
            if evidence_row is None:
                evidence_row = EvidenceItem(
                    source_id=src.id,
                    excerpt=str(ev["excerpt"]),
                    content_hash=content_hash,
                )
                db.add(evidence_row)
                db.flush()

            db.add(
                AssessmentEvidence(
                    assessment_id=assessment.id,
                    evidence_id=evidence_row.id,
                    relation=str(ev["relation"]),
                    relevance_score=float(ev.get("relevance_score", 0.0)),
                )
            )

    return report


def _mark_job_failed(
    db: Session,
    job_id: UUID,
    submission_id: UUID,
    error_message: str,
) -> None:
    db.rollback()
    job = db.get(ProcessingJob, job_id)
    submission = db.get(Submission, submission_id)
    if job is not None:
        job.job_status = JobStatus.FAILED.value
        job.error_message = error_message
        job.completed_at = utc_now()
    if submission is not None:
        submission.status = SubmissionStatus.FAILED.value
    db.commit()


def execute_verification_job(
    submission_id: UUID,
    job_id: UUID,
    session_factory: sessionmaker[Session] = SessionLocal,
    search_provider: SearchProvider | None = None,
    fetcher: SafeURLFetcher | None = None,
    pdf_extractor: PDFExtractor | None = None,
    ocr_extractor: OCRExtractor | None = None,
    upload_dir: str | None = None,
) -> None:
    """Execute the full verification pipeline for any input type.

    Invariant: failed extraction (or empty extracted text) ALWAYS transitions
    both the job and submission to `failed`, never `succeeded`/`completed`.
    """
    db = session_factory()
    try:
        job = db.get(ProcessingJob, job_id)
        submission = db.get(Submission, submission_id)
        if job is None or submission is None:
            logger.warning(
                "Skipping missing job/submission [job_id=%s submission_id=%s]",
                job_id,
                submission_id,
            )
            return

        job.job_status = JobStatus.RUNNING.value
        job.current_stage = JobStage.EXTRACTION.value
        job.progress = 20
        job.attempt_count += 1
        job.started_at = utc_now()
        submission.status = SubmissionStatus.PROCESSING.value
        db.commit()

        # Resolve text from text / URL / PDF / image — raises on failure or empty output.
        active_fetcher = fetcher or SafeURLFetcher(
            timeout_seconds=settings.FETCH_TIMEOUT_SECONDS,
            max_redirects=settings.FETCH_MAX_REDIRECTS,
            max_bytes=settings.FETCH_MAX_BYTES,
            user_agent=settings.USER_AGENT,
        )
        default_pdf = pdf_extractor or (
            lambda path: __import__(
                "app.services.extraction.pdf", fromlist=["extract_pdf_text"]
            ).extract_pdf_text(
                path,
                max_pages=settings.PDF_MAX_PAGES,
                max_pixels=settings.IMAGE_MAX_PIXELS,
                ocr_timeout_seconds=settings.OCR_TIMEOUT_SECONDS,
                tesseract_cmd=settings.TESSERACT_CMD,
            )
        )
        default_ocr = ocr_extractor or (
            lambda path: __import__(
                "app.services.extraction.ocr", fromlist=["extract_image_text"]
            ).extract_image_text(
                path,
                max_pixels=settings.IMAGE_MAX_PIXELS,
                timeout_seconds=settings.OCR_TIMEOUT_SECONDS,
                tesseract_cmd=settings.TESSERACT_CMD,
            )
        )
        resolved = resolve_submission_content(
            input_type=InputType(submission.input_type),
            original_text=submission.original_text,
            original_url=submission.original_url,
            file_path=submission.file_path,
            upload_dir=upload_dir or settings.UPLOAD_DIR,
            fetcher=active_fetcher,
            pdf_extractor=default_pdf,
            ocr_extractor=default_ocr,
        )

        job.current_stage = JobStage.VERIFICATION.value
        job.progress = 65
        db.commit()

        max_ver = db.execute(
            select(func.coalesce(func.max(Report.version), 0)).where(
                Report.submission_id == submission.id
            )
        ).scalar_one()

        org_registry = build_default_registry()
        extracted_preview = claims_by_type(extract_claims(resolved.text))
        claimed_org = (
            extracted_preview[ClaimType.ORGANIZATION].claim_value
            if ClaimType.ORGANIZATION in extracted_preview
            else None
        )
        active_provider = search_provider or build_search_provider_from_settings(
            settings,
            registry=org_registry,
            claimed_org=claimed_org,
        )
        report_payload = verify_announcement(
            resolved.text,
            source_url=resolved.source_url,
            https_downgraded=bool(resolved.fetched_page and resolved.fetched_page.https_downgraded),
            search_provider=active_provider,
            fetcher=active_fetcher,
            fetch_discovered_pages=bool(settings.DISCOVERY_FETCH_PAGES and search_provider is None),
            max_queries=settings.DISCOVERY_MAX_QUERIES,
            max_results_per_query=settings.DISCOVERY_MAX_RESULTS_PER_QUERY,
            max_pages_to_fetch=settings.DISCOVERY_MAX_PAGES_TO_FETCH,
            stale_after_days=settings.EVIDENCE_STALE_DAYS,
            registry=org_registry,
            submission_id=str(submission.id),
            version=int(max_ver) + 1,
        )
        report_payload["extraction_method"] = resolved.method
        _persist_report_graph(db, submission, report_payload, resolved)

        job.current_stage = JobStage.REPORTING.value
        job.progress = 100
        job.job_status = JobStatus.SUCCEEDED.value
        job.completed_at = utc_now()
        submission.status = SubmissionStatus.COMPLETED.value
        db.commit()
    except ExtractionFailedError as exc:
        logger.warning(
            "Extraction failed [job_id=%s submission_id=%s code=%s]: %s",
            job_id,
            submission_id,
            exc.code,
            exc.message,
        )
        _mark_job_failed(db, job_id, submission_id, f"[{exc.code}] {exc.message}")
    except Exception as exc:
        logger.exception(
            "Verification job failed [job_id=%s submission_id=%s]",
            job_id,
            submission_id,
            exc_info=exc,
        )
        _mark_job_failed(db, job_id, submission_id, str(exc))
    finally:
        db.close()


class BackgroundTaskJobRunner:
    """Default local JobRunner backed by FastAPI BackgroundTasks."""

    def __init__(
        self,
        session_factory: sessionmaker[Session] = SessionLocal,
        search_provider: SearchProvider | None = None,
        fetcher: SafeURLFetcher | None = None,
        pdf_extractor: PDFExtractor | None = None,
        ocr_extractor: OCRExtractor | None = None,
        upload_dir: str | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._search_provider = search_provider
        self._fetcher = fetcher
        self._pdf_extractor = pdf_extractor
        self._ocr_extractor = ocr_extractor
        self._upload_dir = upload_dir

    def enqueue(
        self,
        *,
        submission_id: UUID,
        job_id: UUID,
        background_tasks: BackgroundTasks,
    ) -> None:
        background_tasks.add_task(
            execute_verification_job,
            submission_id,
            job_id,
            self._session_factory,
            self._search_provider,
            self._fetcher,
            self._pdf_extractor,
            self._ocr_extractor,
            self._upload_dir,
        )


def get_job_runner() -> JobRunner:
    """FastAPI dependency returning the active JobRunner implementation."""
    return BackgroundTaskJobRunner()
