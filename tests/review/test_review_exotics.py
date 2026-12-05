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

# ----------------------------------------------------------------------------- barrière déjà franchie

# ----------------------------------------------------------------------------- limites numériques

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

