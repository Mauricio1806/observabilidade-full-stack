"""
BRONZE LAYER — raw ingestion of SEC EDGAR filings + facts.
Writes ticker-partitioned parquet + a raw JSON manifest for reprocessing.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from src.aws.s3_storage import get_storage
from src.config import SECTOR_MAP, SP500_TOP50
from src.ingestion.edgar_client import EdgarClient
from src.observability.lineage import lineage_run
from src.observability.logger import LogTimer, get_logger
from src.observability.metrics import (
    INGESTED_FILINGS,
    LAYER_ROWS,
    push_metrics,
)
from src.observability.tracing import setup_tracing, traced

log = get_logger(__name__)


@traced("bronze.run_extract")
def run_extract() -> str:
    """Full bronze extract for the SP500_TOP50 universe."""
    setup_tracing()
    client = EdgarClient()

    with lineage_run(
        job_name="bronze.extract",
        inputs=["sec.edgar.api"],
        outputs=["bronze.filings", "bronze.company_facts"],
    ):
        filings_rows:      list[dict] = []
        facts_rows:        list[dict] = []

        for ticker, cik in SP500_TOP50.items():
            with LogTimer(log, "bronze.ticker", ticker=ticker, cik=cik):
                try:
                    subs  = client.get_submissions(cik)
                    facts = client.get_company_facts(cik)
                except Exception as exc:
                    log.error("bronze.ticker.fail", extra={"ticker": ticker, "error": str(exc)})
                    continue

                for row in _flatten_filings(ticker, cik, subs):
                    filings_rows.append(row)
                    INGESTED_FILINGS.labels(
                        layer="bronze", ticker=ticker,
                        form_type=row.get("form", "unknown"),
                    ).inc()

                facts_rows.extend(_flatten_facts(ticker, cik, facts))

        run_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        filings_df = pd.DataFrame(filings_rows)
        facts_df   = pd.DataFrame(facts_rows)

        storage = get_storage()
        filings_name = f"filings_{run_ts}.parquet"
        facts_name   = f"facts_{run_ts}.parquet"
        filings_uri = storage.write_parquet(filings_df, "bronze", filings_name)
        facts_uri   = storage.write_parquet(facts_df,   "bronze", facts_name)
        storage.write_json({
            "filings":   filings_name,
            "facts":     facts_name,
            "run_ts":    run_ts,
            "n_filings": len(filings_df),
            "n_facts":   len(facts_df),
            "filings_uri": filings_uri,
            "facts_uri":   facts_uri,
        }, "bronze", "_LATEST.json")

        LAYER_ROWS.labels(layer="bronze_filings").set(len(filings_df))
        LAYER_ROWS.labels(layer="bronze_facts").set(len(facts_df))
        push_metrics(job="bronze")

        log.info("bronze.done", extra={
            "n_filings": len(filings_df),
            "n_facts":   len(facts_df),
            "filings_uri": filings_uri,
        })
        return filings_uri


def _flatten_filings(ticker: str, cik: str, subs: dict) -> list[dict]:
    recent = subs.get("filings", {}).get("recent", {})
    forms  = recent.get("form", [])
    dates  = recent.get("filingDate", [])
    access = recent.get("accessionNumber", [])
    period = recent.get("periodOfReport", [])
    rows: list[dict] = []
    for i, form in enumerate(forms):
        rows.append({
            "ticker":       ticker,
            "cik":          cik,
            "sector":       SECTOR_MAP.get(ticker),
            "form":         form,
            "filing_date":  dates[i] if i < len(dates) else None,
            "period":       period[i] if i < len(period) else None,
            "accession":    access[i] if i < len(access) else None,
            "company_name": subs.get("name"),
        })
    return rows


def _flatten_facts(ticker: str, cik: str, facts: dict) -> list[dict]:
    """Flatten us-gaap facts (Revenues, Assets, Liabilities...) into long-format rows."""
    us_gaap = facts.get("facts", {}).get("us-gaap", {})
    rows: list[dict] = []
    for concept, blob in us_gaap.items():
        units = blob.get("units", {})
        for unit, entries in units.items():
            for entry in entries:
                rows.append({
                    "ticker":  ticker,
                    "cik":     cik,
                    "sector":  SECTOR_MAP.get(ticker),
                    "concept": concept,
                    "unit":    unit,
                    "value":   entry.get("val"),
                    "start":   entry.get("start"),
                    "end":     entry.get("end"),
                    "fy":      entry.get("fy"),
                    "fp":      entry.get("fp"),
                    "form":    entry.get("form"),
                    "filed":   entry.get("filed"),
                })
    return rows


if __name__ == "__main__":
    run_extract()
