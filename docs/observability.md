# Observability

Three pillars, one correlation ID: **structured logs**, **traces**, **metrics** — plus data quality and lineage as first-class citizens.

## Correlation via `trace_id`

Every log line carries `trace_id` and `span_id` fields populated from the current OTel context. Loki indexes them, so from any Grafana panel you can:

1. Click a slow span in the Tempo waterfall.
2. "View logs for this trace" → Loki filters by `trace_id`.
3. Every structured field (`ticker`, `endpoint`, `check_name`, `feature`) becomes a facet.

The reserved LogRecord keys (`name`, `message`, `msg`, etc.) are auto-renamed with an `x_` prefix by `_SafeAdapter`, so callers can log arbitrary dicts without worrying about collisions.

## Traces

- Every `run_extract`, `run_transform`, `run_load` is a top-level span.
- Every EDGAR HTTP call is `edgar.get:{endpoint}` with `http.url`, `edgar.attempts`, `http.status_code` attributes.
- Every DQ check is `dq.{check_name}` with `dq.passed`, `dq.observed`, `dq.severity` attributes.
- Every agent turn is `agent.run:{route}` → `agent.step` → `tool.{name}` — you can see the full tool-call fan-out inline.
- FastAPI is instrumented via `FastAPIInstrumentor`, so HTTP requests appear on the same trace as the agent turn they trigger.

Traces export to the OTel Collector via OTLP gRPC (:4317), which fans out to Tempo. If the collector is unreachable, `setup_tracing()` falls back to a console exporter so local runs don't break.

## Metrics

The `sec_*` metric surface (see the README for the full list) is exposed two ways:

- **Batch jobs** (Bronze, Silver, Gold, Features) push through the Pushgateway at the end of each run. This is the right pattern for short-lived Airflow / Glue tasks — no long-running exporter needed.
- **Long-lived services** (the FastAPI agent) expose `/metrics` directly on port 8000. Prometheus scrapes it every 15s.

The registry is scoped per process (`CollectorRegistry`) so a Lambda invocation only ever pushes its own metrics; there's no accidental state bleeding between concurrent runs.

## Data quality

The `DataQualityEngine` is a fluent-API expectation runner with two severity levels:

- **`warn`** — records the failure as a Prometheus counter (`sec_quality_checks_total{status="fail"}`) and a WARN log. The pipeline continues.
- **`critical`** — same, plus `raise_on_critical()` throws a `RuntimeError`, which propagates up and fails the Airflow task or Step Functions state.

Built-in checks: `expect_row_count_between`, `expect_columns_present`, `expect_no_nulls` (with tolerance), `expect_unique`, `expect_values_in_range`, `expect_custom` (any `df -> bool` lambda).

Each check emits an OTel span so you can trace `dq.row_count_between` failures back to the exact silver run.

## Lineage

`lineage_run(job_name, inputs, outputs)` is a context manager wrapping every stage. It fires START on entry, COMPLETE on clean exit, FAIL with the exception message on error — as OpenLineage v2 events to Marquez at `http://marquez:5000/api/v1/lineage`.

Lineage never breaks the pipeline: emission errors are logged at DEBUG and swallowed. If Marquez is down, jobs keep running.

## Grafana dashboards

Provisioned automatically from `observability/grafana/`:

- **Pipeline SLOs** (`sec-pipeline-slo`): row counts, DQ gauge, EDGAR p95, failed-check rate.
- **Feature Store — Health & Drift** (`sec-feature-store`): features per family, null-rate top-15, PSI top-20 with red band at 0.25.
- **SEC EDGAR Agent** (`sec-agent`): requests/min by status, latency p50/p95/p99, tool fan-out, tokens per minute.

Datasources are wired via `provisioning/datasources/datasources.yaml`. Loki + Tempo are correlated through `traceID` on both sides.

## CloudWatch mirror (AWS only)

When `CLOUDWATCH_ENABLED=true`, the batch jobs and Lambda also emit a curated subset (`rows`, `duration_ms`, `dq_score`, `n_features`, `AgentLatencyMs`) to CloudWatch under the `ObservabilityFullStack` namespace. This lets teams already invested in CloudWatch alarms / SNS keep their runbooks intact — you're not forced onto Grafana.

## What to alarm on

| Signal | Threshold | Action |
| :--- | :--- | :--- |
| `sec_quality_score{layer="silver_facts"}` | < 0.90 for 15 min | page on-call |
| `sec_feature_drift_psi` | > 0.25 on any feature | ticket for feature owner |
| `sec_ingestion_latency_seconds_bucket{status="429"}` | > 0 | slow the client, check rate config |
| `sec_agent_latency_seconds` p95 | > 20s | investigate tool depth or model latency |
| `sec_agent_tokens_total{kind="input"}` rate | > baseline × 3 | check for prompt-injection loops |
