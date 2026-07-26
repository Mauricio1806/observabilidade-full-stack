"""
Observability Full Stack — Ingest DAG.
Bronze -> Silver -> Gold, @daily, with SLA and exponential retry.
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator
import sys

sys.path.insert(0, "/opt/airflow")


def _run_bronze(**_):
    from src.ingestion.bronze import run_extract
    from src.observability.tracing import setup_tracing
    setup_tracing()
    return run_extract()


def _run_silver(**_):
    from src.transformation.silver import run_transform
    from src.observability.tracing import setup_tracing
    setup_tracing()
    return run_transform()


def _run_gold(**_):
    from src.transformation.gold import run_load
    from src.observability.tracing import setup_tracing
    setup_tracing()
    return run_load()


default_args = {
    "owner":                     "data-platform",
    "retries":                   3,
    "retry_delay":               timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "email_on_failure":          False,
    "sla":                       timedelta(hours=2),
}


with DAG(
    dag_id="sec_edgar_ingest",
    description="Bronze -> Silver -> Gold from SEC EDGAR filings",
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    default_args=default_args,
    tags=["sec","edgar","lakehouse","observability"],
    doc_md=__doc__,
) as dag:

    bronze = PythonOperator(
        task_id="bronze_extract",
        python_callable=_run_bronze,
        execution_timeout=timedelta(minutes=30),
    )
    silver = PythonOperator(
        task_id="silver_transform",
        python_callable=_run_silver,
        execution_timeout=timedelta(minutes=15),
    )
    gold = PythonOperator(
        task_id="gold_load",
        python_callable=_run_gold,
        execution_timeout=timedelta(minutes=15),
    )

    bronze >> silver >> gold
