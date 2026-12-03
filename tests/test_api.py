"""API tests against a temporary database seeded with synthetic data (no network)."""

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import services
from api.main import app
from qplat.data.db import Database, utc_now


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = Database(tmp_path_factory.mktemp("api") / "api.db")
    dates = pd.bdate_range("2025-01-01", periods=300)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(0).normal(0, 0.01, len(dates))))
    db.upsert_spots([{"ticker": "AAPL", "date": d.strftime("%Y-%m-%d"), "close": float(c)}
                     for d, c in zip(dates, closes)])
    db.upsert_ticker(ticker="AAPL", name="Apple", sector="Technology", dividend_yield=0.005, currency="USD")
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "FRED"}
                     for t, r in [(0.25, 0.042), (1, 0.044), (2, 0.047), (10, 0.052), (30, 0.056)]])
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "ECB", "currency": "EUR",
                      "quote_type": "zero"} for t, r in [(0.25, 0.025), (1, 0.026), (10, 0.032), (30, 0.038)]])
    asof = utc_now()
    db.upsert_options([{"asof": asof, "ticker": "AAPL", "expiry": "2027-01-15", "strike": k, "option_type": ot,
                        "bid": b, "ask": b + 0.2, "last": b, "volume": 1.0, "open_interest": 1.0,
                        "vendor_iv": 0.25, "spot": float(closes[-1])}
                       for k, ot, b in [(90, "put", 2.0), (95, "put", 3.0), (105, "call", 4.0), (110, "call", 2.5)]])
    db.insert_news([{"id": "n1", "ticker": "AAPL", "published": utc_now(), "title": "t", "publisher": "p",
                     "url": "u", "summary": "", "source": "s", "fetched_at": utc_now()}])
    db.upsert_sentiment([{"news_id": "n1", "model": "m", "score": 0.5, "label": "positive", "rationale": "r",
                          "scored_at": utc_now()}])
    # 30 years of a synthetic mean-reverting 3-month rate for the Vasicek lab
    from qplat.theory.vasicek import simulate_ou
    days = pd.bdate_range("1996-01-01", "2026-10-08")
    path = simulate_ou(0.03, 0.3, 0.03, 0.01, 1 / 252, len(days) - 1, seed=5)[0]
    db.upsert_short_rates([{"series": "USD_3M", "date": d.strftime("%Y-%m-%d"), "rate": float(r)}
                           for d, r in zip(days, path)])
    # Shiller-like monthly S&P data since 1871: a persistent log dividend yield, returns unrelated to it
    rng = np.random.default_rng(6)
    months = pd.period_range("1871-01", "2026-09", freq="M")
    ldp = np.empty(len(months))
    ldp[0] = np.log(0.04)
    for i in range(1, len(months)):
        ldp[i] = 0.004 * np.log(0.04) + 0.996 * ldp[i - 1] + 0.04 * rng.standard_normal()
    price = 4.0 * np.exp(np.cumsum(0.005 + 0.04 * rng.standard_normal(len(months))))
    db.upsert_shiller([{"month": str(m), "price": float(pr), "dividend": float(pr * np.exp(x)), "earnings": None,
                        "cpi": None, "gs10": None} for m, pr, x in zip(months, price, ldp)])
    # one scored AAPL headline per session over the last 80 sessions, published before the New York close
    score = np.tanh(np.cumsum(rng.normal(0, 0.2, 80)) * 0.3)
    db.insert_news([{"id": f"h{i}", "ticker": "AAPL", "published": f"{d.strftime('%Y-%m-%d')}T15:00:00+00:00",
                     "title": f"h{i}", "publisher": "p", "url": "u", "summary": "", "source": "s", "fetched_at": utc_now()}
                    for i, d in enumerate(dates[-81:-1])])
    db.upsert_sentiment([{"news_id": f"h{i}", "model": "m", "score": float(v), "label": "neutral", "rationale": "r",
                          "scored_at": utc_now()} for i, v in enumerate(score)])
    # real €STR fixings and ECB averages (extract of tests/data/rfr_published.json); no SOFR, to test the 409
    rfr = json.loads((Path(__file__).parent / "data" / "rfr_published.json").read_text())
    db.upsert_overnight([{"index_name": "ESTR", "date": k, "rate": v} for k, v in rfr["fixings"]["ESTR"].items()])
    db.upsert_overnight_published([{"index_name": "ESTR", "date": t, "kind": k, "value": v}
                                   for t, row in rfr["published"]["ESTR"].items() for k, v in row.items()])
    services.get_db.cache_clear()
    original = services.get_db
    services.get_db = lambda: db
    try:
        yield TestClient(app)
    finally:
        services.get_db = original


VANILLA = {"spot": 42, "strike": 40, "expiry": 0.5, "vol": 0.2, "rate": {"mode": "flat", "flat_rate": 0.1},
           "mc_paths": 20000, "tree_steps": 200}


def test_vanilla_three_methods(client):
    r = client.post("/api/price/vanilla", json=VANILLA)
    assert r.status_code == 200
    res = {m["method"]: m for m in r.json()["results"]}
    assert res["Black-Scholes"]["greeks"]["price"] == pytest.approx(4.7594, abs=1e-4)
    assert res["Monte Carlo"]["std_error"] > 0


def test_american_skips_black_scholes(client):
    r = client.post("/api/price/vanilla", json={**VANILLA, "exercise": "american", "option_type": "put"})
    assert [m["method"] for m in r.json()["results"]] == ["Binomial (CRR)", "Monte Carlo"]


