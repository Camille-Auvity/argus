"""Revue du 2026-12-04, lot « vanilla » : tests de reproduction (moteur seul, ni base ni réseau).

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe ; il est marqué
xfail(strict=True) pour que la suite officielle reste verte. Pour voir les échecs :

    python -m pytest tests/review/test_review_vanilla.py --runxfail -q -p no:cacheprovider
"""

import math

import numpy as np
import pytest

from qplat.curves import InterpolatedCurve
from qplat.instruments import AmericanOption, EuropeanOption, OptionType
from qplat.pricers import BinomialTreePricer, BlackScholesPricer, MonteCarloPricer, implied_volatility
from qplat.pricers.base import FiniteDifferencePricer
from qplat.pricers.black_scholes import bs_price, implied_volatility_vec

BS = BlackScholesPricer()
REASON = "revue 2026-12-04 : "


# ----------------------------------------------------------------------------- 1. gamma de l'arbre

@pytest.mark.xfail(strict=True, reason=REASON + "gamma de l'arbre CRR par bump de 1 % : faux dès que l'écart entre nœuds 2σ√(T/N) dépasse ~0,5 %")
def test_tree_gamma_matches_black_scholes_with_ui_settings():
    """Européenne à la monnaie, réglages proposés par la page Options (pas de l'arbre 100 à 2000, 500 par défaut).
    Le gamma de l'arbre doit rester à 10 % du gamma fermé (le test officiel tolère 10 % sur un seul cas, N = 800)."""
    cases = [  # (vol, T, pas)
        (0.20, 1.00, 500),    # défaut de la page, option à 1 an
        (0.50, 0.25, 500),    # défaut de la page sur un titre à 50 % de vol (NVDA)
        (0.25, 1.00, 2000),   # même le maximum proposé ne suffit pas
        (0.20, 0.25, 100),    # minimum proposé
    ]
    ratios = {}
    for vol, t, n in cases:
        opt = EuropeanOption(spot=100, strike=100, expiry=t, vol=vol, rate=0.03)
        ratios[(vol, t, n)] = BinomialTreePricer(steps=n).gamma(opt) / BS.gamma(opt)
    assert all(abs(r - 1) < 0.10 for r in ratios.values()), f"gamma arbre / gamma Black-Scholes : {ratios}"


# ----------------------------------------------------------------------------- 2. rho de Longstaff-Schwartz

@pytest.mark.xfail(strict=True, reason=REASON + "rho LSM avec un bump de 1 pb : la règle d'exercice change d'un bump à l'autre, le résultat est du bruit")
def test_lsm_rho_is_stable_and_close_to_tree():
    """Put américain à la monnaie, 3 mois, vol 50 %, r = 4,5 % : le rho Monte Carlo (100 000 trajectoires, nombres
    aléatoires communs) doit avoir le bon signe et rester à 30 % du rho de l'arbre, quelle que soit la graine."""
    am = AmericanOption(spot=100, strike=100, expiry=0.25, vol=0.5, rate=0.045, option_type="put")
    tree = BinomialTreePricer(steps=1000).rho(am)
    rhos = {seed: MonteCarloPricer(n_paths=100_000, seed=seed).rho(am) for seed in (42, 1, 2, 3, 4)}
    assert all(abs(r / tree - 1) < 0.30 for r in rhos.values()), f"rho arbre {tree:.2f}, rho LSM par graine {rhos}"


# ----------------------------------------------------------------------------- 3. call américain LSM sous l'européen

