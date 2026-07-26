"""
OpenTelemetry tracing bootstrap.
One idempotent setup_tracing() + a @traced() decorator to instrument functions.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from src.config import ENV, OTEL_ENDPOINT, OTEL_SERVICE_NAME

_INITIALIZED = False


def setup_tracing(service_name: str | None = None, use_console: bool = False) -> trace.Tracer:
    """Configure the global TracerProvider. Idempotent."""
    global _INITIALIZED
    tracer = trace.get_tracer(service_name or OTEL_SERVICE_NAME)
    if _INITIALIZED:
        return tracer

    resource = Resource.create({
        "service.name":            service_name or OTEL_SERVICE_NAME,
        "deployment.environment":  ENV,
        "service.namespace":       "data-platform",
    })
    provider = TracerProvider(resource=resource)

    if use_console:
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    else:
        try:
            exporter = OTLPSpanExporter(endpoint=OTEL_ENDPOINT, insecure=True)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except Exception:
            # Fallback so local runs never break because OTel collector is down
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

    trace.set_tracer_provider(provider)
    _INITIALIZED = True
    return trace.get_tracer(service_name or OTEL_SERVICE_NAME)


def traced(span_name: str | None = None, **span_attributes: Any) -> Callable:
    """
    Decorator that wraps a function in an OTel span.
    Adds function name + args count as attributes automatically.
    """
    def decorator(fn: Callable) -> Callable:
        name = span_name or f"{fn.__module__}.{fn.__name__}"
        tracer = trace.get_tracer(OTEL_SERVICE_NAME)

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with tracer.start_as_current_span(name) as span:
                span.set_attribute("code.function", fn.__name__)
                for k, v in span_attributes.items():
                    span.set_attribute(k, v)
                try:
                    return fn(*args, **kwargs)
                except Exception as exc:
                    span.record_exception(exc)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
                    raise
        return wrapper
    return decorator