def test_vanilla_profile(client):
    r = client.post("/api/price/vanilla/profile", json=VANILLA).json()
    assert len(r["spots"]) == len(r["series"]["delta"]) == 49


def test_validation_error(client):
    assert client.post("/api/price/vanilla", json={**VANILLA, "expiry": -1}).status_code == 422


def test_curves_and_bonds(client):
    usd = client.get("/api/curves/USD").json()
    assert usd["quote_type"] == "par" and set(usd["curves"]) == {"linear_zero", "loglinear_df"}
    eur = client.get("/api/curves/EUR").json()
    assert eur["curves"]["loglinear_df"]["zero"][0] == pytest.approx(0.025, abs=1e-3)
    assert client.get("/api/curves/JPY").status_code == 404
    bond = client.post("/api/bonds/analytics", json={"currency": "USD", "maturity": 10, "coupon_rate": 0.052,
                                                      "frequency": 2}).json()
    assert bond["dirty_price"] == pytest.approx(100, abs=1e-6)


def test_curve_pricing_uses_stored_curve(client):
    r = client.post("/api/price/vanilla", json={**VANILLA, "rate": {"mode": "curve", "currency": "EUR"}})
    assert r.status_code == 200


def test_barrier_and_autocall(client):
    b = client.post("/api/price/barrier", json={"spot": 100, "strike": 100, "expiry": 0.5, "vol": 0.25,
                                                "barrier": 95, "barrier_type": "down-and-out",
                                                "rate": {"mode": "flat", "flat_rate": 0.08},
                                                "dividend_yield": 0.04, "mc_paths": 10000}).json()
    assert b["results"][0]["greeks"]["price"] == pytest.approx(4.5126, abs=1e-3)
    a = client.post("/api/price/autocall", json={"spot": 100, "vol": 0.2, "maturity": 2, "mc_paths": 5000,
                                                 "with_greeks": False}).json()
    assert sum(a["redemption_probabilities"]) == pytest.approx(1.0)


FLAT = {"spot": 100, "vol": 0.25, "dividend_yield": 0.01, "rate": {"mode": "flat", "flat_rate": 0.03}}


def test_digital_asian_cliquet(client):
    d = client.post("/api/price/digital", json={**FLAT, "strike": 100, "expiry": 1, "mc_paths": 20000}).json()
    assert [r["method"] for r in d["results"]] == ["Closed form (BS)", "Monte Carlo"]
    assert d["call_spread"][-1]["price"] == pytest.approx(d["results"][0]["greeks"]["price"], rel=1e-3)
    assert set(d["profile"]["series"]) == {"price", "delta", "gamma", "vega"}
    a = client.post("/api/price/asian", json={**FLAT, "strike": 100, "expiry": 1, "mc_paths": 20000}).json()
    assert [r["method"] for r in a["results"]] == ["Lévy approximation", "Monte Carlo", "MC + control variate"]
    assert a["variance_reduction"] > 50 and a["convergence"][-1]["n_paths"] == 20000
    c = client.post("/api/price/cliquet", json={**FLAT, "mc_paths": 20000}).json()
    mc = c["results"][0]["greeks"]
    assert mc["delta"] == pytest.approx(0.0, abs=1e-9) and mc["vega"] < 0
    assert sum(c["histogram"]["counts"]) == 20000 and len(c["vol_profile"]["spots"]) == 12


def test_credit_endpoints(client):
    c = client.post("/api/credit/cds", json={"maturity": 5, "coupon_bp": 100}).json()
    assert [round(r["model_bp"], 6) for r in c["table"]] == [40, 55, 70, 95, 110, 120]
    assert c["risk"]["cs01"] > 0 and c["risk"]["par_spread"] == pytest.approx(0.0095)
    bad = client.post("/api/credit/cds", json={"tenors": [1, 5], "spreads_bp": [500, 10]})
    assert bad.status_code == 422
    # AAPL has no balance sheet in this database
    assert client.get("/api/credit/merton/AAPL/inputs").status_code == 404
    m = client.post("/api/credit/merton", json={"equity": 100, "equity_vol": 0.6, "debt_face": 120,
                                                "market_spread_bp": 300}).json()
    assert 0 < m["fit"]["default_probability"] < 1 and len(m["cds"]["spreads_bp"]) == 6
    assert m["spread_change_for_equity_down_1pct_bp"] > 0 and m["implied_equity_vol"] is not None


def test_cds_position_and_spread_update(client):
    params = {"reference": "X", "currency": "EUR", "maturity": "2031-06-20", "coupon_bp": 100,
              "spreads_bp": [40, 55, 70, 95, 110, 120]}
    pid = client.post("/api/portfolio/positions", json={"kind": "cds", "quantity": 1e7, "params": params}).json()["id"]
    try:
        row = next(p for p in client.get("/api/portfolio").json()["positions"] if p["id"] == pid)
        assert row["pnl_base"] == pytest.approx(0.0, abs=1e-6) and row["cs01"] > 0 and row["jtd"] > 0
        r = client.patch(f"/api/portfolio/positions/{pid}/spreads", json={"spreads_bp": [80, 110, 140, 190, 220, 240]})
        assert r.status_code == 200
        row = next(p for p in client.get("/api/portfolio").json()["positions"] if p["id"] == pid)
        assert row["pnl_base"] > 0          # protection buyer gains when spreads widen
        bad = client.patch(f"/api/portfolio/positions/{pid}/spreads", json={"spreads_bp": [1, 2]})
        assert bad.status_code == 422
    finally:
        client.delete(f"/api/portfolio/positions/{pid}")


