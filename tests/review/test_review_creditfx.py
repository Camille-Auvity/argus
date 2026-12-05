"""Revue du 2026-12-04, lot « creditfx » : tests de reproduction (CDS, options de change ; Merton corrigé en passe 5).

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe ; il est marqué
xfail(strict=True) pour que la suite officielle reste verte. Pour voir les échecs :

    python -m pytest tests/review/test_review_creditfx.py --runxfail -q -p no:cacheprovider

Aucun test n'ouvre la base ni le réseau : les routeurs sont appelés directement, avec une courbe plate
et des doublures à la place de la base (monkeypatch).
"""

import numpy as np
import pytest

from qplat.credit import CDS, bootstrap_hazard, cds_risk
from qplat.curves import FlatCurve

REASON = "revue 2026-12-04 : "
CURVE = FlatCurve(0.03)
TENORS = [1, 2, 3, 5, 7, 10]
BBB = np.array([40, 55, 70, 95, 110, 120]) * 1e-4      # profil par défaut de la page CDS (web/src/lib/credit.ts)
BB = [120, 160, 200, 260, 290, 310]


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
