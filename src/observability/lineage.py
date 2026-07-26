"""
OpenLineage-compatible lineage events.
Marks the inputs/outputs of every pipeline stage for a visual topology in Marquez.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import requests

from src.config import OTEL_SERVICE_NAME
from src.observability.logger import get_logger

log = get_logger(__name__)

OPENLINEAGE_URL       = os.getenv("OPENLINEAGE_URL",       "http://marquez:5000")
OPENLINEAGE_NAMESPACE = os.getenv("OPENLINEAGE_NAMESPACE", OTEL_SERVICE_NAME)
OPENLINEAGE_ENABLED   = os.getenv("OPENLINEAGE_ENABLED", "true").lower() == "true"


def _dataset(name: str, facets: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"namespace": OPENLINEAGE_NAMESPACE, "name": name, "facets": facets or {}}


def _emit(payload: dict[str, Any]) -> None:
    if not OPENLINEAGE_ENABLED:
        return
    try:
        requests.post(
            f"{OPENLINEAGE_URL}/api/v1/lineage",
            json=payload, timeout=3.0,
        )
    except Exception as exc:
        # Never fail the pipeline over lineage
        log.debug("lineage.emit.fail", extra={"error": str(exc)})


@contextmanager
def lineage_run(job_name: str, inputs: list[str], outputs: list[str]) -> Iterator[str]:
    """
    Emits START/COMPLETE (or FAIL) events around the block.
    inputs/outputs are dataset names (e.g. 'bronze.filings').
    """
    run_id = str(uuid.uuid4())
    ts = datetime.now(UTC).isoformat()
    base = {
        "eventTime":    ts,
        "producer":     f"https://{OTEL_SERVICE_NAME}/lineage/v1",
        "schemaURL":    "https://openlineage.io/spec/2-0-2/OpenLineage.json",
        "run":          {"runId": run_id},
        "job":          {"namespace": OPENLINEAGE_NAMESPACE, "name": job_name},
        "inputs":       [_dataset(n) for n in inputs],
        "outputs":      [_dataset(n) for n in outputs],
    }
    _emit({**base, "eventType": "START"})
    try:
        yield run_id
    except Exception as exc:
        _emit({
            **base,
            "eventType": "FAIL",
            "eventTime": datetime.now(UTC).isoformat(),
            "run": {"runId": run_id, "facets": {"errorMessage": {"message": str(exc)}}},
        })
        raise
    else:
        _emit({
            **base,
            "eventType": "COMPLETE",
            "eventTime": datetime.now(UTC).isoformat(),
        })
