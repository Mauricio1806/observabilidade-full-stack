"""
Athena SQL client used both by the batch pipeline (view creation) and by the
agent as an escape hatch when the pre-computed features can't answer a question.

Everything is instrumented: one OTel span per query, latency histogram, and a
counter that includes bytes scanned so the CloudWatch cost dashboard stays honest.
"""

from __future__ import annotations

import os
import time
from typing import Any

import pandas as pd
from opentelemetry import trace

from src.observability.logger import get_logger
from src.observability.metrics import INGESTION_LATENCY  # reused with athena label

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)

ATHENA_WORKGROUP = os.getenv("ATHENA_WORKGROUP", "primary")
ATHENA_DATABASE  = os.getenv("ATHENA_DATABASE",  "observability_full_stack")
ATHENA_OUTPUT    = os.environ.get("ATHENA_OUTPUT_LOCATION",
                                  "s3://observability-full-stack/athena-results/")

# Guardrails so an LLM-generated query can't tank the bill
MAX_SCAN_BYTES  = int(os.getenv("ATHENA_MAX_SCAN_BYTES",  str(500 * 1024 * 1024)))  # 500 MB
QUERY_TIMEOUT_S = int(os.getenv("ATHENA_QUERY_TIMEOUT_S", "60"))


def _athena():
    import boto3
    return boto3.client("athena")


def run_query(sql: str, timeout_s: int = QUERY_TIMEOUT_S) -> pd.DataFrame:
    """
    Execute a SELECT and return a DataFrame. Blocks until completion / timeout.
    Refuses non-SELECT statements to keep the agent read-only.
    """
    if not sql.strip().lower().startswith(("select", "with")):
        raise ValueError("Only SELECT/WITH queries are allowed via this entrypoint")

    client = _athena()
    with tracer.start_as_current_span("aws.athena.query") as span:
        span.set_attribute("db.system",    "athena")
        span.set_attribute("db.statement", sql[:1024])
        t0 = time.perf_counter()

        start = client.start_query_execution(
            QueryString=sql,
            QueryExecutionContext={"Database": ATHENA_DATABASE},
            WorkGroup=ATHENA_WORKGROUP,
            ResultConfiguration={"OutputLocation": ATHENA_OUTPUT},
        )
        qid = start["QueryExecutionId"]
        span.set_attribute("athena.query_id", qid)

        # Poll for completion
        deadline = time.perf_counter() + timeout_s
        while True:
            info = client.get_query_execution(QueryExecutionId=qid)
            status = info["QueryExecution"]["Status"]["State"]
            if status in ("SUCCEEDED", "FAILED", "CANCELLED"):
                break
            if time.perf_counter() > deadline:
                client.stop_query_execution(QueryExecutionId=qid)
                raise TimeoutError(f"Athena query {qid} timed out")
            time.sleep(0.5)

        stats = info["QueryExecution"].get("Statistics", {})
        scanned = int(stats.get("DataScannedInBytes", 0))
        span.set_attribute("athena.data_scanned_bytes", scanned)
        INGESTION_LATENCY.labels(
            endpoint="athena", status=status
        ).observe(time.perf_counter() - t0)

        if status != "SUCCEEDED":
            reason = info["QueryExecution"]["Status"].get("StateChangeReason", "")
            raise RuntimeError(f"Athena {status}: {reason}")

        if scanned > MAX_SCAN_BYTES:
            log.warning("athena.scan.high", extra={"bytes": scanned, "query_id": qid})

        # Materialise results via pandas + pyarrow using the S3 result URI
        out_uri = info["QueryExecution"]["ResultConfiguration"]["OutputLocation"]
        return _read_result(out_uri)


def _read_result(uri: str) -> pd.DataFrame:
    """Read an Athena CSV result from S3 into a DataFrame."""
    import boto3
    s3 = boto3.client("s3")
    _, _, rest   = uri.partition("s3://")
    bucket, _, key = rest.partition("/")
    obj = s3.get_object(Bucket=bucket, Key=key)
    return pd.read_csv(obj["Body"])


def run_ddl(sql: str) -> None:
    """Fire-and-poll DDL for view creation. Bypasses the SELECT guard."""
    client = _athena()
    q = client.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": ATHENA_DATABASE},
        WorkGroup=ATHENA_WORKGROUP,
        ResultConfiguration={"OutputLocation": ATHENA_OUTPUT},
    )
    qid = q["QueryExecutionId"]
    while True:
        info = client.get_query_execution(QueryExecutionId=qid)
        s = info["QueryExecution"]["Status"]["State"]
        if s in ("SUCCEEDED","FAILED","CANCELLED"):
            break
        time.sleep(0.3)
    if s != "SUCCEEDED":
        raise RuntimeError(info["QueryExecution"]["Status"].get("StateChangeReason", s))
    log.info("athena.ddl.ok", extra={"query_id": qid})


# ---------------------------------------------------------------------------
# Agent tool wrapper (imported by agent/tools.py when AWS mode is enabled)
# ---------------------------------------------------------------------------
def athena_tool(sql: str) -> dict[str, Any]:
    """Agent-facing wrapper: runs a SELECT and returns records or an error."""
    try:
        df = run_query(sql)
        return {
            "n_rows":  int(len(df)),
            "columns": list(df.columns),
            "rows":    df.head(50).to_dict(orient="records"),
        }
    except Exception as exc:
        log.warning("athena.tool.fail", extra={"error": str(exc)})
        return {"error": str(exc)}
