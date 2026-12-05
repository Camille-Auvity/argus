"""Publication to GitHub Pages: which option snapshot is published, what the export warns about, and the check of the
database restored by the workflow (scripts/export_static.py, scripts/check_database.py, revue 2026-12-04 bug 22)."""

import math
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest
from scipy.stats import norm

from qplat.data.db import Database

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.check_database import check  # noqa: E402
from scripts.export_static import trimmed_database  # noqa: E402

FULL, PARTIAL = "2026-12-03T20:45:00+00:00", "2026-12-04T21:00:00+00:00"
EXPIRIES = ("2027-01-15", "2027-03-19", "2027-06-18")


def _bs(spot, k, t, r, sig, kind):
    d1 = (math.log(spot / k) + (r + 0.5 * sig * sig) * t) / (sig * math.sqrt(t))
    d2 = d1 - sig * math.sqrt(t)
    if kind == "call":
        return spot * norm.cdf(d1) - k * math.exp(-r * t) * norm.cdf(d2)
    return k * math.exp(-r * t) * norm.cdf(-d2) - spot * norm.cdf(-d1)


def _rows(asof, expiries, strikes, kinds=("call", "put"), ticker="SPY", two_sided=True):
    out = []
    for e in expiries:
        days = (date.fromisoformat(e) - date.fromisoformat(asof[:10])).days
        for k in strikes:
            for kind in kinds:
                p = _bs(100.0, k, days / 365, 0.02, 0.2, kind)
                out.append(dict(asof=asof, ticker=ticker, expiry=e, strike=float(k), option_type=kind,
                                bid=p * 0.99 if two_sided else 0.0, ask=p * 1.01 if two_sided else 0.0, last=p,
                                volume=10.0, open_interest=10.0, vendor_iv=0.2, spot=100.0))
    return out


def _db_with_partial_snapshot(tmp_path):
    """A complete snapshot (3 expiries, 9 strikes, calls and puts) then, later, a partial one (one expiry, 3 ITM
    strikes, calls only) whose quotes are all two-sided: the download was cut short."""
    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(FULL, EXPIRIES, range(80, 125, 5)))
    db.upsert_options(_rows(PARTIAL, EXPIRIES[:1], (70, 75, 80), kinds=("call",)))
    return db


def _published_snapshots(tmp_path):
    stats = trimmed_database(tmp_path / "qplat.db", tmp_path / "out" / "qplat.db")
    con = sqlite3.connect(tmp_path / "out" / "qplat.db")
    kept = {r[0] for r in con.execute("SELECT DISTINCT asof FROM option_quotes")}
    con.close()
    return kept, stats


# ----------------------------------------------------------------------------- which snapshot (bug 22)

def test_partial_snapshot_does_not_replace_complete_one(tmp_path):
    """Two-sided share alone (MIN_TWO_SIDED) let a later partial snapshot win: smile at 0 expiries, Heston, surface,
    variance and lesson 1 in 422. A snapshot must also hold half the expiries and a quarter of the quotes."""
    db = _db_with_partial_snapshot(tmp_path)
    assert db.latest_option_asof("SPY") == FULL


def test_export_keeps_the_complete_snapshot(tmp_path):
    _db_with_partial_snapshot(tmp_path)
    kept, stats = _published_snapshots(tmp_path)
    assert kept == {FULL}
    assert stats["warnings"] == []


def test_later_complete_snapshot_still_wins(tmp_path):
    db = _db_with_partial_snapshot(tmp_path)
    later = "2026-12-05T20:45:00+00:00"
    db.upsert_options(_rows(later, EXPIRIES, range(80, 125, 5)))
    assert db.latest_option_asof("SPY") == later


def test_partial_snapshot_is_used_when_it_is_the_only_one(tmp_path):
    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(PARTIAL, EXPIRIES[:1], (70, 75, 80), kinds=("call",)))
    assert db.latest_option_asof("SPY") == PARTIAL


# ----------------------------------------------------------------------------- export warnings

