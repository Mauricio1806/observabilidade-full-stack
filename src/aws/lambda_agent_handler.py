"""
AWS Lambda handler for the SEC EDGAR agent.

Deploy shape: container image (built from ``Dockerfile.lambda``), fronted by
API Gateway or a Function URL. Cold start warms the ``Agent`` at import time
so subsequent invocations reuse the client + cached feature store.

Environment variables required:
    ANTHROPIC_API_KEY, DATA_BUCKET, STORAGE_BACKEND=s3,
    OTEL_EXPORTER_OTLP_ENDPOINT (ADOT collector), CLOUDWATCH_ENABLED=true
"""

from __future__ import annotations

import json
from typing import Any

from src.agent.graph import Agent
from src.aws.cloudwatch_metrics import put_metric
from src.observability.logger import get_logger
from src.observability.tracing import setup_tracing

log = get_logger(__name__)
setup_tracing(service_name="sec-edgar-agent-lambda")

# Warmed at cold start; reused across invocations
_AGENT: Agent | None = None


def _agent() -> Agent:
    global _AGENT
    if _AGENT is None:
        _AGENT = Agent()
        log.info("lambda.agent.warmed")
    return _AGENT


def handler(event: dict[str, Any], context) -> dict[str, Any]:
    """Function URL / API Gateway proxy integration handler."""
    body_raw = event.get("body")
    if isinstance(body_raw, str):
        try:
            body = json.loads(body_raw)
        except json.JSONDecodeError:
            return _resp(400, {"error": "invalid JSON body"})
    else:
        body = body_raw or event

    message = body.get("message")
    route   = body.get("route", "lambda")
    if not message:
        return _resp(400, {"error": "missing 'message' field"})

    log.info("lambda.request", extra={
        "route": route, "chars": len(message),
        "request_id": getattr(context, "aws_request_id", None),
    })

    result = _agent().run(message, route=route)
    put_metric("AgentLatencyMs",    result["latency_ms"], unit="Milliseconds",
               dimensions={"Route": route})
    put_metric("AgentStepsCount",   result["n_steps"],    unit="Count",
               dimensions={"Route": route})

    return _resp(200, result)


def _resp(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode":       status,
        "headers":          {"content-type": "application/json"},
        "body":             json.dumps(body, default=str),
        "isBase64Encoded":  False,
    }
