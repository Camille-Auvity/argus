"""English version (api/i18n.py): no French left in the provenance formulas, decimal points, chart series names and
market tenors (revue 2026-12-04, criterion D8)."""
import re

import pytest
from fastapi.testclient import TestClient

from api.main import app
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


def test_provenance_formulas_have_no_french_in_english():
    c = TestClient(app)
    bad = []
    for method, url in [("get", "/api/rfr/fixings"), ("post", "/api/rfr/ois"), ("post", "/api/rfr/futures"),
                        ("post", "/api/sabr/zabr"), ("post", "/api/hull-white/price"), ("post", "/api/hull-white/callable")]:
        r = c.request(method.upper(), url, json={} if method == "post" else None, headers={"X-Lang": "en"})
        assert r.status_code == 200, (url, r.status_code)
        for path, s in _walk(r.json().get("provenance", {})):
            if path.endswith(".formula") and FRENCH.search(s):
                bad.append((url, path, s))
    assert not bad, bad


def test_hull_white_formula_uses_decimal_point_in_english():
    r = TestClient(app).post("/api/hull-white/price", json={}, headers={"X-Lang": "en"})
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
