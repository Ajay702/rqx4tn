"""API tests against the committed January 2026 snapshot."""

import json

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(main.app)


def test_health_and_meta(client):
    assert client.get("/api/health").json() == {"ok": True}
    meta = client.get("/api/meta").json()
    assert meta["evalStart"] == "2026-01-02" and meta["evalEnd"] == "2026-02-01"
    assert meta["runs"] > 0


@pytest.mark.parametrize(
    "params",
    [
        {"start": "2026-01-10", "end": "2026-01-09"},  # end before start
        {"start": "2026-01-01", "end": "2026-03-01"},  # window over 40 days
        {"start": "2026-01-10", "end": "2026-01-11", "cutoff": "25:00"},
        {"start": "2026-01-10", "end": "2026-01-11", "mode": "weekly"},
        {"start": "2026-01-10", "end": "2026-01-11", "mode": "horizon", "horizon": 99},
        {"start": "2026-01-10", "end": "2026-01-11", "match": "nearest"},
    ],
)
def test_series_rejects_bad_input(client, params):
    assert client.get("/api/series", params=params).status_code == 422


def test_series_never_uses_a_forecast_published_after_the_cutoff(client):
    res = client.get("/api/series", params={"start": "2026-01-12", "end": "2026-01-13", "mode": "horizon", "horizon": 6})
    assert res.status_code == 200
    body = res.json()
    assert body["forecasts"], "expected forecasts in a mid-January window"
    for f in body["forecasts"]:
        assert f["horizonH"] >= 6  # published at least 6h before delivery
        assert f["low"] <= f["high"]


def test_hourly_match_scores_against_half_hour_mean(client):
    point = client.get("/api/metrics", params={"match": "point"}).json()["summary"]
    hourly = client.get("/api/metrics", params={"match": "hourly"}).json()["summary"]
    assert point["n"] > 0 and hourly["n"] > 0
    assert hourly["mae"] != point["mae"]


def test_equivalent_rules_share_cache(client):
    main._evaluate.cache_clear()
    # In day-ahead mode the horizon is ignored, so these are the same rule.
    a = client.get("/api/metrics", params={"mode": "dayahead", "horizon": 3}).json()
    b = client.get("/api/metrics", params={"mode": "dayahead", "horizon": 30}).json()
    assert a == b
    assert main._evaluate.cache_info().hits == 1


def test_responses_are_strict_json(client):
    # NaN/Infinity would make browsers' JSON.parse fail.
    for path in ("/api/metrics", "/api/horizon-curve", "/api/evolution?day=2026-01-15"):
        text = client.get(path).text
        json.loads(text, parse_constant=lambda c: pytest.fail(f"{path} returned {c}"))
