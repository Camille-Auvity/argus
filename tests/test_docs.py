"""Figures shown to visitors (PRODUCT.md, README, reproduced results) stay in line with the test suite."""
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def _test_count() -> int:
    m = re.search(r"export const TEST_COUNT = (\d+);", (ROOT / "web/src/lib/tour.ts").read_text(encoding="utf8"))
    assert m
    return int(m.group(1))


def _own_tests_text() -> str:
    return "\n".join(p.read_text(encoding="utf8") for p in TESTS.glob("test_*.py"))


def test_product_md_line22_test_count_matches_test_count():
    text = (ROOT / "PRODUCT.md").read_text(encoding="utf8")
    m = re.search(r"tests \((\d+)\)", text)
    assert m, "PRODUCT.md ne cite plus de nombre de tests entre parentheses"
    assert int(m.group(1)) == _test_count()


def test_product_md_line46_test_count_matches_test_count():
    text = (ROOT / "PRODUCT.md").read_text(encoding="utf8")
    m = re.search(r"(\d+) automated tests", text)
    assert m
    assert int(m.group(1)) == _test_count()


def test_moreira_muir_announced_figures_are_pinned_by_a_test():
    """Alpha 4,9 % / beta 0,60 / appraisal 0,33 (README, loading screen, reproduced results) are recomputed on the
    frozen Fama-French panel by tests/test_research.py."""
    assert "Tableau I" in (ROOT / "README.md").read_text(encoding="utf8")
    txt = (TESTS / "test_research.py").read_text(encoding="utf8")
    assert re.search(r"approx\(0\.33|approx\(0\.60|approx\(0\.04[89]|approx\(4\.9", txt)


def test_vix_gap_to_official_vix_is_tested():
    """The median gap to ^VIX shown in the reproduced results is recomputed by tests/test_variance.py."""
    txt = _own_tests_text()
    assert re.search(r"\^VIX|vix-check|median_abs_gap|_vix_check", txt)


# Review of 2026-12-04: lines of the reproduced-results table that did not match their test.

def test_readme_longstaff_value_matches_tree():
    from qplat.instruments import AmericanOption
    from qplat.pricers import BinomialTreePricer
    m = re.search(r"Longstaff et Schwartz \(2001\) à (\d+,\d+)", (ROOT / "README.md").read_text(encoding="utf8"))
    assert m, "ligne README introuvable"
    announced = float(m.group(1).replace(",", "."))
    o = AmericanOption(spot=36, strike=40, expiry=1.0, rate=0.06, vol=0.2, option_type="put")
    assert round(BinomialTreePricer(steps=2000).price(o), 2) == announced


def test_rfr_one_year_index_claim_has_a_year_of_published_index():
    src = (ROOT / "web/src/components/ReplicatedResults.tsx").read_text(encoding="utf8")
    assert "one-year index" in src, "formulation absente"
    pub = json.loads((TESTS / "data/rfr_published.json").read_text(encoding="utf8"))["published"]
    for k in ("ESTR", "SOFR"):
        ds = sorted(date.fromisoformat(x) for x in pub[k])
        assert (ds[-1] - ds[0]).days >= 360, k


def test_rfr_test_tolerance_is_the_announced_gap():
    readme = (ROOT / "README.md").read_text(encoding="utf8")
    assert "écart ≤ 5·10⁻⁸" in readme
    tols = [float(x) for x in re.findall(r"abs=(\d+e-8)", (TESTS / "test_rfr.py").read_text(encoding="utf8"))]
    assert tols and max(tols) <= 5e-8

