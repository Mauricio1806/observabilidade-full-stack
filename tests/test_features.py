"""Unit tests for the feature engineering modules."""

import numpy as np
import pandas as pd
import pytest

from src.feature_engineering.cross_sectional import compute_cross_sectional
from src.feature_engineering.financial_ratios import compute_financial_ratios
from src.feature_engineering.temporal_features import compute_temporal_features


@pytest.fixture
def gold_sample() -> pd.DataFrame:
    dates = pd.date_range("2020-03-31", periods=8, freq="QE-DEC")
    rows = []
    for ticker, sector, base_rev in [
        ("AAPL", "Technology",     80_000_000_000),
        ("MSFT", "Technology",     50_000_000_000),
        ("JPM",  "Financials",     40_000_000_000),
    ]:
        for i, d in enumerate(dates):
            rows.append({
                "ticker": ticker, "sector": sector,
                "end": d, "report_year": d.year, "report_quarter": d.quarter,
                "Revenues":            base_rev * (1 + i * 0.05),
                "NetIncomeLoss":       base_rev * 0.25 * (1 + i * 0.03),
                "GrossProfit":         base_rev * 0.4,
                "OperatingIncomeLoss": base_rev * 0.3,
                "Assets":              base_rev * 5,
                "AssetsCurrent":       base_rev * 1.5,
                "Liabilities":         base_rev * 3,
                "LiabilitiesCurrent":  base_rev * 1.0,
                "LongTermDebt":        base_rev * 1.0,
                "StockholdersEquity":  base_rev * 2,
                "CashAndCashEquivalentsAtCarryingValue": base_rev * 0.5,
                "ResearchAndDevelopmentExpense": base_rev * 0.1,
            })
    return pd.DataFrame(rows)


def test_financial_ratios_shape(gold_sample):
    out = compute_financial_ratios(gold_sample)
    assert not out.empty
    assert "fr_net_margin" in out.columns
    assert (out["fr_net_margin"].between(-1, 1)).all()


def test_financial_ratios_safe_div():
    df = pd.DataFrame({
        "ticker": ["X"], "sector": ["Test"], "end": [pd.Timestamp("2020-01-01")],
        "report_year": [2020],
        "Revenues": [0.0], "NetIncomeLoss": [100.0],
        "Assets": [np.nan], "StockholdersEquity": [200.0],
    })
    out = compute_financial_ratios(df)
    # Division by zero must yield NaN, not inf
    assert pd.isna(out.iloc[0]["fr_net_margin"])
    assert not np.isinf(out.iloc[0]["fr_net_margin"])


def test_temporal_features_yoy(gold_sample):
    out = compute_temporal_features(gold_sample)
    assert "tf_revenue_yoy" in out.columns
    # After 4 quarters we should have non-null YoY
    aapl = out[out["ticker"] == "AAPL"].sort_values("end")
    assert aapl["tf_revenue_yoy"].tail(3).notna().all()


def test_cross_sectional_z(gold_sample):
    ratios = compute_financial_ratios(gold_sample)
    cs = compute_cross_sectional(ratios)
    z_cols = [c for c in cs.columns if c.endswith("_z")]
    assert len(z_cols) > 0
    # Within each (sector, end) group, z-scores must be finite (or NaN)
    for c in z_cols:
        assert not np.isinf(cs[c].dropna()).any()
