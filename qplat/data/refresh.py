"""Refresh jobs, shared by the scheduler script and the dashboard button."""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from qplat import config
from qplat.core.calendars import EXCHANGE_CALENDAR, is_business_day
from qplat.data import market, news
from qplat.data.db import Database
from qplat.models import surface_history

log = logging.getLogger(__name__)

JOBS = ("info", "prices", "options", "rates", "news", "sentiment")


def market_is_open(now: datetime | None = None, market: config.Market = config.MARKETS["US"]) -> bool:
    """Trading-hours check on the exchange calendar (NYSE / Euronext holidays; half-days count as full days)."""
    now = (now or datetime.now(ZoneInfo(market.tz))).astimezone(ZoneInfo(market.tz))
    if not is_business_day(now.date(), EXCHANGE_CALENDAR[market.name]):
        return False
    return market.open <= now.time() <= market.close


def open_markets(now: datetime | None = None) -> set[str]:
    return {name for name, m in config.MARKETS.items() if market_is_open(now, m)}


def run_jobs(db: Database, tickers: list[str], jobs: tuple[str, ...] = JOBS) -> dict[str, str]:
    """Run each job, logging failures without stopping the others."""
    report: dict[str, str] = {}

    def run(name: str, fn):
        try:
            msg = str(fn())
            db.log(name, "ok", msg)
            report[name] = f"ok: {msg}"
        except Exception as exc:
            log.exception("job %s failed", name)
            db.log(name, "error", repr(exc))
            report[name] = f"error: {exc!r}"

    for t in tickers:
        if "info" in jobs:
            run(f"info:{t}", lambda t=t: market.fetch_ticker_info(db, t) or "updated")
            run(f"fundamentals:{t}", lambda t=t: market.fetch_fundamentals(db, t))
        if "prices" in jobs:
            run(f"prices:{t}", lambda t=t: (market.fetch_spot_history(db, t), market.fetch_intraday_spot(db, t)))
        if "options" in jobs:
            run(f"options:{t}", lambda t=t: market.fetch_option_chain(db, t))
            run(f"surface:{t}", lambda t=t: surface_history.update(db, t))
        if "news" in jobs:
            run(f"news:{t}", lambda t=t: news.fetch_news(db, t))
    if "options" in jobs:
        # retention: intraday snapshots for a week, then one per day (deleted pages are reused, no VACUUM needed)
        run("retention", lambda: {"option_rows_deleted": db.prune_option_snapshots(),
                                  "log_rows_deleted": db.prune_refresh_log()})
    if "rates" in jobs:
        run("rates", lambda: market.fetch_all_curves(db))
        run("factors", lambda: market.fetch_ff_factors(db))
        run("short_rates", lambda: market.fetch_short_rates(db))
        run("overnight", lambda: market.fetch_overnight(db))
        run("shiller", lambda: market.fetch_shiller(db))
    if "sentiment" in jobs:
        from qplat.data.sentiment import SentimentScorer

        run("sentiment", lambda: SentimentScorer().score_pending(db))
    return report
