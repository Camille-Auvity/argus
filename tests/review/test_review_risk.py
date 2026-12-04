"""Revue critique du 2026-12-04, lot 6 : portefeuille et risque.

Chaque test affirme le comportement ATTENDU et échoue aujourd'hui : il est marqué xfail(strict=True) et
deviendra XPASS (donc rouge) le jour où le défaut est corrigé, ce qui obligera à retirer le marqueur.
Aucun test n'ouvre data/qplat.db : le moteur est appelé sur un MarketSnapshot synthétique, l'API sur une base
temporaire construite ici.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import services
from api.main import app
from api.routers import portfolio as portfolio_router
from qplat.curves import FlatCurve
from qplat.data.db import Database
from qplat.risk.portfolio import (
    MarketSnapshot, Position, aggregate, historical_var, pnl_explain, stress_grid, value_book, value_position,
)

TODAY = date(2026, 10, 12)          # a Monday, business day in TARGET
FX = "EURUSD=X"


def snapshot(day: date = TODAY) -> MarketSnapshot:
    return MarketSnapshot(
        valuation_date=day,
        spots={"AAPL": 100.0, FX: 1.08},
        vols={"AAPL": lambda T: 0.25, FX: lambda T: 0.07},
        dividends={"AAPL": 0.0, FX: 0.0},
        currencies={"AAPL": "USD", FX: "USD"},
        curves={"USD": FlatCurve(0.04), "EUR": FlatCurve(0.025)},
        fx_to_base={"EUR": 1.0, "USD": 0.9},
    )


def iso(days: int) -> str:
    return (TODAY + timedelta(days=days)).isoformat()


def fx_option(option_type="call", strike=1.10, atm=0.07, quantity=1_000_000) -> Position:
    return Position(2, "fxoption", quantity, FX, {"expiry": iso(180), "strike": strike, "option_type": option_type,
                                                  "atm": atm, "rr25": 0.003, "bf25": 0.0025})


# ----------------------------------------------------------------------------- aggregated Greeks

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le delta cash total, libellé « exposition actions équivalente » "
                   "(Portfolio.tsx:104), additionne le delta EUR/USD des options de change (qplat/risk/portfolio.py:287, 502)")
def test_total_delta_cash_is_equity_exposure_only():
    vals = value_book([Position(1, "equity", 10, "AAPL"), fx_option()], snapshot())
    assert all(v.error is None for v in vals)
    total = aggregate(vals, lambda v: "total")[0]
    assert total["delta_cash"] == pytest.approx(vals[0].delta_cash_base)      # 10 actions à 100 $ = 900 €


# ----------------------------------------------------------------------------- stress tests

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : la grille « choc sur les actions » (Portfolio.tsx:562) choque aussi "
                   "EUR/USD, sous-jacent des options de change, sans toucher au taux de conversion (portfolio.py:80)")
def test_equity_spot_shock_does_not_move_an_fx_option():
    grid = stress_grid([fx_option()], snapshot())
    flat_vol = grid["pnl"][grid["vol_shocks"].index(0.0)]
    assert max(abs(x) for x in flat_vol) < 1e-6 * 1_000_000


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : une position dont la revalorisation échoue sous un choc est comptée "
                   "à zéro en silence (book_value, portfolio.py:487) : put EUR/USD très dans la monnaie, ATM 5 %, choc de vol −5 pts")
def test_stress_does_not_silently_zero_a_position_that_fails_under_the_shock():
    p = fx_option(option_type="put", strike=1.30, atm=0.05)
    snap = snapshot()
    assert value_position(p, snap).error is None
    grid = stress_grid([p], snap)
    pnl = grid["pnl"][grid["vol_shocks"].index(-0.05)][grid["spot_shocks"].index(0.0)]
    # a deep in-the-money option keeps its intrinsic value when vol falls: the loss is its time value, not 100 %
    assert pnl > -0.5 * grid["base_value"]


# ----------------------------------------------------------------------------- VaR

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : la VaR est documentée « risque actions seulement, le change passe par "
                   "les chocs » (About.tsx:104, provenance_portfolio.py:95) mais inclut EURUSD=X dès qu'une option de change est en book")
def test_var_covers_equity_underlyings_only_as_documented():
    vals = value_book([Position(1, "equity", 10, "AAPL"), fx_option()], snapshot())
    rng = np.random.default_rng(0)
    out = historical_var(vals, {"AAPL": rng.normal(0, 0.01, 250), FX: rng.normal(0, 0.005, 250)}, snapshot().spots)
    assert out["tickers"] == ["AAPL"]


# ----------------------------------------------------------------------------- expiry

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : une option qui expire le jour de valorisation vaut 0 au lieu de sa "
                   "valeur intrinsèque (if T <= 0: return result(0.0), portfolio.py:448)")
def test_option_expiring_today_is_worth_its_intrinsic_value():
    p = Position(1, "option", 1, "AAPL", {"strike": 150, "expiry": TODAY.isoformat(), "option_type": "put",
                                          "exercise": "european"})
    v = value_position(p, snapshot())
    assert v.error is None
    assert v.unit_price == pytest.approx(50.0, rel=1e-3)


# ----------------------------------------------------------------------------- P&L explain

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le jour du coupon, le prix coupon couru chute du coupon et le P&L "
                   "l'affiche comme une perte (aucun flux encaissé n'est compté) : portfolio.py:229, 357-364")
def test_bond_coupon_date_is_not_a_loss():
    bond = Position(1, "bond", 1, None, {"currency": "EUR", "maturity": "2031-10-12", "coupon_rate": 0.03, "frequency": 1})
    out = pnl_explain([bond], snapshot(TODAY - timedelta(days=1)), snapshot(TODAY))
    # coupon of 3 per 100 of face paid today: price + cash received is unchanged up to one day of carry
    assert abs(out["totals"]["actual"]) < 0.5


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : P&L explain d'un swap de variance qui démarre aujourd'hui : un theta "
                   "d'un jour est compté alors que le swap n'avait pas commencé à la clôture précédente, d'où un résiduel de même taille")
def test_explain_of_a_variance_swap_starting_today_has_no_phantom_theta():
    p = Position(1, "varswap", 10_000, "AAPL", {"start_date": TODAY.isoformat(), "maturity": iso(91), "strike_vol": 0.25})
    row = pnl_explain([p], snapshot(TODAY - timedelta(days=1)), snapshot(TODAY))["rows"][0]
    assert abs(row["theta"]) > 1.0                       # the phantom theta exists, otherwise the test says nothing
    assert abs(row["residual"]) <= 0.1 * abs(row["theta"])


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le « theta » d'un CDS est son portage en cash (carry_1d, portfolio.py:375) "
                   "alors que le P&L expliqué est une variation de valeur : résiduel par construction, spot et courbes inchangés")
def test_explain_of_a_cds_has_a_small_residual_when_nothing_moves():
    cds = Position(1, "cds", 1_000_000, None, {"reference": "X", "currency": "EUR", "maturity": "2031-12-20", "coupon_bp": 100,
                                               "recovery": 0.4, "spreads_bp": [20, 28, 36, 55, 68, 80]})
    row = pnl_explain([cds], snapshot(TODAY - timedelta(days=1)), snapshot(TODAY))["rows"][0]
    assert abs(row["theta"]) > 1.0
    assert abs(row["residual"]) <= 0.2 * abs(row["theta"])


# ----------------------------------------------------------------------------- API on a temporary database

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


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : paramètre manquant = 500 au lieu de 422 (describe() est rappelé dans "
                   "le except de value_position, portfolio.py:479 ; q['currency'] est lu hors du try, ligne 337)")
def test_missing_parameter_is_a_validation_error(client):
    client.delete("/api/portfolio")
    r = _add(client, kind="option", ticker="AAPL", quantity=1, params={"expiry": "2027-06-18", "option_type": "put"})
    assert r.status_code == 422


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : avec un prix d'entrée fourni, la position n'est jamais valorisée avant "
                   "d'être enregistrée (api/routers/portfolio.py:280-288) ; une position invalide rend ensuite tout le book illisible (500)")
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


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : un sous-jacent avec un seul cours en base (aucun rendement) fait "
                   "échouer tout l'onglet risque en 500 (np.quantile sur un tableau vide, portfolio.py:554)")
def test_risk_survives_an_underlying_without_any_return(client):
    client.delete("/api/portfolio")
    try:
        assert _add(client, kind="equity", ticker="NEW1", quantity=10).status_code == 200
        r = client.get("/api/portfolio/risk")
        assert r.status_code == 200
        assert r.json()["var"]["n_scenarios"] == 0
    finally:
        client.delete("/api/portfolio")


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : une quantité nulle est acceptée (PositionIn.quantity sans contrainte, "
                   "api/routers/portfolio.py:214) et crée une position fantôme")
def test_zero_quantity_is_rejected(client):
    client.delete("/api/portfolio")
    try:
        r = _add(client, kind="equity", ticker="AAPL", quantity=0)
        assert r.status_code == 422
    finally:
        client.delete("/api/portfolio")