def test_caps_and_fx_endpoints(client):
    c = client.post("/api/caps/price", json={"currency": "USD", "maturity": 5}).json()
    assert c["strike"] == pytest.approx(c["atm_strike"])
    assert c["price"] == pytest.approx(c["parity"]["other_price"], rel=1e-9)      # ATM: cap = floor
    assert c["greeks"]["dv01"] > 0 and len(c["caplets"]) == 19
    bad = client.post("/api/caps/price", json={"currency": "EUR", "model": "black", "strike": -0.01, "vol": 0.3})
    assert bad.status_code == 422
    # no EUR/USD quotes in this database
    assert client.get("/api/fx/market").status_code == 409
    fx = client.post("/api/fx/price", json={"spot": 1.10, "expiry": 0.5, "strike_mode": "delta", "delta": 0.25}).json()
    assert fx["option"]["delta"] == pytest.approx(0.25, abs=1e-9)
    assert fx["smile"]["pillars"]["25D call"]["vol"] - fx["smile"]["pillars"]["25D put"]["vol"] == pytest.approx(0.003)


def test_cap_and_fx_positions(client):
    params = {"currency": "USD", "cf_kind": "cap", "maturity": "2031-06-20", "frequency": 4, "strike": None,
              "model": "bachelier", "vol": 0.01}
    r = client.post("/api/portfolio/positions", json={"kind": "capfloor", "quantity": 1e7, "params": params})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    try:
        row = next(p for p in client.get("/api/portfolio").json()["positions"] if p["id"] == pid)
        assert 0.03 < row["params"]["strike"] < 0.07              # ATM strike filled in at inception
        assert row["dv01"] < 0 and row["vega"] > 0 and row["error"] is None
    finally:
        client.delete(f"/api/portfolio/positions/{pid}")
    # no EUR/USD history in this database: the FX option cannot be valued
    fx = client.post("/api/portfolio/positions", json={"kind": "fxoption", "quantity": 1e6, "params": {
        "expiry": "2027-06-20", "strike": 1.1, "option_type": "call", "atm": 0.07}})
    assert fx.status_code == 409


def test_variance_swap_position(client):
    r = client.post("/api/portfolio/positions", json={"kind": "varswap", "ticker": "AAPL", "quantity": 50_000,
                                                      "params": {"maturity": "2027-06-30", "strike_vol": None}})
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    try:
        row = next(p for p in client.get("/api/portfolio").json()["positions"] if p["id"] == pid)
        assert 0.05 < row["params"]["strike_vol"] < 1.0                     # fair strike filled in at inception
        assert row["unit_price"] == pytest.approx(0.0, abs=1e-9) and row["vega"] > 0 and row["gamma_cash"] > 0
        assert row["delta"] == 0 and row["error"] is None
    finally:
        client.delete(f"/api/portfolio/positions/{pid}")


def test_allocation_endpoints(client):
    db = services.get_db()
    dates = pd.bdate_range("2025-01-01", periods=300)
    rng = np.random.default_rng(3)
    for t, vol in (("MSFT", 0.015), ("EURUSD=X", 0.004)):
        closes = 100 * np.exp(np.cumsum(rng.normal(0, vol, len(dates))))
        db.upsert_spots([{"ticker": t, "date": d.strftime("%Y-%m-%d"), "close": float(c)} for d, c in zip(dates, closes)])
    o = client.post("/api/allocation/optimize", json={"tickers": ["AAPL", "MSFT"], "lookback_days": 250})
    assert o.status_code == 200, o.text
    w = o.json()["optimal"]["weights"]
    assert sum(w.values()) == pytest.approx(1.0) and min(w.values()) >= -1e-9
    assert len(o.json()["frontier"]["long_only"]) > 2
    b = client.post("/api/allocation/backtest", json={"tickers": ["AAPL", "MSFT"], "window": 60})
    assert b.status_code == 200, b.text
    assert {s["name"] for s in b.json()["strategies"]} >= {"1/N", "Min variance long-only"}


def test_research_endpoints(client):
    assert client.get("/api/research/vol-managed/summary").status_code == 409     # no factors yet
    db = services.get_db()
    dates = pd.bdate_range("2000-01-01", periods=21 * 80)
    rng = np.random.default_rng(5)
    frame = pd.DataFrame({c: rng.normal(0.0003, 0.01, len(dates)) for c in ("mkt_rf", "smb", "hml", "mom")},
                         index=dates.strftime("%Y-%m-%d"))
    frame["rf"] = 0.0001
    db.upsert_factors(frame)
    s = client.get("/api/research/vol-managed/summary").json()
    assert {r["factor"] for r in s["rows"]} == {"mkt_rf", "smb", "hml", "mom"}
    d = client.post("/api/research/vol-managed", json={"factor": "mom", "leverage_cap": 2, "cost_bp": 5}).json()
    assert max(d["series"]["weight"]) <= 2 + 1e-9 and len(d["buckets"]) == 5


def test_theory_endpoints(client):
    t = client.post("/api/theory/tree", json={"path": "du"}).json()
    assert t["price"] == pytest.approx(11.820, abs=1e-3) and t["market_maker"]["net"] == pytest.approx(0.0, abs=1e-9)
    assert len(t["nodes"]) == 6
    h = client.post("/api/theory/hedge", json={"n_paths": 2000, "n_rebalance": 26}).json()
    assert len(h["convergence"]) == 6 and h["pnl"]["sd"] > 0 and len(h["path"]["spot"]) == 27
    assert client.get("/api/theory/hedge-backtest").status_code == 409      # no SPY / VIX history here
    assert client.get("/api/theory/measures/AAPL?days=60").status_code == 422   # fixture chain too thin for SVI
    assert client.get("/api/theory/measures/MC.PA").status_code == 404


