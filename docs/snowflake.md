# Snowflake Integration

The Snowflake layer mounts the S3 medallion as an External Stage, making all
parquet files queryable via standard SQL — no ingestion pipeline required.

## Architecture

```
S3 (observabilidade-full-stack bucket)
  └── observability-full-stack/data/
        ├── bronze/    (raw filings + facts)
        ├── silver/    (cleaned + typed)
        ├── gold/      (pivoted financials)
        └── features/  (44-feature store)
              ↑
        Storage Integration (IAM AssumeRole)
              ↑
        Snowflake External Stage (S3_MEDALLION)
              ↑
        View: MEDALLION.FEATURES_LATEST
```

## Resources created

| Resource | Name | Purpose |
|---|---|---|
| Database | `SEC_EDGAR_LAKEHOUSE` | Top-level namespace |
| Schema | `MEDALLION` | Bronze/Silver/Gold/Features |
| Warehouse | `COMPUTE_WH` (X-Small) | Auto-suspend 60s |
| Storage Integration | `S3_OBSERVABILIDADE` | IAM AssumeRole to S3 |
| External Stage | `S3_MEDALLION` | S3 path → Snowflake |
| File Format | `PARQUET_FORMAT` | Parquet reader |
| View | `FEATURES_LATEST` | All 44 features typed |

## Setup

See [`infra/sql/snowflake_setup.sql`](../infra/sql/snowflake_setup.sql) for
the complete DDL. The setup requires:

1. Creating a Snowflake account on AWS us-east-1 (same region as S3).
2. Creating an IAM role `snowflake-s3-integration-role` in your AWS account.
3. Running `DESC INTEGRATION S3_OBSERVABILIDADE` in Snowflake and updating
   the IAM trust policy with the returned `STORAGE_AWS_IAM_USER_ARN` and
   `STORAGE_AWS_EXTERNAL_ID`.

## Example queries

```sql
-- Apple latest metrics
SELECT ticker, report_year, fr_net_margin, fr_gross_margin, fr_rnd_intensity
FROM MEDALLION.FEATURES_LATEST
WHERE ticker = 'AAPL'
ORDER BY report_year DESC
LIMIT 3;

-- Top 10 companies by ROE
SELECT ticker, sector, report_year, fr_return_on_equity
FROM MEDALLION.FEATURES_LATEST
ORDER BY fr_return_on_equity DESC
LIMIT 10;

-- Sector averages
SELECT sector,
       ROUND(AVG(fr_net_margin) * 100, 2)    AS avg_net_margin_pct,
       ROUND(AVG(fr_rnd_intensity) * 100, 2) AS avg_rnd_pct
FROM MEDALLION.FEATURES_LATEST
WHERE report_year = 2026
GROUP BY sector
ORDER BY avg_net_margin_pct DESC;
```

## Cost

The X-Small warehouse auto-suspends after 60 seconds of inactivity.
A typical analytical query costs < $0.001 on the trial ($400 credit).
