#!/usr/bin/env python3
"""Carry history built on this machine to the published site.

The online build starts from the database it published last time, so what was computed locally
(a sentiment backfill, the daily volatility surfaces fitted on old option snapshots) never reaches it
on its own. This script writes it to versioned files that the publishing workflow merges in.

    python scripts/seed_history.py export     # local database -> seed/*.json.gz
    python scripts/seed_history.py import     # seed files -> database (used by the workflow)

Import never overwrites: rows already in the database are kept, so the files only fill gaps.

  seed/news_sentiment.json.gz       scored headlines (news + sentiment tables)
  seed/vol_surface_history.json.gz  one fitted volatility surface per ticker and day
"""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qplat import config  # noqa: E402
from qplat.data.db import Database  # noqa: E402

SEED_DIR = ROOT / "seed"
SUMMARY_CHARS = 400   # what the sentiment scorer reads; the rest is not shown either

# file -> {table: (columns, SELECT ... ORDER BY ...)}
SEEDS: dict[str, dict[str, tuple[tuple[str, ...], str]]] = {
    "news_sentiment.json.gz": {
        "news": (("id", "ticker", "published", "title", "publisher", "url", "summary", "source", "fetched_at"),
                 "FROM news n WHERE EXISTS (SELECT 1 FROM sentiment s WHERE s.news_id = n.id) ORDER BY published, id"),
        "sentiment": (("news_id", "model", "score", "label", "rationale", "scored_at"),
                      "FROM sentiment ORDER BY news_id, model"),
    },
    "vol_surface_history.json.gz": {
        "vol_surface_history": (("date", "ticker", "asof", "spot", "atm_1m", "atm_3m", "atm_6m", "atm_1y", "skew_3m",
                                 "rmse", "grid"), "FROM vol_surface_history ORDER BY date, ticker"),
    },
}


def export(db_path: Path, seed_dir: Path = SEED_DIR) -> dict:
    con = sqlite3.connect(db_path)
    seed_dir.mkdir(parents=True, exist_ok=True)
    counts: dict = {}
    for name, tables in SEEDS.items():
        payload = {}
        for table, (cols, rest) in tables.items():
            rows = [list(r) for r in con.execute(f"SELECT {','.join(cols)} {rest}")]
            if table == "news":
                i = cols.index("summary")
                for r in rows:
                    r[i] = r[i][:SUMMARY_CHARS] if r[i] else r[i]
            payload[table] = rows
            counts[table] = len(rows)
        # mtime=0 and no file name: the same rows give the same bytes, so an unchanged export leaves git clean
        with open(seed_dir / name, "wb") as f, gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as z:
            z.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode())
    con.close()
    return counts


def load(db_path: Path, seed_dir: Path = SEED_DIR) -> dict:
    Database(db_path)   # creates the schema on a fresh database
    con = sqlite3.connect(db_path)
    added: dict = {}
    for name, tables in SEEDS.items():
        path = seed_dir / name
        if not path.exists():
            continue
        payload = json.loads(gzip.decompress(path.read_bytes()))
        for table, (cols, _) in tables.items():
            before = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            with con:
                con.executemany(f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                payload.get(table, []))
            added[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] - before
    con.close()
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("export", "import"))
    parser.add_argument("--db", type=Path, default=config.DB_PATH)
    parser.add_argument("--seed-dir", type=Path, default=SEED_DIR)
    args = parser.parse_args()
    if args.action == "export":
        if not args.db.exists():
            sys.exit(f"database not found: {args.db}")
        print(json.dumps(export(args.db, args.seed_dir)))
    else:
        print(json.dumps({"added": load(args.db, args.seed_dir)}))


if __name__ == "__main__":
    main()
