-- ============================================================================
-- Redshift Spectrum: mount the Glue catalog as an external schema so a
-- Redshift cluster can query the S3 medallion directly with no ingestion.
--
-- Replace <account_id>, <region>, and <iam_role_name> before running.
-- ============================================================================

DROP SCHEMA IF EXISTS spectrum_sec;

CREATE EXTERNAL SCHEMA spectrum_sec
FROM DATA CATALOG
DATABASE 'observability_full_stack'
IAM_ROLE 'arn:aws:iam::<account_id>:role/<iam_role_name>'
REGION '<region>'
CREATE EXTERNAL DATABASE IF NOT EXISTS;

-- Materialised view for BI (kept in Redshift, refreshed nightly)
CREATE MATERIALIZED VIEW mv_top_movers
    AUTO REFRESH YES
AS
WITH yoy AS (
    SELECT
        ticker,
        sector,
        report_year,
        "Revenues"                                                     AS revenues,
        LAG("Revenues") OVER (PARTITION BY ticker ORDER BY report_year) AS revenues_prev
    FROM spectrum_sec.gold_financials
)
SELECT
    ticker,
    sector,
    report_year,
    revenues,
    revenues_prev,
    (revenues - revenues_prev) / NULLIF(revenues_prev, 0) AS yoy_growth
FROM yoy
WHERE revenues_prev IS NOT NULL;

-- Quick sanity check: top-10 revenue growers in the most recent year
SELECT ticker, sector, report_year, yoy_growth
FROM mv_top_movers
WHERE report_year = (SELECT MAX(report_year) FROM mv_top_movers)
ORDER BY yoy_growth DESC
LIMIT 10;
