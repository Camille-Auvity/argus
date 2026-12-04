"""Revue du 2026-12-04, lot ratescore : courbes, conventions, calendriers, FRA, obligations, taux au jour le jour.

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe (xfail strict : la suite reste verte).
Pour voir les échecs :  python -m pytest tests/review/test_review_ratescore.py --runxfail -q -p no:cacheprovider

Aucun test ne lit data/qplat.db : les tests d'API tournent sur une base temporaire (même montage que tests/test_api.py).
"""

import json
from datetime import date as d
from pathlib import Path

import pytest

from qplat.core.calendars import leg_schedule
from qplat.core.conventions import DayCount, year_fraction
from qplat.core.indices import fallback_spread
from qplat.curves import FlatCurve, ParRateQuote
from qplat.instruments import FixedRateBond
from qplat.pricers import DiscountingBondPricer
from qplat.pricers.fra import FRA

REVUE = "revue 2026-12-04 : "

# courbe Treasury du 2026-12-03 telle que publiée dans web/public/engine/qplat.db (par yields)
USD_PAR = [(1 / 12, 0.0429), (0.25, 0.0434), (0.5, 0.0452), (1.0, 0.0471), (2.0, 0.0486), (3.0, 0.0489), (5.0, 0.0492),
           (7.0, 0.0499), (10.0, 0.0508), (20.0, 0.0547), (30.0, 0.0542)]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """API sur une base temporaire : courbe USD réelle du 2026-12-03, fixings €STR de l'extrait de test, plus une
    publication BCE du 2026-12-04 qui ne contient que l'index (cas de la base publiée ce jour-là)."""
    from fastapi.testclient import TestClient

    from api import services
    from api.main import app
    from api.routers import rfr
    from qplat.data.db import Database

    db = Database(tmp_path_factory.mktemp("ratescore") / "ratescore.db")
    db.upsert_rates([{"asof": "2026-12-03", "tenor_years": t, "rate": r, "source": "Treasury"} for t, r in USD_PAR])
    data = json.loads((Path(__file__).parents[1] / "data" / "rfr_published.json").read_text())
    db.upsert_overnight([{"index_name": "ESTR", "date": k, "rate": v} for k, v in data["fixings"]["ESTR"].items()])
    db.upsert_overnight_published([{"index_name": "ESTR", "date": t, "kind": k, "value": v}
                                   for t, row in data["published"]["ESTR"].items() for k, v in row.items()])
    db.upsert_overnight_published([{"index_name": "ESTR", "date": "2026-12-04", "kind": "INDEX", "value": 110.37618}])
    caches = (rfr._fixings_view, rfr._futures_cached, rfr._ois_cached, rfr._fallback)
    for c in caches:
        c.cache_clear()
    original = services.get_db
    services.get_db = lambda: db
    try:
        yield TestClient(app)
    finally:
        services.get_db = original
        for c in caches:
            c.cache_clear()


# ----------------------------------------------------------------------------- bugs

@pytest.mark.xfail(strict=True, reason=REVUE + "dates d'effet des fallbacks LIBOR décalées d'un an (table affichée sur /rates/rfr)")
def test_libor_fallback_effective_dates():
    """Annonce de la FCA du 5 mars 2021 : GBP, EUR, CHF, JPY LIBOR cessent après le 31 décembre 2021, les ténors USD
    restants après le 30 juin 2023. Le fallback s'applique donc depuis le 1er janvier 2022 et le 1er juillet 2023."""
    assert fallback_spread("GBP", "LIBOR", "6M").from_date == "2022-01-01"
    assert fallback_spread("EUR", "LIBOR", "3M").from_date == "2022-01-01"
    assert fallback_spread("USD", "LIBOR", "3M").from_date == "2023-07-01"


