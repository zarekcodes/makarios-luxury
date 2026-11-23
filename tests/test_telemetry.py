"""Tests for the request timer and the failed-or-slow request log."""

import logging
import re

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app import telemetry
from app.main import app
from app.telemetry import add_request_telemetry

client = TestClient(app)

LOGGER = "makarios.requests"


def bare_app() -> FastAPI:
    """A tiny app with the telemetry and routes that fail, which the real app has none of."""
    test_app = FastAPI()
    add_request_telemetry(test_app)

    @test_app.get("/ok")
    def ok() -> dict[str, str]:
        return {"status": "ok"}

    @test_app.get("/unavailable")
    def unavailable() -> None:
        raise HTTPException(status_code=503)

    @test_app.get("/crash")
    def crash() -> None:
        raise RuntimeError("database went away")

    return test_app


def request_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == LOGGER]


def test_every_response_says_how_long_the_app_took() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert re.fullmatch(r"app;dur=\d+\.\d", response.headers["Server-Timing"])


def test_a_fast_successful_request_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        TestClient(bare_app()).get("/ok")

    assert request_warnings(caplog) == []


def test_a_slow_request_is_logged(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every request is slower than -1 ms, so this one counts as slow.
    monkeypatch.setattr(telemetry, "SLOW_REQUEST_MS", -1)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        TestClient(bare_app()).get("/ok")

    [message] = request_warnings(caplog)
    assert "method=GET path=/ok status=200 duration_ms=" in message


def test_a_server_error_response_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        response = TestClient(bare_app()).get("/unavailable")

    assert response.status_code == 503
    [message] = request_warnings(caplog)
    assert "path=/unavailable status=503" in message


def test_an_uncaught_exception_is_logged_as_a_500(caplog: pytest.LogCaptureFixture) -> None:
    crashing = TestClient(bare_app(), raise_server_exceptions=False)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        response = crashing.get("/crash")

    assert response.status_code == 500
    [message] = request_warnings(caplog)
    assert "path=/crash status=500" in message
