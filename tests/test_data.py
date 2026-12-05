import json
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from qplat.data.db import Database, utc_now
from qplat import config
from qplat.data.market import curve_from_par_yields, curve_from_quotes, realized_vol
from qplat.data.refresh import market_is_open, open_markets
from qplat.data.sentiment import SentimentScorer, aggregate_sentiment


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.db")


def _news(i, ticker="AAPL"):
    return {"id": f"n{i}", "ticker": ticker, "published": utc_now(), "title": f"headline {i}",
            "publisher": "x", "url": f"https://example.com/{i}", "summary": "", "source": "test",
            "fetched_at": utc_now()}


def test_spots_and_rates_round_trip(db):
    db.upsert_spots([{"ticker": "AAPL", "date": "2026-10-08", "close": 100.0},
                     {"ticker": "AAPL", "date": "2026-10-09", "close": 101.0}])
    assert db.latest_spot("AAPL") == 101.0
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": 1.0, "rate": 0.04, "source": "FRED"},
                     {"asof": "2026-10-09", "tenor_years": 1.0, "rate": 0.05, "source": "FRED"},
                     {"asof": "2026-10-09", "tenor_years": 1.0, "rate": 0.02, "source": "ECB",
                      "currency": "EUR", "quote_type": "zero"}])
    assert db.latest_rates("USD").rate.tolist() == [0.05]
    assert db.latest_rates("EUR").quote_type.tolist() == ["zero"]
    assert db.latest_rates("JPY").empty


def test_usd_fallback_source_used_only_without_fred(db):
    db.upsert_rates([{"asof": "2026-10-10", "tenor_years": 10.0, "rate": 0.05, "source": "yfinance"}])
    assert db.latest_rates("USD").source.tolist() == ["yfinance"]
    db.upsert_rates([{"asof": "2026-10-08", "tenor_years": 10.0, "rate": 0.04, "source": "FRED"}])
    assert db.latest_rates("USD").source.tolist() == ["FRED"]


def test_stale_preferred_source_is_skipped(db):
    # a source that stopped updating (FRED timing out) gives way to a fresher one after a few days
    db.upsert_rates([{"asof": "2026-11-04", "tenor_years": 10.0, "rate": 0.04, "source": "FRED"},
                     {"asof": "2026-11-25", "tenor_years": 10.0, "rate": 0.05, "source": "yfinance"}])
    assert db.latest_rates("USD").source.tolist() == ["yfinance"]
    db.upsert_rates([{"asof": "2026-11-24", "tenor_years": 10.0, "rate": 0.048, "source": "Treasury"}])
    assert db.latest_rates("USD").source.tolist() == ["Treasury"]
    assert set(db.rate_history("USD").source) == {"Treasury"}


def test_short_rates_round_trip(db):
    db.upsert_short_rates([{"series": "USD_3M", "date": "2026-01-02", "rate": 0.04},
                           {"series": "USD_3M", "date": "2026-01-05", "rate": 0.041}])
    s = db.short_rates("USD_3M")
    assert s.index.tolist() == ["2026-01-02", "2026-01-05"] and s.iloc[-1] == 0.041
    assert db.short_rates("EUR_3M").empty


def test_migration_adds_columns_to_old_database(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE rate_quotes (asof TEXT, tenor_years REAL, rate REAL, source TEXT, "
                "PRIMARY KEY (asof, tenor_years, source))")
    con.execute("INSERT INTO rate_quotes VALUES ('2026-01-01', 1.0, 0.04, 'FRED')")
    con.commit()
    con.close()
    old = Database(path).latest_rates("USD")
    assert old.currency.tolist() == ["USD"] and old.quote_type.tolist() == ["par"]


def test_news_insert_is_idempotent(db):
    assert db.insert_news([_news(1), _news(2)]) == 2
    assert db.insert_news([_news(1), _news(3)]) == 1


class FakeClient:
    """Mimics client.beta.messages.create and records the request."""

    def __init__(self, scores):
        self.scores = scores
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        items = [{"id": k, "score": v, "label": "positive", "rationale": "r"} for k, v in self.scores.items()]
        items.append({"id": "unknown", "score": 0.1, "label": "neutral", "rationale": "ignored"})
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps({"items": items}))])


