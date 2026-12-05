"""SABR: Hagan's expansion, its limits, calibration, density and a Monte Carlo check."""

import math

import numpy as np
import pytest
from scipy.stats import norm

from qplat.models.sabr import (
    SabrParams, alpha_from_atm, black_undiscounted, calibrate, density, implied_black_vol, lognormal_vol, normal_vol, simulate,
)

F, T = 0.03, 2.0


def test_no_vol_of_vol_and_beta_one_is_black_scholes():
    p = SabrParams(0.25, 1.0, 0.0, 0.0)
    assert lognormal_vol(F, [0.02, 0.03, 0.05], T, p) == pytest.approx([0.25] * 3, abs=1e-12)


def test_no_vol_of_vol_and_beta_zero_is_the_normal_model():
    # beta = 0, nu = 0: the forward is Gaussian with vol alpha; Hagan's vol must reprice the exact Bachelier call
    p = SabrParams(0.008, 0.0, 0.0, 0.0)
    for K in (0.015, 0.03, 0.045):
        sd = p.alpha * math.sqrt(T)
        exact = (F - K) * norm.cdf((F - K) / sd) + sd * norm.pdf((F - K) / sd)
        assert float(black_undiscounted(F, K, T, lognormal_vol(F, K, T, p))) == pytest.approx(exact, rel=2e-3)
        assert normal_vol(F, K, T, float(lognormal_vol(F, K, T, p))) == pytest.approx(0.008, rel=2e-3)


def test_atm_cubic_round_trip_and_limits():
    for beta in (0.0, 0.5, 1.0):
        a = alpha_from_atm(0.25, F, T, beta, -0.3, 0.4)
        assert float(lognormal_vol(F, F, T, SabrParams(a, beta, -0.3, 0.4))) == pytest.approx(0.25, rel=1e-12)
    # near the money the smile is continuous through K = F (z / x(z) limit)
    p = SabrParams(0.03, 0.5, -0.3, 0.4)
    v = lognormal_vol(F, [F * (1 - 1e-9), F, F * (1 + 1e-9)], T, p)
    assert np.ptp(v) < 1e-9
    with pytest.raises(ValueError):
        SabrParams(0.03, 0.5, 1.0, 0.4)


def test_parameters_move_the_smile_as_expected():
    base = SabrParams(0.03, 0.5, 0.0, 0.4)
    k_lo, k_hi = 0.02, 0.04
    skew = lambda p: float(lognormal_vol(F, k_lo, T, p) - lognormal_vol(F, k_hi, T, p))  # noqa: E731
    assert skew(SabrParams(0.03, 0.5, -0.5, 0.4)) > skew(base) > skew(SabrParams(0.03, 0.5, 0.5, 0.4))
    wings = lambda p: float(lognormal_vol(F, k_lo, T, p) + lognormal_vol(F, k_hi, T, p) - 2 * lognormal_vol(F, F, T, p))  # noqa: E731
    assert wings(SabrParams(0.03, 0.5, 0.0, 0.8)) > wings(base) > 0
    # backbone: with beta = 0 the ATM Black vol falls as the forward rises, with beta = 1 it does not move
    atm = lambda f, b: float(lognormal_vol(f, f, T, SabrParams(0.25 * 0.03 ** (1 - b), b, 0.0, 1e-9)))  # noqa: E731
    assert atm(0.04, 0.0) < atm(0.03, 0.0) and atm(0.04, 1.0) == pytest.approx(atm(0.03, 1.0))


def test_shifted_sabr_handles_negative_rates():
    p = SabrParams(0.05, 0.5, -0.2, 0.3, shift=0.02)
    v = lognormal_vol(-0.005, [-0.01, -0.005, 0.01], T, p)
    assert np.all(np.isfinite(v)) and np.all(v > 0)
    with pytest.raises(ValueError):
        lognormal_vol(-0.005, [-0.03], T, p)