def test_market_endpoints(client):
    tickers = client.get("/api/tickers").json()
    aapl = next(t for t in tickers if t["ticker"] == "AAPL")
    assert aapl["sentiment"] == pytest.approx(0.5) and len(aapl["sparkline"]) == 60
    assert len(client.get("/api/tickers/AAPL/history?days=100").json()["close"]) == 100
    smile = client.get("/api/vol/AAPL/smile").json()
    assert smile["expiries"] and all(0 < p["iv"] < 2 for p in smile["expiries"][0]["points"])
    assert client.get("/api/vol/MC.PA/smile").status_code == 404
    summary = client.get("/api/sentiment/summary").json()
    assert summary["by_sector"][0]["sector"] == "Technology"
    assert client.get("/api/status").json()["markets"]["EU"]["currency"] == "EUR"


def test_explain_endpoints(client):
    am = {**VANILLA, "spot": 36, "exercise": "american", "option_type": "put", "rate": {"mode": "flat", "flat_rate": 0.06}}
    bs = client.post("/api/explain/black-scholes", json=VANILLA).json()
    assert bs["price"] == pytest.approx(4.7594, abs=1e-4) and len(bs["density"]["s"]) == 240
    tree = client.post("/api/explain/tree", json={**am, "display_steps": 4}).json()
    assert len(tree["nodes"]) == 15 and tree["boundary"]["t"]
    root = next(n for n in tree["nodes"] if n["i"] == 0)
    assert root["value"] == pytest.approx(tree["price_display"])
    mc = client.post("/api/explain/monte-carlo", json=VANILLA).json()
    assert abs(mc["price"] - mc["reference"]) < 4 * mc["std_error"]
    assert mc["antithetic"]["variance_reduction"] > 1
    lsm = client.post("/api/explain/lsm", json={**am, "lsm_steps": 20}).json()
    assert lsm["price"] > lsm["european_price"] and lsm["regression"]["points"]["s"]
    g = client.post("/api/explain/greeks", json={**VANILLA, "method": "tree"}).json()
    delta = next(r for r in g["rows"] if r["greek"] == "delta")
    assert delta["value"] == pytest.approx(g["closed_form"]["delta"], abs=0.01)


def test_english_responses(client):
    """X-Lang: en (or ?_lang=en in the static build) translates the API's French texts, errors included."""
    fr = client.delete("/api/portfolio/positions/999999")
    en = client.delete("/api/portfolio/positions/999999", headers={"X-Lang": "en"})
    assert fr.status_code == en.status_code == 404
    assert fr.json()["detail"] == "position introuvable" and en.json()["detail"] == "position not found"
    assert client.delete("/api/portfolio/positions/999999?_lang=en").json()["detail"] == "position not found"


def test_translation_templates():
    from api.i18n import translate, translate_text

    assert translate_text("Put européen SPY K=740 éch. 2027-01-12") == "European put SPY K=740 exp. 2027-01-12"
    assert translate_text("Cliquet ^STOXX50E 2 ans (floor local -5 %, cap local 5 %)") == "Cliquet ^STOXX50E 2 years (local floor -5%, local cap 5%)"
    assert translate_text("texte inconnu") == "texte inconnu"           # unknown text is left as is
    assert translate({"Taux": "Taux", "n": 3, "rows": ["Prix"]}) == {"Taux": "Rates", "n": 3, "rows": ["Price"]}   # keys untouched


def test_vasicek_lab(client):
    r = client.get("/api/theory/vasicek?start=2000")
    assert r.status_code == 200
    d = r.json()
    e = d["estimate"]
    assert e["mean_reverting"] and 0.05 < e["kappa"] < 1.5 and abs(e["theta"] - 0.03) < 0.02
    assert d["history"]["dates"][0] >= "2000-01-01" and len(d["windows"]) == 4
    assert d["simulation"]["kappa_mean"] > 0
    ts = d["term_structure"]
    assert len(ts["grid"]) == len(ts["market"]) == len(ts["vasicek_q"])
    assert ts["calibration"]["rmse"] < 0.005
    assert client.get("/api/theory/vasicek?start=1995").status_code == 422
    assert client.get("/api/theory/vasicek?currency=EUR").status_code == 409   # no EUR history in the fixture
    en = client.get("/api/theory/vasicek?start=1995", headers={"X-Lang": "en"}).json()["detail"]
    assert en.startswith("possible start:")


def test_stambaugh_lab(client):
    sim = client.get("/api/theory/stambaugh/simulate?rho=0.98&corr=-0.9&n=200").json()
    assert sim["beta_bias"] > 0 and sim["size_ols_one_sided"] > sim["size_ah_one_sided"]
    assert len(sim["t_hist"]["ols"]["counts"]) == 50 and len(sim["scatter"]["rho_err"]) == 600
    assert client.get("/api/theory/stambaugh/simulate?rho=1.2").status_code == 422

    dp = client.get("/api/theory/stambaugh/dividend-yield?start=1950").json()
    e = dp["estimate"]
    assert e["n"] > 800 and e["rho"] > 0.95 and abs(e["corr_uv"]) < 0.2   # synthetic: shocks unrelated
    assert dp["first"] == "1950-01" and len(dp["windows"]) == 4 and 0 <= dp["bootstrap"]["p_one_sided"] <= 1
    assert client.get("/api/theory/stambaugh/dividend-yield?start=1900").status_code == 422

    se = client.get("/api/theory/stambaugh/sentiment?target=AAPL&halflife=3").json()
    assert se["n_sessions_covered"] == 80 and se["n"] == 79
    assert se["bootstrap"]["n_boot"] == 2000 and se["first"] < se["last"]
    raw = client.get("/api/theory/stambaugh/sentiment?target=AAPL&halflife=0").json()
    assert se["estimate"]["rho"] > raw["estimate"]["rho"]          # smoothing makes the signal more persistent
    assert client.get("/api/theory/stambaugh/sentiment?target=MSFT").status_code == 409
    assert client.get("/api/theory/stambaugh/sentiment?target=TSLA", headers={"X-Lang": "en"}).json()["detail"].startswith("possible ticker:")


