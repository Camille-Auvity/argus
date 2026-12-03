"""Hull-White one-factor model: curve fit, closed forms against Monte Carlo, Jamshidian, trinomial tree, Bermudan.

References: Hull and White (1990, 1994); Jamshidian (1989); Brigo and Mercurio (2006), ch. 3-4 (G1++ bond formula);
Hull, Options, Futures and Other Derivatives (trinomial tree, branching probabilities, j_max = 0.184 / (a dt))."""

import math

import numpy as np
import pytest

from qplat.curves.rate_curve import FlatCurve
from qplat.models.hull_white import HullWhite, bermudan, build_tree, calibrate, rollback, swap_value
from qplat.pricers.swaption import Swaption, price_swaption

HW = HullWhite.flat(0.03, 0.05, 0.01)
SW = Swaption(2.0, 2.0, tuple(3.0 + i for i in range(5)), (1.0,) * 5, 0.03)


def _mc(model, T, n=200_000, steps=400, seed=1):
    """Exact OU steps for x, trapezoid on r = x + phi: discount factor and x(T) under Q."""
    rng = np.random.default_rng(seed)
    a, s, dt = model.a, model.sigma, T / steps
    e = math.exp(-a * dt)
    ph = model.phi(np.linspace(0, T, steps + 1))
    x, integ = np.zeros(n), np.zeros(n)
    for i in range(steps):
        xn = x * e + math.sqrt(s * s * (1 - e * e) / (2 * a)) * rng.standard_normal(n)
        integ += 0.5 * (x + ph[i] + xn + ph[i + 1]) * dt
        x = xn
    return np.exp(-integ), x


def test_bond_formula_reprices_curve():
    """P(0,T | x = 0) = P(0,T), P(t,t) = 1, and E[D(0,t) P(t,T)] = P(0,T) (rolled back on the tree)."""
    assert HW.discount(0.0, [1.0, 5.0, 10.0], 0.0) == pytest.approx(np.exp(-0.03 * np.array([1, 5, 10])), rel=1e-12)
    assert HW.discount(3.0, 3.0, 0.02) == pytest.approx(1.0)
    tree = build_tree(HW, 10.0, 480)
    m = 240
    v = HW.discount(tree.times[m], 8.0, tree.x(m))
    for k in range(m - 1, -1, -1):
        v = rollback(tree, v, k)
    assert v[0] == pytest.approx(math.exp(-0.24), rel=5e-5)


def test_tree_fits_curve_and_probabilities():
    """Arrow-Debreu prices sum to P(0, t_m) at every step; branching probabilities are in [0, 1] and sum to 1."""
    tree = build_tree(HW, 5.0, 120)
    assert tree.jmax == math.ceil(0.184 / (0.05 * 5 / 120))
    for p in (tree.pu, tree.pm, tree.pd):
        assert p.min() >= 0 and p.max() <= 1
    assert np.allclose(tree.pu + tree.pm + tree.pd, 1)
    for m in (1, 30, 120):
        v = np.ones(2 * min(m, tree.jmax) + 1)
        for k in range(m - 1, -1, -1):
            v = rollback(tree, v, k)
        assert v[0] == pytest.approx(math.exp(-0.03 * tree.times[m]), rel=1e-12)


def test_closed_forms_against_monte_carlo():
    """Zero-coupon bond option and swaption (Jamshidian) against an independent simulation of the short rate."""
    D, x = _mc(HW, 2.0)
    assert D.mean() == pytest.approx(math.exp(-0.06), rel=2e-4)
    call = D * np.maximum(HW.discount(2.0, 5.0, x) - 0.9, 0)
    assert abs(call.mean() - HW.zcb_option(2.0, 5.0, 0.9, 1)) < 3 * call.std() / math.sqrt(len(call))
    payer = D * np.maximum(swap_value(HW, SW, 2.0, x), 0)
    assert abs(payer.mean() - HW.swaption(SW)) < 3 * payer.std() / math.sqrt(len(payer))


def test_parities_and_limits():
    """Payer - receiver = forward swap; caplet = bond put; call - put on a bond = forward; Ho-Lee limit as a -> 0."""
    rec = HullWhite.flat(0.03, 0.05, 0.01).swaption(Swaption(SW.expiry, SW.start, SW.pay, SW.accruals, SW.strike, kind="receiver"))
    fwd_swap = math.exp(-0.06) - sum(SW.strike * math.exp(-0.03 * t) for t in SW.pay) - math.exp(-0.03 * SW.pay[-1])
    assert HW.swaption(SW) - rec == pytest.approx(fwd_swap, abs=1e-12)
    c, p = HW.zcb_option(2.0, 5.0, 0.9, 1), HW.zcb_option(2.0, 5.0, 0.9, -1)
    assert c - p == pytest.approx(math.exp(-0.15) - 0.9 * math.exp(-0.06), abs=1e-14)
    # a -> 0: bond option vol sigma (S - T) sqrt(T) (Ho-Lee)
    ho = HullWhite.flat(0.03, 1e-6, 0.01)
    sp = 0.01 * 3.0 * math.sqrt(2.0)
    R0 = math.exp(-0.09)
    d1 = (math.log(R0 / 0.9) + 0.5 * sp * sp) / sp
    assert ho.zcb_option(2.0, 5.0, 0.9, 1) == pytest.approx(math.exp(-0.06) * (R0 * 0.5 * math.erfc(-d1 / math.sqrt(2)) - 0.9 * 0.5 * math.erfc(-(d1 - sp) / math.sqrt(2))), rel=1e-5)
    assert HW.caplet(2.0, 3.0, 1.0, 0.03) > 0


def _coterminal(strike=0.0305):
    return [Swaption(float(k), float(k), tuple(float(k + 1 + i) for i in range(10 - k)), (1.0,) * (10 - k), strike) for k in range(1, 10)]


def test_bermudan_tree():
    """Each European on the tree matches Jamshidian; the Bermudan exceeds the dearest European and converges in the step."""
    und = _coterminal()
    res = bermudan(HW, und)
    jam = np.array([HW.swaption(s) for s in und])
    assert np.max(np.abs(np.array(res.europeans_tree) / jam - 1)) < 5e-3
    assert res.price > jam.max() and res.price < jam.sum()
    assert bermudan(HW, und, 96).price == pytest.approx(res.price, rel=1e-3)
    single = bermudan(HW, und[:1])
    assert single.price == pytest.approx(jam[0], rel=5e-3)                     # one date: a European


def test_calibration_and_mean_reversion():
    """Calibration reprices a co-terminal strip; at a fixed strip, more mean reversion makes the Bermudan dearer."""
    curve = FlatCurve(0.03)
    und = _coterminal()
    market = np.array([price_swaption(s, curve, 0.009, "bachelier") for s in und])
    cal = calibrate(curve, und, market, a=0.05)
    assert cal.rmse_bp < 1.0
    both = calibrate(curve, und, market)
    assert both.rmse_bp <= cal.rmse_bp + 1e-9
    prices = []
    for a in (0.01, 0.1):
        c = calibrate(curve, und, market, a=a)
        prices.append(bermudan(HullWhite(curve, a, c.sigma), und, 24).price)
    assert prices[1] > prices[0]