@pytest.mark.xfail(strict=True, reason=REASON + "LSM exerce à tort des calls sans dividende : prix américain inférieur au prix européen")
def test_lsm_american_call_not_below_european():
    """Call américain sans dividende = call européen (Merton). Sur 8 graines, la moyenne LSM doit rester dans
    3 erreurs standard de Black-Scholes ; elle est en dessous de 0,7 %."""
    kw = dict(spot=100, strike=100, expiry=0.25, vol=0.25, rate=0.045, option_type="call")
    european = BS.price(EuropeanOption(**kw))
    prices = np.array([MonteCarloPricer(n_paths=100_000, seed=s).price(AmericanOption(**kw)) for s in (42, 1, 2, 3, 4, 5, 6, 7)])
    se_mean = prices.std(ddof=1) / math.sqrt(len(prices))
    assert prices.mean() > european - 3 * se_mean, (
        f"LSM moyen {prices.mean():.4f} < européen {european:.4f} ({(prices.mean() - european) / se_mean:+.1f} erreurs standard, "
        f"{(prices < european).mean():.0%} des graines sous l'européen)")


# ----------------------------------------------------------------------------- 4. theta fermé avec une courbe

@pytest.mark.xfail(strict=True, reason=REASON + "BlackScholesPricer.theta utilise le taux zéro r(T) au lieu du taux forward f(T) : faux dès que la courbe n'est pas plate")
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

@pytest.mark.xfail(strict=True, reason=REASON + "_std_error apparie mal les trajectoires antithétiques quand n_paths est impair")
def test_antithetic_standard_error_with_odd_number_of_paths():
    opt = EuropeanOption(spot=100, strike=100, expiry=1.0, vol=0.2, rate=0.03)
    se_even = MonteCarloPricer(n_paths=100_000).price_with_error(opt)[1]
    se_odd = MonteCarloPricer(n_paths=100_001).price_with_error(opt)[1]
    assert se_odd == pytest.approx(se_even, rel=0.02), f"erreur standard : {se_even:.5f} (100 000) contre {se_odd:.5f} (100 001)"


# ----------------------------------------------------------------------------- 6. Monte Carlo, queue lourde

@pytest.mark.xfail(strict=True, reason=REASON + "Monte Carlo sans garde-fou quand σ√T est grand : prix 0 ± 0 pour un call qui vaut le spot")
def test_monte_carlo_error_bar_covers_black_scholes_at_ui_bounds():
    """Bornes de la page Options : vol 500 %, maturité 30 ans. Black-Scholes donne 100,00 ; l'intervalle Monte Carlo
    doit le contenir (ou le pricer doit refuser)."""
    opt = EuropeanOption(spot=100, strike=100, expiry=30.0, vol=5.0, rate=0.03)
    price, se = MonteCarloPricer(n_paths=100_000).price_with_error(opt)
    assert abs(price - BS.price(opt)) <= 3 * se, f"Monte Carlo {price:.4f} ± {se:.4f}, Black-Scholes {BS.price(opt):.4f}"


# ----------------------------------------------------------------------------- 7. arbre, dépassement de capacité

@pytest.mark.xfail(strict=True, reason=REASON + "u**N dépasse la capacité des flottants : l'arbre renvoie inf pour le prix et NaN pour les grecques, sérialisés en null par l'API (vol 500 %, 30 ans, 2000 pas)")
def test_tree_price_is_finite_at_ui_bounds():
    opt = EuropeanOption(spot=100, strike=100, expiry=30.0, vol=5.0, rate=0.03)
    with np.errstate(all="ignore"):
        price = BinomialTreePricer(steps=2000).price(opt)
    assert math.isfinite(price), f"prix de l'arbre : {price}"


# ----------------------------------------------------------------------------- 8. zéro négatif

@pytest.mark.xfail(strict=True, reason=REASON + "put très hors de la monnaie : prix -0.0, affiché « -0,0000 » par Intl.NumberFormat")
def test_black_scholes_deep_otm_put_price_is_not_negative_zero():
    opt = EuropeanOption(spot=100, strike=50, expiry=1 / 365, vol=0.2, rate=0.03, option_type="put")
    price = BS.price(opt)
    assert math.copysign(1.0, price) > 0, f"prix = {price!r}"


# ----------------------------------------------------------------------------- 9 et 10. vol implicite

