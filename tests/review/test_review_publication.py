"""Revue 2026-12-04, lot « secrets et publication » (critères B4, E14).

Tests de reproduction : ils affirment le comportement attendu et sont marqués
xfail(strict=True). Aucun correctif, aucun appel réseau, base temporaire.
"""
import time

import pytest

from qplat.data.db import Database


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : last_refresh prend la dernière ligne de "
                   "refresh_log, erreurs comprises (api/routers/market.py:42)")
def test_last_refresh_is_not_moved_by_a_failed_job(tmp_path, monkeypatch):
    """Le bandeau « Données il y a X » lit /api/market/status.last_refresh.

    Un job qui échoue (Yahoo qui bloque une IP cloud, cas prévu par pages.yml) écrit
    une ligne status='error' datée de maintenant : l'âge affiché repart de zéro alors
    qu'aucune donnée n'a été mise à jour.
    """
    from api import services
    from api.routers import market

    db = Database(tmp_path / "qplat.db")
    db.log("prices:SPY", "ok", "updated")
    last_success = db.refresh_log(1).ts.iloc[0]
    time.sleep(1.1)
    db.log("prices:SPY", "error", "HTTPError('429 Too Many Requests')")

    monkeypatch.setattr(services, "get_db", lambda: db)
    assert market.status()["last_refresh"] == last_success
