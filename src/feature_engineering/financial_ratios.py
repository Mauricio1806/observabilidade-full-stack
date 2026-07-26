"""
Family 1 — Financial ratios per (ticker, period).
Each ratio is a feature named with the fr_<snake_case> convention.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.observability.logger import get_logger
from src.observability.metrics import FEATURES_COMPUTED
from src.observability.tracing import traced

log = get_logger(__name__)


def _safe_div(num: pd.Series, den: pd.Series) -> pd.Series:
    """Division that returns NaN on 0 or NaN denominators (no infs)."""
    d = den.replace({0: np.nan})
    return (num / d).replace([np.inf, -np.inf], np.nan)


@traced("features.financial_ratios")
def compute_financial_ratios(gold_financials: pd.DataFrame) -> pd.DataFrame:
    """
    Input: gold.financials with columns [ticker, sector, end, Revenues, NetIncomeLoss, ...]
    Output: DataFrame keyed by (ticker, end) with fr_* feature columns.
    """
    df = gold_financials.copy()

    def col(name: str) -> pd.Series:
        return df[name] if name in df.columns else pd.Series(index=df.index, dtype="float64")

    out = pd.DataFrame({
        "ticker":      df["ticker"],
        "sector":      df.get("sector"),
        "end":         df["end"],
        "report_year": df.get("report_year"),

        # Profitability
        "fr_net_margin":         _safe_div(col("NetIncomeLoss"),      col("Revenues")),
        "fr_gross_margin":       _safe_div(col("GrossProfit"),        col("Revenues")),
        "fr_operating_margin":   _safe_div(col("OperatingIncomeLoss"),col("Revenues")),
        "fr_return_on_assets":   _safe_div(col("NetIncomeLoss"),      col("Assets")),
        "fr_return_on_equity":   _safe_div(col("NetIncomeLoss"),      col("StockholdersEquity")),

        # Leverage & solvency
        "fr_debt_to_equity":     _safe_div(col("Liabilities"),        col("StockholdersEquity")),
        "fr_debt_ratio":         _safe_div(col("Liabilities"),        col("Assets")),
        "fr_long_term_debt_ratio":_safe_div(col("LongTermDebt"),      col("Assets")),

        # Liquidity
        "fr_current_ratio":      _safe_div(col("AssetsCurrent"),      col("LiabilitiesCurrent")),
        "fr_cash_ratio":         _safe_div(
            col("CashAndCashEquivalentsAtCarryingValue"), col("LiabilitiesCurrent")
        ),

        # Efficiency & size
        "fr_asset_turnover":     _safe_div(col("Revenues"),           col("Assets")),
        "fr_rnd_intensity":      _safe_div(col("ResearchAndDevelopmentExpense"), col("Revenues")),

        # Raw scalars kept for reference (useful for the agent's tool answers)
        "fr_revenues_usd":       col("Revenues"),
        "fr_net_income_usd":     col("NetIncomeLoss"),
        "fr_assets_usd":         col("Assets"),
    })

    FEATURES_COMPUTED.labels(family="financial_ratios").inc(len(out))
    log.info("features.financial_ratios.done", extra={
        "rows": len(out), "cols": [c for c in out.columns if c.startswith("fr_")],
    })
    return out
