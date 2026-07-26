"""
Parquet-backed feature store with versioning and PSI drift monitoring.
Orchestrates the feature-family builders and materializes the final table.

Version convention: v{semver}_{run_ts}, e.g. v0.3.0_20260723T145900Z
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from src.config import FEATURE_DIR, GOLD_DIR, SILVER_DIR
from src.feature_engineering.cross_sectional import compute_cross_sectional
from src.feature_engineering.financial_ratios import compute_financial_ratios
from src.feature_engineering.temporal_features import compute_temporal_features
from src.feature_engineering.text_features import compute_text_features
from src.observability.lineage import lineage_run
from src.observability.logger import LogTimer, get_logger
from src.observability.metrics import (
    FEATURE_DRIFT,
    FEATURE_NULL_RATE,
    LAYER_ROWS,
    push_metrics,
)
from src.observability.quality import DataQualityEngine
from src.observability.tracing import setup_tracing, traced

log = get_logger(__name__)

FEATURE_STORE_VERSION = "v0.3.0"


@traced("features.build")
def build_feature_store() -> Path:
    setup_tracing()

    gold_meta   = json.loads((GOLD_DIR / "_LATEST.json").read_text())
    silver_meta = json.loads((SILVER_DIR / "_LATEST.json").read_text())

    gold_fin  = pd.read_parquet(GOLD_DIR / gold_meta["financials"])
    silver_filings = pd.read_parquet(SILVER_DIR / silver_meta["filings"])

    with lineage_run(
        job_name="features.build",
        inputs=[f"gold.financials::{gold_meta['financials']}",
                f"silver.filings::{silver_meta['filings']}"],
        outputs=[f"features.{FEATURE_STORE_VERSION}"],
    ):
        with LogTimer(log, "features.compose"):
            ratios   = compute_financial_ratios(gold_fin)
            temporal = compute_temporal_features(gold_fin)
            text     = compute_text_features(silver_filings)

            # Merge order matters: base = ratios (has sector + end)
            df = ratios.merge(temporal, on=["ticker","end"], how="left")

            cs = compute_cross_sectional(df)
            df = df.merge(cs.drop(columns=["sector"], errors="ignore"),
                          on=["ticker","end"], how="left")

            # Text features are yearly aggregations — join on year
            df["end"] = pd.to_datetime(df["end"], errors="coerce")
            df["report_year"] = df["end"].dt.year
            # text uses filing_year; rename to match before merging
            text = text.rename(columns={"filing_year": "report_year"})
            df = df.merge(text, on=["ticker","report_year"], how="left")

        # ------------------------------------------------------------
        # DQ + null-rate metrics
        # ------------------------------------------------------------
        with LogTimer(log, "features.dq"):
            dq = (
                DataQualityEngine("features", df)
                .expect_row_count_between(low=100, high=1_000_000)
                .expect_no_nulls("ticker")
                .expect_no_nulls("end")
                .expect_unique(["ticker","end"])
            )
            dq.raise_on_critical()

            feature_cols = [c for c in df.columns
                            if c.startswith(("fr_","tf_","cs_","tx_"))]
            for c in feature_cols:
                nr = float(df[c].isna().mean())
                FEATURE_NULL_RATE.labels(feature_name=c).set(nr)

        # ------------------------------------------------------------
        # Drift vs previous version (PSI on numeric features)
        # ------------------------------------------------------------
        with LogTimer(log, "features.drift"):
            prev = _load_previous_version()
            if prev is not None:
                for c in feature_cols:
                    if c in prev.columns:
                        psi = _population_stability_index(prev[c], df[c])
                        FEATURE_DRIFT.labels(feature_name=c).set(psi)
                        if psi > 0.25:
                            log.warning("features.drift.high",
                                        extra={"feature": c, "psi": psi})
            else:
                log.info("features.drift.skip", extra={"reason": "no previous version"})

        # ------------------------------------------------------------
        # Persist
        # ------------------------------------------------------------
        run_ts  = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        version = f"{FEATURE_STORE_VERSION}_{run_ts}"
        out = FEATURE_DIR / f"features_{version}.parquet"
        df.to_parquet(out, index=False)

        (FEATURE_DIR / "_LATEST.json").write_text(json.dumps({
            "version":       version,
            "path":          out.name,
            "run_ts":        run_ts,
            "n_rows":        len(df),
            "n_features":    len(feature_cols),
            "feature_cols":  feature_cols,
            "dq":            dq.summary(),
        }, indent=2, default=str))

        LAYER_ROWS.labels(layer="features").set(len(df))
        push_metrics(job="features")

        log.info("features.done", extra={
            "version": version, "rows": len(df), "n_features": len(feature_cols),
        })
        return out


def _load_previous_version() -> pd.DataFrame | None:
    files = sorted(FEATURE_DIR.glob("features_v*.parquet"))
    if len(files) < 2:
        return None
    return pd.read_parquet(files[-2])


def _population_stability_index(expected: pd.Series, actual: pd.Series,
                                bins: int = 10) -> float:
    """PSI = sum((a - e) * ln(a / e)) on binned distributions."""
    exp = pd.to_numeric(expected, errors="coerce").dropna()
    act = pd.to_numeric(actual,   errors="coerce").dropna()
    if len(exp) < 20 or len(act) < 20:
        return 0.0
    edges = np.linspace(exp.min(), exp.max(), bins + 1)
    if edges[0] == edges[-1]:
        return 0.0
    exp_h, _ = np.histogram(exp, bins=edges)
    act_h, _ = np.histogram(act, bins=edges)
    e = (exp_h / exp_h.sum()).clip(1e-6)
    a = (act_h / act_h.sum()).clip(1e-6)
    return float(np.sum((a - e) * np.log(a / e)))


if __name__ == "__main__":
    build_feature_store()
