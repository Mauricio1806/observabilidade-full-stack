"""
SEC EDGAR HTTP client.
Rate limiting + exponential backoff + OTel spans + Prometheus histograms per call.
"""

from __future__ import annotations

import time
from typing import Any

import requests
from opentelemetry import trace

from src.config import (
    SEC_BACKOFF_BASE,
    SEC_MAX_RETRIES,
    SEC_RATE_LIMIT_SECONDS,
    SEC_USER_AGENT,
)
from src.observability.logger import get_logger
from src.observability.metrics import INGESTION_LATENCY

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)

_HEADERS_DATA_SEC_GOV = {
    "User-Agent":      SEC_USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Host":            "data.sec.gov",
}
_HEADERS_WWW_SEC_GOV = {
    "User-Agent":      SEC_USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Host":            "www.sec.gov",
}


class EdgarClient:
    """
    Sync client with per-instance rate limiting.
    SEC recommends <= 10 req/s. Default 0.12s spacing = ~8.3 req/s (safety margin).
    """

    def __init__(self, rate_limit_s: float = SEC_RATE_LIMIT_SECONDS):
        self.rate_limit_s = rate_limit_s
        self._last_call = 0.0
        self.session = requests.Session()

    def _throttle(self) -> None:
        elapsed = time.perf_counter() - self._last_call
        if elapsed < self.rate_limit_s:
            time.sleep(self.rate_limit_s - elapsed)
        self._last_call = time.perf_counter()

    def _pick_headers(self, url: str) -> dict[str, str]:
        if "data.sec.gov" in url:
            return _HEADERS_DATA_SEC_GOV
        return _HEADERS_WWW_SEC_GOV

    def get_json(self, url: str, endpoint: str) -> dict[str, Any]:
        """GET with retry/backoff. Emits span + histogram."""
        last_exc: Exception | None = None
        with tracer.start_as_current_span(f"edgar.get:{endpoint}") as span:
            span.set_attribute("http.url", url)
            span.set_attribute("edgar.endpoint", endpoint)

            for attempt in range(1, SEC_MAX_RETRIES + 1):
                self._throttle()
                started = time.perf_counter()
                status  = "err"
                try:
                    resp = self.session.get(url, headers=self._pick_headers(url), timeout=30)
                    status = str(resp.status_code)
                    if resp.status_code == 429:
                        wait = SEC_BACKOFF_BASE ** attempt
                        log.warning("edgar.rate_limited", extra={
                            "url": url, "attempt": attempt, "sleep_s": wait,
                        })
                        time.sleep(wait)
                        continue
                    resp.raise_for_status()
                    data = resp.json()
                    span.set_attribute("http.status_code", resp.status_code)
                    span.set_attribute("edgar.attempts",    attempt)
                    return data
                except Exception as exc:
                    last_exc = exc
                    log.warning("edgar.get.retry", extra={
                        "url": url, "attempt": attempt, "error": str(exc),
                    })
                    time.sleep(SEC_BACKOFF_BASE ** attempt)
                finally:
                    dt = time.perf_counter() - started
                    INGESTION_LATENCY.labels(endpoint=endpoint, status=status).observe(dt)

            span.set_status(trace.Status(trace.StatusCode.ERROR, "max retries exhausted"))
            raise RuntimeError(f"EDGAR call failed after {SEC_MAX_RETRIES} retries: {url}") from last_exc

    # -----------------------------------------------------------------
    # High-level endpoints
    # -----------------------------------------------------------------
    def get_submissions(self, cik: str) -> dict[str, Any]:
        cik10 = cik.zfill(10)
        return self.get_json(
            f"https://data.sec.gov/submissions/CIK{cik10}.json",
            endpoint="submissions",
        )

    def get_company_facts(self, cik: str) -> dict[str, Any]:
        cik10 = cik.zfill(10)
        return self.get_json(
            f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json",
            endpoint="companyfacts",
        )

    def get_company_tickers(self) -> dict[str, Any]:
        return self.get_json(
            "https://www.sec.gov/files/company_tickers.json",
            endpoint="tickers",
        )
