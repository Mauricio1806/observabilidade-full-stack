"""
Structured JSON logger with automatic trace/span correlation.
Emits one JSON line per record with trace_id/span_id injected for Loki + Tempo correlation.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from datetime import UTC, datetime
from typing import Any

from opentelemetry import trace

from src.config import ENV, LOG_JSON, LOG_LEVEL, OTEL_SERVICE_NAME


class TraceContextFilter(logging.Filter):
    """Injects the current OTel trace_id + span_id into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = trace.get_current_span().get_span_context()
        if ctx and ctx.is_valid:
            record.trace_id = format(ctx.trace_id, "032x")
            record.span_id  = format(ctx.span_id,  "016x")
        else:
            record.trace_id = "0" * 32
            record.span_id  = "0" * 16
        return True


class JsonFormatter(logging.Formatter):
    """Formatter that emits one JSON object per record (Loki-friendly)."""

    _RESERVED = {
        "name","msg","args","levelname","levelno","pathname","filename",
        "module","exc_info","exc_text","stack_info","lineno","funcName",
        "created","msecs","relativeCreated","thread","threadName",
        "processName","process","getMessage","message","asctime",
    }

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts":       datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level":    record.levelname,
            "logger":   record.name,
            "message":  record.getMessage(),
            "service":  OTEL_SERVICE_NAME,
            "env":      ENV,
            "trace_id": getattr(record, "trace_id", None),
            "span_id":  getattr(record, "span_id", None),
        }
        # Extra fields passed via `logger.info("msg", extra={...})`
        for key, val in record.__dict__.items():
            if key not in self._RESERVED and key not in payload:
                payload[key] = val
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


def get_logger(name: str) -> logging.Logger:
    """Return a configured, idempotent logger. Safe to call many times.

    Any collisions between caller-provided ``extra=`` keys and LogRecord
    reserved names (``name``, ``message``, ``msg``, ...) are automatically
    prefixed with ``x_`` so callers can log arbitrary dicts safely.
    """
    root = logging.getLogger()
    if not getattr(root, "_configured", False):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(
            JsonFormatter() if LOG_JSON
            else logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        handler.addFilter(TraceContextFilter())
        root.handlers = [handler]
        root.setLevel(LOG_LEVEL)
        root._configured = True  # type: ignore[attr-defined]
    return _SafeAdapter(logging.getLogger(name), {})


# Names reserved by LogRecord — passing them via `extra=` raises KeyError.
# We prefix any collision with 'x_' to keep the data without breaking logging.
_RESERVED_LOGRECORD_KEYS = {
    "name","msg","args","levelname","levelno","pathname","filename","module",
    "exc_info","exc_text","stack_info","lineno","funcName","created","msecs",
    "relativeCreated","thread","threadName","processName","process","message",
    "asctime",
}


def _safe_extra(extra: dict[str, Any] | None) -> dict[str, Any]:
    if not extra:
        return {}
    return {
        (f"x_{k}" if k in _RESERVED_LOGRECORD_KEYS else k): v
        for k, v in extra.items()
    }


class _SafeAdapter(logging.LoggerAdapter):
    """Auto-sanitises `extra=` on every call."""
    def process(self, msg, kwargs):
        if "extra" in kwargs:
            kwargs["extra"] = _safe_extra(kwargs["extra"])
        return msg, kwargs


class LogTimer:
    """Context manager that logs the duration of a block with structured fields."""

    def __init__(self, logger: logging.Logger, event: str, **fields: Any):
        self.logger = logger
        self.event  = event
        self.fields = fields

    def __enter__(self) -> LogTimer:
        self._t0 = time.perf_counter()
        self.logger.info(f"{self.event}.start", extra=self.fields)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        dt = (time.perf_counter() - self._t0) * 1000.0
        payload = {**self.fields, "duration_ms": round(dt, 2)}
        if exc_type is None:
            self.logger.info(f"{self.event}.end", extra=payload)
        else:
            payload["error"] = str(exc)
            self.logger.error(f"{self.event}.fail", extra=payload, exc_info=True)
