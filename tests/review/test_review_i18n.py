"""Revue 2026-12-04, lot 3 : traductions (critère D8). Tests écrits pour échouer tant que le défaut existe."""
import re

import pytest
from fastapi.testclient import TestClient

from api.main import app

REASON = "revue 2026-12-04 : "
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


@pytest.mark.xfail(strict=True, reason=REASON + "les formules de provenance (rfr, sabr, hull-white) restent en français en anglais : "
                                                "« max |r̂ − r_publié| », « V_{sans option} − V », « σ_N^{rayons} − σ_N^{fermée} »")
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


@pytest.mark.xfail(strict=True, reason=REASON + "formule Hull-White : « j_max = ⌈0,184 / (aΔt)⌉ » garde la virgule décimale française en anglais")
def test_hull_white_formula_uses_decimal_point_in_english():
    r = TestClient(app).post("/api/hull-white/price", json={}, headers={"X-Lang": "en"})
    assert r.status_code == 200
    bad = [(p, s) for p, s in _walk(r.json().get("provenance", {})) if re.search(r"\d,\d", s)]
    assert not bad, bad


@pytest.mark.xfail(strict=True, reason=REASON + "Exotics.tsx:304 : série ECharts `name: \"Prix\"` hors tr(), visible dans l'infobulle en anglais")
def test_exotics_chart_series_name_is_translated():
    from pathlib import Path
    src = Path(__file__).resolve().parents[2].joinpath("web/src/pages/Exotics.tsx").read_text(encoding="utf8")
    assert 'name: "Prix"' not in src
