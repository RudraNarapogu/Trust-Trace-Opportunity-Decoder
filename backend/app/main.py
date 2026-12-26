"""FastAPI application entrypoint for TrustTrace."""

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request

from app.api.router import api_v1_router
from app.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.database.session import init_db
from app.schemas.common import RootResponse


def create_app(*, initialize_database: bool = True) -> FastAPI:
    """Construct and configure the TrustTrace FastAPI application."""
    configure_logging(settings.LOG_LEVEL)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if initialize_database:
            init_db()
        yield

    application = FastAPI(
        title=settings.APP_NAME,
        description="Evidence-based digital opportunity verification platform.",
        version=settings.APP_VERSION,
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        incoming_id = request.headers.get("X-Request-ID")
        request_id = incoming_id.strip() if incoming_id else f"req_{uuid4().hex}"
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(application)
    application.include_router(api_v1_router, prefix=settings.API_V1_PREFIX)

    @application.get("/", response_model=RootResponse, tags=["System"])
    async def root() -> RootResponse:
        return RootResponse(
            application=settings.APP_NAME,
            version=settings.APP_VERSION,
            message=f"{settings.APP_NAME} API is running",
            docs="/docs",
        )

    return application


app = create_app()
