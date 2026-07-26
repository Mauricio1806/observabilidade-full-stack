# Agent

Small enough to fit in your head. Big enough to answer real analyst questions.

## Loop

The whole state machine is in `src/agent/graph.py`:

```python
loop step in 1..max_steps:
    response = client.messages.create(
        model=AGENT_MODEL, tools=TOOL_SCHEMAS, messages=messages
    )
    if response.stop_reason == "end_turn":
        return final answer + trace
    if response.stop_reason == "tool_use":
        for each tool_use block:
            execute TOOL_REGISTRY[name](**input)
        append tool_result blocks
        continue
    else: break
```

That's it. No LangChain, no LangGraph, no framework indirection. The trade-off is intentional: it's easier to onboard, easier to trace, and lets the observability layer see every step without instrumentation gymnastics.

## Tools

| Tool | Backed by | Purpose |
| :--- | :--- | :--- |
| `list_available_features` | `_load_features()` | Enumerate features by family. Call when you don't know the exact name. |
| `get_company_features` | features parquet | Latest (or year-specific) vector for one ticker. |
| `compare_companies` | features parquet | One feature across multiple tickers. |
| `rank_by_feature` | features parquet | Top-N by feature with optional sector/year filter. |
| `get_recent_filings` | silver filings | Recent filings, optionally filtered by form. |
| `run_athena_query` | Athena workgroup | AWS-only. Read-only SELECT/WITH escape hatch with a 500 MB scan cap. |

Each tool is wrapped by `_instrument(tool_name)`, which:

- Opens an OTel span `tool.{name}` and attaches every argument as `arg.{k}`.
- Times the call with a `tool.latency_ms` attribute.
- Increments `sec_agent_tool_calls_total{tool_name, status}`.
- Records exceptions on the span and returns `{"error": "..."}` to the model rather than raising — the LLM course-corrects way better than a stack trace does.

## Prompt

Full text in `src/agent/prompts.py`. The important parts:

- Explicit feature naming convention (fr_/tf_/cs_/tx_) so the model doesn't invent columns.
- "Always ground quantitative claims in tool results." Combined with typed tools, this eliminates the "confident hallucination" failure mode entirely — the agent quotes numbers only when a tool returned them.
- Response format: lead with the answer, then the numeric evidence, then a caveat if data is thin.

## Deployment shapes

### Local (FastAPI)

```
POST /agent/chat        → single-turn agent call
GET  /agent/features    → list of features (no LLM)
GET  /healthz           → liveness
GET  /metrics           → Prometheus scrape
```

Instrumented with `FastAPIInstrumentor` so HTTP request spans nest under the agent turn.

### AWS (Lambda)

Container image built from `Dockerfile.lambda`, run on arm64 with 2 GB memory and 60 s timeout. Fronted by an IAM-authenticated Function URL. Agent object is warmed at cold start and reused across invocations. Reserved concurrency capped at 10 to bound Anthropic spend during a burst.

## Offline eval

`airflow/dags/sec_edgar_agent_eval_dag.py` runs a 5-question benchmark nightly at 03:00 UTC and stores results to `agent_eval_latest.json`:

```json
{
  "summary": {
    "n": 5, "p50_ms": 4211, "p95_ms": 8117,
    "avg_steps": 2.4, "max_steps": 4
  },
  "runs": [ { "question": "...", "answer": "...", "steps": [...] } ]
}
```

This gives you a regression signal on the agent independent of the underlying data pipeline — if p95 latency or step count jumps, either the model got worse at planning or a tool got slower.

## Extending

To add a new tool:

1. Implement it in `tools.py`, decorated with `@_instrument("tool_name")`.
2. Register in `TOOL_REGISTRY`.
3. Add a JSON Schema entry to `TOOL_SCHEMAS`.

That's the whole contract. The graph loop, metrics, and traces pick it up automatically.
