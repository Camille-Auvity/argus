"""Overnight rates after LIBOR: compounding, OIS, overnight futures, fallbacks.

References: the compounded averages and indices published by the ECB (€STR) and the New York Fed (SOFR), reproduced
from the daily fixings (extract in tests/data/rfr_published.json, retrieved 2026-12-03 from the official APIs, fixings
from August 2025 so that the index ratios span a year, 2025-11-20 to 2026-12-03);
M. Henrard, Interest Rate Instruments and Market Conventions Guide, post-LIBOR edition (2024): tables 6.1, 8.3-8.4,
10.1, 21.1 and equations 10.1-10.4; Hull and White (1990) / Brigo and Mercurio (2006) for the futures convexity."""

import json
import math
from datetime import date as d
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qplat.core.calendars import Roll, add_business_days, add_months, adjust
from qplat.core.conventions import DayCount, year_fraction
from qplat.core.indices import FALLBACK_SPREADS, OIS_CONVENTIONS, OVERNIGHT_INDICES, fallback_spread
from qplat.curves import FlatCurve
from qplat.models.hull_white import HullWhite
from qplat.pricers.rfr import (
    OIS, RFRFuture, accrue, expected_growth, fallback_rate, future_quote, monthly_futures, ois_value, period_factor,
    quarterly_futures,
)

DATA = json.loads((Path(__file__).parent / "data" / "rfr_published.json").read_text())
FIX = {k: pd.Series(v) for k, v in DATA["fixings"].items()}
PUB = DATA["published"]
CURVE = FlatCurve(0.03)


# ----------------------------------------------------------------------------- published averages and indices

def test_estr_compounded_averages_match_the_ecb():
    """ECB compounded €STR averages (1M, 3M): start = publication date minus the tenor, rolled to a TARGET business
    day by modified preceding (23 August 2026, a Sunday, gives 21 August; 1 November gives 2 November); published to 5 decimals of a percent."""
    n = 0
    for t, row in PUB["ESTR"].items():
        end = d.fromisoformat(t)
        for tenor, months in (("1M", 1), ("3M", 3)):
            start = adjust(add_months(end, -months), "TARGET", Roll.MODIFIED_PRECEDING)
            assert accrue(FIX["ESTR"], start, end).rate == pytest.approx(row[tenor], abs=5e-8), (t, tenor)
            n += 1
    assert n >= 20


def test_estr_index_ratio():
    """Compounded €STR index: I(t2) / I(t1) = prod (1 + r_d delta_d) over [t1, t2)."""
    dates = sorted(PUB["ESTR"])
    t1, t2 = dates[0], dates[-1]
    ratio = PUB["ESTR"][t2]["INDEX"] / PUB["ESTR"][t1]["INDEX"]
    assert accrue(FIX["ESTR"], d.fromisoformat(t1), d.fromisoformat(t2)).factor == pytest.approx(ratio, rel=1e-8)


def test_sofr_averages_and_index_match_the_new_york_fed():
    """SOFR 30- and 90-day averages: calendar days back from the publication date, the rate of a non-business day being
    the preceding one; SOFR Index ratio."""
    for t, row in PUB["SOFR"].items():
        end = d.fromisoformat(t)
        for tenor, days in (("30D", 30), ("90D", 90)):
            start = end - pd.Timedelta(days=days).to_pytimedelta()
            assert accrue(FIX["SOFR"], start, end).rate == pytest.approx(row[tenor], abs=5e-8), (t, tenor)
    dates = sorted(PUB["SOFR"])
    ratio = PUB["SOFR"][dates[-1]]["INDEX"] / PUB["SOFR"][dates[0]]["INDEX"]
    assert accrue(FIX["SOFR"], d.fromisoformat(dates[0]), d.fromisoformat(dates[-1])).factor == pytest.approx(ratio, rel=1e-8)


def test_compounding_identities():
    """Henrard eq. 10.1 and 10.3: a Friday fixing accrues over the weekend; with equal rates the compounded rate is above
    the rate, the arithmetic average equal to it."""
    fx = pd.Series({"2026-11-27": 0.02, "2026-11-30": 0.02, "2026-12-01": 0.02, "2026-12-02": 0.02, "2026-12-03": 0.02})
    a = accrue(fx, d(2026, 11, 27), d(2026, 12, 4))
    assert a.factor == pytest.approx((1 + 3 * 0.02 / 360) * (1 + 0.02 / 360) ** 4)
    assert a.average == pytest.approx(0.02) and a.rate > 0.02 and a.fixings == 5
    assert a.delta == pytest.approx(7 / 360)
    # a start that is not a fixing date takes the preceding fixing (weekend start)
    b = accrue(fx, d(2026, 11, 28), d(2026, 12, 1))
    assert b.factor == pytest.approx((1 + 2 * 0.02 / 360) * (1 + 0.02 / 360)) and b.fixings == 2
    with pytest.raises(ValueError):
        accrue(fx, d(2026, 11, 1), d(2026, 11, 30))


