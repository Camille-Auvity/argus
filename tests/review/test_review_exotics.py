"""Revue critique du 2026-12-04, lot « exotics » (barrières, digitales, asiatiques, cliquets, autocalls).

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe. Ils sont marqués
xfail(strict=True) pour que la suite officielle reste verte ; la preuve du défaut est la sortie de

    python -m pytest tests/review/test_review_exotics.py --runxfail -q -p no:cacheprovider

Aucun accès réseau ni base de données : moteur seul (et une fonction pure de api/provenance.py).
"""

import numpy as np
import pytest

from qplat.curves.rate_curve import InterpolatedCurve
from qplat.instruments import AsianOption, Autocallable, BarrierOption, DigitalOption
from qplat.pricers import (
    AnalyticBarrierPricer, GeometricAsianPricer, MonteCarloBarrierPricer, MonteCarloExoticPricer,
)

ANALYTIC = AnalyticBarrierPricer()
HAUG = dict(strike=100, rate=0.08, dividend_yield=0.04, vol=0.25)  # marché de la table 4-13 de Haug


# ----------------------------------------------------------------------------- common random numbers (A2)

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le theta Monte Carlo d'une barrière perd les nombres "
                                       "aléatoires communs quand ceil(252 T) change après le bump d'un jour")
def test_mc_barrier_theta_keeps_common_random_numbers():
    # T = 0,3 an : 76 pas avant le bump, 75 après -> tirages différents, le theta devient du bruit.
    # A T = 0,5 an (126 pas des deux côtés) le même test passe à 1 % près.
    opt = BarrierOption(spot=100, expiry=0.3, barrier=80, barrier_type="down-and-out", **HAUG)
    theta_mc = MonteCarloBarrierPricer(n_paths=50_000).theta(opt)   # réglages de l'API (graine 7)
    theta_cf = ANALYTIC.theta(opt)
    assert theta_mc == pytest.approx(theta_cf, rel=0.15)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le theta Monte Carlo d'une asiatique perd les nombres "
                                       "aléatoires communs quand un fixing tombe dans le bump d'un jour")
def test_mc_asian_theta_keeps_common_random_numbers():
    # 252 fixings sur 6 mois : le premier fixing (0,00198 an) passe pendant le bump de 1/365 an,
    # la grille perd une colonne et les tirages ne sont plus les mêmes.
    opt = AsianOption.regular(0.5, 252, spot=100, strike=100, vol=0.2, rate=0.03, dividend_yield=0.01,
                              averaging="geometric")
    theta_mc = MonteCarloExoticPricer(n_paths=50_000).theta(opt)
    theta_cf = GeometricAsianPricer().theta(opt)
    assert theta_mc == pytest.approx(theta_cf, rel=0.30)


# ----------------------------------------------------------------------------- barrière déjà franchie

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le Monte Carlo en observation continue price comme "
                                       "vivante une knock-out dont le spot est déjà au-delà de la barrière")
def test_mc_barrier_already_breached_is_knocked_out():
    # up-and-out, spot 110 au-dessus de la barrière 105 : l'option est morte (formule fermée : 0).
    # C'est le cas rencontré par le bump de spot +1 % quand la barrière est à moins de 1 % du spot.
    opt = BarrierOption(spot=110, expiry=0.5, barrier=105, barrier_type="up-and-out", **HAUG)
    assert ANALYTIC.price(opt) == 0.0
    assert MonteCarloBarrierPricer(n_paths=20_000).price(opt) == pytest.approx(0.0, abs=1e-9)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : à moins de 1 % de la barrière, le delta par différence "
                                       "centrée mélange l'option vivante et l'option désactivée")
def test_delta_near_the_barrier_is_the_delta_of_the_live_option():
    opt = BarrierOption(spot=100, strike=100, expiry=1, barrier=99.5, barrier_type="down-and-out",
                        vol=0.2, rate=0.03, dividend_yield=0.01)
    eps = 1e-4   # dérivée de la fonction de prix du côté vivant
    true_delta = (ANALYTIC.price(opt.with_spot(100 + eps)) - ANALYTIC.price(opt.with_spot(100 - eps))) / (2 * eps)
    assert ANALYTIC.delta(opt) == pytest.approx(true_delta, rel=0.05)


# ----------------------------------------------------------------------------- limites numériques

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : OverflowError dans (H/S)^(2 mu) quand la vol tend vers 0 "
                                       "(barrière up) : l'API répond 500")
