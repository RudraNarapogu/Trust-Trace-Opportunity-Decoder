"""Shared Pytest fixtures providing an isolated temporary SQLite database."""

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database.base import Base
from app.database.session import get_db
from app.main import create_app
from app.workers.runner import BackgroundTaskJobRunner, get_job_runner


@pytest.fixture()
def test_db_factory(tmp_path: Path) -> Generator[sessionmaker[Session], None, None]:
    import app.models  # noqa: F401

    db_file = tmp_path / "test_trusttrace.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
        class_=Session,
    )
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture()
def client(
    test_db_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[TestClient, None, None]:
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(upload_dir))

    app = create_app(initialize_database=False)

    def _override_get_db() -> Generator[Session, None, None]:
        db = test_db_factory()
        try:
            yield db
        finally:
            db.close()

    def _override_job_runner() -> BackgroundTaskJobRunner:
        return BackgroundTaskJobRunner(session_factory=test_db_factory)

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_job_runner] = _override_job_runner

    with TestClient(app) as test_client:
        yield test_client
