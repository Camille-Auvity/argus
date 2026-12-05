#!/usr/bin/env python3
"""Check that a downloaded database is a sound Argus database before the publish workflow builds on it.

    python scripts/check_database.py data/qplat.db

Exit 1, with a GitHub annotation, when the file is not SQLite (an HTML error page saved as qplat.db), fails SQLite's
quick_check, or has no price history: the run then stops and the site already online stays unchanged
(.github/workflows/pages.yml). Prints the row counts otherwise.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

REQUIRED = ("tickers", "spot_prices", "rate_quotes", "option_quotes", "news", "refresh_log")


def check(path: Path) -> dict[str, int]:
    """Row count per required table; ValueError if the database cannot be built on."""
    if not path.exists() or path.stat().st_size == 0:
        raise ValueError(f"{path} is missing or empty")
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise ValueError(f"{path} is not a SQLite database (error page saved instead?)")
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        status = con.execute("PRAGMA quick_check").fetchone()[0]
        if status != "ok":
            raise ValueError(f"{path} is corrupt: {status}")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = [t for t in REQUIRED if t not in tables]
        if missing:
            raise ValueError(f"{path} lacks the tables {', '.join(missing)}")
        counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in REQUIRED}
    finally:
        con.close()
    if counts["spot_prices"] == 0:
        raise ValueError(f"{path} has no price history")
    return counts


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("data/qplat.db")
    try:
        counts = check(path)
    except ValueError as exc:
        print(f"::error::{exc}: publication stopped, the site online is unchanged.")
        sys.exit(1)
    print(", ".join(f"{t}: {n}" for t, n in counts.items()))


if __name__ == "__main__":
    main()
