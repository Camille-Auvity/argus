"""Daily history of the SVI implied-volatility surface.

For each ticker and each day with a stored option snapshot (the last one of the day), the SVI surface is
fitted and summarised: constant-maturity ATM vols, a 3-month skew and a coarse grid of the whole surface.
The grid lets the interface show the surface as it was on any past day; the summary gives the time series.
"""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from qplat.analytics.smile import compute_smile
from qplat.data.db import USABLE_SNAPSHOT, snapshots_sql
from qplat.models.svi import VolSurface, build_surface

# K/F from 0.80 to 1.20 and maturities in days: coarse enough to store every day, fine enough to see the shape
GRID_MONEYNESS = tuple(round(0.80 + 0.025 * i, 3) for i in range(17))
GRID_DAYS = (14, 30, 61, 91, 122, 182, 273, 365, 547)
HEADLINE_DAYS = {"atm_1m": 30, "atm_3m": 91, "atm_6m": 182, "atm_1y": 365}
SKEW_DAYS, SKEW_PUT, SKEW_CALL = 91, 0.9, 1.1
MIN_EXPIRIES, MIN_HORIZON_DAYS = 3, 91


def _inside(surface: VolSurface, T: float) -> bool:
    """Only report maturities covered by the quoted expiries (no extrapolation beyond the last one)."""
    return surface.times[0] * 0.5 <= T <= surface.times[-1] * 1.0001


def _vol(surface: VolSurface, moneyness: float, days: float) -> float | None:
    T = days / 365
    if not _inside(surface, T):
        return None
    v = float(surface.implied_vol(math.log(moneyness), T))
    return v if math.isfinite(v) and v > 0 else None


def summarise(surface: VolSurface) -> dict:
    """Headline numbers and the coarse grid of one fitted surface."""
    out: dict = {key: _vol(surface, 1.0, d) for key, d in HEADLINE_DAYS.items()}
    put, call = _vol(surface, SKEW_PUT, SKEW_DAYS), _vol(surface, SKEW_CALL, SKEW_DAYS)
    out["skew_3m"] = put - call if put is not None and call is not None else None
    rmse = [s.rmse_vol for s in surface.slices if math.isfinite(s.rmse_vol)]
    out["rmse"] = float(np.mean(rmse)) if rmse else None
    grid = [[None if (v := _vol(surface, m, d)) is None else round(v, 5) for m in GRID_MONEYNESS] for d in GRID_DAYS]
    out["grid"] = json.dumps({"moneyness": GRID_MONEYNESS, "days": GRID_DAYS, "iv": grid}, separators=(",", ":"))
    return out


def _curve_on(db, currency: str, date: str):
    """The rate curve as it was on `date` (last quotes on or before it; the first available otherwise)."""
    from qplat.data.market import curve_from_quotes

    hist = db.rate_history(currency)
    if hist.empty:
        return None
    dates = hist["asof"].unique()
    before = [d for d in dates if d <= date]
    day = before[-1] if before else dates[0]
    q = hist[hist["asof"] == day].sort_values("tenor_years")
    return curve_from_quotes(tuple(q["tenor_years"]), tuple(q["rate"]), q["quote_type"].iloc[0])


def update(db, ticker: str) -> dict:
    """Fit and store every day whose last snapshot is not yet summarised (or changed since). Returns counts."""
    snaps = db.query(f"""SELECT substr(asof, 1, 10) AS date, {USABLE_SNAPSHOT} AS asof FROM ({snapshots_sql('ticker=?')})
                         GROUP BY substr(asof, 1, 10) ORDER BY date""", (ticker,))
    if snaps.empty:
        return {"fitted": 0, "skipped": 0}
    done = db.query("SELECT date, asof FROM vol_surface_history WHERE ticker=?", (ticker,))
    done = dict(zip(done["date"], done["asof"]))
    tickers = db.tickers()
    row = tickers[tickers.ticker == ticker]
    q = float(row.dividend_yield.iloc[0]) if not row.empty and pd.notna(row.dividend_yield.iloc[0]) else 0.0
    ccy = str(row.currency.iloc[0]) if not row.empty and pd.notna(row.currency.iloc[0]) else "USD"
    fitted = skipped = 0
    for date, asof in zip(snaps["date"], snaps["asof"]):
        if done.get(date) == asof:
            continue
        chain = db.query("SELECT * FROM option_quotes WHERE ticker=? AND asof=?", (ticker, asof))
        # a snapshot without a single two-sided quote (pre-market download: last trades only) is not a market
        # observation of the day: the surface would be fitted on stale prices
        if chain.empty or not ((chain["bid"] > 0) & (chain["ask"] >= chain["bid"])).any():
            skipped += 1
            continue
        curve = _curve_on(db, ccy, date)
        # a partial download (too few expiries, or none beyond 3 months) is not a surface; checked before the costly fit
        horizon = (pd.Timestamp(chain["expiry"].max()) - pd.Timestamp(date)).days if not chain.empty else 0
        if (curve is None or chain["spot"].dropna().empty or chain["expiry"].nunique() < MIN_EXPIRIES
                or horizon < MIN_HORIZON_DAYS):
            skipped += 1
            continue
        spot = float(chain["spot"].dropna().iloc[0])
        try:
            surface = build_surface(compute_smile(chain, q, curve), spot, q, curve)
        except ValueError:
            skipped += 1
            continue
        if len(surface.slices) < MIN_EXPIRIES:      # a partial download: not a surface
            skipped += 1
            continue
        db.upsert_vol_surface([{"date": date, "ticker": ticker, "asof": asof, "spot": spot, **summarise(surface)}])
        fitted += 1
    return {"fitted": fitted, "skipped": skipped}
