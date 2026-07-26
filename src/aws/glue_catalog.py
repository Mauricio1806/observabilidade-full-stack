"""
AWS Glue Data Catalog integration.

Registers Bronze / Silver / Gold / Features tables so Athena, Redshift Spectrum,
and downstream BI can query them without another ingestion step.

Schemas are inferred from the parquet files themselves through the Glue crawler,
but we also provide a programmatic ``ensure_table`` that upserts external tables
directly — useful when we don't want to pay for a crawler run.
"""

from __future__ import annotations

import os
from typing import Any

from src.observability.logger import get_logger
from src.observability.tracing import traced

log = get_logger(__name__)

GLUE_DATABASE = os.getenv("GLUE_DATABASE", "observability_full_stack")


def _glue():
    import boto3
    return boto3.client("glue")


@traced("aws.glue.ensure_database")
def ensure_database(name: str = GLUE_DATABASE) -> None:
    client = _glue()
    try:
        client.get_database(Name=name)
        log.info("glue.database.exists", extra={"name": name})
    except client.exceptions.EntityNotFoundException:
        client.create_database(DatabaseInput={"Name": name})
        log.info("glue.database.created", extra={"name": name})


@traced("aws.glue.ensure_table")
def ensure_table(
    table_name: str,
    s3_location: str,
    columns: list[tuple[str, str]],
    partition_keys: list[tuple[str, str]] | None = None,
    database: str = GLUE_DATABASE,
) -> None:
    """
    Upsert an external Parquet table pointing at s3_location.

    columns:        list of (name, glue_type) pairs, e.g. [("ticker","string"), ("value","double")]
    partition_keys: same shape; optional
    """
    client = _glue()
    table_input: dict[str, Any] = {
        "Name":                table_name,
        "TableType":           "EXTERNAL_TABLE",
        "Parameters":          {"classification": "parquet",
                                "has_encrypted_data": "false",
                                "typeOfData": "file"},
        "PartitionKeys":       [{"Name": n, "Type": t} for n, t in (partition_keys or [])],
        "StorageDescriptor": {
            "Columns":         [{"Name": n, "Type": t} for n, t in columns],
            "Location":        s3_location,
            "InputFormat":     "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
            "OutputFormat":    "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat",
            "SerdeInfo": {
                "SerializationLibrary":
                    "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe",
                "Parameters": {"serialization.format": "1"},
            },
            "StoredAsSubDirectories": False,
        },
    }
    try:
        client.get_table(DatabaseName=database, Name=table_name)
        client.update_table(DatabaseName=database, TableInput=table_input)
        log.info("glue.table.updated", extra={"table": table_name})
    except client.exceptions.EntityNotFoundException:
        client.create_table(DatabaseName=database, TableInput=table_input)
        log.info("glue.table.created", extra={"table": table_name})


# ---------------------------------------------------------------------------
# Canonical schemas for the medallion tables
# ---------------------------------------------------------------------------
BRONZE_FILINGS_COLUMNS: list[tuple[str, str]] = [
    ("ticker", "string"), ("cik", "string"), ("sector", "string"),
    ("form", "string"), ("filing_date", "timestamp"),
    ("period", "timestamp"), ("accession", "string"), ("company_name", "string"),
]
BRONZE_FACTS_COLUMNS: list[tuple[str, str]] = [
    ("ticker","string"),("cik","string"),("sector","string"),
    ("concept","string"),("unit","string"),("value","double"),
    ("start","timestamp"),("end","timestamp"),("fy","int"),("fp","string"),
    ("form","string"),("filed","string"),
]
GOLD_FINANCIALS_COLUMNS: list[tuple[str, str]] = [
    ("ticker","string"),("sector","string"),("end","timestamp"),
    ("report_year","int"),("report_quarter","int"),
    ("Revenues","double"),("NetIncomeLoss","double"),("Assets","double"),
    ("Liabilities","double"),("StockholdersEquity","double"),
    ("OperatingIncomeLoss","double"),("GrossProfit","double"),
    ("ResearchAndDevelopmentExpense","double"),
    ("CashAndCashEquivalentsAtCarryingValue","double"),
    ("AssetsCurrent","double"),("LiabilitiesCurrent","double"),
    ("LongTermDebt","double"),("EarningsPerShareBasic","double"),
    ("CommonStockSharesOutstanding","double"),
]


@traced("aws.glue.register_all")
def register_all(bucket: str, prefix: str = "observability-full-stack") -> None:
    """One-shot registration of the medallion tables. Idempotent."""
    ensure_database()
    base = f"s3://{bucket}/{prefix}"
    ensure_table("bronze_filings",  f"{base}/bronze/",   BRONZE_FILINGS_COLUMNS)
    ensure_table("bronze_facts",    f"{base}/bronze/",   BRONZE_FACTS_COLUMNS)
    ensure_table("gold_financials", f"{base}/gold/",     GOLD_FINANCIALS_COLUMNS)
    log.info("glue.register.done", extra={"bucket": bucket, "prefix": prefix})
