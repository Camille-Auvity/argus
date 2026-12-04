"""Revue 2026-12-04, lot 5 « données et fraîcheur » (critères B4, B5).

Tests de reproduction : ils affirment le comportement attendu et sont marqués
xfail(strict=True). Aucun correctif, aucun appel réseau, base temporaire.
"""
import math
from datetime import date
import sys
from pathlib import Path

import pytest
from scipy.stats import norm

from qplat.data.db import Database

ROOT = Path(__file__).resolve().parent.parent.parent
FULL, PARTIAL = "2026-12-03T20:45:00+00:00", "2026-12-04T21:00:00+00:00"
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


def _db_with_partial_snapshot(tmp_path):
    """Un relevé complet (3 échéances, 9 strikes, calls et puts) puis, plus récent, un relevé partiel
    (une échéance, 3 strikes ITM, calls seulement) dont toutes les cotations sont à deux côtés."""
    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(FULL, EXPIRIES, range(80, 125, 5)))
    db.upsert_options(_rows(PARTIAL, EXPIRIES[:1], (70, 75, 80), kinds=("call",)))
    return db


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : un relevé partiel (une échéance, 3 cotations, 100 % à deux côtés) "
                   "plus récent remplace le relevé complet, MIN_TWO_SIDED ne mesure que la part bid/ask (qplat/data/db.py:22)")
def test_partial_snapshot_does_not_replace_complete_one(tmp_path):
    db = _db_with_partial_snapshot(tmp_path)
    assert db.latest_option_asof("SPY") == FULL


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : l'export garde le relevé partiel et supprime le relevé complet "
                   "(scripts/export_static.py:46, même règle USABLE_SNAPSHOT)")
def test_export_keeps_the_complete_snapshot(tmp_path):
    import sqlite3

    sys.path.insert(0, str(ROOT))
    from scripts.export_static import trimmed_database

    _db_with_partial_snapshot(tmp_path)
    trimmed_database(tmp_path / "qplat.db", tmp_path / "out" / "qplat.db")
    kept = {r[0] for r in sqlite3.connect(tmp_path / "out" / "qplat.db").execute("SELECT DISTINCT asof FROM option_quotes")}
    assert kept == {FULL}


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
