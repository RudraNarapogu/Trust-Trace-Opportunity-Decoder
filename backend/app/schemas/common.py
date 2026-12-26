"""Shared Pydantic schemas used across API endpoints."""

from typing import Any

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error body returned on 4xx/5xx responses."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    request_id: str


class ErrorResponse(BaseModel):
    """Standard error envelope."""

    error: ErrorDetail


class PaginationMeta(BaseModel):
    """Pagination metadata returned on list endpoints."""

    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: str
    application: str
    environment: str
    version: str
    timestamp: str


class RootResponse(BaseModel):
    """Root endpoint banner schema."""

    application: str
    version: str
    message: str
    docs: str