@pytest.mark.xfail(strict=True, reason=REASON + "implied_volatility_vec ne reconnaît que la chaîne 'put' : un OptionType.PUT est traité comme un call")
def test_vectorised_implied_vol_accepts_option_type_enum():
    put = float(bs_price(100, 110, 0.5, 0.03, 0.01, 0.25, -1))
    assert implied_volatility(put, 100, 110, 0.5, 0.03, 0.01, OptionType.PUT) == pytest.approx(0.25, abs=1e-7)
    iv = implied_volatility_vec([put], 100, [110], 0.5, 0.03, 0.01, [OptionType.PUT])[0]
    assert iv == pytest.approx(0.25, abs=1e-7), f"vol implicite vectorisée avec OptionType.PUT : {iv}"


@pytest.mark.xfail(strict=True, reason=REASON + "prix égal à l'intrinsèque : la version scalaire renvoie la borne 1e-4, la version vectorisée un nombre arbitraire")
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

@pytest.mark.xfail(strict=True, reason=REASON + "importance='auto' sur une option dans la monnaie : poids de Girsanov explosifs, prix faux et intervalle qui ne le couvre pas")
def test_importance_sampling_auto_stays_within_its_error_bar_in_the_money():
    """Réglages par défaut du labo Girsanov (S = 100, r = 3 %, vol 20 %, 6 mois, 20 000 trajectoires), strike 40 saisi
    à la place de 150 : le call vaut 60,60. L'estimateur « sans biais » doit rester dans 3 erreurs standard."""
    opt = EuropeanOption(spot=100, strike=40, expiry=0.5, vol=0.2, rate=0.03)
    price, se = MonteCarloPricer(n_paths=20_000, importance="auto").price_with_error(opt)
    assert abs(price - BS.price(opt)) <= 3 * se, f"préférentiel {price:.4f} ± {se:.4f}, Black-Scholes {BS.price(opt):.4f}"


# ----------------------------------------------------------------------------- 11. profil gamma américain de la page
# Tests 11 et 12 ajoutés par le second passage (contradicteur) de la revue.

def _node_gamma(opt, steps):
    """Gamma lu sur les nœuds du pas 2 de l'arbre (Hull, Options, Futures and Other Derivatives, ch. 21,
    « Greek letters » sur arbre) : aucun bump de spot, donc aucune résonance avec la grille des nœuds."""
    lat = BinomialTreePricer(steps=steps).lattice(opt)
    s, v = lat.spots[2], lat.values[2]
    return ((v[0] - v[1]) / (s[0] - s[1]) - (v[1] - v[2]) / (s[1] - s[2])) / (0.5 * (s[0] - s[2]))


@pytest.mark.xfail(strict=True, reason=REASON + "profil gamma d'une américaine : arbre à 150 pas codé en dur (api/routers/pricing.py:92) + bump de 1 % = courbe en dents de scie")
def test_american_gamma_profile_of_the_options_page_is_smooth():
    """Reproduit `_vanilla_profile` (moteur seul) pour un put américain du type NVDA (spot = strike = 150, vol 50 %,
    3 mois) : 49 spots de 60 % à 140 % du spot, BinomialTreePricer(steps=150). À ±8 % du spot, le gamma tracé doit
    rester à 25 % du gamma lu sur les nœuds d'un arbre de 1000 pas."""
    spots = np.linspace(0.6 * 150, 1.4 * 150, 49)
    pricer = BinomialTreePricer(steps=150)
    ratios = {}
    for s in spots[np.abs(spots / 150 - 1) <= 0.08]:
        opt = AmericanOption(spot=float(s), strike=150, expiry=0.25, vol=0.5, rate=0.045, option_type="put")
        ratios[round(float(s), 2)] = round(pricer.greeks(opt).gamma / _node_gamma(opt, 1000), 2)
    assert all(abs(r - 1) < 0.25 for r in ratios.values()), f"gamma du graphique / gamma de référence : {ratios}"


