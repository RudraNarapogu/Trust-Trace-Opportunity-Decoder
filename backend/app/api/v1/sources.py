"""Source metadata and domain observation endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.source import SourceRead
from app.services import submissions as submission_service

router = APIRouter(prefix="/sources")


@router.get(
    "/{source_id}",
    response_model=SourceRead,
    summary="Retrieve source metadata and domain observations",
)
def get_source(
    source_id: UUID,
    db: Session = Depends(get_db),
) -> SourceRead:
    source = submission_service.get_source_or_404(db, source_id)
    return SourceRead.model_validate(source)
