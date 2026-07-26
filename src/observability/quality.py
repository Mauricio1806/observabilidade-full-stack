"""
Lightweight data-quality engine — Great Expectations style but zero dependency.
Each check returns pass/fail + observed value; results are emitted as OTel spans + Prometheus metrics.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import pandas as pd
from opentelemetry import trace

from src.observability.logger import get_logger
from src.observability.metrics import QUALITY_CHECKS, QUALITY_SCORE

log = get_logger(__name__)
tracer = trace.get_tracer(__name__)


@dataclass
class CheckResult:
    name:       str
    layer:      str
    passed:     bool
    observed:   float
    threshold:  float
    message:    str = ""
    severity:   str = "warn"   # warn|critical
    metadata:   dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DataQualityEngine:
    """
    Runs a battery of checks on a DataFrame and returns an aggregated score.
    Emits OTel spans + Prometheus counters per check.
    """

    def __init__(self, layer: str, df: pd.DataFrame):
        self.layer   = layer
        self.df      = df
        self.results: list[CheckResult] = []

    # -----------------------------------------------------------------
    # Built-in checks
    # -----------------------------------------------------------------
    def expect_row_count_between(self, low: int, high: int) -> DataQualityEngine:
        n = len(self.df)
        passed = low <= n <= high
        self._record(CheckResult(
            name="row_count_between", layer=self.layer, passed=passed,
            observed=float(n), threshold=float(low),
            message=f"rows={n} expected in [{low}, {high}]",
            severity="critical",
        ))
        return self

    def expect_columns_present(self, cols: list[str]) -> DataQualityEngine:
        missing = [c for c in cols if c not in self.df.columns]
        passed = not missing
        self._record(CheckResult(
            name="columns_present", layer=self.layer, passed=passed,
            observed=float(len(self.df.columns)), threshold=float(len(cols)),
            message=f"missing={missing}" if missing else "ok",
            severity="critical",
            metadata={"missing": missing},
        ))
        return self

    def expect_no_nulls(self, col: str, tolerance: float = 0.0) -> DataQualityEngine:
        if col not in self.df.columns:
            self._record(CheckResult(
                name=f"no_nulls[{col}]", layer=self.layer, passed=False,
                observed=1.0, threshold=tolerance,
                message="column missing", severity="critical",
            ))
            return self
        null_rate = float(self.df[col].isna().mean())
        passed = null_rate <= tolerance
        self._record(CheckResult(
            name=f"no_nulls[{col}]", layer=self.layer, passed=passed,
            observed=null_rate, threshold=tolerance,
            message=f"null_rate={null_rate:.4f}",
        ))
        return self

    def expect_unique(self, cols: list[str]) -> DataQualityEngine:
        dup = int(self.df.duplicated(subset=cols).sum())
        passed = dup == 0
        self._record(CheckResult(
            name=f"unique[{','.join(cols)}]", layer=self.layer, passed=passed,
            observed=float(dup), threshold=0.0,
            message=f"duplicates={dup}",
            severity="critical",
        ))
        return self

    def expect_values_in_range(self, col: str, low: float, high: float,
                                tolerance: float = 0.01) -> DataQualityEngine:
        if col not in self.df.columns:
            self._record(CheckResult(
                name=f"range[{col}]", layer=self.layer, passed=False,
                observed=1.0, threshold=tolerance,
                message="column missing", severity="critical",
            ))
            return self
        series = pd.to_numeric(self.df[col], errors="coerce")
        out = float(((series < low) | (series > high)).mean())
        passed = out <= tolerance
        self._record(CheckResult(
            name=f"range[{col}]", layer=self.layer, passed=passed,
            observed=out, threshold=tolerance,
            message=f"out_of_range_rate={out:.4f} bounds=[{low},{high}]",
        ))
        return self

    def expect_custom(self, name: str, fn: Callable[[pd.DataFrame], bool],
                      severity: str = "warn") -> DataQualityEngine:
        try:
            passed = bool(fn(self.df))
            self._record(CheckResult(
                name=name, layer=self.layer, passed=passed,
                observed=1.0 if passed else 0.0, threshold=1.0,
                severity=severity,
            ))
        except Exception as exc:
            self._record(CheckResult(
                name=name, layer=self.layer, passed=False,
                observed=0.0, threshold=1.0,
                message=str(exc), severity="critical",
            ))
        return self

    # -----------------------------------------------------------------
    # Reporting
    # -----------------------------------------------------------------
    def _record(self, r: CheckResult) -> None:
        self.results.append(r)
        with tracer.start_as_current_span(f"dq.{r.name}") as span:
            span.set_attribute("dq.layer",     r.layer)
            span.set_attribute("dq.passed",    r.passed)
            span.set_attribute("dq.observed",  r.observed)
            span.set_attribute("dq.threshold", r.threshold)
            span.set_attribute("dq.severity",  r.severity)
        QUALITY_CHECKS.labels(
            check_name=r.name, layer=r.layer,
            status="pass" if r.passed else "fail",
        ).inc()
        # LogRecord reserves 'name', 'message', 'msg', etc. — remap.
        payload = r.to_dict()
        payload["check_name"] = payload.pop("name")
        (log.info if r.passed else log.warning)(
            f"dq.check.{'pass' if r.passed else 'fail'}",
            extra=payload,
        )

    def summary(self) -> dict[str, Any]:
        total    = len(self.results)
        passed   = sum(1 for r in self.results if r.passed)
        critical = [r for r in self.results if r.severity == "critical" and not r.passed]
        score    = (passed / total) if total else 1.0
        QUALITY_SCORE.labels(layer=self.layer).set(score)
        return {
            "layer":              self.layer,
            "total_checks":       total,
            "passed":             passed,
            "failed":             total - passed,
            "critical_failures":  len(critical),
            "score":              round(score, 4),
            "checks":             [r.to_dict() for r in self.results],
        }

    def raise_on_critical(self) -> None:
        """Blow up the pipeline if any critical DQ check failed."""
        crit = [r for r in self.results if r.severity == "critical" and not r.passed]
        if crit:
            names = ", ".join(r.name for r in crit)
            raise RuntimeError(f"Critical DQ failures on layer '{self.layer}': {names}")
