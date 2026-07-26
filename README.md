# observabilidade-full-stack

**SEC EDGAR medallion lakehouse with production-grade observability, a versioned feature store, and a Claude-powered analytical agent — deployable to local Docker or AWS (S3 + Glue + Athena + Lambda + Step Functions).**

[![CI](https://github.com/Mauricio1806/observabilidade-full-stack/actions/workflows/ci.yml/badge.svg)](https://github.com/Mauricio1806/observabilidade-full-stack/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.12-blue)
![airflow](https://img.shields.io/badge/airflow-2.10-017CEE)
![aws](https://img.shields.io/badge/AWS-S3%20%7C%20Glue%20%7C%20Athena%20%7C%20Lambda%20%7C%20StepFunctions-FF9900)
![observability](https://img.shields.io/badge/OTel%20%7C%20Prometheus%20%7C%20Grafana%20%7C%20Loki%20%7C%20Tempo-purple)
![agent](https://img.shields.io/badge/Anthropic-Claude%20Sonnet%204.6-D97757)

This project takes the classic bronze/silver/gold pipeline over SEC EDGAR (~50 S&P 500 companies) and pushes it in three directions that senior data engineering roles actually care about:

1. **Full-stack observability** — every layer, every ratio, every LLM tool call ends up as a correlated trace, metric, and structured log. If it can silently drift, we alarm on it.
2. **Feature engineering with drift monitoring** — a versioned parquet feature store with 40+ financial, temporal, cross-sectional and text features, PSI drift alerts between versions.
3. **Integrated Claude agent** — a stateless FastAPI (or Lambda) service that answers analyst questions by calling typed tools bound directly to the feature store, with Athena as an escape hatch for arbitrary SQL.

## Table of contents

- [Architecture](#architecture)
- [What's in each pillar](#whats-in-each-pillar)
- [Metrics at a glance](#metrics-at-a-glance)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Quickstart (local)](#quickstart-local)
- [Quickstart (AWS)](#quickstart-aws)
- [Talking to the agent](#talking-to-the-agent)
- [Observability tour](#observability-tour)
- [Feature catalogue](#feature-catalogue)
- [Testing & CI](#testing--ci)

---

## Architecture

```
                     ┌──────────────────┐
                     │  SEC EDGAR APIs  │
                     └────────┬─────────┘
                              │  rate-limited (8.3 req/s), retries, spans
                              ▼
   ┌────────────────────────────────────────────────────────────────┐
   │  BRONZE  →  SILVER  →  GOLD  →  FEATURE STORE  (Parquet)       │
   │  (raw)     (typed +   (pivot)   (fr_ / tf_ / cs_ / tx_ )       │
   │            DQ gate)                                            │
   └───────┬───────────────┬─────────────┬────────────┬────────────┘
           │ OpenLineage   │ Prometheus  │ OTel traces│ Loki logs
           ▼               ▼             ▼            ▼
       ┌──────┐        ┌─────────┐   ┌──────┐    ┌──────┐
       │Marquez│       │Prometheus│  │Tempo │    │Loki  │
       └──────┘        └────┬────┘   └──┬───┘    └──┬───┘
                            └───────────┴───────────┘
                                        │
                                        ▼
                                  ┌──────────┐
                                  │ Grafana  │  (SLO / DQ / Features / Agent)
                                  └──────────┘

           ┌─────────────────────────────────────────────┐
           │  Agent (FastAPI locally / Lambda on AWS)    │
           │   claude-sonnet-4-6 + typed tools           │
           │   ├── get_company_features                  │
           │   ├── compare_companies                     │
           │   ├── rank_by_feature                       │
           │   ├── get_recent_filings                    │
           │   └── run_athena_query (AWS-only escape hatch)│
           └─────────────────────────────────────────────┘
```

The same Python packages run on Docker (Airflow LocalExecutor) and on AWS (Glue jobs + Step Functions + Lambda). The only thing that changes between them is `STORAGE_BACKEND=local|s3`.

## What's in each pillar

### 1. Observability

- **Structured JSON logs** with automatic `trace_id`/`span_id` injection (Loki-native).
- **OpenTelemetry traces** on every SEC HTTP call, DQ check, feature computation, tool invocation and agent step; exported to Tempo via the OTel Collector.
- **Prometheus metrics** — 12 curated metrics covering ingestion latency, layer row counts, DQ pass rates, per-feature null rates, PSI drift scores, agent latency, tool fan-out and token spend. Batch jobs push through the Pushgateway; the agent exposes `/metrics` directly.
- **Data quality engine** — Great Expectations-style expectations (`expect_row_count_between`, `expect_no_nulls`, `expect_unique`, `expect_values_in_range`, `expect_custom`) with `warn` vs `critical` severities. Critical failures block the pipeline.
- **OpenLineage** — every stage emits START/COMPLETE events to Marquez for a live dataset topology.
- **CloudWatch mirror** — a curated subset of metrics goes to CloudWatch when `CLOUDWATCH_ENABLED=true`, powering AWS-native alarms.

### 2. Feature engineering

Four families, all prefixed so downstream consumers (and the agent) can filter by concern:

| Prefix | Family | Examples |
| :--- | :--- | :--- |
| `fr_` | Financial ratios | `fr_net_margin`, `fr_return_on_equity`, `fr_debt_to_equity`, `fr_current_ratio`, `fr_rnd_intensity` |
| `tf_` | Temporal | `tf_revenue_yoy`, `tf_revenue_ma8`, `tf_net_income_volatility`, `tf_positive_ni_streak` |
| `cs_` | Cross-sectional | `cs_fr_net_margin_z`, `cs_fr_return_on_equity_rank` (z-score & percentile inside sector-period) |
| `tx_` | Text & cadence | `tx_n_primary_filings`, `tx_mean_days_between`, `tx_polarity` (dictionary sentiment) |

Versioned as `features_v{semver}_{run_ts}.parquet`. Every build computes **PSI drift** vs the previous version per feature and alarms when PSI > 0.25.

### 3. Agent

- **Anthropic messages API** with `tool_use`. No LangGraph — the state machine is 60 lines of Python you can actually reason about.
- **Typed tools** bound directly to the feature store (`get_company_features`, `compare_companies`, `rank_by_feature`, `get_recent_filings`) and, on AWS, an `run_athena_query` escape hatch that runs read-only SQL with a 500 MB scan cap.
- **Full instrumentation** — one OTel span per turn, one per tool call, per-tool counter and per-route latency histogram, plus input/output token counters.
- **Two deployment targets** — `uvicorn` behind the FastAPI app locally, and a Lambda container image with a Function URL on AWS. Same code.
- **Offline eval** — the `sec_edgar_agent_eval` DAG runs a 5-question benchmark nightly and stores p50/p95/steps + full trace.

## Metrics at a glance

| Metric | Type | Purpose |
| :--- | :--- | :--- |
| `sec_ingested_filings_total` | counter | Throughput per `ticker,form_type` |
| `sec_ingestion_latency_seconds` | histogram | SEC EDGAR call latency, labelled by `endpoint,status` |
| `sec_layer_rows` | gauge | Row count per medallion layer |
| `sec_quality_checks_total` | counter | Pass/fail per check, layer |
| `sec_quality_score` | gauge | Rolling DQ score per layer (0-1) |
| `sec_features_computed_total` | counter | Rows materialised per feature family |
| `sec_feature_null_rate` | gauge | Null rate per feature |
| `sec_feature_drift_psi` | gauge | PSI vs previous feature-store version |
| `sec_agent_requests_total` | counter | Agent invocations by route/status |
| `sec_agent_latency_seconds` | histogram | End-to-end agent latency |
| `sec_agent_tool_calls_total` | counter | Tool fan-out per turn |
| `sec_agent_tokens_total` | counter | Input/output tokens (spend proxy) |

## Tech stack

| Layer | Technology |
| :--- | :--- |
| Language | Python 3.12 |
| Data plane | pandas 2.2, pyarrow 17, Parquet |
| Orchestration | Apache Airflow 2.10 (local) · AWS Step Functions + EventBridge (cloud) |
| Storage | Local FS · S3 with Glacier lifecycle |
| Catalog | AWS Glue Data Catalog + daily crawler |
| Query | AWS Athena (with cost cap) · Redshift Spectrum external schema |
| Agent | Anthropic Python SDK 0.39 · FastAPI 0.115 · AWS Lambda (arm64, container) |
| Observability | OpenTelemetry 1.27, Prometheus, Grafana 11, Loki 3, Tempo 2, Marquez (OpenLineage), CloudWatch |
| IaC | Terraform 1.6 (S3, Glue, Athena, Lambda, ECR, Step Functions, EventBridge Scheduler, IAM) |
| CI | GitHub Actions (ruff + pytest + terraform validate + docker build) |

## Repository layout

```
observabilidade-full-stack/
├── src/
│   ├── observability/     ← logger / tracing / metrics / quality / lineage
│   ├── ingestion/         ← EDGAR client + bronze
│   ├── transformation/    ← silver / gold
│   ├── feature_engineering/  ← financial_ratios · temporal · cross_sectional · text · feature_store
│   ├── agent/             ← Claude tool-use loop + FastAPI server
│   └── aws/               ← S3 storage adapter · Glue catalog · Athena client · CloudWatch · Lambda handler
├── airflow/dags/          ← ingest / features / agent_eval
├── infra/
│   ├── terraform/         ← S3 + Glue + Athena + Lambda + Step Functions
│   ├── step_functions/    ← ASL definition
│   └── sql/               ← Athena views + Redshift Spectrum DDL
├── observability/         ← Prometheus / Tempo / OTel-Collector configs + Grafana dashboards
├── tests/                 ← 18 unit tests (features, DQ, EDGAR client, agent tools)
├── docker-compose.yml     ← Airflow + agent + full observability stack
├── Dockerfile.agent       ← container image for the FastAPI agent
├── Dockerfile.lambda      ← container image for the Lambda agent
└── Makefile               ← up / down / ingest / features / agent / test / lint / tf-plan
```

## Quickstart (local)

```bash
# 1. Configure secrets
cp .env.example .env
# then edit .env and set ANTHROPIC_API_KEY

# 2. Bring up the stack
make up

# 3. Trigger the pipeline
make ingest          # runs bronze -> silver -> gold end to end
make features        # builds the feature store

# 4. Talk to the agent
curl -X POST http://localhost:8000/agent/chat \
  -H 'content-type: application/json' \
  -d '{"message":"Which S&P 500 healthcare company has the highest R&D intensity?"}'

# 5. Open the dashboards
open http://localhost:3000       # Grafana (admin/admin)
open http://localhost:8080       # Airflow UI (admin/admin)
open http://localhost:3080       # Marquez lineage UI
```

## Quickstart (AWS)

```bash
cd infra/terraform

# Bootstrap
terraform init
terraform apply \
    -var="data_bucket_name=my-globally-unique-lakehouse" \
    -var="lambda_image_uri=$ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-agent:latest"

# Build & push the agent image
aws ecr get-login-password --region us-east-1 \
  | docker login --username AWS --password-stdin $ACCOUNT.dkr.ecr.us-east-1.amazonaws.com
docker build -f Dockerfile.lambda -t agent .
docker tag agent:latest $ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-agent:latest
docker push $ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/observability-full-stack-agent:latest

# Kick the pipeline
aws stepfunctions start-execution --state-machine-arn $(terraform output -raw pipeline_arn)

# Ask the agent (Function URL uses IAM auth by default)
curl --aws-sigv4 "aws:amz:us-east-1:lambda" \
     --user "$AWS_ACCESS_KEY_ID:$AWS_SECRET_ACCESS_KEY" \
     -X POST "$(terraform output -raw agent_function_url)" \
     -d '{"message":"Rank top 5 Technology companies by ROE for 2024"}'
```

## Talking to the agent

Sample turn (real trace, formatted):

```
User: Compare debt-to-equity for JPM, BAC and GS. Which is most leveraged?

Agent step 1 → tool_use(compare_companies, tickers=[JPM,BAC,GS], feature=fr_debt_to_equity)
Agent step 2 → tool_use(rank_by_feature, feature=fr_debt_to_equity, sector=Financials, top_n=5)
Agent step 3 → end_turn

Answer:
Goldman Sachs is the most leveraged of the three in the latest reported year,
with a debt-to-equity ratio of 11.8, versus JPM at 9.1 and BAC at 8.7 (FY2024).
Across the Financials sector cohort these three sit in the top quartile,
which is expected for pure-play investment banks.
```

Every step is captured as an OTel span (`agent.step`, `tool.compare_companies`, `tool.rank_by_feature`) and every tool call is a Prometheus counter increment.

## Observability tour

Three Grafana dashboards ship provisioned under **SEC EDGAR Lakehouse** folder:

- **Pipeline SLOs** — row counts per layer, DQ gauge (green ≥ 0.98, red < 0.9), EDGAR p95 latency, failed-check rate per layer.
- **Feature Store — Health & Drift** — features per family, top-15 worst null rates, top-20 PSI drift with a red band at 0.25.
- **SEC EDGAR Agent — Traffic, Latency & Cost** — requests/min by status, p50/p95/p99 latency, tool fan-out, input/output tokens per minute.

Tempo is wired to Loki via `trace_id`, so clicking a slow agent turn in Grafana jumps you straight to its logs.

## Feature catalogue

| Feature | Family | Description |
| :--- | :--- | :--- |
| `fr_net_margin` | ratios | Net income / revenues |
| `fr_gross_margin` | ratios | Gross profit / revenues |
| `fr_operating_margin` | ratios | Operating income / revenues |
| `fr_return_on_assets` | ratios | Net income / total assets |
| `fr_return_on_equity` | ratios | Net income / stockholders equity |
| `fr_debt_to_equity` | ratios | Total liabilities / equity |
| `fr_current_ratio` | ratios | Current assets / current liabilities |
| `fr_cash_ratio` | ratios | Cash / current liabilities |
| `fr_asset_turnover` | ratios | Revenues / assets |
| `fr_rnd_intensity` | ratios | R&D / revenues |
| `tf_revenue_yoy` | temporal | 4-quarter YoY revenue growth |
| `tf_revenue_ma4/ma8` | temporal | 4Q / 8Q rolling mean of revenue |
| `tf_revenue_std4` | temporal | 4Q rolling std |
| `tf_net_income_volatility` | temporal | 8Q rolling std of NI pct change |
| `tf_positive_ni_streak` | temporal | Consecutive quarters with positive NI |
| `cs_fr_*_z` | cross-sect. | Z-score inside `(sector, end)` |
| `cs_fr_*_rank` | cross-sect. | Percentile rank inside `(sector, end)` |
| `tx_n_primary_filings` | text | 10-K/Q/K count per year |
| `tx_mean_days_between` | text | Filing cadence |
| `tx_polarity` | text | Dictionary sentiment (when filing_text is provided) |

Full inventory in [`docs/features.md`](docs/features.md).

## Testing & CI

- 18 unit tests covering feature computation (rounding, safe-div, YoY logic), DQ engine (pass/fail/critical), EDGAR client (429 retry, exhaustion), and every agent tool.
- `pytest` and `ruff` run on push in [`.github/workflows/ci.yml`](.github/workflows/ci.yml).
- `terraform fmt -check` + `terraform validate` on the infra directory.
- `docker build` sanity check on both agent images.

```bash
make test    # runs pytest
make lint    # ruff check
make tf-fmt  # terraform fmt + validate
```

---

**Author** — [Mauricio Behrens](https://linkedin.com/in/mauricio-behrens) · Senior Data Engineer

Related repos: [SEC-EDGAR-Lakehouse-Batch](https://github.com/Mauricio1806/SEC-EDGAR-Lakehouse-Batch) (the batch-only precursor) · [FIN-TRADER](https://github.com/Mauricio1806/FIN-TRADER) (financial signal engine) · [job-radar](https://github.com/Mauricio1806/job-radar) (jobs automation).
