"""Revue 2026-12-04, lot 2 : chiffres de presentation. Chaque test affirme le comportement ATTENDU."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _test_count() -> int:
    m = re.search(r"export const TEST_COUNT = (\d+);", (ROOT / "web/src/lib/tour.ts").read_text(encoding="utf8"))
    assert m
    return int(m.group(1))


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : PRODUCT.md:22 annonce 'tests (225)' alors que TEST_COUNT = 400")
def test_product_md_line22_test_count_matches_test_count():
    text = (ROOT / "PRODUCT.md").read_text(encoding="utf8")
    m = re.search(r"tests \((\d+)\)", text)
    assert m, "PRODUCT.md ne cite plus de nombre de tests entre parentheses"
    assert int(m.group(1)) == _test_count()


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : PRODUCT.md:46 annonce '225 automated tests' alors que TEST_COUNT = 400")
def test_product_md_line46_test_count_matches_test_count():
    text = (ROOT / "PRODUCT.md").read_text(encoding="utf8")
    m = re.search(r"(\d+) automated tests", text)
    assert m
    assert int(m.group(1)) == _test_count()
