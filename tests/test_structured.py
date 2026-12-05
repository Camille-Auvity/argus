import numpy as np
import pytest

from qplat.instruments import Autocallable, BarrierOption, BarrierType, EuropeanOption
from qplat.pricers import (
    AnalyticBarrierPricer, BlackScholesPricer, MonteCarloAutocallPricer, MonteCarloBarrierPricer,
)

ANALYTIC = AnalyticBarrierPricer()

# Haug, "The Complete Guide to Option Pricing Formulas", table 4-13:
# S=100, T=0.5, r=8%, b=4%, sigma=25%, rebate=3, H=95 (down) / 105 (up)
HAUG = {
    ("down-and-out", "call"): [9.0246, 6.7924, 4.8759],
    ("down-and-in", "call"): [7.7627, 4.0109, 2.0576],
    ("up-and-out", "call"): [2.6789, 2.3580, 2.3453],
    ("up-and-in", "call"): [14.1112, 8.4482, 4.5910],
    ("down-and-out", "put"): [2.2798, 2.2947, 2.6252],
    ("down-and-in", "put"): [2.9586, 6.5677, 11.9752],
    ("up-and-out", "put"): [3.7760, 5.4932, 7.5187],
    ("up-and-in", "put"): [1.4653, 3.3721, 7.0846],
}


def barrier(bt, ot, k=100.0, rebate=0.0, monitoring=None, **kw):
    params = dict(spot=100, strike=k, expiry=0.5, rate=0.08, dividend_yield=0.04, vol=0.25,
                  barrier=95 if bt.startswith("down") else 105, barrier_type=bt, option_type=ot,
                  rebate=rebate, monitoring_per_year=monitoring)
    params.update(kw)
    return BarrierOption(**params)


@pytest.mark.parametrize("key", list(HAUG))
def test_reiner_rubinstein_matches_haug(key):
    bt, ot = key
    for k, expected in zip((90, 100, 110), HAUG[key]):
        assert ANALYTIC.price(barrier(bt, ot, k, rebate=3.0)) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize("direction", ["down", "up"])
@pytest.mark.parametrize("ot", ["call", "put"])
def test_in_out_parity(direction, ot):
    vanilla = BlackScholesPricer().price(EuropeanOption(spot=100, strike=100, expiry=0.5, rate=0.08,
                                                        dividend_yield=0.04, vol=0.25, option_type=ot))
    out = ANALYTIC.price(barrier(f"{direction}-and-out", ot))
    in_ = ANALYTIC.price(barrier(f"{direction}-and-in", ot))
    assert out + in_ == pytest.approx(vanilla, abs=1e-10)


@pytest.mark.parametrize("bt", [b.value for b in BarrierType])
def test_monte_carlo_bridge_matches_continuous_closed_form(bt):
    opt = barrier(bt, "call")
    price, se = MonteCarloBarrierPricer(n_paths=100_000, steps_per_year=100).price_with_error(opt)
    assert abs(price - ANALYTIC.price(opt)) < 4 * se + 1e-3


def test_discrete_monitoring_bgk_vs_monte_carlo():
    opt = barrier("down-and-out", "call", rebate=2.0, monitoring=52)
    price, se = MonteCarloBarrierPricer(n_paths=200_000).price_with_error(opt)
    assert abs(price - ANALYTIC.price(opt)) < 4 * se + 0.02


def test_breached_barrier():
    knocked = barrier("down-and-out", "call", spot=90, rebate=1.5)
    assert ANALYTIC.price(knocked) == 1.5
    activated = barrier("down-and-in", "call", spot=90)
    vanilla = BlackScholesPricer().price(EuropeanOption(spot=90, strike=100, expiry=0.5, rate=0.08,
                                                        dividend_yield=0.04, vol=0.25))
    assert ANALYTIC.price(activated) == pytest.approx(vanilla)


def autocall(**kw):
    params = dict(spot=100, vol=0.2, rate=0.03, dividend_yield=0.02, coupon_rate=0.02)
    params.update(kw)
    return Autocallable.regular(3, 4, **params)


def test_autocall_probabilities_consistent():
    a = MonteCarloAutocallPricer(n_paths=50_000).analyze(autocall())
    assert a.redemption_probabilities.sum() == pytest.approx(1.0)
    assert 0 < a.expected_life <= 3.0
    assert 0 <= a.loss_probability < 1