def test_sentiment_scoring_pipeline(db):
    db.insert_news([_news(1), _news(2)])
    client = FakeClient({"n1": 0.6, "n2": 3.0})  # out-of-range score gets clipped
    scorer = SentimentScorer(model="test-model", client=client)
    assert scorer.score_pending(db) == 2
    assert scorer.score_pending(db) == 0  # nothing left to score
    req = client.calls[0]
    assert req["output_config"]["format"]["type"] == "json_schema"
    news = db.news_with_sentiment("AAPL").set_index("id")
    assert news.loc["n2", "score"] == 1.0
    agg = aggregate_sentiment(news.reset_index())
    assert agg.loc[0, "sentiment"] == pytest.approx(0.8)


def test_sentiment_refusal_raises(db):
    client = FakeClient({})
    client.beta.messages.create = lambda **kw: SimpleNamespace(stop_reason="refusal", stop_details=None, content=[])
    with pytest.raises(RuntimeError):
        SentimentScorer(model="m", client=client).score_headlines("AAPL", [{"id": "a", "title": "t"}])


def test_market_hours():
    ny = ZoneInfo("America/New_York")
    assert market_is_open(datetime(2026, 10, 13, 10, 0, tzinfo=ny))
    assert not market_is_open(datetime(2026, 10, 13, 17, 0, tzinfo=ny))
    assert not market_is_open(datetime(2026, 10, 11, 12, 0, tzinfo=ny))  # Sunday
    paris = ZoneInfo("Europe/Paris")
    assert open_markets(datetime(2026, 10, 13, 10, 0, tzinfo=paris)) == {"EU"}
    assert open_markets(datetime(2026, 10, 13, 16, 0, tzinfo=paris)) == {"EU", "US"}
    assert open_markets(datetime(2026, 10, 13, 20, 0, tzinfo=paris)) == {"US"}
    assert open_markets(datetime(2026, 10, 13, 23, 0, tzinfo=paris)) == set()


@pytest.mark.parametrize("ticker, market", [("AAPL", "US"), ("SPY", "US"), ("MC.PA", "EU"), ("SAP.DE", "EU"),
                                            ("ASML.AS", "EU"), ("^STOXX50E", "EU"), ("^FCHI", "EU")])
def test_market_classification(ticker, market):
    assert config.market_of(ticker).name == market


def test_zero_quotes_used_directly():
    import numpy as np

    curve = curve_from_quotes([0.25, 1, 10], [0.025, 0.026, 0.032], "zero")
    assert curve.zero_rate(np.array([0.25, 1.0, 10.0])) == pytest.approx([0.025, 0.026, 0.032])


def test_treasury_curve_reprices_par_yields():
    tenors = [1 / 12, 0.25, 0.5, 1, 2, 5, 10, 30]
    rates = [0.041, 0.042, 0.0425, 0.044, 0.047, 0.0495, 0.052, 0.056]
    curve = curve_from_par_yields(tenors, rates)
    from qplat.instruments import FixedRateBond
    from qplat.pricers import DiscountingBondPricer

    bond = FixedRateBond(maturity=10, coupon_rate=0.052, frequency=2)
    assert DiscountingBondPricer(curve).dirty_price(bond) == pytest.approx(100.0, abs=1e-8)


def test_realized_vol_constant_returns_zero():
    assert realized_vol(pd.Series([100 * 1.01**i for i in range(50)])) == pytest.approx(0.0, abs=1e-12)


def test_select_expiries_spreads_the_term_structure():
    from datetime import timezone

    from qplat.data.market import select_expiries

    today = datetime(2026, 10, 12, tzinfo=timezone.utc)
    weeklies = [f"2026-{m:02d}-{d:02d}" for m in (10, 11, 12) for d in (14, 16, 21, 23, 28, 30) if not (m == 11 and d == 30)]
    listed = weeklies + ["2027-01-15", "2027-03-19", "2027-06-18", "2027-09-17", "2027-12-17", "2028-01-21"]
    chosen = select_expiries(listed, today)
    assert chosen[0] == "2026-10-21" and chosen[-1] == "2028-01-21"  # ~1 week ... ~1.5 years
    assert len(chosen) == len(set(chosen)) <= 9


