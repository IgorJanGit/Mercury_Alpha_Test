"""
OpenTelemetry tracing helpers for scripts/pipeline — extracted so the OTel
plumbing (optional import handling, span/event wrappers, config) lives in
one place instead of being interleaved with orchestration logic, and so it
can be exercised/imported independently. Mirrors the existing separation of
analytics.py (PostHog distinct_id) from the main pipeline script.

Tracing is entirely optional and off by default. If the opentelemetry
packages aren't installed, or PIPELINE_OTEL_ENABLED isn't set, every
function here degrades to a documented no-op — callers never need to check
availability themselves.
"""
from __future__ import annotations

import os
from contextlib import nullcontext
from pathlib import Path

try:
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    OTEL_AVAILABLE = True
except Exception:
    trace = None
    Resource = None
    TracerProvider = None
    BatchSpanProcessor = None
    OTLPSpanExporter = None
    OTEL_AVAILABLE = False

_otel_tracer = None


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def init_otel() -> bool:
    """Initialize OpenTelemetry tracing when configured and dependencies exist.

    Returns True if a real tracer was set up, False if tracing stays a no-op
    (disabled via env var, packages not installed, or setup failed) — the
    return value is informational only, every other function here is always
    safe to call regardless of it.
    """
    global _otel_tracer
    if not _env_flag("PIPELINE_OTEL_ENABLED", False):
        return False
    if not OTEL_AVAILABLE:
        return False

    try:
        service_name = os.environ.get("OTEL_SERVICE_NAME", "mercury-pipeline")
        service_version = os.environ.get("OTEL_SERVICE_VERSION", "1.0.0")
        resource = Resource.create({
            "service.name": service_name,
            "service.version": service_version,
            "deployment.environment": os.environ.get("OTEL_ENV", "local"),
        })

        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter()
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _otel_tracer = trace.get_tracer("mercury.pipeline")
        return True
    except Exception:
        _otel_tracer = None
        return False


def _filtered_attrs(attrs: dict | None) -> dict:
    """Drop None values — OTel attribute values must be set types (str,
    bool, int, float, or a homogeneous sequence of one of those), and a
    caller building an attrs dict inline (`{"k": maybe_none_value}`) is the
    common way a None sneaks in."""
    if not attrs:
        return {}
    return {k: v for k, v in attrs.items() if v is not None}


class _SpanContext:
    """Wraps a real OTel span's context manager to also apply attrs and
    record exceptions on exit. Module-level (not redefined per _otel_span()
    call, as it originally was inline) since its behavior doesn't depend on
    anything from the enclosing call beyond what's passed to __init__."""

    def __init__(self, cm, attrs: dict | None):
        self._cm = cm
        self._attrs = attrs

    def __enter__(self):
        span = self._cm.__enter__()
        if span and self._attrs:
            for k, v in _filtered_attrs(self._attrs).items():
                span.set_attribute(k, v)
        return span

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_val is not None and trace:
            span = trace.get_current_span()
            if span and hasattr(span, "record_exception"):
                span.record_exception(exc_val)
        return self._cm.__exit__(exc_type, exc_val, exc_tb)


def _otel_span(name: str, attrs: dict | None = None):
    """Return a real span context when OTel is enabled, otherwise a no-op
    context — always safe to use in a `with` block regardless of whether
    tracing is active."""
    if not _otel_tracer:
        return nullcontext(None)
    return _SpanContext(_otel_tracer.start_as_current_span(name), attrs)


def _otel_event(name: str, attrs: dict | None = None) -> None:
    """Record an event on the current span, if tracing is active. No-op
    (never raises) otherwise."""
    if not _otel_tracer or not trace:
        return
    try:
        span = trace.get_current_span()
        if span:
            span.add_event(name, attributes=_filtered_attrs(attrs))
    except Exception:
        pass


def _slug_list_attr(paths: list[Path], limit: int = 25) -> str:
    """Build a stable comma-separated slug list for span/event attributes."""
    if not paths:
        return ""
    slugs = [p.name for p in paths[:limit]]
    suffix = "" if len(paths) <= limit else ",..."
    return ",".join(slugs) + suffix
