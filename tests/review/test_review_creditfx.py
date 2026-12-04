"""Revue du 2026-12-04, lot « creditfx » : tests de reproduction (CDS, Merton, options de change).

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe ; il est marqué
xfail(strict=True) pour que la suite officielle reste verte. Pour voir les échecs :

    python -m pytest tests/review/test_review_creditfx.py --runxfail -q -p no:cacheprovider

Aucun test n'ouvre la base ni le réseau : les routeurs sont appelés directement, avec une courbe plate
et des doublures à la place de la base (monkeypatch).
"""

import math
import warnings

import numpy as np
import pandas as pd
import pytest

from qplat.credit import CDS, bootstrap_hazard, calibrate_merton, cds_risk, merton_fit, merton_hazard_curve
from qplat.curves import FlatCurve

REASON = "revue 2026-12-04 : "
CURVE = FlatCurve(0.03)
TENORS = [1, 2, 3, 5, 7, 10]
BBB = np.array([40, 55, 70, 95, 110, 120]) * 1e-4      # profil par défaut de la page CDS (web/src/lib/credit.ts)
BB = [120, 160, 200, 260, 290, 310]


# ----------------------------------------------------------------------------- 1. Merton : lien actions / crédit

@pytest.mark.xfail(strict=True, reason=REASON + "« Action −1 % » et « spread selon le cours de l'action » recalibrent à vol action "
                                             "constante : le spread BAISSE quand l'action baisse dès que D/E >= 3")
def test_merton_spread_rises_when_equity_falls_with_debt_fixed(monkeypatch):
    """Entreprise endettée saisie à la main sur /credit/merton : E = 12 Md, D = 60 Md, vol action 35 %, horizon 5 ans.
    Dans Merton, à dette et vol des actifs fixées, le spread est une fonction décroissante de V, donc de E :
    une baisse de l'action doit élargir le spread (c'est le lien actions / crédit de la section 20.5)."""
    from api.routers import credit

    monkeypatch.setattr(credit, "_curve", lambda spec: CURVE)
    monkeypatch.setattr(credit.prov, "merton", lambda *a, **k: {})
    out = credit._merton(credit.MertonRequest(equity=12e9, equity_vol=0.35, debt_face=60e9, horizon=5.0, currency="EUR"))
    by_move = {round(r["move"], 2): r["spread_bp"] for r in out["by_equity"]}
    assert out["spread_change_for_equity_down_1pct_bp"] > 0, out["spread_change_for_equity_down_1pct_bp"]
    assert by_move[-0.6] > by_move[0.0] > by_move[0.6], (by_move[-0.6], by_move[0.0], by_move[0.6])


# ----------------------------------------------------------------------------- 2. Merton : pont vers le CDS

@pytest.mark.xfail(strict=True, reason=REASON + "merton_hazard_curve écrête sans le dire la survie N(d2(T)) (np.minimum.accumulate) : pour une "
                                             "entreprise endettée, la courbe CDS implicite ne correspond plus aux probabilités du modèle")
def test_merton_hazard_curve_matches_model_default_probabilities_when_levered():
    """Même contrôle que tests/test_credit.py::test_merton_hazard_curve_matches_survival, sur une entreprise endettée
    (E = 100, D = 300, vol action 40 %, horizon 10 ans : V < D). La section 20.6 dit que la survie de Merton
    Q(T) = N(d2(T)) est échantillonnée chaque trimestre.

    Note du contradicteur : dans ce cas N(d2(T)) CROÎT avec T (PD du modèle 53 % à 3 mois, 39 % à 10 ans) : ce n'est
    pas une fonction de survie, et aucune courbe d'intensité positive ne peut la reproduire. Le défaut est l'écrêtage
    silencieux. Deux corrections sont donc acceptées : reproduire les probabilités du modèle, ou refuser / signaler
    (ValueError ou warning)."""
    fit = calibrate_merton(100.0, 0.4, 300.0, T=10.0, r=0.03)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            h = merton_hazard_curve(fit, CURVE, horizon=10.0)
        except ValueError:
            return
    if caught:
        return
    gaps = {}
    for T in (1.0, 5.0, 10.0):
        direct = merton_fit(fit.assets, fit.asset_vol, 300.0, T, 0.03).default_probability
        gaps[T] = (round(float(1 - h.survival(T)), 4), round(direct, 4))
    assert all(abs(a - b) < 1e-6 for a, b in gaps.values()), f"(courbe, modèle) par maturité : {gaps}"