# ----------------------------------------------------------------------------- conventions (Henrard tables)

def test_conventions_tables():
    """Tables 6.1, 21.1 and 8.3-8.4."""
    e, s, g = OVERNIGHT_INDICES["ESTR"], OVERNIGHT_INDICES["SOFR"], OVERNIGHT_INDICES["SONIA"]
    assert (e.day_count, e.guide_calendar, e.publication_lag, e.secured) == (DayCount.ACT_360, "EUTA", 1, False)
    assert (s.day_count, s.guide_calendar, s.secured) == (DayCount.ACT_360, "USGS", True)
    assert g.day_count == DayCount.ACT_365F and OVERNIGHT_INDICES["SARON"].publication_lag == 0
    assert (OIS_CONVENTIONS["ESTR"].spot_lag, OIS_CONVENTIONS["ESTR"].pay_lag) == (2, 2)
    assert (OIS_CONVENTIONS["SONIA"].spot_lag, OIS_CONVENTIONS["SONIA"].pay_lag) == (0, 0)
    assert fallback_spread("USD", "LIBOR", "3M").spread_bp == 26.161
    assert fallback_spread("GBP", "LIBOR", "6M").spread_bp == 27.66
    assert fallback_spread("EUR", "LIBOR", "3M").spread_bp == 9.62
    assert fallback_spread("CAD", "CDOR", "3M").spread_bp == 32.138
    assert len(FALLBACK_SPREADS) == 39


# ----------------------------------------------------------------------------- OIS

def test_ois_par_and_float_leg():
    """On a curve: the floating coupon of a period is P(s)/P(e) - 1, paid two business days later; at the par rate the
    swap is worth zero; the payer gains when rates rise."""
    today = d(2026, 12, 3)
    ois = OIS.spot_starting("ESTR", today, 60, 0.0, 1e7)
    assert ois.start == d(2026, 12, 7) and len(ois.schedule()) == 5
    r = ois_value(ois, CURVE, today)
    t = lambda x: year_fraction(today, x)
    flt = sum((CURVE.discount(t(s)) / CURVE.discount(t(e)) - 1) * CURVE.discount(t(p)) for s, e, p in ois.schedule())
    assert r.float_leg == pytest.approx(1e7 * flt)
    ann = sum(year_fraction(s, e, DayCount.ACT_360) * CURVE.discount(t(p)) for s, e, p in ois.schedule())
    assert r.annuity == pytest.approx(ann) and r.par_rate == pytest.approx(flt / ann)
    at_par = ois_value(OIS("ESTR", ois.start, ois.end, r.par_rate, 1e7), CURVE, today)
    assert at_par.value == pytest.approx(0, abs=1e-6)
    assert at_par.dv01 < 0 and at_par.dv01 == pytest.approx(-1e7 * 1e-4 * r.annuity, rel=0.05)
    # par rate of a flat continuous curve: (e^{r tau365} - 1) / tau360 for a single period, up to the pay lag
    one = OIS.spot_starting("ESTR", today, 12)
    (s, e, p), = one.schedule()
    expected = (math.exp(0.03 * (e - s).days / 365) - 1) / ((e - s).days / 360)
    assert ois_value(one, CURVE, today).par_rate == pytest.approx(expected, rel=1e-12)


def test_seasoned_ois_uses_the_fixings():
    """A period that started in the past: published fixings, the last one carried to today, then the curve."""
    today, fx = d(2026, 12, 3), FIX["ESTR"]
    ois = OIS("ESTR", d(2026, 6, 3), d(2027, 6, 3), 0.022, 1e7)
    pf = period_factor(fx, ois.start, ois.end, CURVE, today, "TARGET")
    assert pf.realised == pytest.approx(accrue(fx, d(2026, 6, 3), d(2026, 12, 3)).factor)
    assert pf.bridge == 1.0                                    # the fixing of 2 December covers up to today
    assert pf.projected == pytest.approx(1 / CURVE.discount(year_fraction(today, ois.end)))
    assert 0.49 < pf.known_fraction < 0.51
    r = ois_value(ois, CURVE, today, fx)
    assert r.periods[0].float_rate == pytest.approx(pf.rate)
    # same swap without fixings: the past half is lost (the curve starts today)
    assert ois_value(ois, CURVE, today).float_leg < r.float_leg


# ----------------------------------------------------------------------------- overnight futures

def test_futures_dates():
    """Henrard 10.2: 3M contracts run from IMM date to IMM date (12 to 14 weeks); 1M contracts cover the month."""
    q = quarterly_futures("SOFR", d(2026, 12, 3), 8)
    assert (q[0].start, q[0].end) == (d(2026, 9, 16), d(2026, 12, 16))
    assert all(x.start.weekday() == 2 and 84 <= (x.end - x.start).days <= 98 for x in q)
    assert all(a.end == b.start for a, b in zip(q, q[1:]))
    m = monthly_futures("SOFR", d(2026, 12, 3), 3)
    assert [(x.start, x.end) for x in m] == [(d(2026, 12, 1), d(2027, 1, 1)), (d(2027, 1, 1), d(2027, 2, 1)), (d(2027, 2, 1), d(2027, 3, 1))]