def test_old_unscored_news_are_not_sent_for_scoring(db):
    old = {**_news(1), "published": "2020-01-01T00:00:00+00:00"}
    db.insert_news([old, _news(2)])
    assert db.unscored_news("m")["id"].tolist() == ["n2"]
    assert set(db.unscored_news("m", max_age_days=None)["id"]) == {"n1", "n2"}


def test_option_snapshot_retention(db):
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    def snap(asof, ticker="SPY"):
        return {"asof": asof.isoformat(), "ticker": ticker, "expiry": "2030-01-01", "strike": 100.0,
                "option_type": "call", "bid": 1.0, "ask": 1.1, "last": 1.0, "volume": 1.0,
                "open_interest": 1.0, "vendor_iv": 0.2, "spot": 100.0}

    old_day = (now - timedelta(days=20)).replace(hour=14, minute=0)
    rows = [snap(old_day), snap(old_day + timedelta(hours=1)), snap(old_day + timedelta(hours=2)),  # same old day
            snap(old_day + timedelta(hours=2), "AAPL"),
            snap(now - timedelta(days=1)), snap(now - timedelta(days=1, hours=1))]                   # recent
    db.upsert_options(rows)
    assert db.prune_option_snapshots(keep_days=7) == 2          # two older intraday SPY snapshots
    left = db.query("SELECT ticker, asof FROM option_quotes ORDER BY ticker, asof")
    assert len(left) == 4
    spy_old = left[(left.ticker == "SPY") & (left["asof"] < (now - timedelta(days=7)).isoformat())]
    assert spy_old["asof"].tolist() == [(old_day + timedelta(hours=2)).isoformat()]  # last of the day kept
    assert db.prune_option_snapshots(keep_days=7) == 0          # idempotent


def test_closed_market_snapshot_is_not_the_latest_chain(db):
    """Yahoo returns bid = ask = 0 while the US market is closed (seen on the 07:59 UTC SPY chain of 4 December 2026):
    such a snapshot must not hide the last usable one, for the pages, the daily retention or the static export."""
    from datetime import datetime, timedelta, timezone

    day = datetime.now(timezone.utc).replace(hour=20, minute=45, second=0, microsecond=0) - timedelta(days=20)

    def snap(asof, bid, ask, strike):
        return {"asof": asof.isoformat(), "ticker": "SPY", "expiry": "2030-01-01", "strike": strike, "option_type": "call",
                "bid": bid, "ask": ask, "last": 1.0, "volume": 1.0, "open_interest": 1.0, "vendor_iv": 0.2, "spot": 100.0}

    open_ = [snap(day, 1.0, 1.1, k) for k in (90.0, 100.0, 110.0)]
    night = day + timedelta(hours=3, minutes=14)                    # 23:59 UTC, still the same UTC day
    closed = [snap(night, 0.0, 0.0, 90.0), snap(night, 0.0, 0.0, 100.0), snap(night, 1.0, 1.1, 110.0)]
    db.upsert_options(open_ + closed)
    assert db.latest_option_asof("SPY") == day.isoformat()
    assert (db.latest_option_chain("SPY")["bid"] > 0).all()
    db.prune_option_snapshots(keep_days=7)                          # the day keeps its usable snapshot
    assert db.query("SELECT DISTINCT asof FROM option_quotes")["asof"].tolist() == [day.isoformat()]
    assert db.latest_option_asof("NONE") is None and db.latest_option_chain("NONE").empty


def test_shiller_dates_and_round_trip(db):
    from qplat.data.market import shiller_month

    assert shiller_month(1871.01) == "1871-01" and shiller_month(1871.1) == "1871-10" and shiller_month(2026.12) == "2026-12"
    assert shiller_month(2026.0) is None
    db.upsert_shiller([{"month": "2026-09", "price": 7669.4, "dividend": 81.99, "earnings": 295.5, "cpi": 337.5, "gs10": 0.0499},
                       {"month": "2026-10", "price": 7726.7, "dividend": None, "earnings": None, "cpi": 338.8, "gs10": 0.0513}])
    df = db.shiller()
    assert list(df.index) == ["2026-09", "2026-10"] and np.isnan(df.loc["2026-10", "dividend"])


