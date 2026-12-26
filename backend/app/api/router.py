"""Versioned API router aggregation."""

from fastapi import APIRouter

from app.api.v1 import health, reports, sources, submissions

api_v1_router = APIRouter()
api_v1_router.include_router(health.router, tags=["System"])
api_v1_router.include_router(submissions.router, tags=["Submissions"])
api_v1_router.include_router(reports.router, tags=["Reports"])
api_v1_router.include_router(sources.router, tags=["Sources"])
