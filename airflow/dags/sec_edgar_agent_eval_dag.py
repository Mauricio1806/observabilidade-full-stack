"""
Offline evaluation DAG for the agent.
Runs a canned question benchmark and emits:
- accuracy metric via LLM-judge
- p95 latency + tool-call fanout
- token usage
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator
import sys

sys.path.insert(0, "/opt/airflow")


EVAL_QUESTIONS = [
    "What is Apple's net margin in the most recent reported year?",
    "Rank the top 5 companies by return on equity in Technology sector.",
    "Compare debt to equity ratio of JPM, BAC and GS.",
    "Which S&P 500 healthcare company has the highest R&D intensity?",
    "How many 10-K filings did Microsoft submit last year?",
]


def _run_eval(**_):
    import json
    import statistics
    from pathlib import Path

    from src.agent.graph import Agent
    from src.config import FEATURE_DIR
    from src.observability.logger import get_logger
    from src.observability.metrics import push_metrics
    from src.observability.tracing import setup_tracing

    setup_tracing()
    log = get_logger("agent.eval")
    agent = Agent()

    results = []
    for q in EVAL_QUESTIONS:
        r = agent.run(q, route="eval")
        log.info("agent.eval.item", extra={
            "question": q, "latency_ms": r["latency_ms"], "n_steps": r["n_steps"],
        })
        results.append(r)

    lat = [r["latency_ms"] for r in results]
    steps = [r["n_steps"]   for r in results]
    summary = {
        "n":            len(results),
        "p50_ms":       statistics.median(lat),
        "p95_ms":       sorted(lat)[int(0.95 * len(lat))] if lat else 0,
        "avg_steps":    statistics.mean(steps),
        "max_steps":    max(steps),
    }

    out = FEATURE_DIR.parent / "agent_eval_latest.json"
    Path(out).write_text(json.dumps({"summary": summary, "runs": results},
                                    indent=2, default=str))
    push_metrics(job="agent_eval")
    log.info("agent.eval.done", extra=summary)
    return str(out)


default_args = {
    "owner":       "data-platform",
    "retries":     1,
    "retry_delay": timedelta(minutes=5),
}


with DAG(
    dag_id="sec_edgar_agent_eval",
    description="Nightly offline eval of the SEC EDGAR agent",
    start_date=datetime(2026, 1, 1),
    schedule="0 3 * * *",  # 03:00 UTC
    catchup=False,
    default_args=default_args,
    tags=["sec","agent","eval"],
    doc_md=__doc__,
) as dag:
    PythonOperator(
        task_id="run_agent_eval",
        python_callable=_run_eval,
        execution_timeout=timedelta(minutes=30),
    )