# ----------------------------------------------------------------------------- 3. CDS : recouvrement élevé

@pytest.mark.xfail(strict=True, reason=REASON + "le bump de recouvrement +1 % (rec01) fait échouer tout le pricing quand la courbe "
                                             "se bootstrappe à R mais plus à R + 1 %")
def test_cds_risk_prices_default_profile_at_the_maximum_recovery_of_the_form():
    """Page CDS, profil BBB par défaut, recouvrement 95 % (maximum du champ). Le bootstrap réussit à R = 95 % :
    la valeur, le spread au pair et le CS01 existent. Seul rec01 (R + 1 %) n'a pas de solution."""
    assert all(x > 0 for x in bootstrap_hazard(TENORS, BBB, CURVE, 0.95).hazards)      # la courbe existe
    risk, _ = cds_risk(CDS(maturity=5.0, coupon=0.01, recovery=0.95, notional=1e7), TENORS, BBB, CURVE)
    assert risk.par_spread == pytest.approx(0.0095, abs=1e-10)


@pytest.mark.xfail(strict=True, reason=REASON + "message « spread curve too inverted » renvoyé pour une courbe croissante (BBB) "
                                             "ou plate (5000 bp) quand le recouvrement est élevé")
def test_bootstrap_does_not_blame_inversion_for_an_upward_or_flat_curve():
    messages = []
    for spreads, recovery in ((BBB, 0.97), ([0.5] * 6, 0.95)):
        try:
            bootstrap_hazard(TENORS, spreads, CURVE, recovery)
        except ValueError as exc:
            messages.append(str(exc))
    assert not any("inverted" in m for m in messages), messages


# ----------------------------------------------------------------------------- 4. CDS : contrôle du panneau de transparence

@pytest.mark.xfail(strict=True, reason=REASON + "contrôle « CS01 ≈ RPV01 × N × 1 bp » à 5 % : affiché « À vérifier » sur les profils "
                                             "BB, B et stressé avec le coupon par défaut (100 bp)")
def test_cds_provenance_checks_pass_on_the_page_presets():
    """Profil « Crossover (BB) » du menu, coupon 100 bp par défaut, courbe de taux plate pour ne pas lire la base."""
    from api.routers import credit
    from api.schemas import RateSpec

    out = credit._cds(credit.CDSRequest(spreads_bp=BB, recovery=0.4, rate=RateSpec(mode="flat", flat_rate=0.03)))
    failed = [(c["label"], c["values"]) for c in out["provenance"]["checks"] if not c["ok"]]
    assert not failed, failed


# ----------------------------------------------------------------------------- 5. Merton : bilan incomplet

@pytest.mark.xfail(strict=True, reason=REASON + "une ligne de dette absente du bilan Yahoo (NULL en base) donne NaN : "
                                             "float(nan or 0.0) vaut nan, et la réponse n'est plus sérialisable")
def test_merton_inputs_with_a_missing_short_term_debt_line(monkeypatch):
    """qplat/data/market.py::_first renvoie None quand la ligne « Current Debt » manque : la colonne vaut NULL.
    Attendu : dette court terme comptée pour 0, point de défaut KMV = ½ dette long terme."""
    from api.routers import credit

    class FakeDB:
        def tickers(self):
            return pd.DataFrame([{"ticker": "XYZ", "name": "XYZ SA", "currency": "USD", "shares_outstanding": 1e9,
                                  "short_term_debt": np.nan, "long_term_debt": 10e9, "total_debt": 10e9,
                                  "financial_currency": "USD", "fundamentals_at": "2026-12-03T14:30:00+00:00"}])

        def spot_history(self, ticker):
            return pd.DataFrame({"date": pd.date_range("2026-10-01", periods=40, tz="UTC"), "close": np.full(40, 100.0)})

    monkeypatch.setattr(credit.services, "get_db", lambda: FakeDB())
    monkeypatch.setattr(credit.services, "ticker_currency", lambda ticker, tickers=None: "USD")
    monkeypatch.setattr(credit, "_equity_vol", lambda ticker, history: (0.3, "test"))
    out = credit.merton_inputs("XYZ")
    assert math.isfinite(out["kmv_default_point"]) and out["kmv_default_point"] == pytest.approx(5e9), out