def test_settled_futures_equal_the_fixings():
    """A contract whose period is over settles at 1 - r on the published fixings (eq. 10.1-10.4)."""
    fx, today = FIX["SOFR"], d(2026, 12, 3)
    three = future_quote(RFRFuture("SOFR", "3M", d(2026, 6, 17), d(2026, 9, 16)), fx, CURVE, today)
    assert three.known_fraction == 1.0 and three.futures_rate == pytest.approx(accrue(fx, d(2026, 6, 17), d(2026, 9, 16)).rate)
    assert three.price == pytest.approx(100 * (1 - three.futures_rate))
    one = future_quote(RFRFuture("SOFR", "1M", d(2026, 10, 1), d(2026, 11, 1)), fx, CURVE, today)
    assert one.futures_rate == pytest.approx(accrue(fx, d(2026, 10, 1), d(2026, 11, 1)).average)


def test_futures_convexity_hull_white():
    """No vol: futures = forward. With Hull-White the convexity is positive and grows with the expiry; it vanishes on a
    fully fixed contract."""
    today = d(2026, 12, 3)
    futs = quarterly_futures("SOFR", today, 8)
    low = HullWhite(CURVE, 0.03, 1e-6)
    hw = HullWhite(CURVE, 0.03, 0.01)
    for f in futs:
        assert future_quote(f, FIX["SOFR"], CURVE, today, low).convexity == pytest.approx(0, abs=1e-10)
    conv = [future_quote(f, FIX["SOFR"], CURVE, today, hw).convexity for f in futs]
    assert all(c >= 0 for c in conv) and all(b > a for a, b in zip(conv[1:], conv[2:]))
    # Ho-Lee order of magnitude for the 2-year contract: 1/2 sigma^2 T_s T_e
    f = futs[-1]
    ts, te = year_fraction(today, f.start), year_fraction(today, f.end)
    assert conv[-1] == pytest.approx(0.5 * 0.01**2 * ts * te * 365 / 360, rel=0.15)
    m = monthly_futures("SOFR", today, 6)
    cm = [future_quote(x, FIX["SOFR"], CURVE, today, hw).convexity for x in m]
    assert all(b > a for a, b in zip(cm, cm[1:])) and cm[0] < 1e-6


def test_expected_growth_against_monte_carlo():
    """E^Q[exp int_a^b r] under Hull-White: closed form against a simulation of x (exact Gaussian steps)."""
    hw = HullWhite(CURVE, 0.05, 0.012)
    a, b, n, steps = 1.0, 1.5, 200_000, 300
    rng = np.random.default_rng(7)
    t = np.linspace(0, b, steps + 1)
    dt = t[1] - t[0]
    x = np.zeros(n)
    integral = np.zeros(n)
    phi = hw.phi(t)
    e, v = math.exp(-hw.a * dt), hw.sigma**2 * (1 - math.exp(-2 * hw.a * dt)) / (2 * hw.a)
    for i in range(steps):
        x_new = x * e + math.sqrt(v) * rng.standard_normal(n)
        if t[i] >= a - 1e-12:
            integral += 0.5 * (x + x_new + phi[i] + phi[i + 1]) * dt
        x = x_new
    sample = np.exp(integral)
    closed = expected_growth(CURVE, a, b, hw)
    assert abs(sample.mean() - closed) < 3 * sample.std() / math.sqrt(n) + 2e-6
    assert closed > expected_growth(CURVE, a, b)


# ----------------------------------------------------------------------------- fallback

def test_fallback_rate():
    """Fallback = overnight compounded in arrears over the IBOR period + the fixed ISDA spread."""
    rate, acc = fallback_rate(FIX["SOFR"], d(2026, 12, 1), "3M", 26.161, "FED")
    assert acc.start == d(2026, 9, 1) and rate == pytest.approx(acc.rate + 26.161e-4)


def test_libor_fallback_effective_dates():
    """FCA announcement of 5 March 2021: GBP, EUR, CHF, JPY LIBOR cease after 31 December 2021, the remaining USD
    tenors after 30 June 2023 (1W and 2M with the others, after 31 December 2021). The fallback therefore applies from
    1 January 2022 and 1 July 2023."""
    assert fallback_spread("GBP", "LIBOR", "6M").from_date == "2022-01-01"
    assert fallback_spread("EUR", "LIBOR", "3M").from_date == "2022-01-01"
    assert fallback_spread("USD", "LIBOR", "3M").from_date == "2023-07-01"
    assert fallback_spread("USD", "LIBOR", "1W").from_date == "2022-01-01"
