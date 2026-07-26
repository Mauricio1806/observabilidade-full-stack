# Feature catalogue

Every feature is one column in `data/features/features_v{semver}_{run_ts}.parquet` and is namespaced by a two-letter prefix so consumers (dashboards, ML jobs, the agent) can filter by concern.

## `fr_` — Financial ratios

Computed from the wide gold table `(ticker, sector, end, Revenues, NetIncomeLoss, Assets, ...)` in `feature_engineering/financial_ratios.py`. Division is protected by `_safe_div`, which returns NaN on zero or NaN denominators — never infinity.

| Feature | Formula | Notes |
| :--- | :--- | :--- |
| `fr_net_margin` | NetIncomeLoss / Revenues | |
| `fr_gross_margin` | GrossProfit / Revenues | |
| `fr_operating_margin` | OperatingIncomeLoss / Revenues | |
| `fr_return_on_assets` | NetIncomeLoss / Assets | |
| `fr_return_on_equity` | NetIncomeLoss / StockholdersEquity | |
| `fr_debt_to_equity` | Liabilities / StockholdersEquity | |
| `fr_debt_ratio` | Liabilities / Assets | |
| `fr_long_term_debt_ratio` | LongTermDebt / Assets | |
| `fr_current_ratio` | AssetsCurrent / LiabilitiesCurrent | |
| `fr_cash_ratio` | Cash / LiabilitiesCurrent | Uses `CashAndCashEquivalentsAtCarryingValue` |
| `fr_asset_turnover` | Revenues / Assets | |
| `fr_rnd_intensity` | R&D / Revenues | NaN if R&D not reported |
| `fr_revenues_usd` | raw | Kept so the agent can quote absolute numbers |
| `fr_net_income_usd` | raw | |
| `fr_assets_usd` | raw | |

## `tf_` — Temporal features

Quarterly-frequency inputs sorted by `end` per ticker.

| Feature | Definition |
| :--- | :--- |
| `tf_revenue_yoy` | `(Revenues[t] - Revenues[t-4]) / Revenues[t-4]` |
| `tf_net_income_yoy` | analog on NetIncomeLoss |
| `tf_revenue_ma4` | 4-quarter rolling mean of Revenues (min 2 periods) |
| `tf_revenue_ma8` | 8-quarter rolling mean of Revenues |
| `tf_revenue_std4` | 4-quarter rolling std |
| `tf_revenue_momentum` | `Revenues.pct_change(4)` |
| `tf_net_income_volatility` | 8-quarter rolling std of NI pct change |
| `tf_positive_ni_streak` | Consecutive quarters with NetIncomeLoss > 0 (resets on any non-positive) |

## `cs_` — Cross-sectional

Sector-relative signals computed inside each `(sector, end)` group in `cross_sectional.py`. For every target `col` in the list `[fr_net_margin, fr_gross_margin, fr_operating_margin, fr_return_on_assets, fr_return_on_equity, fr_debt_to_equity, fr_current_ratio, fr_asset_turnover, fr_rnd_intensity]` we materialise:

- `cs_{col}_z` — z-score inside the (sector, end) group, NaN when std is 0.
- `cs_{col}_rank` — percentile rank inside the same group, in `[0, 1]`.

This lets the agent answer *"Which Financials company has the strongest ROE vs its peers this quarter?"* with a single `rank_by_feature` call.

## `tx_` — Text and cadence

Derived from silver filings (and optional filing text).

| Feature | Definition |
| :--- | :--- |
| `tx_n_primary_filings` | Count of 10-K/Q/8-K per (ticker, year) |
| `tx_mean_days_between` | Mean gap in days between consecutive primary filings |
| `tx_max_gap_days` | Max gap in days |
| `tx_pos_count` | LM-abridged positive lexicon count (when filing_text given) |
| `tx_neg_count` | LM-abridged negative lexicon count |
| `tx_unc_count` | Uncertainty lexicon count |
| `tx_len_tokens` | Total tokens in filing text |
| `tx_polarity` | `(pos - neg) / len_tokens` |

The sentiment features are gated on the caller providing a `filing_text` DataFrame to `compute_text_features`. In the default pipeline that argument is `None` (SEC EDGAR filings are HTML/XBRL and require a dedicated MD&A extractor). The infrastructure is ready — plug in your extractor of choice (BeautifulSoup on `<TYPE>10-K` sections, or an S3-hosted text corpus) and the features materialise.

## Versioning and drift

Every build writes to `features_v{semver}_{run_ts}.parquet` and updates `_LATEST.json` with the version, path, DQ summary, and `feature_cols` list. When at least two versions exist, the builder computes a **10-bin population stability index** per feature vs the previous version:

- PSI < 0.10 — no drift
- 0.10 ≤ PSI < 0.25 — moderate drift, ticket the feature owner
- PSI ≥ 0.25 — significant drift, warning log + Grafana red band

The score is emitted as `sec_feature_drift_psi{feature_name="..."}`.
