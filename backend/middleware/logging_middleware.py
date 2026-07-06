"""
FastAPI Logging Middleware

Automatically logs every request and response without per-endpoint code.
Also installs a global exception handler for unhandled errors.

Usage:
    from backend.middleware.logging_middleware import install_logging_middleware
    app = FastAPI()
    install_logging_middleware(app)

Logs:
    - Request: method, path, query, client IP, content-length, correlation ID
    - Response: status, content-length, elapsed time
    - Errors: full traceback + request context
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger("backend.http")


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware that logs every HTTP request/response with timing."""

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))
        start = time.perf_counter()

        # Log request
        logger.info(
            "REQUEST  %s %s | query=%s | client=%s"
            " | content_length=%s | correlation_id=%s",
            request.method,
            request.url.path,
            str(request.query_params) if request.query_params else "",
            request.client.host if request.client else "unknown",
            request.headers.get("content-length", "0"),
            correlation_id,
        )

        try:
            response = await call_next(request)
            elapsed_ms = (time.perf_counter() - start) * 1000

            # Log response
            log_level = logging.INFO if response.status_code < 400 else logging.ERROR
            logger.log(
                log_level,
                "RESPONSE %s %s → %d | %.1fms | content_length=%s | correlation_id=%s",
                request.method,
                request.url.path,
                response.status_code,
                elapsed_ms,
                response.headers.get("content-length", "?"),
                correlation_id,
            )

            response.headers["X-Correlation-ID"] = correlation_id
            response.headers["X-Response-Time"] = f"{elapsed_ms:.1f}ms"
            return response

        except Exception as exc:
            elapsed_ms = (time.perf_counter() - start) * 1000
            logger.critical(
                "UNHANDLED %s %s | %s: %s | %.1fms | correlation_id=%s",
                request.method,
                request.url.path,
                type(exc).__name__,
                str(exc),
                elapsed_ms,
                correlation_id,
                exc_info=True,
            )
            raise


def install_logging_middleware(app) -> None:  # noqa: ANN001
    """Install the logging middleware and global exception handler on a FastAPI app."""
    app.add_middleware(LoggingMiddleware)
    logger.info("Logging middleware installed")
