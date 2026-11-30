"""Swaptions: Black / Bachelier, settlement, implied vols, and the cap / swaption inconsistency in a LMM."""

from datetime import date

import numpy as np
import pytest
from scipy.stats import norm

from qplat.curves import FlatCurve
from qplat.pricers.swaption import (
    Swaption, annuity, cash_annuity, cash_price_tsr, correlation, expiry_date, forward_ladder, implied_vol, lmm_paths,
    lmm_swap_values, lmm_swaption, price_swaption, rebonato_vol, swap_rate, swaption_greeks, _expect,
)
from qplat.core.calendars import is_business_day

TODAY = date(2026, 11, 30)
CURVE = FlatCurve(0.03)


def make(strike=0.03, expiry=date(2028, 11, 30), tenor=5, ccy="EUR", **kw):
    return Swaption.from_dates(TODAY, expiry, ccy, tenor, strike=strike, **kw)


def test_hull_textbook_swaption():
    # Hull, example 29.3: 6% flat (continuous), 5y option on a 3y semi-annual swap, K = 6.2%, vol 20%: 2.07 per 100
    sw = Swaption(5.0, 5.0, tuple(5.5 + 0.5 * i for i in range(6)), (0.5,) * 6, 0.062, frequency=2, notional=100)
    assert swap_rate(sw, FlatCurve(0.06)) == pytest.approx(0.0609, abs=5e-5)
    assert price_swaption(sw, FlatCurve(0.06), 0.20, "black") == pytest.approx(2.07, abs=0.005)


@pytest.mark.parametrize("model,vol", [("black", 0.3), ("bachelier", 0.009)])
@pytest.mark.parametrize("settlement", ["swap", "cash"])
def test_payer_receiver_parity(model, vol, settlement):
    p, r = (price_swaption(make(0.035, kind=k, settlement=settlement), CURVE, vol, model) for k in ("payer", "receiver"))
    sw = make(0.035)
    S = swap_rate(sw, CURVE)
    A = annuity(sw, CURVE) if settlement == "swap" else float(CURVE.discount(sw.start)) * cash_annuity(S, 5, 1)
    assert p - r == pytest.approx(A * (S - 0.035), rel=1e-10)


def test_schedule_and_exercise_date():
    sw = make()
    assert len(sw.pay) == 5 and sum(sw.accruals) == pytest.approx(5.0, abs=0.01)           # 30/360 in EUR
    assert sum(make(ccy="USD").accruals) == pytest.approx(5 * 365.25 / 360, abs=0.02)       # ACT/360 in USD
    assert is_business_day(expiry_date(date(2026, 5, 31), 12, "EUR"), "TARGET")
    with pytest.raises(ValueError):
        Swaption(2.0, 1.0, (3.0,), (1.0,), 0.03)


def test_cash_annuity():
    assert cash_annuity(0.03, 5, 1) == pytest.approx((1 - 1.03 ** -5) / 0.03)
    assert cash_annuity(0.0, 10, 2) == pytest.approx(5.0)


def test_quadrature_reproduces_the_closed_form():
    for model, vol in (("black", 0.4), ("bachelier", 0.01)):
        got = _expect(lambda s: np.maximum(s - 0.035, 0), 0.03, 0.035, 5.0, vol, model)
        sw = Swaption(5.0, 5.0, (6.0,), (1.0,), 0.035)
        flat = price_swaption(Swaption(5.0, 5.0, (6.0,), (1.0,), 0.035), CURVE, vol, model)
        S = swap_rate(sw, CURVE)
        got_s = _expect(lambda s: np.maximum(s - 0.035, 0), S, 0.035, 5.0, vol, model)
        assert got > 0 and got_s * annuity(sw, CURVE) == pytest.approx(flat, rel=1e-9)


def test_cash_settlement_market_formula_against_consistent_value():
    kw = dict(strike=0.04, expiry=date(2036, 11, 28), tenor=20, settlement="cash")
    sw = make(**kw)
    market, tsr = price_swaption(sw, CURVE, 0.009), cash_price_tsr(sw, CURVE, 0.009)
    assert market != pytest.approx(tsr, rel=1e-3)                  # long-dated: the market formula is not arbitrage-free
    short = make(0.03, expiry=date(2026, 12, 30), tenor=2, settlement="cash")
    assert price_swaption(short, CURVE, 0.009) == pytest.approx(cash_price_tsr(short, CURVE, 0.009), rel=5e-3)
    # independent Monte Carlo of the consistent value
    S, A, P0 = swap_rate(sw, CURVE), annuity(sw, CURVE), float(CURVE.discount(sw.start))
    z = norm.ppf((np.arange(400_000) + 0.5) / 400_000)
    s = S + 0.009 * np.sqrt(sw.expiry) * z
    b = 1 / sum(sw.accruals)
    a = (P0 / A - b) / S
    mc = A * np.mean((a * s + b) * cash_annuity(s, 20, 1) * np.maximum(s - 0.04, 0))
    assert tsr == pytest.approx(mc, rel=1e-4)


