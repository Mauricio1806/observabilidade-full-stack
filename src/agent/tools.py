"""
Tools the agent can invoke. Each tool:
  - Is instrumented with an OTel span + Prometheus counter
  - Returns JSON-serialisable output
  - Fails with a readable message (the LLM can course-correct)
"""

from __future__ import annotations

import json
import os
import time
from functools import lru_cache
from typing import Any

import pandas as pd
from opentelemetry import trace

from src.config import FEATURE_DIR, SILVER_DIR
from src.observability.logger import get_logger
from src.observability.metrics import AGENT_TOOL_CALLS

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)


# ---------------------------------------------------------------------------
# Lazy loaders — cached across calls in the same process
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _load_features() -> pd.DataFrame:
    meta = json.loads((FEATURE_DIR / "_LATEST.json").read_text())
    df = pd.read_parquet(FEATURE_DIR / meta["path"])
    df["end"] = pd.to_datetime(df["end"], errors="coerce")
    return df


@lru_cache(maxsize=1)
def _load_filings() -> pd.DataFrame:
    meta = json.loads((SILVER_DIR / "_LATEST.json").read_text())
    return pd.read_parquet(SILVER_DIR / meta["filings"])


def _instrument(tool_name: str):
    """Decorator adding OTel span + Prometheus counter around a tool."""
    def decorator(fn):
        def wrapper(**kwargs):
            with tracer.start_as_current_span(f"tool.{tool_name}") as span:
                for k, v in kwargs.items():
                    span.set_attribute(f"arg.{k}", str(v)[:200])
                t0 = time.perf_counter()
                try:
                    result = fn(**kwargs)
                    AGENT_TOOL_CALLS.labels(tool_name=tool_name, status="ok").inc()
                    span.set_attribute("tool.latency_ms",
                                       (time.perf_counter() - t0) * 1000)
                    return result
                except Exception as exc:
                    AGENT_TOOL_CALLS.labels(tool_name=tool_name, status="err").inc()
                    span.record_exception(exc)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
                    log.warning(f"tool.{tool_name}.fail", extra={"error": str(exc)})
                    return {"error": str(exc)}
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------
@_instrument("list_available_features")
def list_available_features() -> dict[str, Any]:
    df = _load_features()
    cols = [c for c in df.columns if c.startswith(("fr_","tf_","cs_","tx_"))]
    families = {
        "financial_ratios":   [c for c in cols if c.startswith("fr_")],
        "temporal":           [c for c in cols if c.startswith("tf_")],
        "cross_sectional":    [c for c in cols if c.startswith("cs_")],
        "text":               [c for c in cols if c.startswith("tx_")],
    }
    return {"n_features": len(cols), "families": families}


@_instrument("get_company_features")
def get_company_features(ticker: str, year: int | None = None) -> dict[str, Any]:
    df = _load_features()
    sub = df[df["ticker"] == ticker.upper()]
    if year is not None:
        sub = sub[sub["end"].dt.year == year]
    if sub.empty:
        return {"error": f"no features for ticker={ticker} year={year}"}
    row = sub.sort_values("end").tail(1).iloc[0]
    return {
        "ticker":   ticker.upper(),
        "sector":   row.get("sector"),
        "period":   str(row["end"].date()),
        "features": {k: (None if pd.isna(v) else float(v) if isinstance(v, int | float) else v)
                     for k,v in row.items()
                     if k.startswith(("fr_","tf_","cs_","tx_"))},
    }


@_instrument("compare_companies")
def compare_companies(tickers: list[str], feature: str,
                      year: int | None = None) -> dict[str, Any]:
    df = _load_features()
    if feature not in df.columns:
        return {"error": f"unknown feature '{feature}'"}
    sub = df[df["ticker"].isin([t.upper() for t in tickers])]
    if year is not None:
        sub = sub[sub["end"].dt.year == year]
    sub = sub.sort_values("end").groupby("ticker").tail(1)
    return {
        "feature": feature,
        "year":    year,
        "values":  [
            {"ticker": r["ticker"], "period": str(r["end"].date()),
             "value": (None if pd.isna(r[feature]) else float(r[feature]))}
            for _, r in sub.iterrows()
        ],
    }


