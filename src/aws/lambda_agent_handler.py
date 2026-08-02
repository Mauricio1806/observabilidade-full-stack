from __future__ import annotations
import json, os
from typing import Any
import boto3

# Fetch API key from SSM
_ssm_name = os.getenv("ANTHROPIC_API_KEY_SSM_NAME")
if _ssm_name and not os.getenv("ANTHROPIC_API_KEY"):
    try:
        _p = boto3.client("ssm").get_parameter(Name=_ssm_name, WithDecryption=True)
        os.environ["ANTHROPIC_API_KEY"] = _p["Parameter"]["Value"]
    except Exception:
        pass

# Download _LATEST.json manifests from S3 to /tmp so local readers work
_bucket = os.getenv("DATA_BUCKET", "")
_prefix = os.getenv("DATA_PREFIX", "observability-full-stack/data")
if _bucket:
    _s3 = boto3.client("s3")
    for _layer in ("bronze", "silver", "gold", "features"):
        _local_dir = f"/tmp/data/{_layer}"
        os.makedirs(_local_dir, exist_ok=True)
        try:
            _obj = _s3.get_object(Bucket=_bucket, Key=f"{_prefix}/{_layer}/_LATEST.json")
            _meta = json.loads(_obj["Body"].read())
            with open(f"{_local_dir}/_LATEST.json", "w") as _f:
                json.dump(_meta, _f)
            # Download the actual parquet file referenced in _LATEST.json
            for _fkey in ("filings", "facts", "financials", "filing_summary", "path"):
                if _fkey in _meta:
                    _fname = _meta[_fkey]
                    _local_file = f"{_local_dir}/{_fname}"
                    if not os.path.exists(_local_file):
                        _s3.download_file(_bucket, f"{_prefix}/{_layer}/{_fname}", _local_file)
        except Exception as _e:
            pass

# Override DATA dirs to /tmp
os.environ.setdefault("STORAGE_BACKEND", "local")
import sys
sys.path.insert(0, "/var/task")

from src.config import FEATURE_DIR, SILVER_DIR, GOLD_DIR, BRONZE_DIR
import src.config as _cfg
from pathlib import Path
_cfg.DATA_DIR    = Path("/tmp/data")
_cfg.BRONZE_DIR  = Path("/tmp/data/bronze")
_cfg.SILVER_DIR  = Path("/tmp/data/silver")
_cfg.GOLD_DIR    = Path("/tmp/data/gold")
_cfg.FEATURE_DIR = Path("/tmp/data/features")

from src.agent.graph import Agent
from src.observability.logger import get_logger
log = get_logger(__name__)

_AGENT = None
def _agent():
    global _AGENT
    if _AGENT is None:
        _AGENT = Agent()
    return _AGENT

def handler(event, context):
    body_raw = event.get("body")
    if isinstance(body_raw, str):
        try:
            body = json.loads(body_raw)
        except Exception:
            return _resp(400, {"error": "invalid JSON body"})
    else:
        body = body_raw or event
    message = body.get("message")
    route = body.get("route", "lambda")
    if not message:
        return _resp(400, {"error": "missing message"})
    result = _agent().run(message, route=route)
    return _resp(200, result)

def _resp(status, body):
    return {"statusCode": status, "headers": {"content-type": "application/json"}, "body": json.dumps(body, default=str), "isBase64Encoded": False}
