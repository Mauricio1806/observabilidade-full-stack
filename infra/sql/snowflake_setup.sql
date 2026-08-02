-- ============================================================================
-- Snowflake Setup: SEC EDGAR Intelligent Lakehouse
-- Account: RCC94616 | Region: us-east-1 | User: MAURICIO
-- Run each statement separately as ACCOUNTADMIN
-- ============================================================================

-- Step 1: Database + Schema + Warehouse
CREATE DATABASE IF NOT EXISTS SEC_EDGAR_LAKEHOUSE;
CREATE SCHEMA IF NOT EXISTS SEC_EDGAR_LAKEHOUSE.MEDALLION;
CREATE WAREHOUSE IF NOT EXISTS COMPUTE_WH
    WAREHOUSE_SIZE = 'X-SMALL'
    AUTO_SUSPEND = 60
    AUTO_RESUME = TRUE
    INITIALLY_SUSPENDED = TRUE;

-- Step 2: Storage Integration (Snowflake <-> S3)
-- Replace STORAGE_AWS_ROLE_ARN with your AWS account's role ARN
CREATE OR REPLACE STORAGE INTEGRATION S3_OBSERVABILIDADE
    TYPE = EXTERNAL_STAGE
    STORAGE_PROVIDER = 'S3'
    ENABLED = TRUE
    STORAGE_AWS_ROLE_ARN = 'arn:aws:iam::<ACCOUNT_ID>:role/snowflake-s3-integration-role'
    STORAGE_ALLOWED_LOCATIONS = ('s3://<DATA_BUCKET>/');

-- Step 3: Get IAM values to configure AWS trust policy
-- Run this and copy STORAGE_AWS_IAM_USER_ARN and STORAGE_AWS_EXTERNAL_ID
-- Then update the IAM role trust policy in AWS with those values
DESC INTEGRATION S3_OBSERVABILIDADE;

-- Step 4: File Format
CREATE OR REPLACE FILE FORMAT MEDALLION.PARQUET_FORMAT
    TYPE = PARQUET;

-- Step 5: External Stage pointing to S3 medallion data
CREATE OR REPLACE STAGE MEDALLION.S3_MEDALLION
    URL = 's3://<DATA_BUCKET>/observability-full-stack/data/'
    STORAGE_INTEGRATION = S3_OBSERVABILIDADE
    FILE_FORMAT = (TYPE = PARQUET);

-- Step 6: View over the feature store parquet
-- Replace the filename with the latest features parquet file
CREATE OR REPLACE VIEW MEDALLION.FEATURES_LATEST AS
SELECT
    $1:ticker::STRING    AS ticker,
    $1:sector::STRING    AS sector,
    $1:end::TIMESTAMP    AS report_end,
    $1:report_year::INT  AS report_year,
    $1:fr_net_margin::FLOAT          AS fr_net_margin,
    $1:fr_gross_margin::FLOAT        AS fr_gross_margin,
    $1:fr_operating_margin::FLOAT    AS fr_operating_margin,
    $1:fr_return_on_assets::FLOAT    AS fr_return_on_assets,
    $1:fr_return_on_equity::FLOAT    AS fr_return_on_equity,
    $1:fr_debt_to_equity::FLOAT      AS fr_debt_to_equity,
    $1:fr_current_ratio::FLOAT       AS fr_current_ratio,
    $1:fr_rnd_intensity::FLOAT       AS fr_rnd_intensity,
    $1:fr_revenues_usd::FLOAT        AS fr_revenues_usd,
    $1:fr_net_income_usd::FLOAT      AS fr_net_income_usd,
    $1:tf_revenue_yoy::FLOAT         AS tf_revenue_yoy,
    $1:cs_fr_net_margin_rank::FLOAT  AS cs_net_margin_rank,
    $1:cs_fr_return_on_equity_rank::FLOAT AS cs_roe_rank
FROM @MEDALLION.S3_MEDALLION/features/
(FILE_FORMAT => 'MEDALLION.PARQUET_FORMAT',
 PATTERN => '.*\.parquet');

-- Step 7: Verify
SELECT * FROM MEDALLION.FEATURES_LATEST
WHERE ticker = 'AAPL'
ORDER BY report_year DESC
LIMIT 3;

-- ============================================================================
-- Sector analysis example
-- ============================================================================
SELECT
    sector,
    COUNT(DISTINCT ticker)              AS n_companies,
    ROUND(AVG(fr_net_margin) * 100, 2) AS avg_net_margin_pct,
    ROUND(AVG(fr_rnd_intensity) * 100, 2) AS avg_rnd_intensity_pct,
    ROUND(AVG(fr_return_on_equity) * 100, 2) AS avg_roe_pct
FROM MEDALLION.FEATURES_LATEST
WHERE report_year = 2026
GROUP BY sector
ORDER BY avg_net_margin_pct DESC;
