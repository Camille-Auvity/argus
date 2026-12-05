#!/usr/bin/env python3
"""Prepare the files the static (GitHub Pages) build serves to the in-browser engine.

    python scripts/export_static.py                  # -> web/public/engine/
    python scripts/export_static.py --out some/dir

Writes:
  qplat.db       a trimmed copy of the database (latest usable option snapshot per ticker,
                 90 days of news, no personal positions) — the source database is untouched
  argus.zip      the Python sources (qplat/ + api/) unpacked by Pyodide in the browser; byte-identical from one build
                 to the next when the code is unchanged (fixed timestamps), so its hash only moves with the code
  wheels/        the pure-Python wheels the browser installs (fastapi, starlette...), pinned in
                 web/src/engine/pypi-packages.json: the site then needs no PyPI at start-up. Copied from PyPI at build
                 time; if that fails the build goes on and the browser falls back to PyPI (--skip-wheels: offline)
  manifest.json  build metadata (data date, sizes, file hashes) shown by the loading screen; the browser versions
                 argus.zip and qplat.db by their hash
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qplat import config  # noqa: E402
from qplat.data.db import MIN_EXPIRY_SHARE, MIN_QUOTE_SHARE, MIN_TWO_SIDED, USABLE_SNAPSHOT, snapshots_sql  # noqa: E402

NEWS_DAYS = 90
LOG_ROWS = 500
PYPI_PACKAGES = ROOT / "web" / "src" / "engine" / "pypi-packages.json"
ZIP_DATE = (1980, 1, 1, 0, 0, 0)   # earliest date a zip can hold: no checkout time inside the archive


def trimmed_database(source: Path, target: Path) -> dict:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    # sqlite backup API: a consistent copy even if the cron is writing at the same time
    with sqlite3.connect(source) as src, sqlite3.connect(tmp) as dst:
        src.backup(dst)
    con = sqlite3.connect(tmp)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=NEWS_DAYS)).isoformat()
    con.executescript(f"""
        CREATE TEMP TABLE snapshot_stats AS {snapshots_sql()};
        CREATE TEMP TABLE keep_snapshot AS SELECT ticker, {USABLE_SNAPSHOT} AS asof FROM snapshot_stats GROUP BY ticker;
        DELETE FROM option_quotes WHERE NOT EXISTS (
            SELECT 1 FROM keep_snapshot k WHERE k.ticker = option_quotes.ticker AND k.asof = option_quotes.asof);
        DELETE FROM sentiment WHERE news_id IN (SELECT id FROM news WHERE published < '{cutoff}');
        DELETE FROM news WHERE published < '{cutoff}';
        DELETE FROM refresh_log WHERE rowid NOT IN (SELECT rowid FROM refresh_log ORDER BY ts DESC LIMIT {LOG_ROWS});
        DELETE FROM positions;
    """)
    con.commit()
    stats = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
             for t in ("tickers", "spot_prices", "rate_quotes", "option_quotes", "news", "sentiment")}
    stats["data_asof"] = con.execute("SELECT MAX(date) FROM spot_prices").fetchone()[0]
    stats["last_refresh"] = con.execute("SELECT MAX(ts) FROM refresh_log WHERE status='ok' AND job != 'retention'").fetchone()[0]
    stats["warnings"] = option_warnings(con)
    con.execute("VACUUM")
    con.close()
    tmp.replace(target)
    return stats


def option_warnings(con: sqlite3.Connection) -> list[str]:
    """What the published site will lack on options: no chain at all, or a kept snapshot that is one-sided (market
    closed) or incomplete. Printed as GitHub annotations by main(); the build goes on (the site keeps its other pages)."""
    if con.execute("SELECT COUNT(*) FROM option_quotes").fetchone()[0] == 0:
        return ["no option chain in the database: smile, Heston, surface, variance and lesson 1 will answer 404"]
    rows = con.execute("""SELECT s.ticker, s.asof, s.two, s.n_expiries, s.max_expiries, s.n_quotes, s.max_quotes
                          FROM snapshot_stats s JOIN keep_snapshot k ON k.ticker = s.ticker AND k.asof = s.asof
                          ORDER BY s.ticker""").fetchall()
    out = []
    for ticker, asof, two, n_exp, max_exp, n_q, max_q in rows:
        if two < MIN_TWO_SIDED:
            out.append(f"{ticker}: latest option snapshot {asof} has {two:.0%} two-sided quotes (market closed?)")
        if n_exp < MIN_EXPIRY_SHARE * max_exp or n_q < MIN_QUOTE_SHARE * max_q:
            out.append(f"{ticker}: option snapshot {asof} is incomplete ({n_exp}/{max_exp} expiries, {n_q}/{max_q} quotes)")
    return out


def python_sources(target: Path) -> int:
    """Zip qplat/ and api/ with fixed timestamps and permissions: same code, same bytes, same hash."""
    n = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for package in ("qplat", "api"):
            for f in sorted((ROOT / package).rglob("*.py")):
                info = zipfile.ZipInfo(f.relative_to(ROOT).as_posix(), date_time=ZIP_DATE)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o644 << 16
                z.writestr(info, f.read_bytes())
                n += 1
    return n


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def copy_wheels(target: Path) -> tuple[list[str], str | None]:
    """Download the pinned wheels into target/; (file names in the pinned order, None) or ([], reason) on failure."""
    pins = json.loads(PYPI_PACKAGES.read_text())
    target.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:", "--disable-pip-version-check",
           "--timeout", "30", "--dest", str(target), *pins]
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as exc:
        shutil.rmtree(target, ignore_errors=True)
        return [], f"could not copy the wheels ({type(exc).__name__}): the browser will install them from PyPI"
    files = []
    for pin in pins:
        name, version = pin.split("==")
        prefix = f"{name.replace('-', '_').lower()}-{version}-"
        match = [w.name for w in target.glob("*.whl") if w.name.lower().startswith(prefix)]
        if len(match) != 1:
            shutil.rmtree(target, ignore_errors=True)
            return [], f"no single wheel for {pin}: the browser will install them from PyPI"
        files.append(match[0])
    return files, None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", type=Path, default=config.DB_PATH)
    parser.add_argument("--out", type=Path, default=ROOT / "web" / "public" / "engine")
    parser.add_argument("--skip-wheels", action="store_true", help="do not copy the wheels (offline build)")
    args = parser.parse_args()
    if not args.db.exists():
        sys.exit(f"database not found: {args.db} — run scripts/refresh.py --force first")

    out = args.out
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    stats = trimmed_database(args.db, out / "qplat.db")
    n_files = python_sources(out / "argus.zip")
    wheels, wheel_warning = ([], None) if args.skip_wheels else copy_wheels(out / "wheels")
    if wheel_warning:
        stats["warnings"].append(wheel_warning)
    manifest = {
        "built_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        **stats,
        "python_files": n_files,
        "db_bytes": (out / "qplat.db").stat().st_size,
        "zip_bytes": (out / "argus.zip").stat().st_size,
        "zip_hash": file_hash(out / "argus.zip"),
        "db_hash": file_hash(out / "qplat.db"),
        "wheels": wheels,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))
    for w in manifest["warnings"]:
        print(f"::warning::{w}")


if __name__ == "__main__":
    main()
