"""Revue du 2026-12-04, lot ratesvol : caps et floors, swaptions, SABR, ZABR, CMS, Hull-White, bermudéennes, callables.

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe (xfail strict : la suite reste verte).
Pour voir les échecs :  python -m pytest tests/review/test_review_ratesvol.py --runxfail -q -p no:cacheprovider

Aucun test ne lit data/qplat.db : tout passe par le moteur sur des courbes plates, sauf le lab SABR, qui est un calcul pur
(aucun accès à la base).
"""

import math
from dataclasses import replace

import numpy as np
import pytest

from qplat.curves import FlatCurve
from qplat.instruments import CallableBond, FixedRateBond
from qplat.models.hull_white import HullWhite, bermudan
from qplat.models.sabr import SabrParams, alpha_from_atm, implied_black_vol, lognormal_vol
from qplat.pricers.callable_bond import effective
from qplat.pricers.capfloor import CapFloor
from qplat.pricers.swaption import Swaption, swap_rate

REVUE = "revue 2026-12-04 : "


def _atm_black(F: float, T: float, normal_vol: float) -> float:
    """Vol de Black ATM équivalente à une vol normale (même montage que api/routers/swaptions.py et sabr.py)."""
    return implied_black_vol(F, F, T, normal_vol * math.sqrt(T) / math.sqrt(2 * math.pi))


@pytest.mark.xfail(strict=True, reason=REVUE + "alpha_from_atm renvoie la racine parasite de la cubique quand la petite racine "
                                               "devient complexe : alpha passe de 0,06 à 1,87, vols de Hagan négatives, prix négatifs")
def test_sabr_alpha_from_atm_sans_racine_parasite():
    """EUR 10 ans x 10 ans du 2026-12-04 (S = 4,07 %, vol normale 90 bp, beta 0,5), nu = 1,0 : à rho = -0,80 alpha vaut
    0,0619 ; à rho = -0,85 la paire de petites racines devient complexe (0,0947 +/- 0,0236 i) et la fonction renvoie la
    seule racine réelle restante, 1,868. Attendu : refuser (ValueError, comme quand aucune racine n'est positive) ou, à
    défaut, rendre un smile dont toutes les vols sont positives."""
    F, T, beta, nu = 0.0407, 10.0, 0.5, 1.0
    atm = _atm_black(F, T, 0.009)
    assert alpha_from_atm(atm, F, T, beta, -0.80, nu) == pytest.approx(0.0619, abs=5e-4)     # côté sain : inchangé
    try:
        alpha = alpha_from_atm(atm, F, T, beta, -0.85, nu)
    except ValueError:
        return                                                                               # refus explicite : acceptable
    strikes = np.array([0.6, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5]) * F
    vols = lognormal_vol(F, strikes, T, SabrParams(alpha, beta, -0.85, nu))
    assert np.all(vols > 0), f"alpha = {alpha:.4f}, vols de Hagan = {np.round(vols, 3)}"


@pytest.mark.xfail(strict=True, reason=REVUE + "le lab SABR répond 422 pour (F 3 %, 25 ans, rho -0,5, beta 0,5) alors que l'alpha "
                                               "demandé existe : c'est la courbe de comparaison beta = 1 qui n'a pas de racine")
def test_sabr_lab_ne_tombe_pas_a_cause_d_une_variante():
    """Le jeu de paramètres de l'utilisateur est valide (alpha = 0,0563) ; seule la variante beta = 1 tracée en comparaison
    échoue (api/routers/sabr.py:135 et :148, appels non protégés). Attendu : la page s'affiche, sans cette variante."""
    from api.routers.sabr import LabRequest, _lab

    F, T = 0.03, 25.0
    atm = _atm_black(F, T, 0.009)
    assert alpha_from_atm(atm, F, T, 0.5, -0.5, 0.4) == pytest.approx(0.0563, abs=5e-4)       # la demande elle-même est saine
    with pytest.raises(ValueError):
        alpha_from_atm(atm, F, T, 1.0, -0.5, 0.4)                                            # la variante, non
    out = _lab(LabRequest(expiry=T, rho=-0.5, mc_paths=5_000))
    assert isinstance(out, dict)


