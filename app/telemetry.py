"""Request telemetry: how long each request took, and a log line when one goes wrong.

Two signals, both cheap enough to run on every request:

- A timer. Every response carries a `Server-Timing` header with the time the app
  spent on it, which shows up in the browser's network panel next to the
  network time. It answers "is the app slow, or the connection?"
- A log line. A request that fails (5xx, or an exception nothing caught) or takes
  longer than SLOW_REQUEST_MS is logged at WARNING on `makarios.requests`, so it
  lands in Railway's logs. Ordinary fast requests aren't logged: the server's
  access log already lists them, and a warning that fires on every request is
  one nobody reads.
"""

import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

request_log = logging.getLogger("makarios.requests")

# Slow enough that a buyer on a phone notices. Pages here do one or two small
# queries and normally finish in a few milliseconds.
SLOW_REQUEST_MS = 500


def add_request_telemetry(app: FastAPI) -> None:
    @app.middleware("http")
    async def time_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # The server turns this into a 500 after it leaves here, so log it
            # as one: from the buyer's side that's what it is.
            log_request(request, 500, elapsed_ms(start))
            raise
        duration = elapsed_ms(start)
        response.headers["Server-Timing"] = f"app;dur={duration:.1f}"
        if response.status_code >= 500 or duration > SLOW_REQUEST_MS:
            log_request(request, response.status_code, duration)
        return response


def elapsed_ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def log_request(request: Request, status: int, duration_ms: float) -> None:
    request_log.warning(
        "request method=%s path=%s status=%d duration_ms=%.1f",
        request.method,
        request.url.path,
        status,
        duration_ms,
    )
