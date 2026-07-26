"""
Family 2 — Temporal features.
YoY growth, rolling means, momentum, and volatility on core metrics.
All features are prefixed with tf_.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.observability.logger import get_logger
from src.observability.metrics import FEATURES_COMPUTED
from src.observability.tracing import traced

log = get_logger(__name__)


def _yoy(series: pd.Series) -> pd.Series:
    prev = series.shift(4)  # quarterly data: 4 lags = 1 year
    return ((series - prev) / prev.replace({0: np.nan})).replace([np.inf, -np.inf], np.nan)


@traced("features.temporal")
def compute_temporal_features(gold_financials: pd.DataFrame) -> pd.DataFrame:
    df = gold_financials.copy().sort_values(["ticker", "end"])
    df["end"] = pd.to_datetime(df["end"], errors="coerce")

    grouped = df.groupby("ticker", group_keys=False)

    out_frames: list[pd.DataFrame] = []
    for ticker, g in grouped:
        rev = g.get("Revenues", pd.Series(index=g.index, dtype="float64"))
        ni  = g.get("NetIncomeLoss", pd.Series(index=g.index, dtype="float64"))

        block = pd.DataFrame({
            "ticker":  ticker,
            "end":     g["end"],
            "tf_revenue_yoy":        _yoy(rev),
            "tf_net_income_yoy":     _yoy(ni),
            "tf_revenue_ma4":        rev.rolling(4, min_periods=2).mean(),
            "tf_revenue_ma8":        rev.rolling(8, min_periods=4).mean(),
            "tf_revenue_std4":       rev.rolling(4, min_periods=2).std(),
            "tf_revenue_momentum":   rev.pct_change(4).replace([np.inf, -np.inf], np.nan),
            "tf_net_income_volatility": ni.pct_change().rolling(8, min_periods=4).std(),
            "tf_positive_ni_streak": _streak(ni > 0),
        })
        out_frames.append(block)

    result = pd.concat(out_frames, ignore_index=True) if out_frames else pd.DataFrame()
    FEATURES_COMPUTED.labels(family="temporal").inc(len(result))
    log.info("features.temporal.done", extra={"rows": len(result)})
    return result


def _streak(bool_series: pd.Series) -> pd.Series:
    """Running count of consecutive True. Resets on False/NaN."""
    out = []
    n = 0
    for v in bool_series.fillna(False).astype(bool):
        n = n + 1 if v else 0
        out.append(n)
    return pd.Series(out, index=bool_series.index, dtype="int64")