@pytest.mark.xfail(strict=True, reason=REVUE + "la convexité effective par défaut (dy = 10 bp, 48 pas/an) est dominée par le bruit de "
                                               "l'arbre : -38,7 sur courbe plate 3 %, contre -88,4 avec un choc de 50 bp et -89,1 à 192 pas")
def test_callable_convexite_effective_stable():
    """Callable 10 ans 3,5 % annuel, rappelable au pair chaque année dès 3 ans, Hull-White a = 3 %, sigma = 1 %, courbe plate
    3 %. La convexité affichée (réglages par défaut de `effective`) doit être celle d'un choc plus large sur le même arbre,
    à 20 % près : le choc de 50 bp donne -88,4 à 48 pas et -89,1 à 192 pas, la valeur par défaut -38,7."""
    bond = FixedRateBond(maturity=10.0, coupon_rate=0.035, face=100.0, frequency=1)
    cb = CallableBond(bond=bond, call_times=tuple(float(t) for t in range(3, 10)), call_prices=(100.0,) * 7)
    hw = HullWhite(FlatCurve(0.03), 0.03, 0.01)
    shown = effective(hw, cb).convexity
    reference = effective(hw, cb, dy=0.005).convexity
    assert reference == pytest.approx(-88.4, abs=1.0)
    assert shown == pytest.approx(reference, rel=0.20), f"affichée {shown:.1f}, référence {reference:.1f}"


@pytest.mark.xfail(strict=True, reason=REVUE + "Hull-White : V(t,T) (hull_white.py:54) s'annule par cancellation dès a <= 1e-6 (B et var_x restent "
                                               "justes), donc la swaption de Jamshidian vaut 0,81 à a = 1e-7 contre 0,067 à a = 1e-4 ; "
                                               "l'API accepte a > 0 sans plancher (l'interface borne a à 0,001 : atteignable par l'API seule)")
def test_hull_white_continu_quand_a_tend_vers_zero():
    """Swaption payeuse 5 ans x 10 ans, courbe plate 3 %, sigma = 1 %. La limite a -> 0 est le modèle de Ho-Lee : le prix à
    a = 1e-7 doit être celui de a = 1e-4 à 1 % près (0,06698 ; obtenu 0,8127)."""
    sw = Swaption(5.0, 5.0, tuple(6.0 + i for i in range(10)), (1.0,) * 10, 0.0305)
    curve = FlatCurve(0.03)
    ref = HullWhite(curve, 1e-4, 0.01).swaption(sw)
    assert ref == pytest.approx(0.06698, abs=2e-4)
    assert HullWhite(curve, 1e-7, 0.01).swaption(sw) == pytest.approx(ref, rel=0.01)


@pytest.mark.xfail(strict=True, reason=REVUE + "la prime de choix de la page Hull-White soustrait l'européenne de Jamshidian au prix de "
                                               "l'arbre (api/routers/hull_white.py:128) : avec une seule date d'exercice elle sort négative "
                                               "(-142 pour 10 M de nominal sur la courbe EUR, -0,42 %)")
def test_bermudeenne_une_date_prime_de_choix_nulle():
    """1 an dans 1 an au taux forward (page : fin du swap 2 ans, premier exercice 1 an), courbe plate 3 %, a = 3 %,
    sigma = 1 %, 10 M de nominal. Avec une seule date la bermudéenne EST l'européenne : l'« option de choisir la date » vaut 0.
    L'arbre à 48 pas/an sous-évalue l'européenne de 0,4 % (erreur de discrétisation ordinaire : -1,9 % à 12 pas, -0,07 % à
    200), et le routeur compare ce prix d'arbre à la formule fermée au lieu de l'européenne du même arbre (`europeans_tree`,
    déjà calculée). Le test reprend la formule du routeur sans passer par l'API (aucun accès à la base). Tolérance : 0,01 bp
    du nominal."""
    curve = FlatCurve(0.03)
    probe = Swaption(1.0, 1.0, (2.0,), (1.0,), 0.03)
    sw = replace(probe, strike=swap_rate(probe, curve), notional=10_000_000.0)
    hw = HullWhite(curve, 0.03, 0.01)
    berm = bermudan(hw, [sw], 48)
    assert berm.price == pytest.approx(berm.europeans_tree[0], rel=1e-12)                   # une seule date : même arbre, même prix
    switch_premium = berm.price - hw.swaption(sw)                                           # formule de api/routers/hull_white.py:128
    assert abs(switch_premium) <= 1e-6 * sw.notional, f"prime de choix {switch_premium:.2f} pour une seule date"