@_instrument("rank_by_feature")
def rank_by_feature(feature: str, top_n: int = 10, ascending: bool = False,
                    sector: str | None = None,
                    year: int | None = None) -> dict[str, Any]:
    df = _load_features()
    if feature not in df.columns:
        return {"error": f"unknown feature '{feature}'"}
    sub = df.copy()
    if sector:
        sub = sub[sub["sector"] == sector]
    if year is not None:
        sub = sub[sub["end"].dt.year == year]
    sub = sub.sort_values("end").groupby("ticker").tail(1)
    sub = sub.dropna(subset=[feature]).sort_values(feature, ascending=ascending).head(top_n)
    return {
        "feature":  feature,
        "sector":   sector,
        "year":     year,
        "ranking":  [
            {"ticker": r["ticker"], "sector": r.get("sector"),
             "period": str(r["end"].date()), "value": float(r[feature])}
            for _, r in sub.iterrows()
        ],
    }


@_instrument("get_recent_filings")
def get_recent_filings(ticker: str, form: str | None = None,
                       limit: int = 5) -> dict[str, Any]:
    df = _load_filings()
    sub = df[df["ticker"] == ticker.upper()]
    if form:
        sub = sub[sub["form"] == form]
    sub = sub.sort_values("filing_date", ascending=False).head(limit)
    return {
        "ticker":  ticker.upper(),
        "form":    form,
        "filings": [
            {"form": r["form"], "filing_date": str(r["filing_date"].date()),
             "accession": r["accession"], "period": (
                 str(r["period"].date()) if pd.notna(r.get("period")) else None
             )}
            for _, r in sub.iterrows()
        ],
    }


# ---------------------------------------------------------------------------
# Schemas — passed to Claude via `tools=` in the Anthropic API
# ---------------------------------------------------------------------------
TOOL_REGISTRY: dict[str, Any] = {
    "list_available_features": list_available_features,
    "get_company_features":    get_company_features,
    "compare_companies":       compare_companies,
    "rank_by_feature":         rank_by_feature,
    "get_recent_filings":      get_recent_filings,
}

# Register the Athena escape hatch when the AWS backend is active.
# The agent uses this when a question requires arbitrary aggregation
# outside the pre-computed feature vector.
# Register the Athena escape hatch when the AWS backend is active.
# The agent uses this when a question requires arbitrary aggregation
# outside the pre-computed feature vector.
if os.getenv("STORAGE_BACKEND", "local").lower() == "s3":
    try:
        from src.aws.athena_client import athena_tool
        TOOL_REGISTRY["run_athena_query"] = _instrument("run_athena_query")(athena_tool)
    except Exception as _exc:  # pragma: no cover
        log.warning("agent.athena_tool.disabled", extra={"error": str(_exc)})


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "list_available_features",
        "description": "List every feature available in the store grouped by family.",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_company_features",
        "description": "Return the latest (or year-specific) feature vector for a ticker.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string", "description": "S&P 500 ticker, e.g. AAPL"},
                "year":   {"type": "integer", "description": "Report year filter"},
            },
            "required": ["ticker"],
        },
    },
    {
        "name": "compare_companies",
        "description": "Compare a single feature across multiple tickers.",
        "input_schema": {
            "type": "object",
            "properties": {
                "tickers": {"type": "array", "items": {"type": "string"}},
                "feature": {"type": "string",
                            "description": "Feature name, e.g. fr_net_margin"},
                "year":    {"type": "integer"},
            },
            "required": ["tickers", "feature"],
        },
    },
    {
        "name": "rank_by_feature",
        "description": "Rank tickers by a feature. Optional sector/year filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "feature":   {"type": "string"},
                "top_n":     {"type": "integer", "default": 10},
                "ascending": {"type": "boolean", "default": False},
                "sector":    {"type": "string"},
                "year":      {"type": "integer"},
            },
            "required": ["feature"],
        },
    },
    {
        "name": "get_recent_filings",
        "description": "Return recent filings for a ticker with optional form filter.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ticker": {"type": "string"},
                "form":   {"type": "string",
                           "description": "Form type, e.g. 10-K, 10-Q, 8-K"},
                "limit":  {"type": "integer", "default": 5},
            },
            "required": ["ticker"],
        },
    },
]

if "run_athena_query" in TOOL_REGISTRY:
    TOOL_SCHEMAS.append({
        "name": "run_athena_query",
        "description": (
            "Escape hatch: run a read-only SELECT against the Glue catalog "
            "via Athena. Use ONLY when the pre-computed features cannot "
            "answer the question. Available tables: bronze_filings, "
            "bronze_facts, gold_financials. Available views: "
            "v_gold_financials_latest, v_sector_aggregates, "
            "v_filing_cadence, v_net_margin_rank. Cost cap: 500 MB scanned."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "sql": {"type": "string",
                        "description": "A single SELECT or WITH statement."},
            },
            "required": ["sql"],
        },
    })
