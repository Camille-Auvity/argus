"""Course page: Black-Scholes step by step, implied volatility by bisection, the 'naive' expected value, and the
endpoints that follow one real contract.

References: Hull, Options, Futures and Other Derivatives, example 15.6 (S = 42, K = 40, r = 10 %, sigma = 20 %,
T = 0.5: d1 = 0.7693, d2 = 0.6278, call 4.76, put 0.81); EDHEC Continuous-Time Finance, lecture 2 (one-period tree)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api import services
from api.main import app
from qplat.data.db import Database, utc_now
from qplat.instruments import FixedRateBond
from qplat.pricers.rates import DiscountingBondPricer, yield_shift_profile
from qplat.pricers.black_scholes import bs_breakdown, bs_price, implied_vol_bisection, implied_volatility
from qplat.theory.replication import build_tree, expected_value_under


# ----------------------------------------------------------------------------- engine

def test_breakdown_reproduces_hull_example_15_6():
    c = bs_breakdown(42, 40, 0.5, 0.10, 0.0, 0.20, "call")
    assert c.d1 == pytest.approx(0.7693, abs=1e-4) and c.d2 == pytest.approx(0.6278, abs=1e-4)
    assert c.n_d1 == pytest.approx(0.7791, abs=1e-4) and c.n_d2 == pytest.approx(0.7349, abs=1e-4)
    assert c.price == pytest.approx(4.76, abs=5e-3)
    p = bs_breakdown(42, 40, 0.5, 0.10, 0.0, 0.20, "put")
    assert p.price == pytest.approx(0.81, abs=5e-3)
    # the pieces add up: d1 = (ln S/K + drift) / sigma sqrt T, price = share leg - cash leg, put-call parity
    assert c.d1 == pytest.approx((c.log_moneyness + c.drift_term) / c.vol_sqrt_t)
    assert c.price == pytest.approx(c.share_leg - c.cash_leg)
    assert c.price - p.price == pytest.approx(42 - 40 * np.exp(-0.05), rel=1e-12)


def test_breakdown_matches_the_pricer_with_dividends():
    b = bs_breakdown(738.5, 739, 0.233, 0.043, 0.0077, 0.15, "call")
    assert b.price == pytest.approx(float(bs_price(738.5, 739, 0.233, 0.043, 0.0077, 0.15, 1)), rel=1e-12)
    assert b.forward == pytest.approx(738.5 * np.exp((0.043 - 0.0077) * 0.233))
    assert 0 < b.delta < 1 and b.n_d2 < b.n_d1                     # N(d2) < N(d1) since d2 = d1 - sigma sqrt T
    with pytest.raises(ValueError):
        bs_breakdown(100, 100, 0.0, 0.03, 0.0, 0.2)


def test_bisection_finds_brents_root_and_halves_the_bracket():
    steps = implied_vol_bisection(4.7594, 42, 40, 0.5, 0.10)
    assert steps[-1].mid == pytest.approx(implied_volatility(4.7594, 42, 40, 0.5, 0.10), abs=1e-4)
    assert steps[-1].mid == pytest.approx(0.20, abs=1e-4)
    widths = [s.hi - s.lo for s in steps]
    assert all(b == pytest.approx(a / 2) for a, b in zip(widths, widths[1:]))
    assert len(steps) == 14                                          # 0.99 / 2^14 < 1e-4
    with pytest.raises(ValueError):
        implied_vol_bisection(30.0, 42, 40, 0.5, 0.10)              # above the price at 100 % vol


def test_expected_value_is_the_price_only_under_pi():
    """The course's one-period call (S = 100, u = 1.2, d = 0.8, R = 1.05, K = 100): Delta = 0.5, B = -38.095,
    price 11.905; the discounted expected payoff equals it only for p = pi = 0.625."""
    t = build_tree(100, 1.2, 0.8, 1.05, 100, "call", 1)
    root = t.node(0, 0)
    assert root.delta == pytest.approx(0.5) and root.bond == pytest.approx(-38.095, abs=1e-3)
    assert t.price == pytest.approx(11.905, abs=1e-3) and t.pi == pytest.approx(0.625)
    assert expected_value_under(t, t.pi) == pytest.approx(t.price, rel=1e-12)
    assert expected_value_under(t, 0.5) == pytest.approx(20 * 0.5 / 1.05)
    values = [expected_value_under(t, p) for p in np.linspace(0, 1, 11)]
    assert all(b > a for a, b in zip(values, values[1:]))           # a call is worth more to someone who expects a rise
    two = build_tree(100, 1.2, 0.8, 1.05, 110, "put", 2)
    assert expected_value_under(two, two.pi) == pytest.approx(two.direct_value(), rel=1e-12)
    with pytest.raises(ValueError):
        expected_value_under(t, 1.5)


# ----------------------------------------------------------------------------- endpoints

@pytest.fixture(scope="module")
def client(tmp_path_factory):
    db = Database(tmp_path_factory.mktemp("learn") / "learn.db")
    dates = pd.bdate_range("2025-06-02", periods=300)
    closes = 100 * np.exp(np.cumsum(np.random.default_rng(1).normal(0, 0.012, len(dates))))
    spot = float(closes[-1])
    db.upsert_spots([{"ticker": "LRN", "date": d.strftime("%Y-%m-%d"), "close": float(c)} for d, c in zip(dates, closes)])
    db.upsert_ticker(ticker="LRN", name="Lesson Corp", sector="Technology", dividend_yield=0.01, currency="USD")
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": t, "rate": r, "source": "FRED"}
                     for t, r in [(0.25, 0.042), (0.5, 0.043), (1, 0.044), (2, 0.047), (10, 0.052), (30, 0.056)]])
    now = datetime.now(timezone.utc)
    rows = []
    for days in (10, 95, 200):                                       # the lesson takes the expiry nearest 91 days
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


def test_contract_is_the_atm_call_about_three_months_out(client):
    c = client.get("/api/learn/contract?ticker=LRN").json()
    assert 80 <= c["days"] <= 100
    assert abs(c["strike"] - c["spot"]) <= 0.05 * c["spot"]
    assert c["call"]["bid"] < c["call"]["mid"] < c["call"]["ask"] and c["put"] is not None
    assert c["vol_realized"] > 0 and c["q"] == pytest.approx(0.01)
    assert client.get("/api/learn/contract?ticker=NONE").status_code == 404


def test_lesson_endpoints(client):
    p = client.get("/api/learn/payoff?ticker=LRN").json()
    c = p["contract"]
    assert p["call_breakeven"] == pytest.approx(c["strike"] + c["call"]["mid"])
    assert min(p["call_profit"]) == pytest.approx(-c["call"]["mid"])          # the most a buyer loses is the premium
    assert p["put_breakeven"] == pytest.approx(c["strike"] - c["put"]["mid"])

    o = client.get("/api/learn/one-period?K=100&option_type=call&p=0.5").json()
    assert o["price"] == pytest.approx(11.905, abs=1e-3) and o["naive"] == pytest.approx(20 * 0.5 / 1.05)
    assert o["check_up"] == pytest.approx(o["Vu"]) and o["check_down"] == pytest.approx(o["Vd"])
    assert client.get("/api/learn/one-period?u=1.01&R=1.05").status_code == 422

    b = client.get("/api/learn/black-scholes?ticker=LRN").json()
    assert b["vol"] == pytest.approx(c["vol_realized"])
    assert abs(b["tree"][-1]["price"] - b["breakdown"]["price"]) < 0.02          # CRR -> Black-Scholes
    assert client.get("/api/learn/black-scholes?ticker=LRN&vol=0.3").json()["vol"] == 0.3

    i = client.get("/api/learn/implied?ticker=LRN").json()
    k = i["contract"]
    assert float(bs_price(k["spot"], k["strike"], k["T"], k["r"], k["q"], i["implied"], 1)) == pytest.approx(i["market_price"], rel=1e-8)
    assert i["steps"][-1]["mid"] == pytest.approx(i["implied"], abs=1e-4)
    assert i["implied"] == pytest.approx(0.22, abs=0.01)                          # the chain was built at 22 %
    assert len(i["smile"]) > 0 and all(r["strike"] > 0 for r in i["smile"])


# ----------------------------------------------------------------------------- lesson 5: Greeks and the delta hedge

def test_one_day_hedged_pnl_is_gamma_against_theta():
    """Hull ch. 19: the delta-hedged seller earns 1/2 Gamma S^2 (sigma^2 dt - m^2) over a step: theta when the move
    is small, a loss beyond sigma sqrt(dt). Full revaluations agree with that identity to second order."""
    from qplat.theory.hedging import one_step_hedged_pnl
    S, K, T, r, q, vol = 100.0, 100.0, 0.25, 0.04, 0.01, 0.2
    moves = np.array([-0.02, -0.01, 0.0, 0.01, 0.02])
    out = one_step_hedged_pnl(S, K, T, r, q, vol, moves)
    assert out["breakeven_move"] == pytest.approx(0.2 * np.sqrt(1 / 365))
    np.testing.assert_allclose(out["hedged"], out["approx"], atol=2e-3)
    assert out["hedged"][2] == pytest.approx(0.5 * vol**2 * S**2 * out["gamma"] / 365, rel=1e-2)
    assert out["hedged"][2] > 0 and out["hedged"][0] < 0 and out["hedged"][-1] < 0
    # the hedge removes the first-order exposure: the naked seller loses ~ Delta x move, the hedged one far less
    assert out["naked"][-1] < -0.9 * out["delta"] * 2 and abs(out["hedged"][-1]) < 0.1 * abs(out["naked"][-1])


def test_greeks_endpoint(client):
    g = client.get("/api/learn/greeks?ticker=LRN").json()
    for chk in g["checks"]:                                                     # each Greek predicts the repricing
        assert chk["actual"] == pytest.approx(chk["predicted"], rel=0.05, abs=2e-3), chk["greek"]
    assert 0 < g["greeks"]["delta"] < 1 and g["greeks"]["gamma"] > 0 and g["greeks"]["theta"] < 0
    near = [p for p in g["profiles"] if p["days"] == 7][0]["gamma"]
    far = g["profiles"][0]["gamma"]
    assert max(near) > max(far)                                                 # gamma peaks as expiry nears
    h = g["hedge"]
    mid = len(h["moves"]) // 2
    assert h["hedged"][mid] > 0 and h["hedged"][0] < 0 and h["hedged"][-1] < 0


def test_hedged_pnl_without_move_is_theta_minus_the_carry_of_the_hedge(client):
    """Revue 2026-12-04, lesson 5: with no move the hedged seller makes 1/2 Gamma S^2 sigma^2 dt, which is not the theta
    alone. By the Black-Scholes PDE it is -theta dt + (r V - (r - q) Delta S) dt: the theta minus the cost of financing the
    Delta shares (net of dividend and of the invested premium). The page now shows that split; check it adds up."""
    g = client.get("/api/learn/greeks?ticker=LRN").json()
    h = g["hedge"]
    mid = len(h["moves"]) // 2
    assert h["moves"][mid] == pytest.approx(0.0, abs=1e-12)
    assert h["theta_income"] == pytest.approx(-g["greeks"]["theta"], rel=1e-12)
    assert h["carry"] < 0                                     # a call hedge borrows: Delta S > V
    assert h["hedged"][mid] == pytest.approx(h["theta_income"] + h["carry"], rel=0.02)


def test_bisection_leaves_a_bracket_under_one_hundredth_of_a_point(client):
    """Revue 2026-12-04, lesson 4: the last row shows the bracket before its last halving (over 0.01 point); the text
    quotes the interval left after it, half the last row, which must be under 0.01 point (1e-4)."""
    steps = client.get("/api/learn/implied?ticker=LRN").json()["steps"]
    last = steps[-1]["hi"] - steps[-1]["lo"]
    assert last >= 1e-4 > last / 2


# ----------------------------------------------------------------------------- lesson 6: rates

def test_yield_shift_profile_is_the_taylor_expansion_of_the_price():
    """Hull ch. 4: dP/P = -D_mod dy + C dy^2/2. For a zero-coupon bond D_mac = T, so D_mod = T / (1 + y/f); a par bond
    is worth 100 at a yield equal to its coupon; the approximation errors shrink as dy^2 (duration) and dy^3 (convexity)."""
    par = yield_shift_profile(FixedRateBond(maturity=10.0, coupon_rate=0.05), 0.05, [-0.01, 0.0, 0.01])
    assert par.price == pytest.approx(100.0, abs=1e-10) and par.full[1] == pytest.approx(100.0, abs=1e-10)
    zc = FixedRateBond(maturity=5.0, coupon_rate=0.0)
    z = yield_shift_profile(zc, 0.04, [0.0])
    assert z.modified_duration == pytest.approx(5.0 / 1.02, rel=1e-12)
    errs = []
    for dy in (0.02, 0.01, 0.005):
        p = yield_shift_profile(FixedRateBond(maturity=30.0, coupon_rate=0.05), 0.05, [dy])
        errs.append((abs(p.full[0] - p.duration_approx[0]), abs(p.full[0] - p.convexity_approx[0])))
    assert errs[0][0] / errs[1][0] == pytest.approx(4, rel=0.15) and errs[0][1] / errs[1][1] == pytest.approx(8, rel=0.25)
    assert all(p_full >= d for p_full, d in zip(par.full, par.duration_approx))           # convexity: always above the tangent


def test_rates_lesson_endpoint(client):
    r = client.get("/api/learn/rates?maturity=10").json()
    b = r["bootstrap"]
    assert b["df1"] == pytest.approx(b["df1_curve"], rel=1e-12)                 # the 1-year rung solved by hand
    assert b["df6"] == pytest.approx(1 / (1 + 0.043 * 0.5))
    assert r["bond"]["price"] == pytest.approx(100.0, abs=1e-8)                 # a pillar par bond reprices at par
    assert r["bond"]["coupon"] == pytest.approx(0.052) and r["bond"]["ytm"] == pytest.approx(0.052)
    assert sum(c["pv"] for c in r["bond"]["cashflows"]) == pytest.approx(r["bond"]["price"])
    durations = [c["modified_duration"] for c in r["compare"]]
    assert durations == sorted(durations) and all(c["change_100bp"] < 0 for c in r["compare"])
    assert client.get("/api/learn/rates?maturity=7").status_code == 422


def test_profile_duration_matches_bond_analytics():
    """The lesson's duration is the one of the bond pricer: discount at a flat curve, read the yield back, compare."""
    from qplat.curves import FlatCurve
    bond = FixedRateBond(maturity=10.0, coupon_rate=0.05)
    a = DiscountingBondPricer(FlatCurve(0.05)).analytics(bond)
    p = yield_shift_profile(bond, a.ytm, [0.0])
    assert p.price == pytest.approx(a.dirty_price, rel=1e-10)
    assert p.modified_duration == pytest.approx(a.modified_duration, rel=1e-12) and p.convexity == pytest.approx(a.convexity, rel=1e-12)
