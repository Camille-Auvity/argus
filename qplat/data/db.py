"""SQLite storage. Fetchers write here; the dashboard only reads.

Schema was designed from what the pricers consume: spot + dividend yield +
realised vol (equity derivatives), option chains (implied-vol smile),
Treasury par yields (curve bootstrap), news + LLM sentiment.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator

import pandas as pd

from qplat import config

# Yahoo Finance sets bid and ask to 0 while the US market is closed: a snapshot taken then has last prices only and
# cannot be priced from (no mid, no implied vol). A snapshot is usable when at least half of its quotes are two-sided.
MIN_TWO_SIDED = 0.5
TWO_SIDED_SHARE = "AVG(CASE WHEN bid > 0 AND ask > 0 THEN 1.0 ELSE 0.0 END)"
# A download cut short (one expiry, a few strikes) can be fully two-sided: a snapshot must also be complete, with at
# least half the expiries and a quarter of the quotes of the largest snapshot of the same ticker in the window read.
# Stored chains have 8 or 9 expiries; their smallest snapshot holds 42 % of the quotes of the largest.
MIN_EXPIRY_SHARE = 0.5
MIN_QUOTE_SHARE = 0.25
_COMPLETE = f"(n_expiries >= {MIN_EXPIRY_SHARE} * max_expiries AND n_quotes >= {MIN_QUOTE_SHARE} * max_quotes)"
# per (ticker, group): the latest usable and complete snapshot; else the latest complete one; else the latest one
USABLE_SNAPSHOT = (f"COALESCE(MAX(CASE WHEN two >= {MIN_TWO_SIDED} AND {_COMPLETE} THEN asof END), "
                   f"MAX(CASE WHEN {_COMPLETE} THEN asof END), MAX(asof))")


def snapshots_sql(where: str = "1") -> str:
    """One row per option snapshot (ticker, asof) with its share of two-sided quotes, its size, and the size of the
    ticker's largest snapshot among those selected by `where`, as a subquery."""
    per_snapshot = (f"SELECT ticker, asof, {TWO_SIDED_SHARE} AS two, COUNT(DISTINCT expiry) AS n_expiries, "
                    f"COUNT(*) AS n_quotes FROM option_quotes WHERE {where} GROUP BY ticker, asof")
    return (f"SELECT *, MAX(n_expiries) OVER (PARTITION BY ticker) AS max_expiries, "
            f"MAX(n_quotes) OVER (PARTITION BY ticker) AS max_quotes FROM ({per_snapshot})")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickers (
    ticker TEXT PRIMARY KEY,
    name TEXT,
    sector TEXT,
    dividend_yield REAL,          -- annual, as a fraction
    currency TEXT,
    updated_at TEXT,
    -- balance sheet (structural credit model), in financial_currency, refreshed weekly
    shares_outstanding REAL,
    short_term_debt REAL,
    long_term_debt REAL,
    total_debt REAL,
    cash REAL,
    financial_currency TEXT,
    fundamentals_at TEXT
);
CREATE TABLE IF NOT EXISTS spot_prices (
    ticker TEXT NOT NULL,
    date TEXT NOT NULL,           -- YYYY-MM-DD (daily close) or ISO timestamp (intraday)
    close REAL NOT NULL,
    PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS rate_quotes (
    asof TEXT NOT NULL,           -- observation date YYYY-MM-DD
    tenor_years REAL NOT NULL,
    rate REAL NOT NULL,           -- as a fraction
    source TEXT NOT NULL,
    currency TEXT NOT NULL DEFAULT 'USD',
    quote_type TEXT NOT NULL DEFAULT 'par',  -- 'par' (bond-equivalent par yield) or 'zero' (continuous)
    PRIMARY KEY (asof, tenor_years, source)
);
CREATE TABLE IF NOT EXISTS option_quotes (
    asof TEXT NOT NULL,           -- snapshot timestamp (UTC, minute)
    ticker TEXT NOT NULL,
    expiry TEXT NOT NULL,         -- YYYY-MM-DD
    strike REAL NOT NULL,
    option_type TEXT NOT NULL,    -- call / put
    bid REAL, ask REAL, last REAL,
    volume REAL, open_interest REAL,
    vendor_iv REAL,
    spot REAL,
    PRIMARY KEY (asof, ticker, expiry, strike, option_type)
);
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY,
    ticker TEXT NOT NULL,
    published TEXT,               -- ISO UTC
    title TEXT NOT NULL,
    publisher TEXT,
    url TEXT,
    summary TEXT,
    source TEXT,
    fetched_at TEXT
);
CREATE TABLE IF NOT EXISTS sentiment (
    news_id TEXT NOT NULL REFERENCES news(id),
    model TEXT NOT NULL,
    score REAL NOT NULL,          -- -1 (very negative) .. +1 (very positive)
    label TEXT NOT NULL,
    rationale TEXT,
    scored_at TEXT,
    PRIMARY KEY (news_id, model)
);
CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book TEXT NOT NULL DEFAULT 'Principal',
    kind TEXT NOT NULL,           -- equity / option / barrier / autocall / bond / future
    ticker TEXT,
    quantity REAL NOT NULL,
    params TEXT NOT NULL,         -- JSON contract terms
    entry_price REAL,             -- per unit, instrument currency
    label TEXT,
    created_at TEXT
);
CREATE TABLE IF NOT EXISTS refresh_log (
    ts TEXT NOT NULL,
    job TEXT NOT NULL,
    status TEXT NOT NULL,
    message TEXT
);
CREATE TABLE IF NOT EXISTS factor_returns (
    date TEXT PRIMARY KEY,        -- YYYY-MM-DD
    mkt_rf REAL, smb REAL, hml REAL, rmw REAL, cma REAL, mom REAL, rf REAL   -- daily simple returns, fractions
);
CREATE TABLE IF NOT EXISTS short_rates (
    series TEXT NOT NULL,         -- USD_3M (Treasury bill, bond-equivalent) or EUR_3M (ECB AAA zero, continuous)
    date TEXT NOT NULL,           -- YYYY-MM-DD
    rate REAL NOT NULL,           -- fraction
    PRIMARY KEY (series, date)
);
CREATE TABLE IF NOT EXISTS overnight_fixings (
    index_name TEXT NOT NULL,     -- ESTR (ECB) or SOFR (New York Fed)
    date TEXT NOT NULL,           -- YYYY-MM-DD: the business day the rate applies to (published the next one)
    rate REAL NOT NULL,           -- fraction, simple ACT/360
    PRIMARY KEY (index_name, date)
);
CREATE TABLE IF NOT EXISTS overnight_published (
    index_name TEXT NOT NULL,     -- ESTR or SOFR
    date TEXT NOT NULL,           -- publication date of the compounded value
    kind TEXT NOT NULL,           -- INDEX, or the compounded average: 1W, 1M, 3M, 6M, 12M (ECB), 30D, 90D, 180D (NY Fed)
    value REAL NOT NULL,          -- index level, or average in fraction
    PRIMARY KEY (index_name, date, kind)
);
CREATE TABLE IF NOT EXISTS shiller_monthly (
    month TEXT PRIMARY KEY,       -- YYYY-MM (Shiller: monthly average of daily S&P composite closes)
    price REAL NOT NULL,          -- S&P composite index
    dividend REAL,                -- dividends per share, trailing twelve months (index units)
    earnings REAL,                -- earnings per share, trailing twelve months
    cpi REAL,
    gs10 REAL                     -- 10-year Treasury yield, fraction
);
CREATE TABLE IF NOT EXISTS vol_surface_history (
    date TEXT NOT NULL,           -- YYYY-MM-DD (UTC) of the snapshot: the last one of the day
    ticker TEXT NOT NULL,
    asof TEXT NOT NULL,           -- option snapshot timestamp used
    spot REAL,
    atm_1m REAL,                  -- implied vol at the forward (k = 0), constant maturity
    atm_3m REAL,
    atm_6m REAL,
    atm_1y REAL,
    skew_3m REAL,                 -- 3-month vol at K/F = 0.9 minus vol at K/F = 1.1
    rmse REAL,                    -- mean SVI fit error over the expiries (implied vol)
    grid TEXT,                    -- JSON: implied vol on a fixed K/F x maturity grid (null outside the quoted range)
    PRIMARY KEY (date, ticker)
);
CREATE INDEX IF NOT EXISTS idx_news_ticker ON news(ticker, published);
CREATE INDEX IF NOT EXISTS idx_opt_ticker ON option_quotes(ticker, asof);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: Path | str = config.DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA)
            self._migrate(con)

    @staticmethod
    def _migrate(con: sqlite3.Connection) -> None:
        """Add columns introduced after the first release to existing databases."""
        added = {
            "tickers": [("currency", "TEXT"), ("shares_outstanding", "REAL"), ("short_term_debt", "REAL"),
                        ("long_term_debt", "REAL"), ("total_debt", "REAL"), ("cash", "REAL"),
                        ("financial_currency", "TEXT"), ("fundamentals_at", "TEXT")],
            "rate_quotes": [("currency", "TEXT NOT NULL DEFAULT 'USD'"), ("quote_type", "TEXT NOT NULL DEFAULT 'par'")],
        }
        for table, columns in added.items():
            existing = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
            for name, decl in columns:
                if name not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    # --- writes ---------------------------------------------------------------

    def _upsert(self, table: str, rows: Iterable[dict]) -> int:
        rows = list(rows)
        if not rows:
            return 0
        # rows may carry different column sets (omitted columns take their SQL default)
        by_cols: dict[tuple[str, ...], list[dict]] = {}
        for r in rows:
            by_cols.setdefault(tuple(r), []).append(r)
        with self.connect() as con:
            for cols, group in by_cols.items():
                sql = f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
                con.executemany(sql, [tuple(r[c] for c in cols) for r in group])
        return len(rows)

    def upsert_ticker(self, **row) -> None:
        """Insert or update only the given columns (info and balance sheet are refreshed separately)."""
        row = {**row, "updated_at": utc_now()}
        cols = list(row)
        updates = ",".join(f"{c}=excluded.{c}" for c in cols if c != "ticker")
        with self.connect() as con:
            con.execute(f"INSERT INTO tickers ({','.join(cols)}) VALUES ({','.join('?' * len(cols))}) "
                        f"ON CONFLICT(ticker) DO UPDATE SET {updates}", tuple(row.values()))

    def upsert_spots(self, rows: Iterable[dict]) -> int:
        return self._upsert("spot_prices", rows)

    def upsert_rates(self, rows: Iterable[dict]) -> int:
        return self._upsert("rate_quotes", rows)

    def upsert_options(self, rows: Iterable[dict]) -> int:
        return self._upsert("option_quotes", rows)

    def insert_news(self, rows: Iterable[dict]) -> int:
        """Insert new articles only (keeps first fetch time); returns rows inserted."""
        rows = list(rows)
        if not rows:
            return 0
        cols = list(rows[0])
        sql = f"INSERT OR IGNORE INTO news ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        with self.connect() as con:
            before = con.total_changes
            con.executemany(sql, [tuple(r[c] for c in cols) for r in rows])
            return con.total_changes - before

    def upsert_sentiment(self, rows: Iterable[dict]) -> int:
        return self._upsert("sentiment", rows)

    def log(self, job: str, status: str, message: str = "") -> None:
        self._upsert("refresh_log", [{"ts": utc_now(), "job": job, "status": status, "message": message[:2000]}])

    # --- reads ----------------------------------------------------------------

    # --- Fama-French factors (research) ---------------------------------------------

    FACTOR_COLUMNS = ("mkt_rf", "smb", "hml", "rmw", "cma", "mom", "rf")

    def upsert_factors(self, frame: pd.DataFrame) -> int:
        """frame indexed by date (YYYY-MM-DD) with any of FACTOR_COLUMNS; existing dates are updated column-wise."""
        cols = [c for c in self.FACTOR_COLUMNS if c in frame.columns]
        if frame.empty or not cols:
            return 0
        rows = [(d, *[None if pd.isna(v) else float(v) for v in vals]) for d, vals in zip(frame.index, frame[cols].to_numpy())]
        updates = ",".join(f"{c}=COALESCE(excluded.{c}, factor_returns.{c})" for c in cols)
        with self.connect() as con:
            con.executemany(f"INSERT INTO factor_returns (date,{','.join(cols)}) VALUES (?{',?' * len(cols)}) "
                            f"ON CONFLICT(date) DO UPDATE SET {updates}", rows)
        return len(rows)

    def factors(self) -> pd.DataFrame:
        df = self.query("SELECT * FROM factor_returns ORDER BY date")
        return df.set_index("date") if not df.empty else df

    # --- short-rate histories (Vasicek lab) ---------------------------------------------

    def upsert_short_rates(self, rows: Iterable[dict]) -> int:
        return self._upsert("short_rates", rows)

    def short_rates(self, series: str) -> pd.Series:
        df = self.query("SELECT date, rate FROM short_rates WHERE series=? ORDER BY date", (series,))
        return df.set_index("date")["rate"] if not df.empty else pd.Series(dtype=float)

    # --- overnight rates (post-LIBOR block) -----------------------------------------------

    def upsert_overnight(self, rows: Iterable[dict]) -> int:
        return self._upsert("overnight_fixings", rows)

    def upsert_overnight_published(self, rows: Iterable[dict]) -> int:
        return self._upsert("overnight_published", rows)

    def overnight(self, index_name: str) -> pd.Series:
        """Daily fixings, indexed by date (YYYY-MM-DD), as fractions."""
        df = self.query("SELECT date, rate FROM overnight_fixings WHERE index_name=? ORDER BY date", (index_name,))
        return df.set_index("date")["rate"] if not df.empty else pd.Series(dtype=float)

    def overnight_published(self, index_name: str) -> pd.DataFrame:
        """Published compounded values: one column per kind, indexed by date."""
        df = self.query("SELECT date, kind, value FROM overnight_published WHERE index_name=? ORDER BY date", (index_name,))
        return df.pivot(index="date", columns="kind", values="value") if not df.empty else pd.DataFrame()

    # --- Shiller long-run S&P data (predictive-regression lab) ---------------------------

    def upsert_shiller(self, rows: Iterable[dict]) -> int:
        return self._upsert("shiller_monthly", rows)

    def shiller(self) -> pd.DataFrame:
        df = self.query("SELECT * FROM shiller_monthly ORDER BY month")
        return df.set_index("month") if not df.empty else df

    def upsert_vol_surface(self, rows: Iterable[dict]) -> int:
        return self._upsert("vol_surface_history", rows)

    def vol_surface_history(self, ticker: str) -> pd.DataFrame:
        return self.query("SELECT * FROM vol_surface_history WHERE ticker=? ORDER BY date", (ticker,))

    def query(self, sql: str, params: tuple = ()) -> pd.DataFrame:
        with self.connect() as con:
            return pd.read_sql_query(sql, con, params=params)

    def tickers(self) -> pd.DataFrame:
        return self.query("SELECT * FROM tickers ORDER BY ticker")

    def spot_history(self, ticker: str) -> pd.DataFrame:
        df = self.query("SELECT date, close FROM spot_prices WHERE ticker=? ORDER BY date", (ticker,))
        df["date"] = pd.to_datetime(df["date"], utc=True, format="mixed")
        return df

    def latest_spot(self, ticker: str) -> float | None:
        df = self.query("SELECT close FROM spot_prices WHERE ticker=? ORDER BY date DESC LIMIT 1", (ticker,))
        return None if df.empty else float(df.iloc[0, 0])

    # preferred source first; a lower-ranked source is used only if the preferred ones have no data
    # or are more than STALE_DAYS older than it (a source that silently stopped updating)
    RATE_SOURCES = {"USD": ("Treasury", "FRED", "yfinance"), "EUR": ("ECB",)}
    STALE_DAYS = 5

    def rate_source(self, currency: str = "USD") -> str | None:
        last = {}
        for source in self.RATE_SOURCES.get(currency, ()):
            d = self.query("SELECT MAX(asof) AS d FROM rate_quotes WHERE source=? AND currency=?",
                           (source, currency))["d"].iloc[0]
            if d:
                last[source] = pd.Timestamp(d)
        if not last:
            return None
        newest = max(last.values())
        return next(s for s in self.RATE_SOURCES[currency]
                    if s in last and (newest - last[s]).days <= self.STALE_DAYS)

    def latest_rates(self, currency: str = "USD") -> pd.DataFrame:
        source = self.rate_source(currency)
        if source is None:
            return self.query("SELECT * FROM rate_quotes WHERE 0")
        return self.query(
            """SELECT * FROM rate_quotes WHERE source=? AND currency=?
               AND asof=(SELECT MAX(asof) FROM rate_quotes WHERE source=? AND currency=?)
               ORDER BY tenor_years""",
            (source, currency, source, currency),
        )

    def rate_history(self, currency: str = "USD") -> pd.DataFrame:
        source = self.rate_source(currency) or ""
        return self.query("SELECT * FROM rate_quotes WHERE currency=? AND source=? ORDER BY asof, tenor_years",
                          (currency, source))

    def latest_option_asof(self, ticker: str) -> str | None:
        """Time of the latest usable option snapshot (two-sided and complete, see USABLE_SNAPSHOT)."""
        d = self.query(f"SELECT {USABLE_SNAPSHOT} AS asof FROM ({snapshots_sql('ticker=?')})", (ticker,))
        return None if d.empty else d["asof"].iloc[0]

    def latest_option_chain(self, ticker: str) -> pd.DataFrame:
        return self.query("SELECT * FROM option_quotes WHERE ticker=? AND asof=?", (ticker, self.latest_option_asof(ticker)))

    def news_with_sentiment(self, ticker: str | None = None, limit: int = 200) -> pd.DataFrame:
        where, params = ("WHERE n.ticker=?", (ticker,)) if ticker else ("", ())
        return self.query(
            f"""SELECT n.*, s.score, s.label, s.rationale, s.model
                FROM news n LEFT JOIN sentiment s ON s.news_id = n.id
                {where} ORDER BY n.published DESC LIMIT {int(limit)}""",
            params,
        )

    def unscored_news(self, model: str, limit: int = 100, max_age_days: float | None = 7) -> pd.DataFrame:
        """Newest unscored headlines; older ones are skipped so a backlog never turns into a large bill."""
        from datetime import timedelta

        since = "" if max_age_days is None else (
            datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        return self.query(
            """SELECT n.* FROM news n
               WHERE NOT EXISTS (SELECT 1 FROM sentiment s WHERE s.news_id = n.id AND s.model = ?)
                 AND COALESCE(n.published, n.fetched_at) >= ?
               ORDER BY n.published DESC LIMIT ?""",
            (model, since, limit),
        )

    # --- positions -----------------------------------------------------------------

    def add_position(self, kind: str, quantity: float, params: dict, ticker: str | None = None,
                     entry_price: float | None = None, book: str = "Principal", label: str = "") -> int:
        import json

        with self.connect() as con:
            cur = con.execute(
                "INSERT INTO positions (book, kind, ticker, quantity, params, entry_price, label, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (book, kind, ticker, quantity, json.dumps(params), entry_price, label, utc_now()))
            return int(cur.lastrowid)

    def positions(self) -> list[dict]:
        import json

        df = self.query("SELECT * FROM positions ORDER BY id")
        rows = df.to_dict("records")
        for r in rows:
            r["params"] = json.loads(r["params"])
            r["entry_price"] = None if pd.isna(r["entry_price"]) else float(r["entry_price"])
            r["ticker"] = None if r["ticker"] is None or (isinstance(r["ticker"], float) and pd.isna(r["ticker"])) else r["ticker"]
        return rows

    def update_position_params(self, position_id: int, params: dict) -> int:
        import json

        with self.connect() as con:
            return con.execute("UPDATE positions SET params=? WHERE id=?", (json.dumps(params), position_id)).rowcount

    def delete_position(self, position_id: int) -> int:
        with self.connect() as con:
            return con.execute("DELETE FROM positions WHERE id=?", (position_id,)).rowcount

    def clear_positions(self) -> int:
        with self.connect() as con:
            return con.execute("DELETE FROM positions").rowcount

    # --- retention -----------------------------------------------------------------

    def prune_option_snapshots(self, keep_days: int = 7) -> int:
        """Keep every option snapshot of the last `keep_days`; before that, only the last usable one of each day
        per ticker (a full daily history stays available). Returns the number of rows deleted."""
        from datetime import timedelta

        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
        with self.connect() as con:
            con.execute("DROP TABLE IF EXISTS temp.keep_snapshots")
            con.execute(f"""CREATE TEMP TABLE keep_snapshots AS
                            SELECT ticker, {USABLE_SNAPSHOT} AS asof FROM ({snapshots_sql('asof < ?')})
                            GROUP BY ticker, substr(asof, 1, 10)""", (cutoff,))
            deleted = con.execute("""DELETE FROM option_quotes WHERE asof < ? AND NOT EXISTS (
                                         SELECT 1 FROM keep_snapshots k
                                         WHERE k.ticker = option_quotes.ticker AND k.asof = option_quotes.asof)""",
                                  (cutoff,)).rowcount
            con.execute("DROP TABLE temp.keep_snapshots")
        return deleted

    def prune_refresh_log(self, keep_days: int = 90) -> int:
        from datetime import timedelta

        cutoff = (datetime.now(timezone.utc) - timedelta(days=keep_days)).isoformat()
        with self.connect() as con:
            return con.execute("DELETE FROM refresh_log WHERE ts < ?", (cutoff,)).rowcount

    def vacuum(self) -> None:
        """Give the freed space back to the disk (rewrites the file; run occasionally, not every refresh)."""
        con = sqlite3.connect(self.path)
        try:
            con.execute("VACUUM")
        finally:
            con.close()

    def refresh_log(self, limit: int = 50) -> pd.DataFrame:
        return self.query("SELECT * FROM refresh_log ORDER BY ts DESC LIMIT ?", (limit,))

    # housekeeping jobs succeed without fetching anything: they say nothing about the age of the data
    HOUSEKEEPING_JOBS = ("retention",)

    def last_successful_refresh(self) -> str | None:
        """Time of the last data job that succeeded: a failed job (a source blocking the runner) must not make
        stale data look fresh."""
        marks = ",".join("?" * len(self.HOUSEKEEPING_JOBS))
        df = self.query(f"SELECT MAX(ts) AS ts FROM refresh_log WHERE status='ok' AND job NOT IN ({marks})",
                        self.HOUSEKEEPING_JOBS)
        return None if df.empty else df.ts.iloc[0]
