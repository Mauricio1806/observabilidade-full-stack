"""EDGAR client behaviour tests (fully mocked, no network)."""

from unittest.mock import MagicMock, patch

import pytest

from src.ingestion.edgar_client import EdgarClient


def _mk_response(status: int, payload: dict | None = None):
    r = MagicMock()
    r.status_code = status
    r.raise_for_status = MagicMock(
        side_effect=None if status < 400 else Exception(f"HTTP {status}")
    )
    r.json = MagicMock(return_value=payload or {})
    return r


def test_get_json_success_first_try():
    client = EdgarClient(rate_limit_s=0.0)
    with patch.object(client.session, "get", return_value=_mk_response(200, {"ok": True})):
        data = client.get_json("https://data.sec.gov/foo", endpoint="test")
    assert data == {"ok": True}


def test_retries_on_429():
    client = EdgarClient(rate_limit_s=0.0)
    responses = [_mk_response(429), _mk_response(429), _mk_response(200, {"ok": True})]
    with patch.object(client.session, "get", side_effect=responses):
        data = client.get_json("https://data.sec.gov/foo", endpoint="test")
    assert data == {"ok": True}


def test_gives_up_after_max_retries(monkeypatch):
    monkeypatch.setenv("SEC_MAX_RETRIES", "2")
    client = EdgarClient(rate_limit_s=0.0)
    with (
        patch.object(client.session, "get", return_value=_mk_response(500)),
        pytest.raises(RuntimeError),
    ):
        client.get_json("https://data.sec.gov/foo", endpoint="test")
