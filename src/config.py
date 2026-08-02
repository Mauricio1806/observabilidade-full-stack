"""
Central configuration for the Observability Full Stack.
Centralized configuration: paths, tickers, rate limits, observability endpoints.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR    = Path(__file__).resolve().parent.parent
DATA_DIR    = BASE_DIR / "data"
BRONZE_DIR  = DATA_DIR / "bronze"
SILVER_DIR  = DATA_DIR / "silver"
GOLD_DIR    = DATA_DIR / "gold"
FEATURE_DIR = DATA_DIR / "features"

import os as _os
# On Lambda the filesystem is read-only except /tmp — skip dir creation
if _os.getenv('AWS_LAMBDA_FUNCTION_NAME') is None:
    for d in (BRONZE_DIR, SILVER_DIR, GOLD_DIR, FEATURE_DIR):
        d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# SEC EDGAR API
# ---------------------------------------------------------------------------
SEC_USER_AGENT = os.getenv(
    "SEC_USER_AGENT",
    "SEC-EDGAR-Intelligent-Lakehouse research@portfolio.com",
)
SEC_RATE_LIMIT_SECONDS = float(os.getenv("SEC_RATE_LIMIT_SECONDS", "0.12"))
SEC_MAX_RETRIES        = int(os.getenv("SEC_MAX_RETRIES", "5"))
SEC_BACKOFF_BASE       = float(os.getenv("SEC_BACKOFF_BASE", "1.5"))

# ---------------------------------------------------------------------------
# Observability
# ---------------------------------------------------------------------------
OTEL_ENDPOINT       = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317")
OTEL_SERVICE_NAME   = os.getenv("OTEL_SERVICE_NAME", "sec-edgar-lakehouse")
PROMETHEUS_PUSH_URL = os.getenv("PROMETHEUS_PUSH_URL", "http://pushgateway:9091")
LOG_LEVEL           = os.getenv("LOG_LEVEL", "INFO")
LOG_JSON            = os.getenv("LOG_JSON", "true").lower() == "true"
ENV                 = os.getenv("ENV", "local")

# ---------------------------------------------------------------------------
# Feature store
# ---------------------------------------------------------------------------
FEATURE_STORE_FORMAT = os.getenv("FEATURE_STORE_FORMAT", "parquet")
FEATURE_STORE_VERSION_KEY = "feature_version"

# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------
ANTHROPIC_API_KEY  = os.getenv("ANTHROPIC_API_KEY", "")
AGENT_MODEL        = os.getenv("AGENT_MODEL", "claude-sonnet-4-6")
AGENT_MAX_TOKENS   = int(os.getenv("AGENT_MAX_TOKENS", "4096"))
AGENT_MAX_STEPS    = int(os.getenv("AGENT_MAX_STEPS", "8"))
VECTOR_STORE_PATH  = FEATURE_DIR / "vector_store"

# ---------------------------------------------------------------------------
# Universe: 50 S&P 500 companies
# Same set as SEC-EDGAR-Lakehouse-Batch for continuity across projects.
# ---------------------------------------------------------------------------
SP500_TOP50: dict[str, str] = {
    "AAPL": "0000320193", "MSFT": "0000789019", "AMZN": "0001018724",
    "NVDA": "0001045810", "GOOGL":"0001652044", "META": "0001326801",
    "BRK-B":"0001067983", "LLY":  "0000059478", "JPM":  "0000019617",
    "AVGO": "0001730168", "XOM":  "0000034088", "TSLA": "0001318605",
    "UNH":  "0000731766", "V":    "0001403161", "PG":   "0000080424",
    "MA":   "0001141391", "JNJ":  "0000200406", "HD":   "0000354950",
    "MRK":  "0000310158", "COST": "0000909832", "ABBV": "0001551152",
    "CVX":  "0000093410", "CRM":  "0001108524", "BAC":  "0000070858",
    "NFLX": "0001065280", "AMD":  "0000002488", "KO":   "0000021344",
    "WMT":  "0000104169", "PEP":  "0000077476", "TMO":  "0000097745",
    "MCD":  "0000063908", "CSCO": "0000858877", "ABT":  "0000001800",
    "ACN":  "0001467373", "GE":   "0000040533", "DHR":  "0000313616",
    "TXN":  "0000097476", "ORCL": "0001341439", "NKE":  "0000320187",
    "PM":   "0001413329", "UNP":  "0000100885", "RTX":  "0000101829",
    "AMGN": "0000318154", "IBM":  "0000051143", "CAT":  "0000018230",
    "SPGI": "0000064040", "GS":   "0000886982", "BLK":  "0001364742",
    "SYK":  "0000310764", "NOW":  "0001373715",
}

SECTOR_MAP: dict[str, str] = {
    "AAPL":"Technology","MSFT":"Technology","NVDA":"Technology","GOOGL":"Technology",
    "META":"Technology","AVGO":"Technology","AMD":"Technology","CRM":"Technology",
    "CSCO":"Technology","TXN":"Technology","ORCL":"Technology","IBM":"Technology",
    "NOW":"Technology","ACN":"Technology",
    "AMZN":"Consumer Discretionary","TSLA":"Consumer Discretionary","HD":"Consumer Discretionary",
    "MCD":"Consumer Discretionary","NKE":"Consumer Discretionary","COST":"Consumer Discretionary",
    "WMT":"Consumer Staples","PG":"Consumer Staples","KO":"Consumer Staples",
    "PEP":"Consumer Staples","PM":"Consumer Staples",
    "JPM":"Financials","BAC":"Financials","V":"Financials","MA":"Financials",
    "GS":"Financials","BLK":"Financials","SPGI":"Financials","BRK-B":"Financials",
    "XOM":"Energy","CVX":"Energy",
    "UNH":"Healthcare","LLY":"Healthcare","JNJ":"Healthcare","MRK":"Healthcare",
    "ABBV":"Healthcare","ABT":"Healthcare","TMO":"Healthcare","DHR":"Healthcare",
    "AMGN":"Healthcare","SYK":"Healthcare",
    "GE":"Industrials","RTX":"Industrials","UNP":"Industrials","CAT":"Industrials",
    "NFLX":"Communication Services",
}

# Sanity check on module load
assert set(SP500_TOP50) == set(SECTOR_MAP), (
    "SECTOR_MAP and SP500_TOP50 must cover the same tickers"
)
