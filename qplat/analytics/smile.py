"""Implied-volatility smile from a stored option chain snapshot."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from qplat.curves.rate_curve import RateCurve
from qplat.pricers.black_scholes import implied_volatility_vec

EXPIRY_CLOSE_TZ = ZoneInfo("America/New_York")  # listed US options expire at the 16:00 NY close


def expiry_year_fraction(asof, expiry) -> float:
    """ACT/365F year fraction from the snapshot time to the 16:00 New York close of the expiry date."""
    a = pd.to_datetime(asof, utc=True)
    d = pd.to_datetime(expiry)
    return (datetime(d.year, d.month, d.day, 16, tzinfo=EXPIRY_CLOSE_TZ) - a).total_seconds() / (365 * 86400)


def compute_smile(chain: pd.DataFrame, dividend_yield: float, curve: RateCurve,
                  moneyness_range: tuple[float, float] = (0.7, 1.3), min_days: float = 2.0) -> pd.DataFrame:
    """OTM options, mid bid/ask (last trade if no two-sided quote), IV by Brent on Black-Scholes.

    Returns one row per option with columns: expiry, T, option_type, strike, moneyness, mid, iv, vendor_iv.
    """
    if chain.empty or not chain["spot"].notna().any():
        return pd.DataFrame(columns=["expiry", "T", "option_type", "strike", "moneyness", "mid", "iv", "vendor_iv"])
    df = chain.copy()
    spot = float(df["spot"].dropna().iloc[0])
    asof = df["asof"].iloc[0]
    df["T"] = [expiry_year_fraction(asof, e) for e in df["expiry"]]
    two_sided = (df["bid"] > 0) & (df["ask"] > 0)
    df["mid"] = np.where(two_sided, (df["bid"] + df["ask"]) / 2, df["last"])
    df["moneyness"] = df["strike"] / spot
    otm = (((df["option_type"] == "call") & (df["strike"] >= spot))
           | ((df["option_type"] == "put") & (df["strike"] < spot)))
    lo, hi = moneyness_range
    df = df[otm & (df["T"] > min_days / 365) & (df["mid"] > 0) & df["moneyness"].between(lo, hi)].copy()
    rates = np.asarray(curve.zero_rate(df["T"].to_numpy(float)), float)
    df["iv"] = implied_volatility_vec(df["mid"].to_numpy(float), spot, df["strike"].to_numpy(float),
                                      df["T"].to_numpy(float), rates, dividend_yield, df["option_type"].to_numpy())
    cols = ["expiry", "T", "option_type", "strike", "moneyness", "mid", "iv", "vendor_iv"]
    return df.dropna(subset=["iv"]).sort_values(["expiry", "strike"])[cols].reset_index(drop=True)


def atm_term_structure(smile: pd.DataFrame) -> pd.DataFrame:
    """Per expiry, the IV of the strike closest to the money."""
    if smile.empty:
        return pd.DataFrame(columns=["expiry", "T", "iv"])
    closest = smile.assign(dist=(smile["moneyness"] - 1).abs()).sort_values("dist").groupby("expiry").first()
    return closest.reset_index()[["expiry", "T", "iv"]].sort_values("T").reset_index(drop=True)
