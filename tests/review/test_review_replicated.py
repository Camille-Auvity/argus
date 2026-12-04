"""Revue 2026-12-04, lot 7 : résultats « reproduits ». Tests qui affirment le comportement attendu (xfail strict)."""
import json
import re
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : README annonce 4,48 'par l'arbre' ; l'arbre CRR donne 4,4867 (4,49 arrondi)")
def test_readme_longstaff_value_matches_tree():
    from qplat.instruments import AmericanOption
    from qplat.pricers import BinomialTreePricer
    m = re.search(r"Longstaff et Schwartz \(2001\) à (\d+,\d+)", (ROOT / "README.md").read_text())
    assert m, "ligne README introuvable"
    announced = float(m.group(1).replace(",", "."))
    o = AmericanOption(spot=36, strike=40, expiry=1.0, rate=0.06, vol=0.2, option_type="put")
    assert round(BinomialTreePricer(steps=2000).price(o), 2) == announced


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : le site annonce un index à un an à 10^-8 ; les index publiés du jeu de test couvrent 13 jours")
def test_rfr_one_year_index_claim_has_a_year_of_published_index():
    src = (ROOT / "web/src/components/ReplicatedResults.tsx").read_text()
    assert "one-year index" in src, "formulation absente"
    pub = json.loads((TESTS / "data/rfr_published.json").read_text())["published"]
    for k in ("ESTR", "SOFR"):
        ds = sorted(date.fromisoformat(x) for x in pub[k])
        assert (ds[-1] - ds[0]).days >= 360, k


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : README annonce un écart <= 5e-8, le test tolère 6e-8")
def test_rfr_test_tolerance_is_the_announced_gap():
    readme = (ROOT / "README.md").read_text()
    assert "écart ≤ 5·10⁻⁸" in readme
    tols = [float(x) for x in re.findall(r"abs=(\d+e-8)", (TESTS / "test_rfr.py").read_text())]
    assert tols and max(tols) <= 5e-8
