"""Revue 2026-12-04, lot 5 « données et fraîcheur » (critères B4, B5).

Tests de reproduction : ils affirment le comportement attendu et sont marqués
xfail(strict=True). Aucun correctif, aucun appel réseau, base temporaire.
"""
import math
from datetime import date

import pytest
from scipy.stats import norm

from qplat.data.db import Database

FULL = "2026-12-03T20:45:00+00:00"
EXPIRIES = ("2027-01-15", "2027-03-19", "2027-06-18")


def _bs(spot, k, t, r, sig, kind):
    d1 = (math.log(spot / k) + (r + 0.5 * sig * sig) * t) / (sig * math.sqrt(t))
    d2 = d1 - sig * math.sqrt(t)
    if kind == "call":
        return spot * norm.cdf(d1) - k * math.exp(-r * t) * norm.cdf(d2)
    return k * math.exp(-r * t) * norm.cdf(-d2) - spot * norm.cdf(-d1)


def _rows(asof, expiries, strikes, kinds=("call", "put"), ticker="SPY"):
    out = []
    for e in expiries:
        days = (date.fromisoformat(e) - date.fromisoformat(asof[:10])).days
        for k in strikes:
            for kind in kinds:
                p = _bs(100.0, k, days / 365, 0.02, 0.2, kind)
                out.append(dict(asof=asof, ticker=ticker, expiry=e, strike=float(k), option_type=kind, bid=p * 0.99,
                                ask=p * 1.01, last=p, volume=10.0, open_interest=10.0, vendor_iv=0.2, spot=100.0))
    return out


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : _smile_cached est clé sur (ticker, asof, spec de taux) sans la date "
                   "de la courbe : une nouvelle courbe ne change pas le smile tant que le relevé d'options est le même "
                   "(api/routers/market.py:94), alors que /api/learn et les pricers lisent la courbe fraîche")
def test_vol_smile_follows_a_new_rate_curve(tmp_path, monkeypatch):
    from api import services
    from api.routers import market

    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(FULL, EXPIRIES, range(80, 125, 5)))
    monkeypatch.setattr(services, "get_db", lambda: db)

    def curve(asof, r):
        return [dict(asof=asof, tenor_years=t, rate=r, source="Treasury", currency="USD", quote_type="zero")
                for t in (0.25, 1.0, 2.0, 5.0)]

    db.upsert_rates(curve("2026-12-03", 0.02))
    market._smile_cached.cache_clear()
    before = market.vol_smile("SPY")["atm_term_structure"][0]["iv"]
    db.upsert_rates(curve("2026-12-04", 0.08))
    after = market.vol_smile("SPY")["atm_term_structure"][0]["iv"]
    assert after != pytest.approx(before, abs=1e-6)
