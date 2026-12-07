"""/api/metrics: off unless a token is set, and then only for whoever sends it."""

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app

client = TestClient(app)

TOKEN = "t" * 40


@pytest.fixture
def token_set(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, metrics_token=TOKEN)  # type: ignore[call-arg]
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)


def test_metrics_are_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setitem(app.dependency_overrides, get_settings, lambda: settings)

    response = client.get("/api/metrics", headers={"Authorization": "Bearer "})

    assert response.status_code == 404


@pytest.mark.usefixtures("token_set")
@pytest.mark.parametrize("header", [None, "Bearer wrong", TOKEN, f"Bearer {TOKEN}x"])
def test_metrics_refuse_a_missing_or_wrong_token(header: str | None) -> None:
    headers = {"Authorization": header} if header is not None else {}

    response = client.get("/api/metrics", headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert "makarios_" not in response.text


@pytest.mark.usefixtures("token_set")
def test_metrics_with_the_token_are_in_prometheus_text_format() -> None:
    response = client.get("/api/metrics", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert 'makarios_inquiries_total{outcome="saved"}' in response.text
    assert 'makarios_inquiries_total{outcome="failed"}' in response.text
    assert "makarios_inquiry_save_seconds_bucket" in response.text


def test_metrics_are_not_in_the_api_docs() -> None:
    assert "/api/metrics" not in app.openapi()["paths"]
