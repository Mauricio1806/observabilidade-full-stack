"""
CloudWatch metrics adapter.

We keep Prometheus as the source of truth for local + Kubernetes/ECS deployments,
but push a curated subset to CloudWatch so AWS-native ops dashboards
(and CloudWatch Alarms feeding SNS -> PagerDuty) keep working.

Use put_pipeline_summary() at the end of each Airflow / Step Functions task.
"""

from __future__ import annotations

import os
from typing import Any

from src.observability.logger import get_logger

log = get_logger(__name__)

CW_NAMESPACE = os.getenv("CLOUDWATCH_NAMESPACE", "ObservabilityFullStack")
CW_ENABLED   = os.getenv("CLOUDWATCH_ENABLED", "false").lower() == "true"


def _cw():
    import boto3
    return boto3.client("cloudwatch")


def put_metric(name: str, value: float, unit: str = "Count",
               dimensions: dict[str, str] | None = None) -> None:
    if not CW_ENABLED:
        return
    try:
        _cw().put_metric_data(
            Namespace=CW_NAMESPACE,
            MetricData=[{
                "MetricName": name,
                "Value":      float(value),
                "Unit":       unit,
                "Dimensions": [{"Name": k, "Value": v}
                               for k, v in (dimensions or {}).items()],
            }],
        )
    except Exception as exc:
        log.warning("cloudwatch.put.fail", extra={"error": str(exc), "metric": name})


def put_pipeline_summary(job: str, summary: dict[str, Any]) -> None:
    """Emit rows / dq_score / duration_ms for a batch job."""
    dims = {"Job": job, "Env": os.getenv("ENV", "local")}
    for key in ("rows", "duration_ms", "dq_score", "n_features"):
        if key in summary:
            put_metric(
                name=key,
                value=float(summary[key]),
                unit="Milliseconds" if key.endswith("_ms") else "Count",
                dimensions=dims,
            )
    log.info("cloudwatch.summary.ok", extra={"job": job, **summary})