def test_calibration_round_trip():
    true = SabrParams(0.035, 0.5, -0.35, 0.45)
    k = F + np.linspace(-0.015, 0.02, 15)
    v = lognormal_vol(F, k, T, true)
    fit = calibrate(F, T, k, v, beta=0.5)
    assert fit.rmse_vol < 1e-8
    assert (fit.params.alpha, fit.params.rho, fit.params.nu) == pytest.approx((true.alpha, true.rho, true.nu), rel=1e-5)
    atm = float(lognormal_vol(F, F, T, true))
    fit2 = calibrate(F, T, k, v, beta=0.5, atm_vol=atm)          # alpha solved from the ATM vol
    assert fit2.params.alpha == pytest.approx(true.alpha, rel=1e-6) and fit2.rmse_vol < 1e-8


def test_density_integrates_to_one_and_turns_negative_in_the_wing():
    p = SabrParams(0.035, 0.5, -0.3, 0.4)
    k = np.linspace(0.002, 0.2, 4000)
    dens = density(F, T, p, k)
    integrate = getattr(np, "trapezoid", None) or np.trapz        # numpy 1 and 2
    assert integrate(dens, k) == pytest.approx(1.0, abs=0.02)
    assert np.sum(dens * k * np.gradient(k)) == pytest.approx(F, rel=0.02)
    # long expiry, high vol of vol, beta = 0: the expansion produces a negative density at low strikes
    bad = SabrParams(0.009, 0.0, -0.2, 0.9)
    assert density(0.01, 20.0, bad, np.linspace(0.0005, 0.01, 50)).min() < 0


def test_hagan_expansion_against_monte_carlo():
    p = SabrParams(0.035, 0.5, -0.3, 0.3)
    fT = simulate(F, 1.0, p, n_paths=200_000, steps=200, seed=3)
    assert fT.mean() == pytest.approx(F, rel=3e-3)                    # the forward is a martingale
    for K in (0.022, 0.03, 0.038):
        phi = 1 if K >= F else -1
        mc = float(np.mean(np.maximum(phi * (fT - K), 0.0)))
        vol_mc = implied_black_vol(F, K, 1.0, mc, phi)
        assert vol_mc == pytest.approx(float(lognormal_vol(F, K, 1.0, p)), abs=0.004)   # 0.4 vol point


# ----------------------------------------------------------------------------- ATM cubic: spurious root (revue 2026-12-04)

def _atm_black(F: float, T: float, normal_vol: float) -> float:
    """ATM Black vol equivalent to a normal vol (same set-up as api/routers/swaptions.py and sabr.py)."""
    return implied_black_vol(F, F, T, normal_vol * math.sqrt(T) / math.sqrt(2 * math.pi))


def test_alpha_from_atm_refuses_the_spurious_root():
    """EUR 10y x 10y of 2026-12-04 (S = 4.07 %, normal vol 90 bp, beta 0.5), nu = 1.0. At rho = -0.80 alpha = 0.0619;
    at rho = -0.85 the small roots of the cubic become a complex pair (0.0947 +/- 0.0236 i) and the only real root,
    1.868, gives negative Hagan vols. The function must refuse it rather than return it."""
    F, T, beta, nu = 0.0407, 10.0, 0.5, 1.0
    atm = _atm_black(F, T, 0.009)
    assert alpha_from_atm(atm, F, T, beta, -0.80, nu) == pytest.approx(0.0619, abs=5e-4)
    with pytest.raises(ValueError, match="Hagan"):
        alpha_from_atm(atm, F, T, beta, -0.85, nu)


def test_sabr_lab_survives_a_comparison_variant_without_alpha():
    """F = 3 %, 25 years, rho -0.5, beta 0.5: the user's parameters are valid (alpha = 0.0563); only the beta = 1
    comparison curve has no alpha. The lab must still answer, with that variant left empty."""
    from api.routers.sabr import LabRequest, _lab

    F, T = 0.03, 25.0
    atm = _atm_black(F, T, 0.009)
    assert alpha_from_atm(atm, F, T, 0.5, -0.5, 0.4) == pytest.approx(0.0563, abs=5e-4)
    with pytest.raises(ValueError):
        alpha_from_atm(atm, F, T, 1.0, -0.5, 0.4)
    out = _lab(LabRequest(expiry=T, rho=-0.5, mc_paths=5_000))
    assert isinstance(out, dict)
