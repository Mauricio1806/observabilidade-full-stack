"""
Observability Full Stack — Feature pipeline DAG.
Depends on sec_edgar_ingest completing the gold layer.
"""

from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator
from airflow.sensors.external_task import ExternalTaskSensor
import sys

sys.path.insert(0, "/opt/airflow")


def _build_features(**_):
    from src.feature_engineering.feature_store import build_feature_store
    from src.observability.tracing import setup_tracing
    setup_tracing()
    return str(build_feature_store())


default_args = {
    "owner":                     "data-platform",
    "retries":                   2,
    "retry_delay":               timedelta(minutes=10),
    "retry_exponential_backoff": True,
    "email_on_failure":          False,
    "sla":                       timedelta(hours=1),
}


with DAG(
    dag_id="sec_edgar_features",
    description="Build the feature store from gold + silver layers",
    start_date=datetime(2026, 1, 1),
    schedule="@daily",
    catchup=False,
    default_args=default_args,
    tags=["sec","features","observability"],
    doc_md=__doc__,
) as dag:

    wait_for_gold = ExternalTaskSensor(
        task_id="wait_for_gold",
        external_dag_id="sec_edgar_ingest",
        external_task_id="gold_load",
        poke_interval=60,
        timeout=60 * 60 * 2,
        mode="reschedule",
    )

    build = PythonOperator(
        task_id="build_feature_store",
        python_callable=_build_features,
        execution_timeout=timedelta(minutes=30),
    )

    wait_for_gold >> build