def test_barrier_closed_form_survives_a_very_low_vol():
    # vol 0,2 % (le champ de l'interface accepte 0,1 %) : le forward 102,02 reste sous la barrière 105,
    # la limite est la valeur intrinsèque actualisée du forward, comme pour la down-and-out (1,9409).
    opt = BarrierOption(spot=100, expiry=0.5, barrier=105, barrier_type="up-and-out", **{**HAUG, "vol": 0.002})
    assert ANALYTIC.price(opt) == pytest.approx(1.9409, abs=1e-3)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : avec un nombre impair de trajectoires, les paires "
                                       "antithétiques sont décalées et l'erreur standard est fausse")
def test_antithetic_standard_error_with_an_odd_number_of_paths():
    opt = DigitalOption(spot=100, strike=100, expiry=1, vol=0.2, rate=0.03, cash=100)
    _, se_even = MonteCarloExoticPricer(n_paths=100_000).price_with_error(opt)
    _, se_odd = MonteCarloExoticPricer(n_paths=100_001).price_with_error(opt)
    assert se_odd == pytest.approx(se_even, rel=0.05)


# ----------------------------------------------------------------------------- autocall

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : Autocallable.regular arrondit maturité x fréquence "
                                       "(arrondi bancaire) : 1,5 an et 2,5 ans annuels donnent le même produit de 2 ans")
def test_autocall_regular_honours_or_rejects_the_requested_maturity():
    def maturity(years):
        try:
            return Autocallable.regular(years, 1, spot=100, vol=0.2).maturity
        except ValueError:
            return "rejected"

    for years in (1.5, 2.5, 3.5):
        assert maturity(years) in (years, "rejected")


# ----------------------------------------------------------------------------- courbe non plate (risque)

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 (risque) : la formule fermée des barrières réduit la courbe "
                                       "au taux zéro à l'échéance ; avec une courbe pentue elle s'écarte du Monte Carlo")
def test_barrier_closed_form_under_a_steep_curve_matches_monte_carlo():
    t = np.array([0.25, 0.5, 1.0, 2.0, 3.0, 5.0])
    z = np.array([0.0, 0.005, 0.015, 0.035, 0.05, 0.06])   # 0 % à 3 mois, 5 % à 3 ans
    steep = InterpolatedCurve(t, np.exp(-z * t))
    opt = BarrierOption(spot=100, strike=100, expiry=3, barrier=85, barrier_type="down-and-out", vol=0.2, rate=steep)
    price, se = MonteCarloBarrierPricer(n_paths=100_000, steps_per_year=100).price_with_error(opt)
    assert abs(ANALYTIC.price(opt) - price) < 4 * se + 0.02


# ----------------------------------------------------------------------------- contrôle affiché

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le contrôle « Monte Carlo contre formule » s'affiche en "
                                       "échec quand l'erreur standard est nulle, même si les deux prix coïncident")
def test_mc_check_does_not_fail_when_monte_carlo_equals_the_formula():
    from api.provenance import mc_check, txt

    # digitale très dans la monnaie : toutes les trajectoires paient, SE = 0, prix MC = formule à 1e-9 près
    check = mc_check(97.789947, 0.0, 97.789947 - 1e-9, txt("Monte Carlo contre formule", "Monte Carlo against formula"))
    assert check["ok"] is True


# ----------------------------------------------------------------------------- ajout du contradicteur

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : barrière à moins de 1 % du spot, le bump de spot du delta "
                                       "Monte Carlo passe au-delà de la barrière, où l'option morte est pricée vivante : "
                                       "delta de signe faux (cas atteignable par la page Barrières)")
def test_mc_barrier_delta_has_the_right_sign_within_one_percent_of_the_barrier():
    # up-and-out call K=90, barrière 100,5, spot 100 : la valeur tombe à 0 sur la barrière, le delta est négatif.
    opt = BarrierOption(spot=100, strike=90, expiry=1, barrier=100.5, barrier_type="up-and-out",
                        vol=0.15, rate=0.045, dividend_yield=0.01)
    eps = 1e-4
    true_delta = (ANALYTIC.price(opt.with_spot(100 + eps)) - ANALYTIC.price(opt.with_spot(100 - eps))) / (2 * eps)
    assert true_delta < 0
    assert MonteCarloBarrierPricer(n_paths=20_000).delta(opt) < 0


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : taux et dividende négatifs, mu^2 + 2r/sigma^2 < 0 : "
                                       "lambda (utile au seul rebate) fait échouer toute la formule fermée "
                                       "(ValueError math domain error, 422 côté API) même sans rebate")
def test_barrier_closed_form_with_negative_rate_and_dividend_keeps_in_out_parity():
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
