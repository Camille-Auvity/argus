"""English version (api/i18n.py): no French left in the provenance formulas, decimal points, chart series names and
market tenors (revue 2026-12-04, criterion D8).

The API tests run on a temporary database (same set-up as tests/test_rates_edge_cases.py), never on data/qplat.db:
the CI checkout has none."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app

# Treasury par yields of 2026-12-03 (as in tests/test_rates_edge_cases.py)
USD_PAR = [(1 / 12, 0.0429), (0.25, 0.0434), (0.5, 0.0452), (1.0, 0.0471), (2.0, 0.0486), (3.0, 0.0489), (5.0, 0.0492),
           (7.0, 0.0499), (10.0, 0.0508), (20.0, 0.0547), (30.0, 0.0542)]
EUR_ZERO = [(0.25, 0.025), (1, 0.026), (2, 0.027), (5, 0.029), (10, 0.032), (30, 0.038)]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """API on a temporary database: USD and EUR curves, published €STR and SOFR fixings (tests/data extract)."""
    from api import services
    from api.routers import hull_white, rfr
    from qplat.data.db import Database

    db = Database(tmp_path_factory.mktemp("i18n") / "i18n.db")
    db.upsert_rates([{"asof": "2026-12-03", "tenor_years": t, "rate": r, "source": "Treasury"} for t, r in USD_PAR])
    db.upsert_rates([{"asof": "2026-12-03", "tenor_years": t, "rate": r, "source": "ECB", "currency": "EUR",
                      "quote_type": "zero"} for t, r in EUR_ZERO])
    data = json.loads((Path(__file__).parent / "data" / "rfr_published.json").read_text())
    for index in ("ESTR", "SOFR"):
        db.upsert_overnight([{"index_name": index, "date": k, "rate": v} for k, v in data["fixings"][index].items()])
        db.upsert_overnight_published([{"index_name": index, "date": t, "kind": k, "value": v}
                                       for t, row in data["published"].get(index, {}).items() for k, v in row.items()])
    caches = (rfr._fixings_view, rfr._futures_cached, rfr._ois_cached, rfr._fallback,
              hull_white._price_cached, hull_white._callable_cached)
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
FRENCH = re.compile(r"[éèêàùçîô]|\b(publiés?|fermée|arbre|marché|croissant|courbe|sans|rayons)\b")


def _walk(o, path="$"):
    if isinstance(o, dict):
        if isinstance(o.get("t"), list) and len(o["t"]) == 2:      # paire {t: [fr, en]} résolue par le front
            return
        for k, v in o.items():
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _walk(v, f"{path}[{i}]")
    elif isinstance(o, str):
        yield path, o


def test_provenance_formulas_have_no_french_in_english(client):
    c = client
    bad = []
    for method, url in [("get", "/api/rfr/fixings"), ("post", "/api/rfr/ois"), ("post", "/api/rfr/futures"),
                        ("post", "/api/sabr/zabr"), ("post", "/api/hull-white/price"), ("post", "/api/hull-white/callable")]:
        r = c.request(method.upper(), url, json={} if method == "post" else None, headers={"X-Lang": "en"})
        assert r.status_code == 200, (url, r.status_code)
        for path, s in _walk(r.json().get("provenance", {})):
            if path.endswith(".formula") and FRENCH.search(s):
                bad.append((url, path, s))
    assert not bad, bad


def test_hull_white_formula_uses_decimal_point_in_english(client):
    r = client.post("/api/hull-white/price", json={}, headers={"X-Lang": "en"})
    assert r.status_code == 200
    bad = [(p, s) for p, s in _walk(r.json().get("provenance", {})) if re.search(r"\d,\d", s)]
    assert not bad, bad


def test_exotics_chart_series_name_is_translated():
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("web/src/pages/Exotics.tsx").read_text(encoding="utf8")
    assert 'name: "Prix"' not in src


def test_fx_tenor_labels_are_translated_in_english():
    from api.i18n import translate
    from api.routers.caps_fx import TENORS as FX_TENORS

    labels = translate([label for label, _ in FX_TENORS])
    assert labels == ["1M", "3M", "6M", "1Y", "2Y"]


def test_delivery_error_is_french_and_translated():
    from api.i18n import translate_text

    assert translate_text("la livraison doit précéder l'échéance de l'obligation") == "delivery must be before bond maturity"


def test_arithmetic_error_is_a_translated_validation_error():
    """An overflow at the edge of a form is a 422 with a readable message, in French and in English, not a 500."""
    import asyncio
    import json

    from api.i18n import translate_text
    from api.main import arithmetic_error_handler

    assert app.exception_handlers[ArithmeticError] is arithmetic_error_handler   # covers OverflowError, ZeroDivisionError
    response = asyncio.run(arithmetic_error_handler(None, OverflowError("math range error")))
    detail = json.loads(response.body)["detail"]
    assert response.status_code == 422 and "dépassement numérique" in detail
    assert translate_text(detail).startswith("no result for these inputs")
