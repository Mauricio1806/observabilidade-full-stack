"""
SILVER LAYER — cleaning, deduplication, canonical form typing.
Runs DQ checks and fails the pipeline if any critical check breaks.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pandas as pd

from src.config import BRONZE_DIR, SILVER_DIR
from src.observability.lineage import lineage_run
from src.observability.logger import LogTimer, get_logger
from src.observability.metrics import LAYER_ROWS, push_metrics
from src.observability.quality import DataQualityEngine
from src.observability.tracing import setup_tracing, traced

log = get_logger(__name__)


PRIMARY_FORMS = {"10-K", "10-Q", "8-K", "20-F", "40-F", "6-K"}


@traced("silver.run_transform")
def run_transform() -> str:
    setup_tracing()

    latest_meta = json.loads((BRONZE_DIR / "_LATEST.json").read_text())
    filings_path = BRONZE_DIR / latest_meta["filings"]
    facts_path   = BRONZE_DIR / latest_meta["facts"]

    with lineage_run(
        job_name="silver.transform",
        inputs=[f"bronze.filings::{filings_path.name}",
                f"bronze.facts::{facts_path.name}"],
        outputs=["silver.filings", "silver.facts"],
    ):
        with LogTimer(log, "silver.read"):
            filings = pd.read_parquet(filings_path)
            facts   = pd.read_parquet(facts_path)

        with LogTimer(log, "silver.clean.filings"):
            filings["filing_date"] = pd.to_datetime(filings["filing_date"], errors="coerce")
            filings["period"]      = pd.to_datetime(filings["period"], errors="coerce")
            filings["is_primary"]  = filings["form"].isin(PRIMARY_FORMS)
            filings = filings.dropna(subset=["ticker", "form", "filing_date"])
            filings = filings.drop_duplicates(subset=["ticker", "accession"])
            filings["filing_year"]    = filings["filing_date"].dt.year
            filings["filing_quarter"] = filings["filing_date"].dt.quarter

        with LogTimer(log, "silver.clean.facts"):
            facts["value"] = pd.to_numeric(facts["value"], errors="coerce")
            facts["end"]   = pd.to_datetime(facts["end"], errors="coerce")
            facts["start"] = pd.to_datetime(facts["start"], errors="coerce")
            facts = facts.dropna(subset=["ticker", "concept", "value", "end"])
            facts = facts.drop_duplicates(subset=["ticker","concept","unit","start","end","form"])
            facts["report_year"]    = facts["end"].dt.year
            facts["report_quarter"] = facts["end"].dt.quarter

        # ---- Data quality gates ---------------------------------------
        with LogTimer(log, "silver.dq.filings"):
            dq_f = (
                DataQualityEngine("silver_filings", filings)
                .expect_row_count_between(low=1_000, high=200_000)
                .expect_columns_present(["ticker","form","filing_date","accession","sector"])
                .expect_no_nulls("ticker")
                .expect_no_nulls("filing_date")
                .expect_unique(["ticker", "accession"])
                .expect_values_in_range("filing_year", 1990, 2100)
            )
            dq_f.raise_on_critical()

        with LogTimer(log, "silver.dq.facts"):
            dq_facts = (
                DataQualityEngine("silver_facts", facts)
                .expect_row_count_between(low=10_000, high=5_000_000)
                .expect_columns_present(["ticker","concept","value","end","unit"])
                .expect_no_nulls("value", tolerance=0.02)
                .expect_values_in_range("report_year", 1990, 2100)
                .expect_custom(
                    "revenues_positive_sample",
                    lambda df: (df.query("concept == 'Revenues'")["value"] > 0).mean() > 0.8,
                    severity="warn",
                )
            )
            dq_facts.raise_on_critical()

        run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        filings_out = SILVER_DIR / f"filings_{run_ts}.parquet"
        facts_out   = SILVER_DIR / f"facts_{run_ts}.parquet"
        filings.to_parquet(filings_out, index=False)
        facts.to_parquet(facts_out,     index=False)

        (SILVER_DIR / "_LATEST.json").write_text(json.dumps({
            "filings":   filings_out.name,
            "facts":     facts_out.name,
            "run_ts":    run_ts,
            "dq":        {"filings": dq_f.summary(), "facts": dq_facts.summary()},
        }, indent=2, default=str))

        LAYER_ROWS.labels(layer="silver_filings").set(len(filings))
        LAYER_ROWS.labels(layer="silver_facts").set(len(facts))
        push_metrics(job="silver")

        log.info("silver.done", extra={
            "filings_rows": len(filings), "facts_rows": len(facts),
            "dq_score_filings": dq_f.summary()["score"],
            "dq_score_facts":   dq_facts.summary()["score"],
        })
        return str(filings_out)


if __name__ == "__main__":
    run_transform()