# ----------------------------------------------------------------------------- 6. Change : cache du prix

@pytest.mark.xfail(strict=True, reason=REASON + "_fx_cached a pour clé la DATE du dernier spot : après un rafraîchissement dans la "
                                             "journée, /api/fx/price reste sur l'ancien spot alors que /api/fx/market donne le nouveau")
def test_fx_price_follows_an_intraday_spot_update(monkeypatch):
    from api.routers import caps_fx

    spot = {"value": 1.0800}
    closes = np.full(300, 1.08)
    monkeypatch.setattr(caps_fx, "_fx_spot", lambda: (spot["value"], "2026-12-04", closes))
    monkeypatch.setattr(caps_fx, "_curve", lambda currency: FlatCurve(0.045 if currency == "USD" else 0.028))
    monkeypatch.setattr(caps_fx, "_curves_version", lambda: "test")
    monkeypatch.setattr(caps_fx.prov, "fx", lambda *a, **k: {})
    caps_fx._fx_cached.cache_clear()
    try:
        req = caps_fx.FXRequest(expiry=0.5, atm=0.056, strike_mode="strike", strike=1.10)
        before = caps_fx.price_fx(req)["market"]["spot"]
        spot["value"] = 1.0908                      # le cron horaire réécrit le cours du jour (même date)
        after = caps_fx.price_fx(req)["market"]["spot"]
    finally:
        caps_fx._fx_cached.cache_clear()
    assert before == pytest.approx(1.0800)
    assert after == pytest.approx(1.0908), f"spot utilisé après la mise à jour : {after}"


# ----------------------------------------------------------------------------- 7. Change : libellés en anglais

@pytest.mark.xfail(strict=True, reason=REASON + "les échéances « 1A » et « 2A » de /api/fx/market ne sont pas traduites (critère D8)")
def test_fx_tenor_labels_are_translated_in_english():
    from api.i18n import translate
    from api.routers.caps_fx import TENORS as FX_TENORS

    labels = translate([label for label, _ in FX_TENORS])
    assert not [x for x in labels if x.endswith("A")], labels



# ----------------------------------------------------------------------------- 8. Merton : ampleur du lien actions / crédit
# (ajout du contradicteur : même défaut que le test 1, sur un levier modéré où le signe est bon mais l'ampleur fausse)

@pytest.mark.xfail(strict=True, reason=REASON + "« Action −1 % » recalibre à vol action constante : la vol des actifs baisse avec l'action "
                                             "et la sensibilité affichée est 5 fois plus faible que celle du modèle (D/E = 1)")
def test_merton_equity_down_sensitivity_keeps_asset_vol_fixed(monkeypatch):
    """E = 100 Md, D = 100 Md, vol action 40 %, horizon 5 ans. Dans Merton, V et sigma_V sont les paramètres : une action
    à −1 % vient d'une baisse de V, à sigma_V et D inchangés (sigma_E monte, c'est l'effet de levier).
    Attendu : +0,98 bp (recalculé ci-dessous) ; le routeur renvoie +0,19 bp."""
    from scipy.optimize import brentq

    from api.routers import credit
    from qplat.credit.merton import merton_equity

    monkeypatch.setattr(credit, "_curve", lambda spec: CURVE)
    monkeypatch.setattr(credit.prov, "merton", lambda *a, **k: {})
    E, vol, D, T, r = 100e9, 0.40, 100e9, 5.0, 0.03
    out = credit._merton(credit.MertonRequest(equity=E, equity_vol=vol, debt_face=D, horizon=T, currency="EUR"))
    fit = calibrate_merton(E, vol, D, T, r)
    v_down = brentq(lambda v: merton_equity(v, fit.asset_vol, D, T, r)[0] - 0.99 * E, 0.5 * fit.assets, fit.assets)
    expected = (merton_fit(v_down, fit.asset_vol, D, T, r).spread - fit.spread) * 1e4
    assert expected == pytest.approx(0.98, abs=0.01)                      # référence recalculée, indépendante du routeur
    got = out["spread_change_for_equity_down_1pct_bp"]
    assert got == pytest.approx(expected, rel=0.10), f"routeur {got:+.3f} bp contre modèle {expected:+.3f} bp"