def test_implied_vols_and_the_black_to_normal_rule():
    sw = make()
    S = swap_rate(sw, CURVE)
    for model, vol in (("black", 0.27), ("bachelier", 0.0085)):
        assert implied_vol(sw, CURVE, price_swaption(sw, CURVE, vol, model), model) == pytest.approx(vol, rel=1e-8)
    atm, far = make(S), make(0.06)
    n_atm = implied_vol(atm, CURVE, price_swaption(atm, CURVE, 0.25, "black"), "bachelier")
    n_far = implied_vol(far, CURVE, price_swaption(far, CURVE, 0.25, "black"), "bachelier")
    assert n_atm == pytest.approx(0.25 * S, rel=0.01)               # rule sigma_N = sigma_B x F: fine at the money...
    assert abs(n_far / (0.25 * S) - 1) > 0.2                        # ... wrong away from it
    with pytest.raises(ValueError):
        implied_vol(make(0.01), CURVE, 1e-6, "bachelier")


def test_greeks():
    for model, vol in (("black", 0.3), ("bachelier", 0.009)):
        pay, rec = (swaption_greeks(make(0.032, kind=k), CURVE, vol, model) for k in ("payer", "receiver"))
        assert pay.dv01 > 0 > rec.dv01 and pay.gamma_1bp > 0 and pay.vega == pytest.approx(rec.vega, rel=1e-9) and pay.theta < 0
        assert pay.hedge_ratio - rec.hedge_ratio == pytest.approx(1.0)
    sw = make(0.03)
    at_expiry = Swaption(0.0, 0.01, (1.01, 2.01), (1.0, 1.0), 0.02)
    assert price_swaption(at_expiry, CURVE, 0.01) == pytest.approx(annuity(at_expiry, CURVE) * (swap_rate(at_expiry, CURVE) - 0.02))
    assert sw.later(0.1).expiry == pytest.approx(sw.expiry - 0.1)


def test_swap_rate_is_the_weighted_average_of_forwards():
    sw = make()
    lad = forward_ladder(sw, CURVE)
    assert lad.weights.sum() == pytest.approx(1) and np.dot(lad.weights, lad.forwards) == pytest.approx(swap_rate(sw, CURVE))


def test_lmm_reprices_forwards_and_caplets():
    sw = make()
    lad, vols = forward_ladder(sw, CURVE), np.full(5, 0.25)
    paths = lmm_paths(lad, vols, correlation(5, 0.1), sw.expiry, 100_000, seed=3)
    df = np.cumprod(1 / (1 + lad.taus * paths), axis=1)
    P = lad.p_start * np.cumprod(1 / (1 + lad.taus * lad.forwards))
    for i in range(5):
        assert lad.p_start * df[:, i].mean() == pytest.approx(P[i], rel=2e-4)                 # bonds are repriced
        d1 = 0.5 * 0.25 * np.sqrt(sw.expiry)
        black = P[i] * lad.forwards[i] * (2 * norm.cdf(d1) - 1)
        mc = lad.p_start * np.mean(df[:, i] * np.maximum(paths[:, i] - lad.forwards[i], 0))
        assert mc == pytest.approx(black, rel=0.015)                                          # so are options on each forward


def test_lmm_swaption_against_rebonato():
    sw = make()
    S, lad, vols = swap_rate(sw, CURVE), forward_ladder(sw, CURVE), np.full(5, 0.25)
    for beta in (0.0, 0.2):
        rho = correlation(5, beta)
        price, se = lmm_swaption(lad, lmm_paths(lad, vols, rho, sw.expiry, 100_000, seed=4), S)
        vol = implied_vol(make(S), CURVE, price, "black")
        assert vol == pytest.approx(rebonato_vol(lad, vols, rho), abs=0.003) and se < 0.01 * price
    # decorrelated forwards diversify: the swaption is cheaper than the caps suggest
    assert rebonato_vol(lad, vols, correlation(5, 0.2)) < rebonato_vol(lad, vols, correlation(5, 0.0)) == pytest.approx(0.25)


def test_lmm_swap_rate_is_a_martingale_under_the_annuity():
    sw = make(tenor=8)
    lad = forward_ladder(sw, CURVE)
    S, A = lmm_swap_values(lad, lmm_paths(lad, np.full(8, 0.3), correlation(8, 0.1), sw.expiry, 100_000))
    assert np.sum(S * A) / np.sum(A) == pytest.approx(swap_rate(sw, CURVE), rel=1e-3)