# ----------------------------------------------------------------------------- 12. gamma de Longstaff-Schwartz

@pytest.mark.xfail(strict=True, reason=REASON + "gamma LSM par bump de 1 % : la règle d'exercice change entre S-h, S et S+h, la différence seconde amplifie ce saut")
def test_lsm_gamma_of_american_call_close_to_black_scholes():
    """Call américain sans dividende = call européen (Merton, 1973) : son gamma est celui de Black-Scholes.
    Le gamma Monte Carlo (100 000 trajectoires, nombres aléatoires communs) doit rester à 30 % de cette valeur."""
    kw = dict(spot=100, strike=100, expiry=0.25, vol=0.5, rate=0.045, option_type="call")
    exact = BS.gamma(EuropeanOption(**kw))
    gammas = {seed: MonteCarloPricer(n_paths=100_000, seed=seed).gamma(AmericanOption(**kw)) for seed in (42, 1, 2)}
    assert all(abs(g / exact - 1) < 0.30 for g in gammas.values()), f"gamma Black-Scholes {exact:.5f}, gamma LSM par graine {gammas}"


# ----------------------------------------------------------------------------- 13 à 15 : troisième passage de la revue

@pytest.mark.xfail(strict=True, reason=REASON + "gamma de l'arbre nul quand aucun nœud terminal ne tombe dans la fenêtre S ± 1 % (strike saisi à 1 % du spot)")
def test_tree_gamma_is_not_zero_one_percent_from_the_money():
    """Call européen S = 100, K = 99 ou 101, vol 50 %, 3 mois, 500 pas (réglage par défaut de la page Options) :
    Black-Scholes donne un gamma de 0,0156 ; le gamma de l'arbre doit en rester à 25 %."""
    ratios = {}
    for strike in (99.0, 101.0):
        opt = EuropeanOption(spot=100, strike=strike, expiry=0.25, vol=0.5, rate=0.045)
        ratios[strike] = round(BinomialTreePricer(steps=500).gamma(opt) / BS.gamma(opt), 3)
    assert all(abs(r - 1) < 0.25 for r in ratios.values()), f"gamma arbre / gamma Black-Scholes par strike : {ratios}"


@pytest.mark.xfail(strict=True, reason=REASON + "Monte Carlo sans garde-fou quand σ√T dépasse 2 : delta d'un call supérieur à 1, sans barre d'erreur")
def test_monte_carlo_call_delta_stays_below_one():
    """Call à la monnaie, vol 100 %, 10 ans (bornes de la page : 500 % et 30 ans), 100 000 trajectoires, graine 42 :
    Black-Scholes donne un delta de 0,953 ; un delta de call ne dépasse jamais e^{-qT} = 1."""
    opt = EuropeanOption(spot=100, strike=100, expiry=10.0, vol=1.0, rate=0.03)
    delta = MonteCarloPricer(n_paths=100_000).delta(opt)
    assert delta <= 1.0, f"delta Monte Carlo {delta:.4f}, Black-Scholes {BS.delta(opt):.4f}"


@pytest.mark.xfail(strict=True, reason=REASON + "README et méthodologie annoncent « 4,48 par l'arbre et par LSM » : l'arbre donne 4,4867, soit 4,49 ; 4,478 est la valeur à 50 dates d'exercice")
def test_tree_american_put_rounds_to_the_published_value():
    """Longstaff-Schwartz (2001), table 1, S = 36, K = 40, r = 6 %, σ = 20 %, T = 1 : 4,478 (différences finies,
    50 dates d'exercice par an) et 4,472 (simulation). README.md:21 et :211, METHODOLOGIE.md:2171."""
    opt = AmericanOption(spot=36, strike=40, expiry=1.0, rate=0.06, vol=0.2, option_type="put")
    tree = BinomialTreePricer(steps=2000).price(opt)
    assert f"{tree:.2f}" == "4.48", f"arbre à 2000 pas : {tree:.4f}"
