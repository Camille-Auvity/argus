"""ZABR: short-expiry expansion by characteristics and arbitrage-free prices from one implicit step.

References: Andreasen and Huge (2011), "ZABR - Expansions for the Masses" and "Volatility Interpolation";
Advanced Derivatives, lecture 7, appendix A (d[x] = dt and the closed form for gamma = 1); Hagan et al. (2002)."""

import math

import numpy as np
import pytest

from qplat.models.sabr import SabrParams, alpha_from_atm, density, implied_black_vol
from qplat.models.zabr import ZabrParams, absorbed, alpha_for_atm, bachelier, expansion, pde, sabr_order0

F, T = 0.03, 10.0


@pytest.mark.parametrize("beta", [0.0, 0.5, 1.0])
@pytest.mark.parametrize("rho", [-0.6, 0.0, 0.5])
def test_gamma_one_is_sabr_closed_form(beta, rho):
    """With gamma = 1 the characteristics give the order-0 SABR formula of the lecture (eq. 61)."""
    p = ZabrParams(0.009 / F**beta, beta, rho, 0.6, 1.0)
    k = np.linspace(-0.03 if beta == 0 else 0.004, 0.10, 30)
    assert np.max(np.abs(expansion(F, k, p)[0] - sabr_order0(F, k, p))) < 5e-6        # 0.05 bp


def test_no_vol_of_vol_is_local_vol():
    """nu = 0: sigma_N(K) = (F - K) / int_K^F du / (alpha u^beta); beta = 0 is Bachelier with vol alpha."""
    k = np.array([0.01, 0.02, 0.04, 0.06])
    assert expansion(F, k, ZabrParams(0.009, 0.0, -0.3, 0.0, 0.7))[0] == pytest.approx(0.009, rel=1e-12)
    p = ZabrParams(0.2, 1.0, 0.0, 0.0)
    assert expansion(F, k, p)[0] == pytest.approx(0.2 * (F - k) / np.log(F / k), rel=1e-12)


def test_atm_and_local_vol():
    """ATM: sigma_N = alpha F^beta; the effective local vol sigma(K) z_s satisfies x(K) = int_K^F du / sigma_loc."""
    p = ZabrParams(0.009 / F**0.5, 0.5, -0.3, 0.5, 0.6)
    assert expansion(F, np.array([F]), p)[0][0] == pytest.approx(0.009, rel=1e-12)
    k = np.linspace(0.012, F, 2001)
    vol, zs = expansion(F, k, p)
    loc = np.sqrt(k) * zs
    x = (F - k[0]) / vol[0]
    integral = float(np.sum(0.5 * (1 / loc[1:] + 1 / loc[:-1]) * np.diff(k)))
    assert integral == pytest.approx(x, rel=5e-4)


def test_gamma_shapes_the_wings():
    """At the same ATM vol and nu, a larger gamma gives fatter wings (vol of vol growing with the vol level)."""
    k = np.array([0.008, 0.08])
    wings = [expansion(F, k, ZabrParams(0.009 / F**0.5, 0.5, -0.3, 0.4, g))[0] for g in (0.0, 0.5, 1.0, 1.3)]
    for lo, hi in zip(wings, wings[1:]):
        assert np.all(hi > lo)


@pytest.mark.parametrize("beta,gamma", [(0.5, 1.0), (0.0, 1.0), (1.0, 1.3), (0.5, 0.0)])
def test_pde_is_arbitrage_free(beta, gamma):
    """One implicit step: density >= 0, total mass 1 and mean F (martingale), including the mass absorbed at 0."""
    a = alpha_for_atm(F, T, 0.009, beta, -0.3, 0.4, gamma)
    q = pde(F, T, ZabrParams(a, beta, -0.3, 0.4, gamma))
    k, c = q.strikes, q.calls
    h = k[1] - k[0]
    assert q.density[1:-1].min() >= -1e-10
    lo, hi = absorbed(q), -(c[-1] - c[-2]) / h
    assert lo + np.sum(q.density[1:-1]) * h + hi == pytest.approx(1.0, abs=1e-10)
    assert lo * k[0] + np.sum(q.density[1:-1] * k[1:-1]) * h + hi * k[-1] == pytest.approx(F, abs=1e-10)
    assert float(np.interp(F, k, c)) == pytest.approx(0.009 * math.sqrt(T / (2 * math.pi)), rel=1e-4)
    assert np.all(np.diff(c) <= 1e-15)                                                     # calls decrease in K


def test_pde_matches_bachelier_without_vol_of_vol():
    """beta = 0, nu = 0: constant local vol, the implicit steps give Bachelier prices."""
    p = ZabrParams(0.009, 0.0, 0.0, 0.0)
    k = np.array([0.02, 0.03, 0.04])
    exact = bachelier(F, k, 1.0, 0.009)
    err = [np.max(np.abs(np.interp(k, q.strikes, q.calls) - exact)) for q in (pde(F, 1.0, p, steps=s) for s in (50, 200))]
    assert err[1] < 1e-3 * exact[1] and err[1] < 0.35 * err[0]                         # first order in time


def test_hagan_density_negative_where_zabr_pde_is_not():
    """The case the PDE exists for: 10-year SABR at a 3% forward, Hagan's density turns negative at low strikes."""
    atm_black = implied_black_vol(F, F, T, 0.009 * math.sqrt(T / (2 * math.pi)))
    p = SabrParams(alpha_from_atm(atm_black, F, T, 0.5, -0.3, 0.4), 0.5, -0.3, 0.4)
    assert density(F, T, p, np.linspace(0.0005, 0.12, 300)).min() < 0
    q = pde(F, T, ZabrParams(alpha_for_atm(F, T, 0.009, 0.5, -0.3, 0.4, 1.0), 0.5, -0.3, 0.4, 1.0), vols=False)
    assert q.density[1:-1].min() >= -1e-10
