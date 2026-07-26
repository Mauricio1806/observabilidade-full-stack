"""Agent tool tests with a synthetic feature store."""

import json
from pathlib import Path

import pandas as pd
import pytest

from src.agent import tools


@pytest.fixture(autouse=True)
def stub_feature_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    df = pd.DataFrame({
        "ticker": ["AAPL", "AAPL", "MSFT", "JPM"],
        "sector": ["Technology","Technology","Technology","Financials"],
        "end":    pd.to_datetime(["2023-09-30","2024-09-30","2024-06-30","2024-06-30"]),
        "report_year": [2023, 2024, 2024, 2024],
        "fr_net_margin":     [0.25, 0.27, 0.31, 0.22],
        "fr_return_on_equity":[1.5, 1.6, 0.4, 0.15],
        "tf_revenue_yoy":    [0.08, 0.05, 0.12, 0.06],
    })
    features_path = tmp_path / "features_v0.parquet"
    df.to_parquet(features_path, index=False)
    (tmp_path / "_LATEST.json").write_text(json.dumps({"path": features_path.name}))

    filings = pd.DataFrame({
        "ticker": ["AAPL","AAPL","MSFT"],
        "form":   ["10-K","10-Q","10-K"],
        "filing_date": pd.to_datetime(["2024-11-01","2024-08-01","2024-07-30"]),
        "accession": ["a1","a2","a3"],
        "period":   pd.to_datetime(["2024-09-30","2024-06-30","2024-06-30"]),
    })
    silver_path = tmp_path / "silver_filings.parquet"
    filings.to_parquet(silver_path, index=False)
    silver_dir = tmp_path / "silver"
    silver_dir.mkdir()
    (silver_dir / "_LATEST.json").write_text(json.dumps({"filings": silver_path.name}))

    monkeypatch.setattr(tools, "FEATURE_DIR", tmp_path)
    monkeypatch.setattr(tools, "SILVER_DIR", silver_dir)
    # Silver expects file in same dir as _LATEST.json
    silver_target = silver_dir / silver_path.name
    silver_target.write_bytes(silver_path.read_bytes())

    tools._load_features.cache_clear()
    tools._load_filings.cache_clear()
    yield
    tools._load_features.cache_clear()
    tools._load_filings.cache_clear()


def test_list_available_features():
    r = tools.list_available_features()
    assert r["n_features"] >= 3
    assert "financial_ratios" in r["families"]


def test_get_company_features_latest():
    r = tools.get_company_features(ticker="AAPL")
    assert r["ticker"] == "AAPL"
    assert r["period"] == "2024-09-30"
    assert r["features"]["fr_net_margin"] == pytest.approx(0.27, rel=1e-3)


def test_compare_companies():
    r = tools.compare_companies(
        tickers=["AAPL","MSFT","JPM"],
        feature="fr_net_margin",
    )
    values = {v["ticker"]: v["value"] for v in r["values"]}
    assert set(values) == {"AAPL","MSFT","JPM"}


def test_rank_by_feature_sector_filter():
    r = tools.rank_by_feature(
        feature="fr_net_margin", top_n=5, sector="Technology",
    )
    tickers = [x["ticker"] for x in r["ranking"]]
    assert tickers == ["MSFT","AAPL"]  # 0.31 > 0.27


def test_rank_unknown_feature_returns_error():
    r = tools.rank_by_feature(feature="fr_does_not_exist")
    assert "error" in r