@pytest.mark.xfail(strict=True, reason=REVUE + "FRA.from_tenors reporte la date de négociation en modified following : un week-end de fin de mois recule dans le passé")
def test_fra_trade_date_on_a_month_end_weekend_moves_forward():
    """Samedi 30 janvier 2027 : le premier jour où l'on peut traiter est le lundi 1er février (spot 3 février,
    FRA 1x4 du 3 mars au 3 juin), comme le font OIS.spot_starting et /api/rates/schedule (Roll.FOLLOWING)."""
    saturday, monday = d(2027, 1, 30), d(2027, 2, 1)
    a, b = FRA.from_tenors(saturday, "EUR", 1, 4), FRA.from_tenors(monday, "EUR", 1, 4)
    assert (a.start, a.end) == (b.start, b.end) == (d(2027, 3, 3), d(2027, 6, 3))


@pytest.mark.xfail(strict=True, reason=REVUE + "contrôle « DV01 ≈ duration × prix × 1 bp » en échec sur une obligation USD annuelle correctement valorisée")
def test_bond_checks_pass_for_an_annual_usd_bond(client):
    """Courbes et obligations, USD, 10 ans, coupon 4,5 % (valeurs par défaut), fréquence « Annuel » : le prix est
    juste, aucun contrôle ne doit passer à « À vérifier ». Le DV01 par translation des taux continus vaut
    D_Macaulay × P × 1 bp, soit (1 + y) fois D_mod × P × 1 bp : l'écart dépasse la tolérance de 5 % dès que y > 5 %."""
    r = client.post("/api/bonds/analytics", json={"currency": "USD", "maturity": 10, "coupon_rate": 0.045, "frequency": 1})
    assert r.status_code == 200
    failed = [c["label"]["t"][0] for c in r.json()["provenance"]["checks"] if not c["ok"]]
    assert failed == []


@pytest.mark.xfail(strict=True, reason=REVUE + "contrôle « ordre de grandeur Ho-Lee » en échec pour un retour à la moyenne a >= 0,4 accepté par la page")
def test_futures_checks_pass_for_a_high_mean_reversion(client):
    """/rates/rfr, futures, a = 0,5 (le champ accepte 0,001 à 1) : la convexité de Hull-White est correcte et
    légitimement inférieure à la limite a -> 0 ; le contrôle ne doit pas s'afficher « À vérifier »."""
    r = client.post("/api/rfr/futures", json={"index": "SOFR", "a": 0.5, "sigma": 0.009, "quarterly": 12, "monthly": 6})
    assert r.status_code == 200
    failed = [c["label"]["t"][0] for c in r.json()["provenance"]["checks"] if not c["ok"]]
    assert failed == []


@pytest.mark.xfail(strict=True, reason=REVUE + "une publication sans moyenne (index seul) donne une ligne vide dans « Dix dernières publications »")
def test_recent_publications_have_no_empty_row(client):
    """Base publiée le 2026-12-04 : la BCE avait déjà l'index du jour, pas encore les moyennes 1M/3M/6M. La première
    ligne du tableau n'a alors qu'une date et trois tirets."""
    recent = client.get("/api/rfr/fixings?index=ESTR").json()["recent"]
    assert recent and all(len(row) > 1 for row in recent)


@pytest.mark.xfail(strict=True, reason=REVUE + "la source des fixings est passée comme un texte imbriqué : l'interface affiche « source : — »")
def test_fixings_provenance_names_its_source(client):
    """/rates/rfr, « D'où viennent ces chiffres ? » : l'argument {3} de « ... ; source : {3}. » est un txt(...) sans
    clé « v », que ProvenancePanel.tsx (ligne 31) rend par un tiret. Chaque argument doit porter une valeur."""
    detail = client.get("/api/rfr/fixings?index=ESTR").json()["provenance"]["inputs"][0]["detail"]
    assert "source" in detail["t"][0]
    assert [a for a in detail["a"] if a.get("v") is None] == []


@pytest.mark.xfail(strict=True, reason=REVUE + "un stub long demandé à la fin est étiqueté long_start quand la jambe n'a qu'une période")
def test_single_long_period_keeps_the_requested_stub_side():
    """/api/rates/schedule, 1 an + 3 mois, fréquence annuelle, « Longue à la fin » : la ligne affiche « longue au
    début » et ACT/ACT ICMA est calculé avec la formule du stub de début."""
    legs = leg_schedule(d(2025, 9, 30), 15, 12, "TARGET", stub="long_end")
    assert [p.stub for p in legs] == ["long_end"]


