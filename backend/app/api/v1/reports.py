"""Verification report retrieval endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.report import ReportRead
from app.services import submissions as submission_service

router = APIRouter(prefix="/reports")


@router.get(
    "/{report_id}",
    response_model=ReportRead,
    summary="Retrieve a specific verification report version",
)
def get_report(
    report_id: UUID,
    db: Session = Depends(get_db),
) -> ReportRead:
    report = submission_service.get_report_or_404(db, report_id)
    return ReportRead.model_validate(report)
