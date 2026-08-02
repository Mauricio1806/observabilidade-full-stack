"""
AWS Lambda handler for the SEC EDGAR agent.
Fetches the Anthropic API key from SSM at cold start and downloads
parquet manifests from S3 to /tmp so the local storage reader works.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import boto3  # noqa: E402

# ---------------------------------------------------------------------------
# Fetch Anthropic key from SSM at cold start
# ---------------------------------------------------------------------------
_ssm_name = os.getenv("ANTHROPIC_API_KEY_SSM_NAME")
if _ssm_name and not os.getenv("ANTHROPIC_API_KEY"):
    try:
        _p = boto3.client("ssm").get_parameter(Name=_ssm_name, WithDecryption=True)
        os.environ["ANTHROPIC_API_KEY"] = _p["Parameter"]["Value"]
    except Exception:  # noqa: BLE001
        pass

# ---------------------------------------------------------------------------
# Download _LATEST.json manifests + parquet files from S3 to /tmp
# ---------------------------------------------------------------------------
_bucket = os.getenv("DATA_BUCKET", "")
_prefix = os.getenv("DATA_PREFIX", "observability-full-stack/data")

if _bucket:
    _s3 = boto3.client("s3")
    for _layer in ("bronze", "silver", "gold", "features"):
        _local_dir = Path(f"/tmp/data/{_layer}")
        _local_dir.mkdir(parents=True, exist_ok=True)
        try:
            _obj = _s3.get_object(Bucket=_bucket, Key=f"{_prefix}/{_layer}/_LATEST.json")
            _meta = json.loads(_obj["Body"].read())
            with (_local_dir / "_LATEST.json").open("w") as _f:
                json.dump(_meta, _f)
            for _fkey in ("filings", "facts", "financials", "filing_summary", "path"):
                if _fkey in _meta:
                    _fname = _meta[_fkey]
                    _local_file = _local_dir / _fname
                    if not _local_file.exists():
                        _s3.download_file(_bucket, f"{_prefix}/{_layer}/{_fname}", str(_local_file))
        except Exception:  # noqa: BLE001
            pass

# ---------------------------------------------------------------------------
# Override DATA dirs to /tmp before importing src modules
# ---------------------------------------------------------------------------
os.environ.setdefault("STORAGE_BACKEND", "local")

from src.agent.graph import Agent  # noqa: E402
from src.observability.logger import get_logger  # noqa: E402

log = get_logger(__name__)

_AGENT: Agent | None = None


def _agent() -> Agent:
    global _AGENT  # noqa: PLW0603
    if _AGENT is None:
        _AGENT = Agent()
        log.info("lambda.agent.warmed")
    return _AGENT


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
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

    result = _agent().run(message, route=route)
    return _resp(200, result)


def _resp(status: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode":      status,
        "headers":         {"content-type": "application/json"},
        "body":            json.dumps(body, default=str),
        "isBase64Encoded": False,
    }