@pytest.mark.xfail(strict=True, reason=REVUE + "30/360 US avec eom=True : seul le cas fin février -> fin février est traité")
def test_thirty_360_us_eom_start_on_the_last_day_of_february():
    """Règle de fin de mois du 30/360 US (30U/360 EOM) : si D1 est le dernier jour de février, D1 = 30. Un coupon
    semestriel fin février -> fin août vaut donc exactement 180/360. Moteur seul : l'API ne passe jamais eom=True."""
    assert year_fraction(d(2023, 2, 28), d(2023, 8, 31), DayCount.THIRTY_360, eom=True) * 360 == pytest.approx(180)


@pytest.mark.xfail(strict=True, reason=REVUE + "ParRateQuote.payment_times arrondit maturité x fréquence au pair le plus proche (round) : une date de flux disparaît")
def test_par_quote_schedule_counts_back_every_period():
    """Dates construites à rebours depuis T avec un pas de 1/m (METHODOLOGIE 3.3) : 2,5 ans en annuel paie à 0,5,
    1,5 et 2,5 ans, comme 1,5 an paie à 0,5 et 1,5 an et comme FixedRateBond(maturity=2.5, frequency=1). Moteur seul :
    les ténors stockés (1, 2, 3, 5... ans en semestriel) ne déclenchent pas le cas."""
    assert ParRateQuote(1.5, 0.04, 1).payment_times().tolist() == pytest.approx([0.5, 1.5])
    assert FixedRateBond(maturity=2.5, coupon_rate=0.04, frequency=1).coupon_times().tolist() == pytest.approx([0.5, 1.5, 2.5])
    assert ParRateQuote(2.5, 0.04, 1).payment_times().tolist() == pytest.approx([0.5, 1.5, 2.5])


# ----------------------------------------------------------------------------- écart A2

@pytest.mark.xfail(strict=True, reason=REVUE + "critère A2 : les pricers de taux n'acceptent qu'une RateCurve, pas un float (as_curve n'est pas appelé)")
def test_bond_pricer_accepts_a_flat_rate():
    """CLAUDE.md : « rate accepte un float ou une RateCurve : un nouveau pricer doit gérer les deux »."""
    bond = FixedRateBond(maturity=5.0, coupon_rate=0.05, frequency=2)
    assert DiscountingBondPricer(0.04).dirty_price(bond) == pytest.approx(DiscountingBondPricer(FlatCurve(0.04)).dirty_price(bond))


# ----------------------------------------------------------------------------- second passage (même revue)

@pytest.mark.xfail(strict=True, reason=REVUE + "future 1M valorisé un samedi, un dimanche ou un jour férié : les jours non ouvrés en cours sont projetés sur 1 ou 2 jours de courbe divisés par 3/360")
def test_one_month_future_is_the_same_on_friday_and_on_saturday():
    """/rates/rfr, futures 1M, page ouverte un week-end (date.today()). Tous les fixings valent 4 % et la courbe plate
    porte le même taux au jour le jour : la moyenne du mois vaut 4 % quel que soit le jour de valorisation.
    _arithmetic (rfr.py:319-325) ramène samedi et dimanche au vendredi, borne le temps du vendredi à 0 (déjà passé)
    mais divise toujours par les 3 jours du week-end."""
    import math

    import pandas as pd

    from qplat.pricers.rfr import RFRFuture, future_quote

    c = 0.04
    curve = FlatCurve(math.log(1 + c / 360) * 365)                  # P(t)/P(t + 1 j) - 1 = c/360
    fixings = pd.Series({x.date().isoformat(): c for x in pd.date_range("2026-11-02", "2026-12-03", freq="B")})
    december = RFRFuture("SOFR", "1M", d(2026, 12, 1), d(2027, 1, 1))
    friday = future_quote(december, fixings, curve, d(2026, 12, 4)).forward_rate
    saturday = future_quote(december, fixings, curve, d(2026, 12, 5)).forward_rate
    assert friday == pytest.approx(c, abs=5e-6)
    assert saturday == pytest.approx(c, abs=5e-6)


