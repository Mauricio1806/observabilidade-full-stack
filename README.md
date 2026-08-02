# observability-full-stack

**Production-grade SEC EDGAR medallion lakehouse with end-to-end observability, a versioned feature store, a Claude-powered analytical agent — and a multi-cloud footprint across Docker, AWS, and Snowflake.**

[![CI](https://github.com/Mauricio1806/observabilidade-full-stack/actions/workflows/ci.yml/badge.svg)](https://github.com/Mauricio1806/observabilidade-full-stack/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.12-blue)
![airflow](https://img.shields.io/badge/airflow-2.10-017CEE)
![aws](https://img.shields.io/badge/AWS-S3%20%7C%20Glue%20%7C%20Athena%20%7C%20Lambda%20%7C%20Step%20Functions-FF9900)
![snowflake](https://img.shields.io/badge/Snowflake-External%20Stage%20%7C%20View-29B5E8)
![observability](https://img.shields.io/badge/OTel%20%7C%20Prometheus%20%7C%20Grafana%20%7C%20Loki%20%7C%20Tempo-purple)
![agent](https://img.shields.io/badge/Anthropic-Claude%20Haiku%204.5-D97757)

This project takes the classic bronze/silver/gold pipeline over SEC EDGAR (~50 S&P 500 companies) and pushes it in three directions that senior data engineering roles actually evaluate:

1. **Full-stack observability** — every layer, every ratio, every LLM tool call ends up as a correlated trace, metric, and structured log.
2. **Feature engineering with drift monitoring** — a versioned parquet feature store with 40+ financial, temporal, cross-sectional and text features, PSI drift alerts between versions.
3. **Integrated Claude agent** — a stateless FastAPI (local) or Lambda (AWS) service that answers analyst questions using typed tools bound to the feature store, with an Athena escape hatch for arbitrary SQL.

---

## Architecture

```
                     ┌──────────────────┐
                     │  SEC EDGAR APIs  │
                     └────────┬─────────┘
                              │  rate-limited (8.3 req/s) · retries · OTel spans
                              ▼
   ┌─────────────────────────────────────────────────────────────────┐
   │  BRONZE  →  SILVER  →  GOLD  →  FEATURE STORE  (Parquet/S3)    │
   │  (raw)     (typed +   (pivot)   fr_ · tf_ · cs_ · tx_          │
   │            DQ gate)             PSI drift per version           │
   └──────┬─────────────┬──────────────┬────────────┬───────────────┘
          │ OpenLineage │ Prometheus   │ OTel traces│ Loki logs
          ▼             ▼             ▼            ▓
      ┌────────┐   ┌──────────┐  ┌───────┐   ┌──────┐
      │Marquez │   │Prometheus│  │ Tempo │   │ Loki │
      └────────┘   └────┬─────┘  └───┬───┘   └──┬───┘
                        └────────────┴───────────┘
                                     │
                               ┌──────────┐
                               │ Grafana  │  Pipeline SLO · Feature Drift · Agent
                               └──────────┘

   ┌──────────────────────────────────────────────────────────────┐
   │  Agent  (FastAPI locally · Lambda on AWS)                    │
   │  claude-haiku-4-5 + typed tools                              │
   │  ├── get_company_features                                    │
   │  ├── compare_companies                                       │
   │  ├── rank_by_feature                                         │
   │  ├── get_recent_filings                                      │
   │  └── run_athena_query  (AWS-only escape hatch)               │
   └──────────────────────────────────────────────────────────────┘

   ┌──────────────────────────────────────────────────────────────┐
   │  Snowflake                                                   │
   │  External Stage → S3 → View MEDALLION.FEATURES_LATEST       │
   │  Zero ingestion · standard SQL · auto-suspend warehouse      │
   └──────────────────────────────────────────────────────────────┘
```

---

## What is in each pillar

### Observability

- **Structured JSON logs** with automatic `trace_id`/`span_id` injection (Loki-native).
- **OpenTelemetry traces** on every SEC HTTP call, DQ check, feature computation, tool invocation and agent step; exported via OTel Collector to Tempo.
- **Prometheus metrics** — 12 curated metrics covering ingestion latency, layer row counts, DQ pass rates, per-feature null rates, PSI drift scores, agent latency, tool fan-out and token spend.
- **Data quality engine** — custom expectation runner (`expect_row_count_between`, `expect_no_nulls`, `expect_unique`, `expect_values_in_range`, `expect_custom`) with `warn`/`critical` severities. Critical failures block the pipeline.
- **OpenLineage** — every stage emits START/COMPLETE events to Marquez for a live dataset topology.
- **CloudWatch** — curated subset of metrics pushed to CloudWatch when `CLOUDWATCH_ENABLED=true`, keeping AWS-native alarms alive.

### Feature engineering

| Prefix | Family | Examples |
| :--- | :--- | :--- |
| `fr_` | Financial ratios | `fr_net_margin`, `fr_return_on_equity`, `fr_debt_to_equity`, `fr_rnd_intensity` |
| `tf_` | Temporal | `fr_revenue_yoy`, `tf_revenue_ma8`, `tf_net_income_volatility`, `tf_positive_ni_streak` |
| `cs_` | Cross-sectional | `cs_fr_net_margin_z`, `cs_fr_return_on_equity_rank` (z-score & percentile inside sector-period) |
| `tx_` | Text & cadence | `tx_n_primary_filings`, `tx_mean_days_between`, `tx_polarity` |

Versioned as `features_v{semver}_{run_ts}.parquet`. Every build computes **PSI drift** vs the previous version per feature and alarms when PSI > 0.25.

### Agent

- Anthropic messages API with `tool_use`. No LangGraph — the state machine is 60 lines of Python.
- Typed tools bound directly to the feature store plus an `run_athena_query` escape hatch on AWS.
- Full instrumentation: one OTel span per turn, one per tool call, per-tool counter, latency histogram, token counters.
- Two deployment targets: `uvicorn` locally, Lambda container image on AWS (same code).
- Offline eval DAG runs a 5-question benchmark nightly and stores p50/p95/steps.

---

## Metrics at a glance

| Metric | Type | Purpose |
| :--- | :--- | :--- |
| `sec_ingested_filings_total` | counter | Throughput per `ticker, form_type` |
| `sec_ingestion_latency_seconds` | histogram | SEC EDGAR call latency by `endpoint, status` |
| `sec_layer_rows` | gauge | Row count per medallion layer |
| `sec_quality_checks_total` | counter | Pass/fail per check and layer |
| `sec_quality_score` | gauge | DQ score per layer (0–1) |
| `sec_features_computed_total` | counter | Rows materialised per feature family |
| `sec_feature_null_rate` | gauge | Null rate per feature |
| `sec_feature_drift_psi` | gauge | PSI vs previous feature-store version |
| `sec_agent_requests_total` | counter | Agent invocations by route and status |
| `sec_agent_latency_seconds` | histogram | End-to-end agent latency |
| `sec_agent_tool_calls_total` | counter | Tool fan-out per turn |
| `sec_agent_tokens_total` | counter | Input/output tokens (spend proxy) |

---

## Tech stack

| Layer | Technology |
| :--- | :--- |
| Language | Python 3.12 |
| Data plane | pandas 2.2, pyarrow 17, Parquet |
| Orchestration | Apache Airflow 2.10 (local) · AWS Step Functions + EventBridge (cloud) |
| Storage | Local FS · S3 with Glacier lifecycle |
| Catalog | AWS Glue Data Catalog + daily crawler |
| Query | AWS Athena (cost-capped) · Snowflake External Stage + View |
| Agent | Anthropic claude-haiku-4-5 · FastAPI 0.115 · AWS Lambda (x86_64, container) |
| Observability | OpenTelemetry 1.27, Prometheus, Grafana 11, Loki 3, Tempo 2, Marquez (OpenLineage), CloudWatch |
| IaC | Terraform 1.6 (S3, Glue, Athena, Lambda, ECR, Step Functions, EventBridge, IAM) |
| CI | GitHub Actions (ruff + pytest + terraform fmt/validate + docker build) |

---

## Repository layout

```
observability-full-stack/
├── src/
│   ├── observability/        logger · tracing · metrics · quality · lineage
│   ├── ingestion/            EDGAR client + bronze layer
│   ├── transformation/       silver (DQ gate) · gold (XBRL pivot)
│   ├── feature_engineering/  ratios · temporal · cross_sectional · text · feature_store (PSI drift)
│   ├── agent/                Claude tool-use loop · FastAPI server
│   └── aws/                  S3 adapter · Glue catalog · Athena client · CloudWatch · Lambda handler
├── airflow/dags/             ingest · features · agent_eval
├── infra/
│   ├── terraform/            S3 · Glue · Athena · Lambda · Step Functions · EventBridge · IAM
│   ├── step_functions/       ASL pipeline definition
│   └── sql/                  athena_views.sql · snowflake_setup.sql · redshift_spectrum.sql
├── observability/            Prometheus · Tempo · OTel Collector configs · Grafana dashboards (3)
├── tests/                    18 unit tests (features, DQ engine, EDGAR client, agent tools)
├── docker-compose.yml        Airflow + agent + full observability stack
├── Dockerfile.agent          FastAPI agent container
├── Dockerfile.lambda         Lambda container (x86_64)
├── Makefile                  up · down · ingest · features · agent · test · lint · tf-plan
└── docs/                     architecture.md · observability.md · aws.md · features.md · agent.md · snowflake.md
```

---

## Quickstart — local

```bash
# 1. Copy and fill in your keys
cp .env.example .env
# Set ANTHROPIC_API_KEY in .env

# 2. Start the full stack
make up

# 3. Run the pipeline
make ingest    # bronze → silver → gold (~20 min, SEC rate limit)
make features  # feature store with PSI drift check

# 4. Ask the agent
curl -X POST http://localhost:8000/agent/chat \
  -H 'content-type: application/json' \
  -d '{"message":"Which S&P 500 technology company has the highest R&D intensity?"}'

# 5. Open dashboards
# Grafana:  http://localhost:3000  (admin/admin)
# Airflow:  http://localhost:8080  (admin/admin123)
# Marquez:  http://localhost:3080
```

---

## Quickstart — AWS

```bash
cd infra/terraform
terraform init
terraform apply \
  -var="data_bucket_name=my-unique-bucket" \
  -var="lambda_image_uri=<account>.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-dev-agent:latest"

# Build and push the Lambda image
aws ecr get-login-password --region us-east-1 \
  | docker login --username AWS --password-stdin <account>.dkr.ecr.us-east-1.amazonaws.com
docker buildx build --provenance=false --platform linux/amd64 \
  -f Dockerfile.lambda \
  -t <account>.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-dev-agent:latest \
  --push .

# Trigger the pipeline
aws stepfunctions start-execution \
  --state-machine-arn $(terraform output -raw pipeline_arn)

# Test the Lambda agent
aws lambda invoke \
  --function-name observability-full-stack-dev-agent \
  --payload '{"message":"What is Apple net margin?"}' \
  --cli-binary-format raw-in-base64-out \
  response.json && cat response.json
```

---

## Quickstart — Snowflake

See [`infra/sql/snowflake_setup.sql`](infra/sql/snowflake_setup.sql) for the complete DDL. In short:

```sql
-- 1. Create storage integration pointing to your S3 bucket
CREATE STORAGE INTEGRATION S3_INTEGRATION ...;

-- 2. Update the IAM trust policy with the values from DESC INTEGRATION
DESC INTEGRATION S3_INTEGRATION;

-- 3. Create the external stage and view
CREATE STAGE MEDALLION.S3_MEDALLION URL='s3://...' STORAGE_INTEGRATION=S3_INTEGRATION;
CREATE VIEW MEDALLION.FEATURES_LATEST AS SELECT $1:ticker::STRING, ...;

-- 4. Query directly — no ingestion needed
SELECT ticker, fr_net_margin, fr_rnd_intensity
FROM MEDALLION.FEATURES_LATEST
WHERE sector = 'Technology'
ORDER BY fr_rnd_intensity DESC
LIMIT 10;
```

---

## Agent example

```
User: Which S&P 500 technology company has the highest R&D intensity?

Step 1 → rank_by_feature(feature=fr_rnd_intensity, sector=Technology, top_n=10)
Step 2 → end_turn

Answer:
META leads all tracked S&P 500 Technology companies in R&D intensity,
spending ~31.4 cents of every revenue dollar on R&D (FY2026-Q1).

| Rank | Ticker | R&D Intensity | Period   |
|------|--------|---------------|----------|
| 1    | META   | 31.4%         | Mar 2026 |
| 2    | AMD    | 23.4%         | Mar 2026 |
| 3    | NOW    | 22.9%         | Jun 2026 |
```

---

## Grafana dashboards

Three dashboards ship pre-provisioned under the **SEC EDGAR Lakehouse** folder:

- **Pipeline SLOs** — row counts, DQ gauge (green ≥ 0.98, red < 0.90), EDGAR p95 latency, failed-check rate.
- **Feature Store — Health & Drift** — features per family, top-15 null rates, top-20 PSI drift with red band at 0.25.
- **Agent — Traffic, Latency & Cost** — requests/min by status, p50/p95/p99 latency, tool fan-out, tokens per minute.

---

## Testing & CI

18 unit tests covering feature computation, DQ engine, EDGAR client (429 retry, exhaustion), and every agent tool. `pytest` + `ruff` + `terraform fmt/validate` + `docker build` run on every push via GitHub Actions.

```bash
make test   # pytest
make lint   # ruff check
```

---

**Author** — [Mauricio Behrens](https://linkedin.com/in/mauricio-behrens) · Senior Data Engineer
