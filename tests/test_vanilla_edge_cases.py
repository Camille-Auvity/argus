"""Options vanilles : cas limites relevés par la revue du 2026-12-04 (moteur seul, ni base ni réseau)."""

import math

import numpy as np
import pytest

from qplat.curves import InterpolatedCurve
from qplat.instruments import EuropeanOption, OptionType
from qplat.pricers import BinomialTreePricer, BlackScholesPricer, MonteCarloPricer, implied_volatility
from qplat.pricers.base import FiniteDifferencePricer
from qplat.pricers.black_scholes import bs_price, implied_volatility_vec

BS = BlackScholesPricer()


# ----------------------------------------------------------------------------- 4. theta fermé avec une courbe

def test_black_scholes_theta_is_the_time_derivative_with_a_curve():
    """`rate` accepte une RateCurve : le theta fermé doit être -dV/dT du prix du même pricer, comme avec un taux plat."""

    class BumpedBS(FiniteDifferencePricer):
        def price(self, inst):
            return BS.price(inst)

    curve = InterpolatedCurve([0.25, 1.0, 2.0, 5.0], [0.99, 0.955, 0.905, 0.78])
    gaps = {}
    for option_type in ("call", "put"):
        opt = EuropeanOption(spot=100, strike=100, expiry=1.0, vol=0.2, rate=curve, option_type=option_type)
        gaps[option_type] = BS.theta(opt) / BumpedBS(time_bump=1e-6).theta(opt) - 1
    assert all(abs(g) < 1e-3 for g in gaps.values()), f"theta fermé / theta par différence finie - 1 : {gaps}"


# ----------------------------------------------------------------------------- 5. erreur standard, nombre impair

# ----------------------------------------------------------------------------- 6. Monte Carlo, queue lourde

def test_monte_carlo_error_bar_covers_black_scholes_at_ui_bounds():
    """Bornes de la page Options : vol 500 %, maturité 30 ans. Black-Scholes donne 100,00 ; l'intervalle Monte Carlo
    doit le contenir (ou le pricer doit refuser)."""
    opt = EuropeanOption(spot=100, strike=100, expiry=30.0, vol=5.0, rate=0.03)
    price, se = MonteCarloPricer(n_paths=100_000).price_with_error(opt)
    assert abs(price - BS.price(opt)) <= 3 * se, f"Monte Carlo {price:.4f} ± {se:.4f}, Black-Scholes {BS.price(opt):.4f}"


# ----------------------------------------------------------------------------- 7. arbre, dépassement de capacité

def test_tree_price_is_finite_at_ui_bounds():
    opt = EuropeanOption(spot=100, strike=100, expiry=30.0, vol=5.0, rate=0.03)
    with np.errstate(all="ignore"):
        price = BinomialTreePricer(steps=2000).price(opt)
    assert math.isfinite(price), f"prix de l'arbre : {price}"


# ----------------------------------------------------------------------------- 8. zéro négatif

def test_black_scholes_deep_otm_put_price_is_not_negative_zero():
    opt = EuropeanOption(spot=100, strike=50, expiry=1 / 365, vol=0.2, rate=0.03, option_type="put")
    price = BS.price(opt)
    assert math.copysign(1.0, price) > 0, f"prix = {price!r}"


# ----------------------------------------------------------------------------- 9 et 10. vol implicite

def test_vectorised_implied_vol_accepts_option_type_enum():
    put = float(bs_price(100, 110, 0.5, 0.03, 0.01, 0.25, -1))
    assert implied_volatility(put, 100, 110, 0.5, 0.03, 0.01, OptionType.PUT) == pytest.approx(0.25, abs=1e-7)
    iv = implied_volatility_vec([put], 100, [110], 0.5, 0.03, 0.01, [OptionType.PUT])[0]
    assert iv == pytest.approx(0.25, abs=1e-7), f"vol implicite vectorisée avec OptionType.PUT : {iv}"


def test_implied_vol_solvers_agree_when_time_value_is_zero():
    """Call très dans la monnaie coté à sa valeur intrinsèque actualisée : la vol n'est pas identifiable.
    Les deux solveurs (annoncés identiques) doivent rendre la même chose, NaN de préférence."""
    spot, strike, t, r, q = 100.0, 50.0, 0.5, 0.03, 0.01
    price = spot * math.exp(-q * t) - strike * math.exp(-r * t)
    scalar = implied_volatility(price, spot, strike, t, r, q, "call")
    vector = float(implied_volatility_vec([price], spot, [strike], t, r, q, ["call"])[0])
    same = (math.isnan(scalar) and math.isnan(vector)) or scalar == pytest.approx(vector, abs=1e-6)
    assert same, f"scalaire {scalar}, vectorisée {vector}"


# ----------------------------------------------------------------------------- 11. échantillonnage préférentiel, dans la monnaie

def test_importance_sampling_auto_stays_within_its_error_bar_in_the_money():
    """Réglages par défaut du labo Girsanov (S = 100, r = 3 %, vol 20 %, 6 mois, 20 000 trajectoires), strike 40 saisi
    à la place de 150 : le call vaut 60,60. L'estimateur « sans biais » doit rester dans 3 erreurs standard."""
    opt = EuropeanOption(spot=100, strike=40, expiry=0.5, vol=0.2, rate=0.03)
    price, se = MonteCarloPricer(n_paths=20_000, importance="auto").price_with_error(opt)
    assert abs(price - BS.price(opt)) <= 3 * se, f"préférentiel {price:.4f} ± {se:.4f}, Black-Scholes {BS.price(opt):.4f}"


def test_monte_carlo_call_delta_stays_below_one():
    """Call à la monnaie, vol 100 %, 10 ans (bornes de la page : 500 % et 30 ans), 100 000 trajectoires, graine 42 :
    Black-Scholes donne un delta de 0,953 ; un delta de call ne dépasse jamais e^{-qT} = 1."""
    opt = EuropeanOption(spot=100, strike=100, expiry=10.0, vol=1.0, rate=0.03)
    delta = MonteCarloPricer(n_paths=100_000).delta(opt)
    assert delta <= 1.0, f"delta Monte Carlo {delta:.4f}, Black-Scholes {BS.delta(opt):.4f}"


