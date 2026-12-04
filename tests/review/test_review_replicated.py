"""Revue 2026-12-04, lot 7 : résultats « reproduits ». Tests qui affirment le comportement attendu (xfail strict)."""
import json
import re
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"


def _own_tests_text():
    return "\n".join(p.read_text() for p in TESTS.glob("test_*.py"))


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


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : aucun test ne fixe alpha 4,9 % / bêta 0,60 / appraisal 0,33 de Moreira-Muir")
def test_moreira_muir_announced_figures_are_pinned_by_a_test():
    assert "Tableau I" in (ROOT / "README.md").read_text()
    txt = (TESTS / "test_research.py").read_text()
    assert re.search(r"approx\(0\.33|approx\(0\.60|approx\(0\.049|approx\(4\.9", txt)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : l'écart au VIX officiel annoncé (~0,4) n'est comparé à ^VIX par aucun test")
def test_vix_gap_to_official_vix_is_tested():
    txt = _own_tests_text()
    assert re.search(r"\^VIX|vix-check|median_abs_gap|_vix_check", txt)
