"""Freeze the real data behind two results shown on the site, so that the test suite pins them on a clean clone
(no data/qplat.db, no network):

- tests/data/ff_mkt_rf_monthly_1926_2015.csv : monthly panel of the Fama-French market factor (compounded excess
  return, within-month realised variance, number of days), July 1926 to December 2015 - the sample of Moreira and
  Muir (2017), Table I.
- tests/data/vix_spy_chains.json.gz : for every day with a stored SPY chain, the two expiries around 30 days used by
  the CBOE VIX formula (quotes with bid > 0 only), the zero rates at those maturities and the official ^VIX close.

Both are read from the local database exactly as the API reads them (api/routers/research.py, api/routers/variance.py).
Run after a refresh:  python scripts/export_test_fixtures.py
"""

import gzip
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from api import services  # noqa: E402
from api.routers import variance  # noqa: E402
from qplat.data.db import MIN_TWO_SIDED  # noqa: E402
from qplat.data.market import VOL_INDEX_TICKERS  # noqa: E402
from qplat.research.vol_managed import monthly_panel  # noqa: E402

OUT = ROOT / "tests" / "data"


def moreira_muir() -> None:
    panel = monthly_panel(services.get_db().factors(), "mkt_rf")
    panel = panel[panel.index <= pd.Period("2015-12", "M")]
    path = OUT / "ff_mkt_rf_monthly_1926_2015.csv"
    panel.rename_axis("month").to_csv(path, float_format="%.17g")
    print(f"{path.name}: {len(panel)} months, {panel.index[0]} to {panel.index[-1]}")


def vix() -> None:
    db = services.get_db()
    q = db.query("SELECT * FROM option_quotes WHERE ticker='SPY'")
    q["day"] = q["asof"].str[:10]
    curve = services.market_curve("USD")
    official = variance._history(VOL_INDEX_TICKERS["VIX"])
    official = official[~official.index.duplicated(keep="last")]
    # same snapshot per day as /api/variance/vix-check
    q["two"] = ((q["bid"] > 0) & (q["ask"] > 0)).astype(float)
    share = q.groupby(["day", "asof"])["two"].mean().reset_index()
    last = share.groupby("day")["asof"].max()
    last.update(share[share["two"] >= MIN_TWO_SIDED].groupby("day")["asof"].max())
    days = []
    for day, asof in last.items():
        if day not in official.index:
            continue
        chain = q[(q["asof"] == asof) & (q["bid"] > 0) & (q["ask"] >= q["bid"])]
        ts = pd.Timestamp(asof).tz_localize(None).normalize()
        counts = chain.groupby("expiry").strike.nunique()
        eligible = sorted(((pd.Timestamp(e) - ts).days, e) for e in counts[counts >= 40].index)
        eligible = [x for x in eligible if x[0] >= 7]
        near = [x for x in eligible if x[0] <= 30]
        nxt = [x for x in eligible if x[0] > 30]
        if not near or not nxt:
            continue
        used = (near[-1], nxt[0])
        sub = chain[chain["expiry"].isin([e for _, e in used])]
        days.append({
            "day": day, "asof": asof, "vix": round(float(official[day]), 4),
            "spot": float(sub["spot"].dropna().iloc[0]),
            "rates": {str(d): float(curve.zero_rate(d / 365.0)) for d, _ in used},
            "quotes": [[r.expiry, r.option_type, float(r.strike), float(r.bid), float(r.ask)] for r in sub.itertuples()],
        })
    path = OUT / "vix_spy_chains.json.gz"
    payload = {"source": "SPY option chains (yfinance) and ^VIX closes stored by the hourly refresh; USD zero rates "
                         "from the stored curve, as /api/variance/vix-check uses them", "days": days}
    with gzip.open(path, "wt", encoding="utf8") as f:
        json.dump(payload, f, separators=(",", ":"))
    print(f"{path.name}: {len(days)} days, {days[0]['day']} to {days[-1]['day']}")


if __name__ == "__main__":
    moreira_muir()
    vix()