def test_surface_history(client):
    db = services.get_db()
    r = client.get("/api/models/AAPL/surface/history")
    assert r.status_code == 404                                  # no fitted day yet
    grid = '{"moneyness":[0.9,1.0,1.1],"days":[30,91],"iv":[[0.3,0.25,0.22],[0.28,0.24,null]]}'
    db.upsert_vol_surface([{"date": d, "ticker": "AAPL", "asof": f"{d}T20:45:00+00:00", "spot": 100.0, "atm_1m": 0.25,
                            "atm_3m": 0.24, "atm_6m": None, "atm_1y": None, "skew_3m": 0.04, "rmse": 0.002, "grid": grid}
                           for d in ("2026-11-02", "2026-11-03")])
    j = client.get("/api/models/AAPL/surface/history").json()
    assert j["dates"] == ["2026-11-02", "2026-11-03"] and j["atm"]["atm_3m"] == [0.24, 0.24]
    assert j["atm"]["atm_6m"] == [None, None] and j["days"] == [30, 91] and j["grids"][1][1][2] is None
    assert client.get("/api/models/MC.PA/surface/history").status_code == 404


def test_credit_desk(client):
    db = services.get_db()
    flat = lambda s: [s] * 6  # noqa: E731
    body = {"entry_spreads_bp": flat(400), "spreads_bp": flat(300), "maturity": 5, "elapsed": 1}
    u = client.post("/api/credit/unwind", json=body).json()
    assert u["clean"] == pytest.approx(-0.01 * u["rpv01"] * 1e7, rel=1e-6)
    assert u["total"] == pytest.approx(u["carry"] + u["rolldown"] + u["spread_linear"] + u["spread_convexity"])
    zero = next(x for x in u["ladder"] if x["shift_bp"] == 0)
    assert zero["exact"] == pytest.approx(u["clean"]) and zero["linear"] == pytest.approx(u["clean"])
    assert client.post("/api/credit/unwind", json={**body, "elapsed": 5}).status_code == 422
    en = client.post("/api/credit/unwind", json={**body, "elapsed": 5}, headers={"Accept-Language": "en"})
    assert en.status_code == 422
    assert client.post("/api/credit/unwind", json={**body, "spreads_bp": flat(-1)}).status_code == 422

    b = client.post("/api/credit/basis", json={}).json()
    assert b["clean"] == pytest.approx(b["model_clean"]) and b["basis_pecs_bp"] == pytest.approx(0, abs=1e-4)
    cheap = client.post("/api/credit/basis", json={"clean_price": b["model_clean"] - 2}).json()
    assert cheap["basis_pecs_bp"] < 0 and cheap["package"]["expected"] == pytest.approx(2, abs=0.01)
    rich = client.post("/api/credit/basis", json={"clean_price": 200}).json()
    assert rich["pecs_bp"] is None

    maturity = (pd.Timestamp.today() + pd.Timedelta(days=1400)).strftime("%Y-%m-%d")
    pid = db.add_position("cds", -2e6, {"reference": "X", "currency": "USD", "maturity": maturity, "coupon_bp": 100,
                                       "recovery": 0.4, "spreads_bp": [40, 55, 70, 95, 110, 120]}, None, 0.0)
    try:
        p = next(x for x in client.get("/api/credit/unwind/positions").json()["positions"] if x["id"] == pid)
        assert p["side"] == "seller" and p["clean"] > 0 and p["accrued"] >= 0
        assert p["total"] == pytest.approx(p["price_pnl"] + p["carry"])
    finally:
        db.delete_position(pid)


