"""
GOLD LAYER — aggregated analytics-ready tables consumed by BI + agent.
Pivots facts by concept and produces dimensional tables keyed by (ticker, period).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pandas as pd

from src.config import GOLD_DIR, SILVER_DIR
from src.observability.lineage import lineage_run
from src.observability.logger import LogTimer, get_logger
from src.observability.metrics import LAYER_ROWS, push_metrics
from src.observability.tracing import setup_tracing, traced

log = get_logger(__name__)

# Concepts we materialise as columns for downstream ratios.
CORE_CONCEPTS = [
    "Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
    "NetIncomeLoss",
    "Assets", "AssetsCurrent",
    "Liabilities", "LiabilitiesCurrent", "LongTermDebt",
    "StockholdersEquity",
    "CashAndCashEquivalentsAtCarryingValue",
    "OperatingIncomeLoss",
    "ResearchAndDevelopmentExpense",
    "GrossProfit",
    "EarningsPerShareBasic",
    "CommonStockSharesOutstanding",
]


@traced("gold.run_load")
def run_load() -> str:
    setup_tracing()

    meta   = json.loads((SILVER_DIR / "_LATEST.json").read_text())
    facts  = pd.read_parquet(SILVER_DIR / meta["facts"])
    filings = pd.read_parquet(SILVER_DIR / meta["filings"])

    with lineage_run(
        job_name="gold.load",
        inputs=[f"silver.facts::{meta['facts']}", f"silver.filings::{meta['filings']}"],
        outputs=["gold.financials", "gold.filing_summary"],
    ):
        with LogTimer(log, "gold.pivot_facts"):
            core = facts[facts["concept"].isin(CORE_CONCEPTS)].copy()
            core = core[core["unit"].isin(["USD", "USD/shares", "shares"])]
            # Prefer full-year (FY) filings on 10-K; fallback to whatever we have
            core = core.sort_values(["ticker","concept","end","filed"]) \
                       .drop_duplicates(subset=["ticker","concept","end"], keep="last")

            pivot = core.pivot_table(
                index=["ticker","sector","end","report_year","report_quarter"],
                columns="concept", values="value", aggfunc="last",
            ).reset_index()
            pivot.columns.name = None
            # Coalesce revenue variants
            if "RevenueFromContractWithCustomerExcludingAssessedTax" in pivot.columns:
                pivot["Revenues"] = pivot["Revenues"].fillna(
                    pivot["RevenueFromContractWithCustomerExcludingAssessedTax"]
                )

        with LogTimer(log, "gold.filing_summary"):
            filing_summary = (
                filings.groupby(["ticker","sector","filing_year"], as_index=False)
                        .agg(n_filings=("accession","count"),
                             n_primary=("is_primary","sum"),
                             last_filing=("filing_date","max"),
                             first_filing=("filing_date","min"))
                        .sort_values(["ticker","filing_year"])
            )

        run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        gold_fin_path = GOLD_DIR / f"financials_{run_ts}.parquet"
        gold_fs_path  = GOLD_DIR / f"filing_summary_{run_ts}.parquet"
        pivot.to_parquet(gold_fin_path, index=False)
        filing_summary.to_parquet(gold_fs_path, index=False)

        (GOLD_DIR / "_LATEST.json").write_text(json.dumps({
            "financials":     gold_fin_path.name,
            "filing_summary": gold_fs_path.name,
            "run_ts":         run_ts,
            "n_financials":   len(pivot),
            "n_summary":      len(filing_summary),
        }, indent=2))

        LAYER_ROWS.labels(layer="gold_financials").set(len(pivot))
        LAYER_ROWS.labels(layer="gold_filing_summary").set(len(filing_summary))
        push_metrics(job="gold")

        log.info("gold.done", extra={
            "n_financials": len(pivot), "n_summary": len(filing_summary),
        })
        return str(gold_fin_path)


if __name__ == "__main__":
    run_load()
