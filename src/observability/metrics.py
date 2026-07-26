"""
Prometheus metrics: counters, histograms and gauges for the pipeline + agent.
Call push_metrics() at the end of each Airflow job to ship to the Pushgateway.
"""

from __future__ import annotations

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    push_to_gateway,
)

from src.config import OTEL_SERVICE_NAME, PROMETHEUS_PUSH_URL
from src.observability.logger import get_logger

log = get_logger(__name__)

# Dedicated registry so batch jobs push only their own metrics
REGISTRY = CollectorRegistry()

# ---------------------------------------------------------------------------
# Pipeline metrics
# ---------------------------------------------------------------------------
INGESTED_FILINGS = Counter(
    "sec_ingested_filings_total",
    "Total filings ingested from SEC EDGAR",
    ["layer", "ticker", "form_type"],
    registry=REGISTRY,
)

INGESTION_LATENCY = Histogram(
    "sec_ingestion_latency_seconds",
    "Latency of individual SEC EDGAR HTTP calls",
    ["endpoint", "status"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30),
    registry=REGISTRY,
)

LAYER_ROWS = Gauge(
    "sec_layer_rows",
    "Row count per medallion layer at last run",
    ["layer"],
    registry=REGISTRY,
)

QUALITY_CHECKS = Counter(
    "sec_quality_checks_total",
    "Data-quality check outcomes",
    ["check_name", "layer", "status"],
    registry=REGISTRY,
)

QUALITY_SCORE = Gauge(
    "sec_quality_score",
    "Overall DQ score per layer (0-1)",
    ["layer"],
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Feature engineering metrics
# ---------------------------------------------------------------------------
FEATURES_COMPUTED = Counter(
    "sec_features_computed_total",
    "Features materialised per family",
    ["family"],
    registry=REGISTRY,
)

FEATURE_NULL_RATE = Gauge(
    "sec_feature_null_rate",
    "Null rate per individual feature (0-1)",
    ["feature_name"],
    registry=REGISTRY,
)

FEATURE_DRIFT = Gauge(
    "sec_feature_drift_psi",
    "PSI drift score of a feature vs previous version",
    ["feature_name"],
    registry=REGISTRY,
)

# ---------------------------------------------------------------------------
# Agent metrics
# ---------------------------------------------------------------------------
AGENT_REQUESTS = Counter(
    "sec_agent_requests_total",
    "Agent invocations",
    ["route", "status"],
    registry=REGISTRY,
)

AGENT_LATENCY = Histogram(
    "sec_agent_latency_seconds",
    "End-to-end latency of an agent turn",
    ["route"],
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 60),
    registry=REGISTRY,
)

AGENT_TOOL_CALLS = Counter(
    "sec_agent_tool_calls_total",
    "Tool calls executed by the agent",
    ["tool_name", "status"],
    registry=REGISTRY,
)

AGENT_TOKENS = Counter(
    "sec_agent_tokens_total",
    "Anthropic tokens consumed by the agent",
    ["kind"],  # input|output
    registry=REGISTRY,
)


def push_metrics(job: str) -> None:
    """Push all metrics from the batch registry to the Pushgateway."""
    try:
        push_to_gateway(PROMETHEUS_PUSH_URL, job=f"{OTEL_SERVICE_NAME}.{job}", registry=REGISTRY)
        log.info("metrics.push.ok", extra={"job": job, "gateway": PROMETHEUS_PUSH_URL})
    except Exception as exc:
        log.warning("metrics.push.fail", extra={"job": job, "error": str(exc)})