@pytest.mark.xfail(strict=True, reason=REVUE + "cap 2,5 ans annuel : n = round(2,5) = 2 périodes de 1,25 an, soit un seul caplet sur un taux "
                                               "15 mois, alors que la méthodologie écrit t_i = i / f")
def test_cap_periodes_de_la_frequence_demandee():
    """METHODOLOGIE : « caplets sur les périodes (t_{i-1}, t_i], avec t_i = i/f ». Une maturité qui n'est pas un multiple de
    la période doit donner un stub ou une erreur, pas des périodes étirées (1,25 an pour un cap annuel)."""
    start, end = CapFloor(maturity=2.5, strike=0.03, kind="cap", frequency=1, notional=1.0).periods()
    assert float(np.max(end - start)) <= 1.0 + 1e-9, f"périodes {np.round(end - start, 4)}"


@pytest.mark.xfail(strict=True, reason=REVUE + "critère A2 : les pricers taux-vol n'acceptent qu'une RateCurve ; un taux float lève "
                                               "AttributeError ('float' object has no attribute 'discount') au lieu de passer par as_curve")
def test_pricers_taux_vol_acceptent_un_taux_float():
    """CLAUDE.md : « rate accepte un float ou une RateCurve : un nouveau pricer doit gérer les deux ». Un taux plat 3 % passé
    en float doit donner le même prix que FlatCurve(0.03) pour le cap, la swaption, le CMS et Hull-White."""
    from qplat.pricers.capfloor import price_capfloor
    from qplat.pricers.cms import Smile, cms_rate
    from qplat.pricers.swaption import price_swaption

    cap = CapFloor(maturity=5.0, strike=0.03, notional=1.0)
    sw = Swaption(5.0, 5.0, (6.0, 7.0), (1.0, 1.0), 0.03)
    curve = FlatCurve(0.03)
    assert price_capfloor(cap, 0.03, 0.2).price == pytest.approx(price_capfloor(cap, curve, 0.2).price)
    assert price_swaption(sw, 0.03, 0.009) == pytest.approx(price_swaption(sw, curve, 0.009))
    assert cms_rate(sw, 0.03, 6.0, Smile("normal", 0.009)).cms == pytest.approx(cms_rate(sw, curve, 6.0, Smile("normal", 0.009)).cms)
    assert HullWhite(0.03, 0.05, 0.01).zcb_option(2.0, 5.0, 0.9) == pytest.approx(HullWhite(curve, 0.05, 0.01).zcb_option(2.0, 5.0, 0.9))


@pytest.mark.xfail(strict=True, reason=REVUE + "page ZABR, échéance 0,1 an (borne basse du champ) : le contrôle « Densité EDP positive » passe au "
                                               "rouge pour un minimum de -8,5e-10, pur bruit d'arrondi face à une densité de l'ordre de 100 "
                                               "(seuil absolu -1e-10, api/routers/sabr.py:292)")
def test_zabr_controle_densite_sans_fausse_alerte():
    """Paramètres par défaut de la page (F 3 %, 90 bp, beta 0,5, rho -0,3, nu 0,4, gamma 1), échéance 0,1 an. L'EDP implicite
    est sans arbitrage par construction (M-matrice) : le contrôle doit rester vert. Calcul pur, aucun accès à la base."""
    from api.routers.sabr import ZabrRequest, _zabr

    out = _zabr(ZabrRequest(expiry=0.1))
    peak = max(out["density"]["pde"])
    assert out["density"]["min_pde"] > -1e-9 * peak                                          # le minimum n'est que du bruit
    check = next(c for c in out["provenance"]["checks"] if c["formula"] == "∂²C/∂K² ≥ 0" and "EDP" in c["label"]["t"][0])
    assert check["ok"], f"min_pde = {out['density']['min_pde']:.2e}, pic de densité {peak:.1f}"
