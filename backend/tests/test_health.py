"""Milestone 1 smoke and contract tests for the TrustTrace API foundation."""

from fastapi.testclient import TestClient

from app.config import settings
from app.core.exceptions import TrustTraceError
from app.main import create_app


def _make_client() -> TestClient:
    return TestClient(create_app())


def test_root_endpoint() -> None:
    client = _make_client()
    response = client.get("/")

    assert response.status_code == 200
    assert "X-Request-ID" in response.headers
    data = response.json()
    assert data["application"] == settings.APP_NAME
    assert data["version"] == settings.APP_VERSION
    assert data["docs"] == "/docs"


def test_health_endpoint() -> None:
    client = _make_client()
    response = client.get(f"{settings.API_V1_PREFIX}/health")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["application"] == settings.APP_NAME
    assert data["environment"] == settings.APP_ENV
    assert data["version"] == settings.APP_VERSION
    assert data["timestamp"].endswith("+00:00")


def test_request_id_echoed_when_provided() -> None:
    client = _make_client()
    response = client.get(
        f"{settings.API_V1_PREFIX}/health",
        headers={"X-Request-ID": "req_custom_test_123"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req_custom_test_123"


def test_not_found_uses_standard_error_envelope() -> None:
    client = _make_client()
    response = client.get(f"{settings.API_V1_PREFIX}/does-not-exist")

    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    error = body["error"]
    assert error["code"] == "NOT_FOUND"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert isinstance(error["message"], str)


def test_domain_error_uses_standard_error_envelope() -> None:
    app = create_app()

    @app.get("/_test/error")
    async def trigger_error() -> None:
        raise TrustTraceError(
            code="SAMPLE_DOMAIN_ERROR",
            message="Simulated domain error.",
            status_code=409,
            details={"field": "url"},
        )

    client = TestClient(app)
    response = client.get("/_test/error")

    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "SAMPLE_DOMAIN_ERROR"
    assert body["error"]["message"] == "Simulated domain error."
    assert body["error"]["details"] == {"field": "url"}
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]


def test_openapi_schema_available() -> None:
    client = _make_client()
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert schema["info"]["title"] == settings.APP_NAME
    assert f"{settings.API_V1_PREFIX}/health" in schema["paths"]


def test_validation_error_uses_standard_error_envelope() -> None:
    client = _make_client()
    response = client.get(f"{settings.API_V1_PREFIX}/submissions/not-a-uuid")

    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]