def test_autocall_degenerate_cases():
    pr = MonteCarloAutocallPricer(n_paths=200_000)
    # never calls, no coupons, full protection => zero-coupon bond
    zc = pr.analyze(autocall(autocall_barrier=1e9, coupon_barrier=1e9, protection_barrier=0.0))
    assert zc.price == pytest.approx(100 * np.exp(-0.03 * 3))
    # never calls, no coupons, never protected => notional * S_T/S_0, i.e. a prepaid forward
    fwd = pr.analyze(autocall(autocall_barrier=1e9, coupon_barrier=1e9, protection_barrier=1e9))
    assert abs(fwd.price - 100 * np.exp(-0.02 * 3)) < 4 * fwd.std_error


def test_autocall_certain_first_call():
    # barrier at 0 => redeemed at first date with one coupon
    inst = autocall(autocall_barrier=0.0, coupon_barrier=0.0)
    a = MonteCarloAutocallPricer(n_paths=10_000).analyze(inst)
    assert a.price == pytest.approx(102 * np.exp(-0.03 * 0.25))
    assert a.redemption_probabilities[0] == 1.0


def test_autocall_memory_worth_more():
    pr = MonteCarloAutocallPricer(n_paths=50_000)
    assert pr.price(autocall(memory=True)) > pr.price(autocall(memory=False))


def test_autocall_greeks_signs():
    g = MonteCarloAutocallPricer(n_paths=50_000).greeks(autocall())
    assert g.delta > 0     # long the underlying through the down-and-in put
    assert g.vega < 0      # short volatility
    assert g.rho < 0       # long a bond-like payoff


def test_initial_level_frozen_under_spot_bump():
    inst = autocall()
    assert inst.with_spot(110).initial_level == 100


# ----------------------------------------------------------------------------- Monte Carlo Greeks near the barrier (revue du 2026-12-04, bugs 8 et 9)

HAUG_MARKET = dict(strike=100, rate=0.08, dividend_yield=0.04, vol=0.25)   # table 4-13 de Haug


def test_mc_barrier_theta_keeps_common_random_numbers():
    # T = 0,3 an : 76 pas avant le bump, 75 après. Le theta garde 76 pas et les mêmes tirages des deux côtés.
    opt = BarrierOption(spot=100, expiry=0.3, barrier=80, barrier_type="down-and-out", **HAUG_MARKET)
    theta_mc = MonteCarloBarrierPricer(n_paths=50_000).theta(opt)   # réglages de l'API (graine 7)
    theta_cf = ANALYTIC.theta(opt)
    assert theta_mc == pytest.approx(theta_cf, rel=0.03)


def test_mc_barrier_already_breached_is_knocked_out():
    # up-and-out, spot 110 au-dessus de la barrière 105 : l'option est morte (formule fermée : 0).
    # C'est le cas rencontré par le bump de spot +1 % quand la barrière est à moins de 1 % du spot.
    opt = BarrierOption(spot=110, expiry=0.5, barrier=105, barrier_type="up-and-out", **HAUG_MARKET)
    assert ANALYTIC.price(opt) == 0.0
    assert MonteCarloBarrierPricer(n_paths=20_000).price(opt) == pytest.approx(0.0, abs=1e-9)


def test_delta_near_the_barrier_is_the_delta_of_the_live_option():
    opt = BarrierOption(spot=100, strike=100, expiry=1, barrier=99.5, barrier_type="down-and-out",
                        vol=0.2, rate=0.03, dividend_yield=0.01)
    eps = 1e-4   # dérivée de la fonction de prix du côté vivant
    true_delta = (ANALYTIC.price(opt.with_spot(100 + eps)) - ANALYTIC.price(opt.with_spot(100 - eps))) / (2 * eps)
    assert ANALYTIC.delta(opt) == pytest.approx(true_delta, rel=0.05)


def test_mc_barrier_delta_has_the_right_sign_within_one_percent_of_the_barrier():
    # up-and-out call K=90, barrière 100,5, spot 100 : la valeur tombe à 0 sur la barrière, le delta est négatif.
    opt = BarrierOption(spot=100, strike=90, expiry=1, barrier=100.5, barrier_type="up-and-out",
                        vol=0.15, rate=0.045, dividend_yield=0.01)
    eps = 1e-4
    true_delta = (ANALYTIC.price(opt.with_spot(100 + eps)) - ANALYTIC.price(opt.with_spot(100 - eps))) / (2 * eps)
    assert true_delta < 0
    assert MonteCarloBarrierPricer(n_paths=20_000).delta(opt) < 0


