"""Portfolio API on a temporary database: invalid positions are refused with a 422, one bad stored position or an
underlying without history does not break the book (revue du 2026-12-04)."""

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import services
from api.main import app
from api.routers import portfolio as portfolio_router
from qplat.data.db import Database


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = Database(tmp_path_factory.mktemp("review_risk") / "risk.db")
    dates = pd.bdate_range("2025-09-01", periods=300)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.01, len(dates))))
    db.upsert_spots([{"ticker": "AAPL", "date": d.strftime("%Y-%m-%d"), "close": float(c)} for d, c in zip(dates, closes)])
    db.upsert_ticker(ticker="AAPL", name="Apple", sector="Technology", dividend_yield=0.005, currency="USD")
    db.upsert_spots([{"ticker": "NEW1", "date": dates[-1].strftime("%Y-%m-%d"), "close": 50.0}])       # a single close
    db.upsert_ticker(ticker="NEW1", name="New listing", sector="Technology", dividend_yield=0.0, currency="USD")
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "FRED"}
                     for t, r in [(0.25, 0.042), (1, 0.044), (2, 0.047), (10, 0.052), (30, 0.056)]])
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "ECB", "currency": "EUR",
                      "quote_type": "zero"} for t, r in [(0.25, 0.025), (1, 0.026), (10, 0.032), (30, 0.038)]])
    services.get_db.cache_clear()
    original = services.get_db
    services.get_db = lambda: db
    portfolio_router._risk.cache_clear()
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        services.get_db = original
        portfolio_router._risk.cache_clear()


def _add(client, **body):
    return client.post("/api/portfolio/positions", json=body)


def test_missing_parameter_is_a_validation_error(client):
    client.delete("/api/portfolio")
    r = _add(client, kind="option", ticker="AAPL", quantity=1, params={"expiry": "2027-06-18", "option_type": "put"})
    assert r.status_code == 422
    assert r.json()["detail"] == "paramètre manquant : strike"


def test_one_invalid_stored_position_does_not_break_the_whole_book(client):
    client.delete("/api/portfolio")
    try:
        assert _add(client, kind="equity", ticker="AAPL", quantity=10).status_code == 200
        _add(client, kind="option", ticker="AAPL", quantity=1, entry_price=5.0, params={"expiry": "2027-06-18", "option_type": "put"})
        r = client.get("/api/portfolio")          # either the bad position was rejected, or it shows as an error row
        assert r.status_code == 200
        assert any(p["kind"] == "equity" and p["error"] is None for p in r.json()["positions"])
    finally:
        client.delete("/api/portfolio")


def test_risk_survives_an_underlying_without_any_return(client):
    client.delete("/api/portfolio")
    try:
        assert _add(client, kind="equity", ticker="NEW1", quantity=10).status_code == 200
        r = client.get("/api/portfolio/risk")
        assert r.status_code == 200
        assert r.json()["var"]["n_scenarios"] == 0
    finally:
        client.delete("/api/portfolio")


def test_zero_quantity_is_rejected(client):
    client.delete("/api/portfolio")
    try:
        r = _add(client, kind="equity", ticker="AAPL", quantity=0)
        assert r.status_code == 422
    finally:
        client.delete("/api/portfolio")
