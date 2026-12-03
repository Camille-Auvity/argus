"""Convexity adjustments: Libor in arrears, CMS by replication (TSR), CMS spread options.

References: Advanced Derivatives, lecture 7 (LIA under Black, CMS replication, Bachelier on the spread);
Hagan (2003) "Convexity conundrums" (linear TSR model, replication of CMS caplets)."""

import math

import numpy as np
import pytest

from qplat.curves.rate_curve import FlatCurve
from qplat.pricers.cms import (
    Smile, cms_option, cms_rate, lia_black, lia_replication, second_moment, spread_option, tsr_coefficients,
)
from qplat.pricers.swaption import Swaption

CURVE = FlatCurve(0.03)
SW = Swaption(5.0, 5.0, tuple(6.0 + i for i in range(10)), (1.0,) * 10, 0.03)   # 5y x 10y, annual
PAY = 6.0


def test_second_moment_closed_forms():
    """Replication of E[S^2]: F^2 + sigma^2 T under Bachelier, F^2 exp(sigma^2 T) under Black."""
    F, T = 0.03, 5.0
    assert second_moment(F, T, Smile("normal", 0.009))[0] == pytest.approx(F * F + 0.009**2 * T, rel=1e-6)
    assert second_moment(F, T, Smile("black", 0.25))[0] == pytest.approx(F * F * math.exp(0.25**2 * T), rel=1e-5)


def test_lia_replication_matches_black_formula():
    """Lecture 7: V = P(0,T) tau F (1 + tau F e^{sigma^2 T}) / (1 + tau F), and the adjustment is positive."""
    F, tau, T, s = 0.03, 0.5, 5.0, 0.2
    p_end = float(CURVE.discount(T + tau))
    p_start = p_end * (1 + tau * F)
    closed = lia_black(F, tau, T, s, p_start)
    assert lia_replication(F, tau, T, Smile("black", s), p_end) == pytest.approx(closed, rel=1e-7)
    assert closed > p_start * tau * F                      # paid early: worth more than the forward
    assert lia_black(F, tau, T, 1e-8, p_start) == pytest.approx(p_start * tau * F, rel=1e-12)


def test_tsr_coefficients():
    """b = 1/sum(delta) and a S0 + b = P(0,T_p)/A(0): the linear model reprices today's ratio."""
    a, b, A, S, p = tsr_coefficients(SW, CURVE, PAY)
    assert b == pytest.approx(0.1)
    assert a * S + b == pytest.approx(p / A, rel=1e-12)
    assert a > 0                                            # paid before most of the annuity: positive adjustment


def test_cms_normal_closed_form():
    """Under Bachelier, the TSR adjustment is A a sigma^2 T / P(0,T_p) exactly."""
    a, b, A, S, p = tsr_coefficients(SW, CURVE, PAY)
    r = cms_rate(SW, CURVE, PAY, Smile("normal", 0.009))
    assert r.adjustment == pytest.approx(A * a * 0.009**2 * 5.0 / p, rel=1e-6)
    assert cms_rate(SW, CURVE, PAY, Smile("normal", 1e-6)).adjustment == pytest.approx(0.0, abs=1e-10)


@pytest.mark.parametrize("smile", [Smile("normal", 0.009), Smile("black", 0.25), Smile("sabr", 0.009, 0.5, -0.3, 0.4)])
def test_cms_cap_floor_parity(smile):
    """Caplet - floorlet = P(0,T_p) (E[S] - K), whatever the smile."""
    r = cms_rate(SW, CURVE, PAY, smile)
    for K in (0.02, 0.03, 0.045):
        cap, floor = cms_option(SW, CURVE, PAY, K, smile, 1), cms_option(SW, CURVE, PAY, K, smile, -1)
        assert cap - floor == pytest.approx(r.p_pay * (r.cms - K), abs=1e-9)
        assert cap > 0 and floor > 0


def test_cms_caplet_low_vol_limit():
    """As the vol vanishes, the caplet tends to its intrinsic value on the forward."""
    r = cms_rate(SW, CURVE, PAY, Smile("normal", 1e-6))
    assert cms_option(SW, CURVE, PAY, 0.025, Smile("normal", 1e-6), 1) == pytest.approx(r.p_pay * (r.forward - 0.025), rel=1e-6)


def test_sabr_limits_and_fat_tails():
    """SABR with beta = 0 and nu -> 0 is a normal model; with vol of vol the right wing fattens and the adjustment grows."""
    normal = cms_rate(SW, CURVE, PAY, Smile("normal", 0.009)).adjustment
    near_normal = cms_rate(SW, CURVE, PAY, Smile("sabr", 0.009, 0.0, 0.0, 1e-6)).adjustment
    assert near_normal == pytest.approx(normal, rel=0.03)
    adj = [cms_rate(SW, CURVE, PAY, Smile("sabr", 0.009, 0.5, 0.0, nu)).adjustment for nu in (0.1, 0.3, 0.6)]
    assert adj[0] < adj[1] < adj[2]


def test_spread_option():
    """Bachelier on S1 - S2: put-call parity, rho = 1 with equal vols is intrinsic, matches Monte Carlo, decreases in rho."""
    f1, f2, s1, s2, T, p = 0.035, 0.028, 0.009, 0.008, 2.0, 0.94
    call, sig = spread_option(f1, f2, s1, s2, 0.7, 0.005, T, p, 1)
    put, _ = spread_option(f1, f2, s1, s2, 0.7, 0.005, T, p, -1)
    assert call - put == pytest.approx(p * (f1 - f2 - 0.005), abs=1e-14)
    assert sig == pytest.approx(math.sqrt(s1**2 - 2 * 0.7 * s1 * s2 + s2**2))
    assert spread_option(f1, f2, 0.009, 0.009, 1.0, 0.005, T, p, 1)[0] == pytest.approx(p * 0.002, abs=1e-14)
    rng = np.random.default_rng(3)
    z1, z2 = rng.standard_normal((2, 400_000))
    x1 = f1 + s1 * math.sqrt(T) * z1
    x2 = f2 + s2 * math.sqrt(T) * (0.7 * z1 + math.sqrt(1 - 0.49) * z2)
    pay = p * np.maximum(x1 - x2 - 0.005, 0)
    assert abs(pay.mean() - call) < 3 * pay.std() / math.sqrt(len(pay))
    prices = [spread_option(f1, f2, s1, s2, r, 0.005, T, p, 1)[0] for r in (-0.5, 0.0, 0.5, 0.9)]
    assert all(x > y for x, y in zip(prices, prices[1:]))