# ----------------------------------------------------------------------------- closed form at the edges of the page (revue 2026-12-04)

def test_barrier_closed_form_survives_a_very_low_vol():
    """(H/S)^(2 mu) overflowed (HTTP 500) as sigma -> 0: the reflection terms are now computed in logs."""
    # vol 0,2 % (le champ de l'interface accepte 0,1 %) : le forward 102,02 reste sous la barrière 105,
    # la limite est la valeur intrinsèque actualisée du forward, comme pour la down-and-out (1,9409).
    opt = BarrierOption(spot=100, expiry=0.5, barrier=105, barrier_type="up-and-out", **{**HAUG_MARKET, "vol": 0.002})
    assert ANALYTIC.price(opt) == pytest.approx(1.9409, abs=1e-3)


def test_barrier_closed_form_with_negative_rate_and_dividend_keeps_in_out_parity():
    """lambda, which only prices a rebate, failed the whole formula (math domain error) when mu^2 + 2r/sigma^2 < 0."""
    # r = -1 %, q = -1,5 %, vol 10 % (bornes pydantic : flat_rate >= -5 %, dividend_yield >= -20 %).
    # Sans rebate, lambda n'intervient dans aucun terme : in + out doit valoir la vanille (4,2961).
    # Monte Carlo (100 000 trajectoires) : out 4,2196 +/- 0,0153, in 0,0680 +/- 0,0022.
    from qplat.instruments import EuropeanOption
    from qplat.pricers import BlackScholesPricer

    market = dict(spot=100, strike=100, expiry=1, vol=0.10, rate=-0.01, dividend_yield=-0.015)
    vanilla = BlackScholesPricer().price(EuropeanOption(**market))
    knock_out = ANALYTIC.price(BarrierOption(barrier=90, barrier_type="down-and-out", **market))
    knock_in = ANALYTIC.price(BarrierOption(barrier=90, barrier_type="down-and-in", **market))
    assert knock_in + knock_out == pytest.approx(vanilla, abs=1e-8)
    assert knock_out == pytest.approx(4.2196, abs=0.06)


def test_autocall_regular_honours_or_rejects_the_requested_maturity():
    def maturity(years):
        try:
            return Autocallable.regular(years, 1, spot=100, vol=0.2).maturity
        except ValueError:
            return "rejected"

    for years in (1.5, 2.5, 3.5):
        assert maturity(years) in (years, "rejected")


def test_mc_check_does_not_fail_when_monte_carlo_equals_the_formula():
    from api.provenance import mc_check, txt

    # digitale très dans la monnaie : toutes les trajectoires paient, SE = 0, prix MC = formule à 1e-9 près
    check = mc_check(97.789947, 0.0, 97.789947 - 1e-9, txt("Monte Carlo contre formule", "Monte Carlo against formula"))
    assert check["ok"] is True


def test_barrier_closed_form_under_a_steep_curve_is_a_flagged_limit():
    """Known limit (methodology 8.2): with a rate curve, Reiner-Rubinstein uses r = z(T); no closed form exists for a
    barrier under time-dependent rates. On a steep curve (0 % at 3 months, 5 % at 3 years) it leaves the Monte Carlo,
    which follows the forward rates, by about a point, and the page's "Monte Carlo against formula" check shows it."""
    from qplat.curves import FlatCurve
    from qplat.curves.rate_curve import InterpolatedCurve

    from api.provenance import mc_check, txt

    t = np.array([0.25, 0.5, 1.0, 2.0, 3.0, 5.0])
    z = np.array([0.0, 0.005, 0.015, 0.035, 0.05, 0.06])
    steep = InterpolatedCurve(t, np.exp(-z * t))
    terms = dict(spot=100, strike=100, expiry=3, barrier=85, barrier_type="down-and-out", vol=0.2)
    opt = BarrierOption(rate=steep, **terms)
    closed = ANALYTIC.price(opt)
    assert closed == pytest.approx(ANALYTIC.price(BarrierOption(rate=FlatCurve(float(steep.zero_rate(3.0))), **terms)), rel=1e-12)
    price, se = MonteCarloBarrierPricer(n_paths=40_000, steps_per_year=100).price_with_error(opt)
    assert closed - price > 6 * se                                   # the limit is real, not noise
    assert mc_check(price, se, closed, txt("Monte Carlo contre formule", "Monte Carlo against formula"))["ok"] is False
