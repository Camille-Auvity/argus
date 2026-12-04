"""Revue 2026-12-04, lot 8 : le Cours (/learn). Tests xfail stricts : ils affirment le comportement attendu."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import services
from api.main import app
from qplat.data.db import Database, utc_now
from qplat.pricers.black_scholes import bs_price


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = Database(tmp_path_factory.mktemp("learnrev") / "learn.db")
    dates = pd.bdate_range("2025-06-02", periods=300)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(1).normal(0, 0.012, len(dates))))
    spot = float(closes[-1])
    db.upsert_spots([{"ticker": "LRN", "date": d.strftime("%Y-%m-%d"), "close": float(c)} for d, c in zip(dates, closes)])
    db.upsert_ticker(ticker="LRN", name="Lesson Corp", sector="Technology", dividend_yield=0.01, currency="USD")
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "FRED"}
                     for t, r in [(0.25, 0.042), (0.5, 0.043), (1, 0.044), (2, 0.047), (10, 0.052), (30, 0.056)]])
    now = datetime.now(timezone.utc)
    rows = []
    for days in (10, 95, 200):
        expiry = (now + timedelta(days=days)).strftime("%Y-%m-%d")
        for k in np.arange(0.8, 1.21, 0.05) * round(spot):
            for ot, phi in (("call", 1), ("put", -1)):
                v = float(bs_price(spot, k, days / 365, 0.043, 0.01, 0.22, phi))
                rows.append({"asof": utc_now(), "ticker": "LRN", "expiry": expiry, "strike": float(k), "option_type": ot,
                             "bid": max(v - 0.05, 0.01), "ask": v + 0.05, "last": v, "volume": 1.0, "open_interest": 1.0,
                             "vendor_iv": 0.22, "spot": spot})
    db.upsert_options(rows)
    services.get_db.cache_clear()
    original = services.get_db
    services.get_db = lambda: db
    try:
        yield TestClient(app)
    finally:
        services.get_db = original


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : leçon 5, le recap et le quiz disent que le vendeur couvert encaisse le theta "
                   "quand le cours ne bouge pas, mais hedged[m=0] (0,124 sur SPY) vaut ½ΓS²σ²dt et non -theta (0,161) : "
                   "le portage (intérêt, dividende) inclus dans le P&L n'est jamais expliqué")
def test_hedged_pnl_without_move_is_the_theta_shown(client):
    g = client.get("/api/learn/greeks?ticker=LRN").json()
    h = g["hedge"]
    mid = len(h["moves"]) // 2
    assert h["moves"][mid] == pytest.approx(0.0, abs=1e-12)
    assert h["hedged"][mid] == pytest.approx(-g["greeks"]["theta"], rel=0.05)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : leçon 4, le texte dit « l'encadrement fait moins de 0,01 point » mais la dernière "
                   "ligne du tableau affiche Bas/Haut distants de 0,012 point (SPY : hi-lo = 1,21e-4)")
def test_last_displayed_bisection_bracket_is_under_one_hundredth_of_a_point(client):
    steps = client.get("/api/learn/implied?ticker=LRN").json()["steps"]
    assert steps[-1]["hi"] - steps[-1]["lo"] < 1e-4
