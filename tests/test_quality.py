"""Data-quality engine tests."""

import pandas as pd
import pytest

from src.observability.quality import DataQualityEngine


def test_row_count_pass_and_fail():
    df = pd.DataFrame({"a": range(50)})
    ok = DataQualityEngine("t", df).expect_row_count_between(10, 100)
    assert ok.summary()["passed"] == 1

    bad = DataQualityEngine("t", df).expect_row_count_between(500, 1000)
    assert bad.summary()["failed"] == 1


def test_no_nulls_tolerance():
    df = pd.DataFrame({"x": [1, 2, None, 4, 5]})
    tight = DataQualityEngine("t", df).expect_no_nulls("x", tolerance=0.0)
    assert tight.summary()["failed"] == 1
    loose = DataQualityEngine("t", df).expect_no_nulls("x", tolerance=0.3)
    assert loose.summary()["passed"] == 1


def test_unique():
    df = pd.DataFrame({"k": [1, 1, 2, 3]})
    r = DataQualityEngine("t", df).expect_unique(["k"])
    assert r.summary()["critical_failures"] == 1


def test_range():
    df = pd.DataFrame({"pct": [0.1, 0.5, 2.0, 0.9]})
    r = DataQualityEngine("t", df).expect_values_in_range("pct", 0, 1, tolerance=0.0)
    assert r.summary()["failed"] == 1


def test_raise_on_critical_blocks_pipeline():
    df = pd.DataFrame({"a": []})
    dq = DataQualityEngine("t", df).expect_row_count_between(10, 100)
    with pytest.raises(RuntimeError):
        dq.raise_on_critical()


def test_columns_present_metadata():
    df = pd.DataFrame({"a": [1]})
    dq = DataQualityEngine("t", df).expect_columns_present(["a","b","c"])
    checks = dq.summary()["checks"]
    assert checks[0]["metadata"]["missing"] == ["b", "c"]
