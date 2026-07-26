"""
Family 4 — Text features derived from filing metadata + textual payload when available.
No FinBERT dependency: dictionary heuristic (abridged Loughran-McDonald)
to keep the pipeline light. If filing_text is provided, sentiment is applied on top.
Prefix tx_.
"""

from __future__ import annotations

import re

import pandas as pd

from src.observability.logger import get_logger
from src.observability.metrics import FEATURES_COMPUTED
from src.observability.tracing import traced

log = get_logger(__name__)

# Abridged Loughran-McDonald dictionary. Swap for the full LM 2023 lexicon in prod.
_POSITIVE = {
    "achieve","achieved","advantage","benefit","boost","enhance","exceed",
    "expand","grew","growth","improved","increase","opportunity","outperform",
    "positive","profit","record","strong","success","successful","upside",
}
_NEGATIVE = {
    "adverse","challenge","concern","decline","decrease","deficit","delay",
    "difficult","disrupt","downturn","impair","impairment","litigation",
    "loss","material weakness","negative","reduce","restructure","risk",
    "shortfall","underperform","weak","worsen",
}
_UNCERTAINTY = {
    "approximate","assume","depend","could","may","might","possibly",
    "probable","tentative","uncertain","unpredictable","volatile",
}

_TOKEN = re.compile(r"[a-z']+")


def _score(text: str, lex: set[str]) -> int:
    if not isinstance(text, str) or not text:
        return 0
    return sum(1 for tok in _TOKEN.findall(text.lower()) if tok in lex)


@traced("features.text")
def compute_text_features(
    silver_filings: pd.DataFrame,
    filing_text: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """
    silver_filings: rows per filing. Used for filing-cadence signals.
    filing_text: optional DF with [ticker, accession, text]. Used for sentiment.
    """
    filings = silver_filings.copy()
    filings["filing_date"] = pd.to_datetime(filings["filing_date"], errors="coerce")
    filings = filings.sort_values(["ticker","filing_date"])

    # Cadence features per ticker per year
    filings["days_since_last_primary"] = (
        filings[filings["is_primary"]]
        .groupby("ticker")["filing_date"]
        .diff().dt.days
    )
    cadence = (
        filings[filings["is_primary"]]
        .groupby(["ticker","filing_year"], as_index=False)
        .agg(tx_n_primary_filings=("accession","count"),
             tx_mean_days_between=("days_since_last_primary","mean"),
             tx_max_gap_days=("days_since_last_primary","max"))
    )

    # Sentiment on filing text if provided
    if filing_text is not None and len(filing_text):
        text_scores = filing_text.copy()
        text_scores["tx_pos_count"] = text_scores["text"].apply(lambda t: _score(t, _POSITIVE))
        text_scores["tx_neg_count"] = text_scores["text"].apply(lambda t: _score(t, _NEGATIVE))
        text_scores["tx_unc_count"] = text_scores["text"].apply(lambda t: _score(t, _UNCERTAINTY))
        text_scores["tx_len_tokens"] = text_scores["text"].apply(
            lambda t: len(_TOKEN.findall(t.lower())) if isinstance(t, str) else 0
        )
        denom = text_scores["tx_len_tokens"].replace({0: 1})
        text_scores["tx_polarity"] = (
            (text_scores["tx_pos_count"] - text_scores["tx_neg_count"]) / denom
        )
        cadence = cadence.merge(
            text_scores[["ticker","tx_polarity","tx_neg_count","tx_pos_count","tx_unc_count"]]
            .groupby("ticker").mean(numeric_only=True).reset_index(),
            on="ticker", how="left",
        )

    FEATURES_COMPUTED.labels(family="text").inc(len(cadence))
    log.info("features.text.done", extra={"rows": len(cadence)})
    return cadence