def test_export_warns_when_there_is_no_option_chain(tmp_path):
    Database(tmp_path / "qplat.db")
    kept, stats = _published_snapshots(tmp_path)
    assert kept == set()
    assert len(stats["warnings"]) == 1 and "no option chain" in stats["warnings"][0]


def test_export_warns_on_a_one_sided_snapshot(tmp_path):
    """Market closed at every download: bid = ask = 0, the snapshot is kept (nothing better) and flagged."""
    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(FULL, EXPIRIES, range(80, 125, 5), two_sided=False))
    kept, stats = _published_snapshots(tmp_path)
    assert kept == {FULL}
    assert len(stats["warnings"]) == 1 and "0% two-sided" in stats["warnings"][0]


# ----------------------------------------------------------------------------- database restored by the workflow

def test_check_database_accepts_a_database_with_prices(tmp_path):
    db = Database(tmp_path / "qplat.db")
    db.upsert_spots([{"ticker": "SPY", "date": "2026-12-04", "close": 600.0}])
    assert check(tmp_path / "qplat.db")["spot_prices"] == 1


@pytest.mark.parametrize("content, message", [
    (b"", "missing or empty"),
    (b"<!DOCTYPE html><html><body>Rate limited</body></html>", "not a SQLite database"),
])
def test_check_database_rejects_a_bad_download(tmp_path, content, message):
    path = tmp_path / "qplat.db"
    path.write_bytes(content)
    with pytest.raises(ValueError, match=message):
        check(path)


def test_check_database_rejects_a_database_without_prices(tmp_path):
    Database(tmp_path / "qplat.db")
    with pytest.raises(ValueError, match="no price history"):
        check(tmp_path / "qplat.db")


# ----------------------------------------------------------------------------- engine files (revue 2026-12-04, partie 5)

def test_python_sources_zip_is_byte_identical_when_the_code_is_unchanged(tmp_path):
    """The browser versions argus.zip by its hash: an hourly data refresh must not change it (R4)."""
    import os
    import time

    from scripts.export_static import ROOT, file_hash, python_sources

    python_sources(tmp_path / "a.zip")
    some_file = ROOT / "qplat" / "__init__.py"
    stat = some_file.stat()
    os.utime(some_file, (stat.st_atime, time.time()))   # a fresh checkout: new mtimes, same code
    try:
        python_sources(tmp_path / "b.zip")
    finally:
        os.utime(some_file, (stat.st_atime, stat.st_mtime))
    assert file_hash(tmp_path / "a.zip") == file_hash(tmp_path / "b.zip")


def test_wheel_copy_failure_falls_back_to_pypi_without_stopping_the_build(tmp_path, monkeypatch):
    """No network at build time: no wheels in the manifest (the browser then uses PyPI) and a warning, not a crash."""
    import subprocess

    import scripts.export_static as export

    def offline(*args, **kwargs):
        raise subprocess.CalledProcessError(1, args[0])

    monkeypatch.setattr(export.subprocess, "run", offline)
    files, warning = export.copy_wheels(tmp_path / "wheels")
    assert files == [] and "PyPI" in warning
    assert not (tmp_path / "wheels").exists()


def test_wheel_copy_lists_one_file_per_pin_in_the_pinned_order(tmp_path, monkeypatch):
    """The worker installs manifest.wheels only if there is exactly one wheel per pinned package."""
    import json

    import scripts.export_static as export

    pins = json.loads(export.PYPI_PACKAGES.read_text())

    def fake_download(cmd, **kwargs):
        dest = Path(cmd[cmd.index("--dest") + 1])
        for pin in reversed(pins):
            name, version = pin.split("==")
            (dest / f"{name.replace('-', '_')}-{version}-py3-none-any.whl").write_bytes(b"")

    monkeypatch.setattr(export.subprocess, "run", fake_download)
    files, warning = export.copy_wheels(tmp_path / "wheels")
    assert warning is None
    assert [f.split("-")[0] for f in files] == [p.split("==")[0].replace("-", "_") for p in pins]