@pytest.mark.xfail(strict=True, reason=REVUE + "future obligataire : livraison exactement sur une date de coupon, le coupon du jour reste dans le prix à terme alors que le couru est nul")
def test_bond_future_is_continuous_across_a_coupon_date():
    """/rates, future obligataire, maturité 10,3 ans, livraison 0,3 an (les deux champs acceptent 2 décimales) : le
    coupon tombe le jour de la livraison. 10.3 - 20 x 0.5 vaut 0.3000000000000007 en flottant : `times <= td`
    (rates.py:75) ne le compte pas comme encaissé avant la livraison, alors que accrued_interest(td) (tolérance 1e-12)
    le considère payé. Le prix pied de coupon à terme est continu en la date de livraison : il ne doit pas sauter."""
    from qplat.instruments import BondFuture
    from qplat.pricers import FuturesPricer

    bond = FixedRateBond(maturity=10.3, coupon_rate=0.04, frequency=2)
    pricer = FuturesPricer(FlatCurve(0.04))
    on_date = pricer.price(BondFuture(bond=bond, delivery=0.3))
    just_after = pricer.price(BondFuture(bond=bond, delivery=0.3001))
    assert on_date == pytest.approx(just_after, abs=0.01)


@pytest.mark.xfail(strict=True, reason=REVUE + "calendrier TARGET : le 31 décembre 2001 (fermeture pour le passage à l'euro fiduciaire) est compté ouvré")
def test_target_was_closed_on_31_december_2001():
    """calendars.py annonce des règles « valid from 2000 » et /api/rates/calendars accepte 2000 à 2100. Le calendrier
    à long terme de TARGET (BCE) fermait aussi le lundi 31 décembre 2001."""
    from qplat.core.calendars import is_business_day

    assert not is_business_day(d(2001, 12, 31), "TARGET")


@pytest.mark.xfail(strict=True, reason=REVUE + "cache de /api/rfr/fixings indexé sur les seuls fixings : des moyennes publiées arrivées plus tard ne s'affichent pas tant que le serveur tourne")
def test_fixings_view_sees_averages_stored_after_the_first_call(tmp_path):
    """Serveur local (python run.py) : la BCE publie l'index avant les moyennes ; un passage du rafraîchissement
    entre les deux remplit le cache, le passage suivant stocke les moyennes sans changer la clé (nombre de fixings
    et date du dernier)."""
    from fastapi.testclient import TestClient

    from api import services
    from api.main import app
    from api.routers import rfr
    from qplat.data.db import Database

    db = Database(tmp_path / "cache.db")
    data = json.loads((Path(__file__).parents[1] / "data" / "rfr_published.json").read_text())
    db.upsert_overnight([{"index_name": "ESTR", "date": k, "rate": v} for k, v in data["fixings"]["ESTR"].items()])
    db.upsert_overnight_published([{"index_name": "ESTR", "date": t, "kind": k, "value": v}
                                   for t, row in data["published"]["ESTR"].items() for k, v in row.items()])
    last = max(data["published"]["ESTR"])
    late = {"index_name": "ESTR", "date": "2026-12-04", "kind": "1M", "value": data["published"]["ESTR"][last]["1M"]}
    db.upsert_overnight_published([{**late, "kind": "INDEX", "value": 110.37618}])
    rfr._fixings_view.cache_clear()
    original = services.get_db
    services.get_db = lambda: db
    try:
        client = TestClient(app)
        assert "1M" not in client.get("/api/rfr/fixings?index=ESTR").json()["recent"][0]
        db.upsert_overnight_published([late])
        assert "1M" in client.get("/api/rfr/fixings?index=ESTR").json()["recent"][0]
    finally:
        services.get_db = original
        rfr._fixings_view.cache_clear()
