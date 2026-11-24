"""Tests for the ingestion layer with a fake HTTP session (no internet needed)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
import requests

from conftest import fawaz_payload
from nairawatch import config
from nairawatch.ingestion import exchangerate_client, fawaz_client, run_ingest


class FakeResponse:
    def __init__(self, status=200, body=b""):
        self.status_code, self.content = status, body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Returns responses from a function(url) -> FakeResponse and records calls."""

    def __init__(self, handler):
        self.handler, self.calls = handler, []

    def get(self, url, timeout=None):
        self.calls.append(url)
        result = self.handler(url)
        if isinstance(result, Exception):
            raise result
        return result


def _fawaz_ok(url):
    base = url.rsplit("/", 1)[1].removesuffix(".json")
    day = url.split("@")[1].split("/")[0] if "@" in url else url.split("//")[1].split(".")[0]
    return FakeResponse(200, json.dumps(fawaz_payload(__import__("datetime").date.fromisoformat(day), base, 1450.0)).encode())


def test_raw_bytes_are_saved_untouched(data_dir):
    body = b'{"date":"2026-11-20",   "usd": {"ngn": 1450.5}}'   # odd spacing must survive
    session = FakeSession(lambda url: FakeResponse(200, body))
    day = config.to_date("2026-11-20")
    outcome = fawaz_client.fetch_day(session, day, "usd", backoff=0)
    assert outcome.status == "downloaded"
    assert fawaz_client.bronze_path(day, "usd").read_bytes() == body


def test_fallback_host_used_when_cdn_fails(data_dir):
    def handler(url):
        return FakeResponse(503) if "cdn.jsdelivr.net" in url else _fawaz_ok(url)

    session = FakeSession(handler)
    outcome = fawaz_client.fetch_day(session, config.to_date("2026-11-20"), "gbp", backoff=0)
    assert outcome.status == "downloaded"
    assert "pages.dev" in outcome.source_url
    assert sum("cdn.jsdelivr.net" in c for c in session.calls) == config.HTTP_MAX_RETRIES  # retried first


def test_timeouts_are_retried_then_logged_as_failed(data_dir, caplog):
    session = FakeSession(lambda url: requests.Timeout("slow"))
    outcome = fawaz_client.fetch_day(session, config.to_date("2026-11-20"), "eur", backoff=0)
    assert outcome.status == "failed"
    assert len(session.calls) == 2 * config.HTTP_MAX_RETRIES
    assert "DATE FAILED: 2026-11-20 eur" in caplog.text


def test_404_is_missing_not_retried(data_dir):
    session = FakeSession(lambda url: FakeResponse(404))
    outcome = fawaz_client.fetch_day(session, config.to_date("2026-11-20"), "cny", backoff=0)
    assert outcome.status == "missing"
    assert len(session.calls) == 2                          # one try per host, no retries


def test_existing_files_are_not_downloaded_again(data_dir):
    session = FakeSession(_fawaz_ok)
    day = config.to_date("2026-11-20")
    fawaz_client.fetch_day(session, day, "usd", backoff=0)
    first = len(session.calls)
    outcome = fawaz_client.fetch_day(session, day, "usd", backoff=0)
    assert outcome.status == "cached" and len(session.calls) == first


def test_exchangerate_api_only_called_for_today_and_once(data_dir):
    today = datetime.now(timezone.utc).date()
    body = json.dumps({"result": "success", "time_last_update_unix": 1,
                       "rates": {"USD": 1, "GBP": 0.76, "EUR": 0.87, "CNY": 7.1, "NGN": 1450}}).encode()
    session = FakeSession(lambda url: FakeResponse(200, body))
    assert exchangerate_client.fetch_today(session, today, backoff=0).status == "downloaded"
    assert exchangerate_client.fetch_today(session, today, backoff=0).status == "cached"
    assert len(session.calls) == 1                          # rate-limit friendly
    past = config.to_date("2026-01-01")
    assert exchangerate_client.fetch_today(session, past, backoff=0).status == "skipped"


def test_run_ingest_is_idempotent(data_dir):
    today = datetime.now(timezone.utc).date()
    er_body = json.dumps({"result": "success", "time_last_update_unix": 1,
                          "rates": {"USD": 1, "GBP": 0.76, "EUR": 0.87, "CNY": 7.1, "NGN": 1450}}).encode()

    def handler(url):
        return FakeResponse(200, er_body) if "open.er-api.com" in url else _fawaz_ok(url)

    session = FakeSession(handler)
    first = run_ingest(today, session=session, backoff=0)
    calls_after_first = len(session.calls)
    assert first["fawaz"]["downloaded"] == 240
    second = run_ingest(today, session=session, backoff=0)
    assert second["fawaz"]["cached"] == 240 and len(session.calls) == calls_after_first
    assert (data_dir / "bronze" / "_manifests" / f"{today.isoformat()}.json").exists()


def test_run_ingest_fails_when_nothing_downloads(data_dir):
    with pytest.raises(RuntimeError):
        run_ingest("2026-11-23", session=FakeSession(lambda url: FakeResponse(500)), backoff=0)