def test_seed_round_trip_keeps_existing_rows(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("seed_history", config.ROOT / "scripts" / "seed_history.py")
    seed_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(seed_mod)
    local, site, seed = Database(tmp_path / "local.db"), Database(tmp_path / "site.db"), tmp_path / "seed"
    news = [{"id": f"n{i}", "ticker": "AAPL", "published": f"2026-11-0{i}T15:00:00+00:00", "title": f"t{i}"}
            for i in range(1, 4)]
    local.insert_news(news)
    local.upsert_sentiment([{"news_id": f"n{i}", "model": "m", "score": 0.1 * i, "label": "positive",
                             "rationale": "", "scored_at": utc_now()} for i in range(1, 3)])
    local.upsert_vol_surface([{"date": "2026-11-02", "ticker": "AAPL", "asof": "2026-11-02T20:45:00+00:00", "atm_3m": 0.2}])
    assert seed_mod.export(local.path, seed) == {"news": 2, "sentiment": 2, "vol_surface_history": 1}
    site.insert_news([news[0]])
    site.upsert_sentiment([{"news_id": "n1", "model": "m", "score": -0.9, "label": "negative",
                            "rationale": "", "scored_at": utc_now()}])
    assert seed_mod.load(site.path, seed) == {"news": 1, "sentiment": 1, "vol_surface_history": 1}
    assert seed_mod.load(site.path, seed) == {"news": 0, "sentiment": 0, "vol_surface_history": 0}
    with site.connect() as con:
        scores = dict(con.execute("SELECT news_id, score FROM sentiment").fetchall())
    assert scores == {"n1": -0.9, "n2": pytest.approx(0.2)}     # the site's own score is kept


def test_last_refresh_is_not_moved_by_a_failed_job(tmp_path, monkeypatch):
    """The "Data X ago" banner reads /api/market/status.last_refresh. A job that fails (Yahoo blocking a cloud IP,
    a case pages.yml lets through) writes a status='error' row dated now: the age must still be counted from the last
    job that succeeded, and housekeeping (retention) does not count as fresh data."""
    import time

    from api import services
    from api.routers import market

    db = Database(tmp_path / "qplat.db")
    db.log("prices:SPY", "ok", "updated")
    last_success = db.refresh_log(1).ts.iloc[0]
    time.sleep(1.1)
    db.log("prices:SPY", "error", "HTTPError('429 Too Many Requests')")
    db.log("retention", "ok", "{'option_rows_deleted': 0}")

    monkeypatch.setattr(services, "get_db", lambda: db)
    assert market.status()["last_refresh"] == last_success


def test_vol_smile_follows_a_new_rate_curve(tmp_path, monkeypatch):
    """Revue 2026-12-04: the smile cache was keyed on the option snapshot only; a new rate curve (same snapshot) must
    change the implied vols, as it does for /api/learn and the pricers."""
    from test_publication import EXPIRIES, FULL, _rows

    from api import services
    from api.routers import market

    db = Database(tmp_path / "qplat.db")
    db.upsert_options(_rows(FULL, EXPIRIES, range(80, 125, 5)))
    monkeypatch.setattr(services, "get_db", lambda: db)

    def curve(asof, r):
        return [dict(asof=asof, tenor_years=t, rate=r, source="Treasury", currency="USD", quote_type="zero")
                for t in (0.25, 1.0, 2.0, 5.0)]

    db.upsert_rates(curve("2026-12-03", 0.02))
    market._smile_cached.cache_clear()
    before = market.vol_smile("SPY")["atm_term_structure"][0]["iv"]
    db.upsert_rates(curve("2026-12-04", 0.08))
    after = market.vol_smile("SPY")["atm_term_structure"][0]["iv"]
    assert after != pytest.approx(before, abs=1e-6)
