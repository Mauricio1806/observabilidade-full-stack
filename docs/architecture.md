# Architecture

## Runtime shapes

The same Python packages under `src/` back two deployment shapes:

| Shape | Orchestrator | Storage | Agent runtime | Observability sinks |
| :--- | :--- | :--- | :--- | :--- |
| Local | Airflow (LocalExecutor) | Local FS | `uvicorn` (FastAPI) | Prometheus + Loki + Tempo + Marquez |
| AWS | Step Functions + EventBridge | S3 + Glue | Lambda (container, arm64) | CloudWatch + optional ADOT collector |

The switch is one env var: `STORAGE_BACKEND=local|s3`. The rest is IAM.

## Medallion layers

### Bronze
Raw dumps from SEC EDGAR (`data.sec.gov/submissions/*` and `companyfacts/*`). Two tables:
- `filings` — one row per filing (form, date, accession, period).
- `facts` — long-format XBRL facts (`concept`, `unit`, `value`, `start`, `end`).

A `_LATEST.json` manifest points the downstream stages at the current run. The bronze writer is idempotent per run timestamp — reruns produce new files rather than overwriting, so time-travel debugging works out of the box.

### Silver
Clean + dedupe + type. Adds `is_primary` (10-K/Q/8-K/20-F/40-F/6-K), `filing_year`, `filing_quarter`. Runs a critical DQ gate: row-count bounds, no-null constraints on `ticker`/`filing_date`, `(ticker, accession)` uniqueness, `filing_year` in a sane range. If any critical check fails, the layer refuses to publish.

### Gold
Pivots the `us-gaap` facts into a wide analytical table keyed by `(ticker, end)`. Coalesces `Revenues` with `RevenueFromContractWithCustomerExcludingAssessedTax` — a common source of NULLs in vanilla EDGAR extracts. Emits `filing_summary` for cadence analysis.

### Feature store
Composes four families and writes to `features/features_v{semver}_{run_ts}.parquet`. Each version emits per-feature null-rate metrics and computes a **10-bin PSI** vs the previous version. PSI > 0.25 fires a warning log and a Grafana threshold.

## Agent runtime

The `Agent` class is a synchronous loop around the Anthropic messages API using tool use. There is no LangGraph, LangChain or agent framework — the entire state machine is:

```
loop step in 1..max_steps:
    response = anthropic.messages.create(messages=..., tools=TOOL_SCHEMAS)
    if response.stop_reason == "end_turn": return response
    if response.stop_reason == "tool_use":
        execute each tool_use block via TOOL_REGISTRY
        append tool_result blocks to messages
        continue
    else: break
```

Every step is an OTel span (`agent.step`), every tool call is a child span (`tool.{name}`), and both feed Prometheus counters + a latency histogram tagged with `route`.

## Data lineage

Every pipeline stage runs inside a `lineage_run(job_name, inputs, outputs)` context manager which emits OpenLineage START/COMPLETE (or FAIL) events to Marquez. The dataset topology is discoverable at http://localhost:3080 — you can click from `sec.edgar.api` → `bronze.filings` → `silver.filings` → `gold.financials` → `features.v0.3.0` and see the run duration + last successful timestamp per stage.

## Cost & safety guardrails

- **SEC EDGAR** — 8.3 req/s ceiling per client instance (SEC's own guidance is <10). Explicit 429 handling with exponential backoff.
- **Athena** — 500 MB scan cap per query enforced in `athena_client.py`, plus a 1 GB workgroup-level cap in Terraform. SELECT/WITH only through the agent tool.
- **Lambda** — `reserved_concurrent_executions=10` on the agent to cap Anthropic spend during a burst.
- **S3** — versioning + SSE-S3 at rest. Bronze objects transition to Glacier after 90 days.

## Extensibility knobs

- Additional feature families are self-registering: drop a new module under `src/feature_engineering/`, call it from `feature_store.build_feature_store()`, and it picks up drift monitoring + null-rate metrics for free through the naming convention.
- Additional agent tools: implement + wrap with `@_instrument`, add to `TOOL_REGISTRY`, add a JSON schema to `TOOL_SCHEMAS`. The graph loop is agnostic.
- Additional layers or views: DDL lives in `infra/sql/`, and the daily Glue crawler picks up any new S3 prefix automatically.
