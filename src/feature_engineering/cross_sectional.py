"""
Family 3 — Cross-sectional (sector-relative) features.
Z-scores and pct-ranks per (sector, period). Prefix cs_.
Lets the agent answer "vs sector" questions without re-aggregating.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.observability.logger import get_logger
from src.observability.metrics import FEATURES_COMPUTED
from src.observability.tracing import traced

log = get_logger(__name__)


TARGETS = [
    "fr_net_margin", "fr_gross_margin", "fr_operating_margin",
    "fr_return_on_assets", "fr_return_on_equity",
    "fr_debt_to_equity", "fr_current_ratio",
    "fr_asset_turnover", "fr_rnd_intensity",
]


@traced("features.cross_sectional")
def compute_cross_sectional(feature_df: pd.DataFrame) -> pd.DataFrame:
    """
    feature_df: joined table with fr_* + sector + end.
    Emits cs_*_z (z-score inside sector-period) and cs_*_rank (0-1 rank).
    """
    if "sector" not in feature_df.columns:
        log.warning("features.cs.skip", extra={"reason": "no sector column"})
        return feature_df[["ticker","end"]].copy()

    df = feature_df.copy()
    df["end"] = pd.to_datetime(df["end"], errors="coerce")

    keys = ["sector", "end"]
    result = df[["ticker","sector","end"]].copy()

    for col in TARGETS:
        if col not in df.columns:
            continue
        grouped = df.groupby(keys)[col]
        mu   = grouped.transform("mean")
        sd   = grouped.transform("std")
        rank = grouped.rank(pct=True)

        result[f"cs_{col}_z"]    = ((df[col] - mu) / sd.replace({0: np.nan})).replace(
            [np.inf, -np.inf], np.nan
        )
        result[f"cs_{col}_rank"] = rank

    FEATURES_COMPUTED.labels(family="cross_sectional").inc(len(result))
    log.info("features.cs.done", extra={
        "rows": len(result),
        "cols": [c for c in result.columns if c.startswith("cs_")],
    })
    return result
