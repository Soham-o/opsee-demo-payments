"""Operational plumbing shared by the demo services: settings, logs, metrics, faults, health.

This file is identical in both demo repositories. They are separate repositories on purpose, so
the file is copied rather than published as a package.
"""

import asyncio
import json
import logging
import os
import re
import sys
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    ProcessCollector,
)
from prometheus_client.exposition import generate_latest
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CORRELATION_HEADER = "X-Correlation-ID"
_CORRELATION_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,64}")
correlation_id: ContextVar[str] = ContextVar("correlation_id", default="-")


class FaultMode(StrEnum):
    """Test equipment for recovery exercises. Always `none` in normal use."""

    NONE = "none"
    ERRORS = "errors"  # business endpoints answer 500; health endpoints stay green
    SLOW = "slow"  # business endpoints wait before answering
    UNHEALTHY = "unhealthy"  # health and readiness answer 503


@dataclass(frozen=True)
class RuntimeSettings:
    service: str
    version: str = "0.0.0-dev"
    commit: str = "unknown"
    fault_mode: FaultMode = FaultMode.NONE
    fault_delay_seconds: float = 5.0

    @classmethod
    def from_env(cls, service: str, env: Mapping[str, str] = os.environ) -> "RuntimeSettings":
        """Read settings. An unknown fault mode or bad delay stops the service at startup."""
        delay = float(env.get("FAULT_DELAY_SECONDS", "5"))
        if not 0 <= delay <= 60:
            raise ValueError("FAULT_DELAY_SECONDS must be between 0 and 60")
        return cls(
            service=service,
            version=env.get("APP_VERSION", "0.0.0-dev"),
            commit=env.get("APP_COMMIT", "unknown"),
            fault_mode=FaultMode(env.get("FAULT_MODE", "none")),
            fault_delay_seconds=delay,
        )


class ServiceError(Exception):
    """An error with a stable code that is safe to show to a client."""

    def __init__(
        self,
        status: int,
        code: str,
        detail: str,
        *,
        extra: Mapping[str, Any] | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail
        self.extra, self.retry_after = dict(extra or {}), retry_after


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self._service = service

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(),
            "service": self._service,
            "event": record.getMessage(),
            "correlation_id": correlation_id.get(),
        }
        entry.update(getattr(record, "fields", {}))
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(service: str) -> logging.Logger:
    logger = logging.getLogger(service)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def error_response(status: int, code: str, detail: str, **extra: Any) -> JSONResponse:
    body = {"code": code, "detail": detail, "correlation_id": correlation_id.get(), **extra}
    return JSONResponse(body, status_code=status)


class RequestMiddleware:
    """Correlation ID, access log, metrics, and a safe answer for unexpected errors."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        logger: logging.Logger,
        requests: Counter,
        duration: Histogram,
        settings: RuntimeSettings,
    ) -> None:
        self._app, self._logger, self._settings = app, logger, settings
        self._requests, self._duration = requests, duration

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        given = Headers(scope=scope).get(CORRELATION_HEADER, "")
        # Only accept safe characters: the value is written to logs.
        current = given if _CORRELATION_PATTERN.fullmatch(given) else str(uuid.uuid4())
        token = correlation_id.set(current)
        started, status = time.perf_counter(), 0

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers[CORRELATION_HEADER] = current
                if self._settings.fault_mode is not FaultMode.NONE:
                    headers["X-Opsee-Fault-Mode"] = self._settings.fault_mode.value
            await send(message)

        try:
            await self._app(scope, receive, send_with_headers)
        except Exception:
            self._logger.exception("request.failed")
            if status:  # the response already started, so it cannot be replaced
                raise
            response = error_response(500, "internal_error", "Unexpected error")
            await response(scope, receive, send_with_headers)
        finally:
            elapsed = time.perf_counter() - started
            # The route template, never the raw path: IDs in labels would grow without limit.
            route = getattr(scope.get("route"), "path", "unmatched")
            method = scope["method"] if scope["method"] in _KNOWN_METHODS else "OTHER"
            self._requests.labels(method, route, str(status)).inc()
            self._duration.labels(method, route).observe(elapsed)
            if route not in _QUIET_ROUTES or status >= 500:
                fields = {
                    "method": method,
                    "route": route,
                    "status": status,
                    "duration_ms": round(elapsed * 1000, 1),
                }
                self._logger.info("request.completed", extra={"fields": fields})
            correlation_id.reset(token)


_KNOWN_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
_QUIET_ROUTES = {"/healthz", "/readyz", "/metrics"}


def fault_gate(settings: RuntimeSettings) -> Any:
    """Dependency for business routes only. Does nothing unless a fault mode was set."""

    async def apply_fault() -> None:
        if settings.fault_mode is FaultMode.SLOW:
            await asyncio.sleep(settings.fault_delay_seconds)
        elif settings.fault_mode is FaultMode.ERRORS:
            raise ServiceError(500, "injected_fault", "Deliberate test failure (FAULT_MODE=errors)")

    return apply_fault


def create_base_app(settings: RuntimeSettings, *, title: str, lifespan: Any = None) -> FastAPI:
    """An app with /healthz, /readyz, /version and /metrics, ready for business routes."""
    logger = configure_logging(settings.service)
    registry = CollectorRegistry()
    ProcessCollector(registry=registry)  # memory, CPU and open files of this process
    requests = Counter(
        "http_requests_total", "HTTP requests", ["method", "route", "status"], registry=registry
    )
    duration = Histogram(
        "http_request_duration_seconds", "HTTP latency", ["method", "route"], registry=registry
    )
    info = Gauge("app_info", "Build", ["service", "version", "commit"], registry=registry)
    info.labels(settings.service, settings.version, settings.commit).set(1)
    fault = Gauge("app_fault_injection_enabled", "1 if a test fault is on", registry=registry)
    fault.set(settings.fault_mode is not FaultMode.NONE)

    @asynccontextmanager
    async def run(app: FastAPI) -> AsyncIterator[None]:
        logger.info("service.started", extra={"fields": {"version": settings.version}})
        if settings.fault_mode is not FaultMode.NONE:
            fields = {"fault_mode": settings.fault_mode.value}
            logger.warning("fault_injection.enabled", extra={"fields": fields})
        if lifespan is None:
            yield
        else:
            async with lifespan(app):
                yield

    app = FastAPI(title=title, version="1", lifespan=run)
    app.state.logger, app.state.registry = logger, registry
    app.add_middleware(
        RequestMiddleware, logger=logger, requests=requests, duration=duration, settings=settings
    )

    @app.exception_handler(ServiceError)
    async def on_service_error(_: Request, error: ServiceError) -> JSONResponse:
        response = error_response(error.status, error.code, error.detail, **error.extra)
        if error.retry_after is not None:
            response.headers["Retry-After"] = str(error.retry_after)
        return response

    def health() -> JSONResponse:
        if settings.fault_mode is FaultMode.UNHEALTHY:
            return JSONResponse({"status": "unhealthy", "reason": "injected"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @app.get("/healthz", tags=["operations"])
    async def healthz() -> JSONResponse:
        """The process is alive."""
        return health()

    @app.get("/readyz", tags=["operations"])
    async def readyz() -> JSONResponse:
        """This service can take traffic. Other services are deliberately not checked."""
        return health()

    @app.get("/version", tags=["operations"])
    async def version() -> dict[str, str]:
        return {
            "service": settings.service,
            "version": settings.version,
            "commit": settings.commit,
            "fault_mode": settings.fault_mode.value,
        }

    @app.get("/metrics", tags=["operations"], include_in_schema=False)
    async def metrics() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    return app