def test_fra_and_calendars(client):
    j = client.post("/api/rates/fra", json={"currency": "USD", "start_months": 3, "end_months": 6}).json()
    assert j["value"] == pytest.approx(0, abs=1e-6) and j["strike"] == j["forward"] and len(j["strip"]) == 11
    off = client.post("/api/rates/fra", json={"currency": "USD", "strike": 0.01, "side": "receiver"}).json()
    rep = off["replication"]
    assert off["value"] < 0 and off["value"] == pytest.approx(rep["n1"] * rep["p1"] + rep["n2"] * rep["p2"])
    assert client.post("/api/rates/fra", json={"start_months": 6, "end_months": 3}).status_code == 422
    c = client.get("/api/rates/calendars?year=2026").json()
    assert {x["name"]: len(x["holidays"]) for x in c["calendars"]} == {"TARGET": 5, "FED": 10, "EURONEXT": 5, "NYSE": 10}
    assert client.get("/api/rates/calendars?year=1900").status_code == 422
    s = client.post("/api/rates/schedule", json={}).json()
    assert s["effective"] == "2025-09-30" and s["maturity"] == "2030-09-30" and len(s["rows"]) == 10
    eom = client.post("/api/rates/schedule", json={"end_of_month": True}).json()
    assert (s["rows"][0]["date"], eom["rows"][0]["date"]) == ("2026-03-30", "2026-03-31")
    assert sum(r["tau_thirty360"] for r in s["rows"]) == pytest.approx(5.0)
    assert s["stubs"] == 0 and all(r["tau_icma"] == 0.5 for r in s["rows"])
    stub = client.post("/api/rates/schedule", json={"extra_months": 3}).json()
    assert stub["stubs"] == 1 and stub["rows"][0]["stub"] == "short_start" and len(stub["rows"]) == 11
    assert client.post("/api/rates/schedule", json={"extra_months": 3, "stub": "long_end"}).json()["rows"][-1]["stub"] == "long_end"
    dc = client.post("/api/rates/daycount", json={}).json()
    vals = {r["convention"]: r["value"] for r in dc["rows"]}
    assert len(vals) == 13 and dc["days"] == 184 and dc["leap_day"] is False
    assert vals["30E/360 ISDA"] == pytest.approx(0.5) and vals["30E/360"] == pytest.approx(181 / 360)
    assert all(abs(e["value"] - e["expected"]) < 1e-12 for e in dc["examples"])
    assert all(r["value"] == r["expected"] for r in dc["rolls"])
    assert client.post("/api/rates/daycount", json={"start": "2025-01-02", "end": "2025-01-01"}).status_code == 422

    p = client.post("/api/portfolio/positions", json={"kind": "fra", "quantity": 1e7, "params": {
        "currency": "EUR", "start_months": 3, "end_months": 6}}).json()
    try:
        assert p["entry_price"] == pytest.approx(0, abs=1e-12)
        row = next(x for x in client.get("/api/portfolio").json()["positions"] if x["id"] == p["id"])
        assert row["kind"] == "fra" and row["error"] is None and row["dv01"] < 0
        assert client.get("/api/portfolio/risk").status_code == 200
    finally:
        client.delete(f"/api/portfolio/positions/{p['id']}")
    bad = client.post("/api/portfolio/positions", json={"kind": "fra", "quantity": 1, "params": {
        "currency": "EUR", "start_months": 6, "end_months": 3}})
    assert bad.status_code == 422


def test_swaptions(client):
    r = client.post("/api/swaptions/price", json={}).json()
    assert r["strike"] == r["swap_rate"] and r["greeks"]["price"] == pytest.approx(r["settlement"]["swap"]) and r["greeks"]["dv01"] > 0
    back = client.post("/api/swaptions/price", json={"market_price": r["greeks"]["price"]}).json()
    assert back["implied_vol"] == pytest.approx(0.009, rel=1e-6)
    cash = client.post("/api/swaptions/price", json={"settlement": "cash", "kind": "receiver"}).json()
    assert cash["greeks"]["price"] == pytest.approx(cash["settlement"]["cash_market"])
    b = client.post("/api/swaptions/price", json={"model": "black", "vol": 0.3}).json()
    assert b["other_vol"] == pytest.approx(b["rule_normal"], rel=0.02)
    assert client.post("/api/swaptions/price", json={"model": "black", "vol": 0.3, "strike": -0.01}).status_code == 422
    c = client.post("/api/swaptions/consistency", json={}).json()
    assert c["atm_vol"] == pytest.approx(c["rebonato"], abs=0.01) and c["atm_vol"] < c["cap_vol"] and len(c["rows"]) == 9

    expiry = (pd.Timestamp.today() + pd.Timedelta(days=700)).strftime("%Y-%m-%d")
    body = {"kind": "swaption", "quantity": 1e7, "params": {"currency": "EUR", "expiry": expiry, "tenor_years": 5, "vol": 0.009}}
    p = client.post("/api/portfolio/positions", json=body).json()
    try:
        row = next(x for x in client.get("/api/portfolio").json()["positions"] if x["id"] == p["id"])
        assert row["error"] is None and row["dv01"] < 0 < row["vega"] and p["entry_price"] > 0
        assert client.get("/api/portfolio/risk").status_code == 200
    finally:
        client.delete(f"/api/portfolio/positions/{p['id']}")
    for bad in ({"expiry": "2020-01-01"}, {"tenor_years": 0}, {"vol": 0}, {"settlement": "gold"}, {"strike": None, "currency": "GBP"}):
        assert client.post("/api/portfolio/positions", json={**body, "params": {**body["params"], **bad}}).status_code == 422


def test_vanilla_provenance(client):
    db = services.get_db()
    h = db.spot_history("AAPL")
    from qplat.data.market import realized_vol
    spot, vol = float(h.close.iloc[-1]), realized_vol(h.close.astype(float))
    body = {"spot": spot, "vol": vol, "dividend_yield": 0.005, "strike": 100, "expiry": 0.5, "ticker": "AAPL",
            "tree_steps": 200, "mc_paths": 20_000}
    d = client.post("/api/explain/vanilla/provenance", json=body).json()
    m = d["inputs"]["market"]
    assert m["spot"] == pytest.approx(spot) and m["vol"] == pytest.approx(vol) and m["dividend_yield"] == pytest.approx(0.005)
    assert m["vol_returns"] == 252 and d["inputs"]["rate"]["source"] == "FRED"
    priced = client.post("/api/price/vanilla", json={k: v for k, v in body.items() if k != "ticker"}).json()["results"]
    assert d["black_scholes"]["price"] == pytest.approx(priced[0]["greeks"]["price"], rel=1e-12)
    assert d["black_scholes"]["greeks"]["delta"] == pytest.approx(priced[0]["greeks"]["delta"], rel=1e-12)
    assert d["black_scholes"]["steps"][-1]["value"] == pytest.approx(d["black_scholes"]["price"])
    assert d["tree"]["price"] == pytest.approx(priced[1]["greeks"]["price"]) and d["monte_carlo"]["std_error"] > 0
    p = d["checks"]["parity"]
    assert p["call"] - p["put"] == pytest.approx(p["forward_value"], abs=1e-10)
    assert d["inputs"]["rate"]["discount"] == pytest.approx(math.exp(-d["inputs"]["rate"]["zero"] * 0.5))
    am = client.post("/api/explain/vanilla/provenance", json={**body, "exercise": "american", "option_type": "put", "ticker": None}).json()
    assert am["black_scholes"]["european_only"] and am["inputs"]["market"] == {} and am["monte_carlo"]["lsm_steps"] == 50
    assert am["tree"]["price"] >= am["black_scholes"]["price"]


