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
