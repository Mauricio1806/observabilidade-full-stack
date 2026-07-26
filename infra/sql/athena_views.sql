-- ============================================================================
-- Athena views for the SEC EDGAR medallion.
-- Register with `python -m src.aws.athena_client < infra/sql/athena_views.sql`
-- or via `aws athena start-query-execution ...`
-- Assumes the Glue database `observability_full_stack` is populated by the
-- daily crawler defined in Terraform.
-- ============================================================================

-- Latest financials snapshot per ticker (one row per company)
CREATE OR REPLACE VIEW v_gold_financials_latest AS
SELECT
    ticker,
    sector,
    "end"                  AS report_end,
    report_year,
    report_quarter,
    "Revenues"             AS revenues_usd,
    "NetIncomeLoss"        AS net_income_usd,
    "GrossProfit"          AS gross_profit_usd,
    "OperatingIncomeLoss"  AS operating_income_usd,
    "Assets"               AS assets_usd,
    "Liabilities"          AS liabilities_usd,
    "StockholdersEquity"   AS equity_usd
FROM (
    SELECT
        *,
        ROW_NUMBER() OVER (PARTITION BY ticker ORDER BY "end" DESC) AS rn
    FROM gold_financials
)
WHERE rn = 1;

-- Sector aggregates
CREATE OR REPLACE VIEW v_sector_aggregates AS
SELECT
    sector,
    report_year,
    COUNT(DISTINCT ticker)                   AS n_companies,
    APPROX_PERCENTILE("Revenues",      0.5)  AS revenues_p50,
    APPROX_PERCENTILE("Revenues",      0.9)  AS revenues_p90,
    APPROX_PERCENTILE("NetIncomeLoss", 0.5)  AS net_income_p50,
    AVG("Revenues")                          AS revenues_avg,
    SUM("Revenues")                          AS revenues_total
FROM gold_financials
GROUP BY sector, report_year;

-- Filing cadence per ticker and year
CREATE OR REPLACE VIEW v_filing_cadence AS
SELECT
    ticker,
    YEAR(filing_date)                            AS filing_year,
    COUNT(*)                                     AS n_filings,
    SUM(CASE WHEN form = '10-K' THEN 1 ELSE 0 END) AS n_10k,
    SUM(CASE WHEN form = '10-Q' THEN 1 ELSE 0 END) AS n_10q,
    SUM(CASE WHEN form = '8-K'  THEN 1 ELSE 0 END) AS n_8k
FROM bronze_filings
GROUP BY ticker, YEAR(filing_date);

-- Sector-relative percentile of a company's net margin
CREATE OR REPLACE VIEW v_net_margin_rank AS
WITH margins AS (
    SELECT
        ticker,
        sector,
        report_year,
        CASE WHEN "Revenues" > 0
             THEN "NetIncomeLoss" / "Revenues"
             ELSE NULL END AS net_margin
    FROM gold_financials
)
SELECT
    ticker,
    sector,
    report_year,
    net_margin,
    PERCENT_RANK() OVER (
        PARTITION BY sector, report_year
        ORDER BY net_margin
    ) AS sector_pct_rank
FROM margins
WHERE net_margin IS NOT NULL;