def test_provenance_panels(client):
    """Every pricing endpoint explains itself: inputs with a source, and checks that pass."""
    db = services.get_db()
    h = db.spot_history("AAPL")
    from qplat.data.market import realized_vol
    mk = {"spot": float(h.close.iloc[-1]), "vol": realized_vol(h.close.astype(float)), "dividend_yield": 0.005, "ticker": "AAPL"}
    cases = [
        ("/api/price/digital", {**mk, "strike": 100, "expiry": 0.5, "mc_paths": 20_000}),
        ("/api/price/asian", {**mk, "strike": 100, "expiry": 1, "mc_paths": 20_000}),
        ("/api/price/cliquet", {**mk, "mc_paths": 20_000}),
        ("/api/price/barrier", {**mk, "strike": 100, "expiry": 1, "barrier": 80, "barrier_type": "down-and-out", "mc_paths": 20_000}),
        ("/api/price/autocall", {**mk, "maturity": 3, "mc_paths": 20_000}),
        ("/api/bonds/analytics", {"currency": "USD", "maturity": 10, "coupon_rate": 0.045, "frequency": 2}),
        ("/api/futures/bond", {"currency": "USD", "maturity": 10, "coupon_rate": 0.045, "delivery": 0.5}),
        ("/api/rates/fra", {"currency": "USD", "start_months": 3, "end_months": 6}),
        ("/api/caps/price", {}), ("/api/swaptions/price", {"currency": "USD"}),
        ("/api/credit/cds", {}), ("/api/credit/unwind", {"entry_spreads_bp": [400] * 6, "spreads_bp": [300] * 6}),
        ("/api/credit/basis", {}),
        ("/api/credit/merton", {"equity": 1e11, "equity_vol": 0.3, "debt_face": 5e10, "currency": "USD"}),
    ]
    for url, body in cases:
        r = client.post(url, json=body)
        assert r.status_code == 200, (url, r.text[:200])
        p = r.json()["provenance"]
        assert p["inputs"] and all(i["source"] in ("market", "estimated", "typed", "contract", "model", "assumption") for i in p["inputs"]), url
        assert all(c["ok"] for c in p["checks"]), (url, [c["label"] for c in p["checks"] if not c["ok"]])
        for text in [i["detail"] for i in p["inputs"] if i["detail"]] + [m["why"] for m in p["methods"]]:
            assert len(text["t"]) == 2 and all(f"{{{k}}}" in text["t"][0] for k in range(len(text["a"]))), (url, text)
    d = client.post("/api/price/digital", json={**mk, "strike": 100, "expiry": 0.5, "mc_paths": 20_000}).json()
    assert [i["source"] for i in d["provenance"]["inputs"][:3]] == ["market", "estimated", "market"]   # all as stored
    hand = client.post("/api/price/digital", json={**mk, "dividend_yield": 0.01, "strike": 100, "expiry": 0.5, "mc_paths": 20_000}).json()
    assert hand["provenance"]["inputs"][2]["source"] == "typed"
    assert d["provenance"]["steps"][-1]["value"]["v"] == pytest.approx(d["results"][0]["greeks"]["price"])
    typed = client.post("/api/price/digital", json={**mk, "spot": mk["spot"] * 1.1, "strike": 100, "expiry": 0.5, "mc_paths": 20_000}).json()
    assert typed["provenance"]["inputs"][0]["source"] == "typed"
    book = client.get("/api/portfolio").json()
    assert book.get("provenance") is None or book["provenance"]["methods"]


def test_sabr_endpoints(client):
    lab = client.post("/api/sabr/lab", json={"mc_paths": 10_000}).json()
    atm = lab["strikes"].index(min(lab["strikes"], key=lambda k: abs(k - 0.03)))
    assert lab["alpha"] > 0 and lab["normal"][atm] == pytest.approx(0.009, abs=2e-4)   # the ATM normal vol is matched
    assert lab["provenance"]["checks"] and len(lab["effects"]["rho"]) == 3
    assert client.post("/api/sabr/lab", json={"forward": -0.004}).status_code == 422
    assert client.post("/api/sabr/lab", json={"forward": -0.004, "shift": 0.02, "mc_paths": 10_000}).status_code == 200
    assert client.get("/api/sabr/equity/AAPL").status_code in (404, 422)          # the fixture's chain is too thin
    # SABR with beta = 0 and no vol of vol is the normal model: the ATM swaption price is Bachelier's
    bach = client.post("/api/swaptions/price", json={"currency": "USD"}).json()
    sabr = client.post("/api/swaptions/price", json={"currency": "USD", "model": "sabr", "sabr_beta": 0, "sabr_rho": 0, "sabr_nu": 1e-9}).json()
    assert sabr["greeks"]["price"] == pytest.approx(bach["greeks"]["price"], rel=1e-6)
    skew = client.post("/api/swaptions/price", json={"currency": "USD", "model": "sabr", "strike": 0.03}).json()
    assert skew["sabr"]["vol_at_strike"] > skew["sabr"]["atm_black"] and all(c["ok"] for c in skew["provenance"]["checks"])


def test_cms_endpoints(client):
    out = client.post("/api/cms/price", json={"currency": "USD"}).json()
    assert out["adjustment"] > 0 and out["cms_rate"] > out["swap_rate"]
    assert out["caplet"] - out["floorlet"] == pytest.approx(out["parity_rhs"], rel=1e-6)
    assert out["by_model"]["sabr"] > out["by_model"]["normal"]             # same ATM price, fatter right wing
    assert all(c["ok"] for c in out["provenance"]["checks"]) and out["lia"]["adjustment"] > 0
    black = client.post("/api/cms/price", json={"currency": "USD", "model": "black", "vol": 0.25}).json()
    assert len(black["provenance"]["checks"]) == 2 and all(c["ok"] for c in black["provenance"]["checks"])
    spread = client.post("/api/cms/spread", json={"currency": "USD", "mc_paths": 20_000}).json()
    assert spread["price"] > 0 and all(c["ok"] for c in spread["provenance"]["checks"])
    assert spread["by_rho"]["price_bp"][0] > spread["by_rho"]["price_bp"][-1]
    assert client.post("/api/cms/spread", json={"tenor_long": 2, "tenor_short": 10}).status_code == 422


def test_zabr_endpoint(client):
    out = client.post("/api/sabr/zabr", json={}).json()
    checks = {c["formula"]: c["ok"] for c in out["provenance"]["checks"]}
    assert checks["∂²C/∂K² ≥ 0"] and checks["∫p = 1,  ∫K p = F"]            # the PDE is arbitrage-free
    assert out["density"]["min_hagan"] < 0 <= out["density"]["min_pde"] + 1e-10  # Hagan is not, at 10 years
    import numpy as np
    assert np.interp(0.03, out["strikes"], out["pde"]) == pytest.approx(0.009, abs=1e-5)
    assert np.interp(0.03, out["strikes"], out["expansion"]) == pytest.approx(0.009, abs=1e-5)
    assert len(out["gammas"]) == 4 and 0 < out["absorbed"] < 1
    assert client.post("/api/sabr/zabr", json={"forward": -0.005}).status_code == 422


def test_hull_white_endpoint(client):
    out = client.post("/api/hull-white/price", json={"currency": "USD", "final_years": 6}).json()
    assert all(c["ok"] for c in out["provenance"]["checks"])
    assert out["bermudan"] > out["max_european"] > 0 and out["rmse_bp"] < 2
    assert all(abs(s["model_vol"] - 0.009) < 5e-4 for s in out["strip"])          # the calibration reprices the strip
    assert out["by_a"]["bermudan"][-1] - out["by_a"]["max_european"][-1] > out["by_a"]["bermudan"][0] - out["by_a"]["max_european"][0]
    assert client.post("/api/hull-white/price", json={"final_years": 3, "first_exercise_years": 3}).status_code == 422


def test_rfr_endpoints(client):
    fx = client.get("/api/rfr/fixings?index=ESTR").json()
    assert all(c["ok"] for c in fx["provenance"]["checks"]) and fx["averages"]["3M"]["dates"]
    assert max(fx["worst"].values()) < 1e-7                                      # ECB averages to 5 decimals of a percent
    assert client.get("/api/rfr/fixings?index=SOFR").status_code == 409
    spot = client.post("/api/rfr/ois", json={"index": "ESTR", "months": 36}).json()
    assert abs(spot["value"]) < 1e-4 and spot["dv01"] < 0 and len(spot["periods"]) == 3
    assert all(c["ok"] for c in spot["provenance"]["checks"])
    seasoned = client.post("/api/rfr/ois", json={"index": "ESTR", "months": 12, "start": "2026-06-03", "fixed_rate": 0.02}).json()
    assert seasoned["seasoned"] and 0 < seasoned["periods"][0]["known"] < 1
    assert client.post("/api/rfr/ois", json={"months": 12, "start": "2020-01-02"}).status_code == 422
    fut = client.post("/api/rfr/futures", json={"index": "ESTR", "sigma": 0.01}).json()
    assert all(c["ok"] for c in fut["provenance"]["checks"]) and fut["rows"]["quarterly"][-1]["convexity"] > 0
    conv = client.get("/api/rfr/conventions").json()
    assert len(conv["spreads"]) == 39 and {r["index"] for r in conv["rates"]} == {"ESTR"}


def test_callable_bond_endpoint(client):
    out = client.post("/api/hull-white/callable", json={"currency": "USD", "maturity_years": 8, "first_exercise_years": 2}).json()
    assert all(c["ok"] for c in out["provenance"]["checks"])
    assert out["price"] < out["straight"] and out["option"] > 0 and out["effective"]["duration"] < out["effective_straight"]["duration"]
    put = client.post("/api/hull-white/callable", json={"currency": "USD", "maturity_years": 8, "first_exercise_years": 2, "kind": "puttable"}).json()
    assert put["price"] > put["straight"]
    oas = client.post("/api/hull-white/callable", json={"currency": "USD", "maturity_years": 8, "first_exercise_years": 2,
                                                        "market_price": out["price"] - 1}).json()
    assert oas["oas"] > 0 and abs(oas["price"] - (out["price"] - 1)) < 1e-6
    assert client.post("/api/hull-white/callable", json={"maturity_years": 5, "first_exercise_years": 5}).status_code == 422
