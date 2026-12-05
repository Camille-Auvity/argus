"""Calendar and day-count conventions.

Platform-wide convention (fixed once, here, to avoid silent price drifts):

* Every time quantity handled by pricers and curves is a **year fraction**
  measured with ACT/365 Fixed from the valuation date.
* Every rate handled internally is **continuously compounded** and expressed
  on that same ACT/365F time axis.
* Market quotes that use other conventions (money-market ACT/360 deposits,
  30/360 bond coupons, ...) are converted at the boundary, when building the
  instrument or the curve, never inside a pricer.
"""

from __future__ import annotations

import calendar as _cal
import math
from datetime import date, timedelta
from enum import Enum


class DayCount(str, Enum):
    """Day counts of Henrard, *Interest Rate Instruments and Market Conventions Guide*, ch. 4 (2006 ISDA Definitions
    4.16 and ICMA Rule 251)."""

    ONE_ONE = "1/1"
    THIRTY_360 = "30/360"                 # 30/360 US, bond basis (ISDA 4.16(f)); optional EOM rule
    THIRTY_E_360 = "30E/360"              # Eurobond basis (4.16(g))
    THIRTY_E_360_ISDA = "30E/360 ISDA"    # 4.16(h): needs the termination date
    THIRTY_E_PLUS_360 = "30E+/360"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_365L = "ACT/365L"                 # ICMA 251.1(i): needs the coupon end date and the frequency
    ACT_365A = "ACT/365A"
    NL_365 = "NL/365"
    ACT_ACT_ISDA = "ACT/ACT"
    ACT_ACT_ICMA = "ACT/ACT ICMA"         # coupon factor: needs the frequency and the stub type
    BUS_252 = "BUS/252"                   # needs a calendar


DEFAULT_DAY_COUNT = DayCount.ACT_365F
TRADING_DAYS_PER_YEAR = 252
STUBS = ("none", "short_start", "long_start", "short_end", "long_end")


def year_fraction(start: date, end: date, convention: DayCount = DEFAULT_DAY_COUNT, *, maturity: date | None = None,
                  period_end: date | None = None, frequency: int | None = None, stub: str = "none",
                  calendar: str | None = None, eom: bool = False) -> float:
    """Accrual factor between two dates.

    maturity    30E/360 ISDA: the termination date (a last day of February there is not moved to 30).
    period_end  ACT/365L: the coupon end date d3 (defaults to `end`).
    frequency   ACT/365L and ACT/ACT ICMA: coupons a year.
    stub        ACT/ACT ICMA: none, short_start, long_start, short_end or long_end.
    calendar    BUS/252: business-day calendar (TARGET, FED, NYSE, EURONEXT, WEEKEND).
    eom         30/360: end-of-month rule (a start on the last day of February counts as the 30th, and so does an end
                on it when the start is one too)."""
    convention = DayCount(convention)
    if end < start:
        return -year_fraction(end, start, convention, maturity=maturity, period_end=period_end, frequency=frequency,
                              stub=stub, calendar=calendar, eom=eom)
    days = (end - start).days
    if convention == DayCount.ONE_ONE:
        return 1.0
    if convention == DayCount.ACT_365F:
        return days / 365.0
    if convention == DayCount.ACT_360:
        return days / 360.0
    if convention in (DayCount.THIRTY_360, DayCount.THIRTY_E_360, DayCount.THIRTY_E_360_ISDA, DayCount.THIRTY_E_PLUS_360):
        return _thirty_360(start, end, convention, maturity, eom)
    if convention == DayCount.ACT_365A:
        return days / (366.0 if _leap_day_in(start, end) else 365.0)
    if convention == DayCount.NL_365:
        return (days - _leap_days_in(start, end)) / 365.0
    if convention == DayCount.ACT_365L:
        d3 = period_end or end
        if (frequency or 1) == 1:
            return days / (366.0 if _leap_day_in(start, d3) else 365.0)
        return days / _days_in_year(d3.year)
    if convention == DayCount.ACT_ACT_ISDA:
        if start.year == end.year:
            return days / _days_in_year(start.year)
        frac = (date(start.year + 1, 1, 1) - start).days / _days_in_year(start.year)
        frac += end.year - start.year - 1
        frac += (end - date(end.year, 1, 1)).days / _days_in_year(end.year)
        return frac
    if convention == DayCount.ACT_ACT_ICMA:
        return _icma(start, end, frequency, stub)
    if convention == DayCount.BUS_252:
        if calendar is None:
            raise ValueError("BUS/252 needs a calendar")
        from qplat.core.calendars import business_days_between
        return business_days_between(start, end, calendar) / 252.0
    raise ValueError(f"Unsupported day count: {convention}")


def _last_of_month(d: date) -> bool:
    return (d + timedelta(days=1)).month != d.month


def _last_of_february(d: date) -> bool:
    return d.month == 2 and _last_of_month(d)


def _thirty_360(start: date, end: date, convention: DayCount, maturity: date | None, eom: bool) -> float:
    """360 (Y2 - Y1) + 30 (M2 - M1) + (D2 - D1), over 360, with each method's day adjustments (Henrard 4.3-4.6)."""
    y1, m1, d1, y2, m2, d2 = start.year, start.month, start.day, end.year, end.month, end.day
    if convention == DayCount.THIRTY_360:
        # 30/360 US (SIA rules, in this order): with the end-of-month rule, last of February counts as 30 on both
        # sides and on the start side alone; then D2 = 31 -> 30 if D1 >= 30; then D1 = 31 -> 30
        if eom and _last_of_february(start) and _last_of_february(end):
            d2 = 30
        if eom and _last_of_february(start):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
    elif convention == DayCount.THIRTY_E_360:
        d1, d2 = min(d1, 30), min(d2, 30)
    elif convention == DayCount.THIRTY_E_360_ISDA:
        if _last_of_month(start):
            d1 = 30
        if (_last_of_february(end) and end != maturity) or d2 == 31:
            d2 = 30
    else:                                                     # 30E+/360
        d1 = min(d1, 30)
        if d2 == 31:
            d2, m2 = 1, m2 + 1
    return (360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)) / 360.0


def _leap_days_in(start: date, end: date) -> int:
    """Number of 29 Februarys in (start, end]."""
    return sum(1 for y in range(start.year, end.year + 1) if _days_in_year(y) == 366 and start < date(y, 2, 29) <= end)


def _leap_day_in(start: date, end: date) -> bool:
    return _leap_days_in(start, end) > 0


def _icma(start: date, end: date, frequency: int | None, stub: str) -> float:
    """ACT/ACT ICMA coupon factor: Adjustment / Freq (Henrard 4.13). The standardised dates are the coupon dates a
    regular schedule would have had."""
    if not frequency or 12 % frequency:
        raise ValueError("ACT/ACT ICMA needs a frequency dividing 12")
    m = 12 // frequency
    if stub == "none":
        adj = 1.0
    elif stub == "short_start":
        adj = (end - start).days / (end - add_months(end, -m)).days
    elif stub == "long_start":
        s1, s2 = add_months(end, -m), add_months(end, -2 * m)
        adj = (s1 - start).days / (s1 - s2).days + 1
    elif stub == "short_end":
        adj = (end - start).days / (add_months(start, m) - start).days
    elif stub == "long_end":
        e1, e2 = add_months(start, m), add_months(start, 2 * m)
        adj = (end - e1).days / (e2 - e1).days + 1
    else:
        raise ValueError(f"unknown stub: {stub}")
    return adj / frequency


def add_months(d: date, months: int) -> date:
    """Same day `months` later, cut at the end of the month."""
    y, mth = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, mth + 1, min(d.day, _cal.monthrange(y, mth + 1)[1]))


def _days_in_year(year: int) -> int:
    return 366 if (year % 4 == 0 and year % 100 != 0) or year % 400 == 0 else 365


# --- Rate conversions -------------------------------------------------------

def simple_to_continuous(rate: float, tau: float) -> float:
    """Simple (money-market) rate over accrual tau -> continuous rate on same tau."""
    return math.log1p(rate * tau) / tau


def compounded_to_continuous(rate: float, frequency: int) -> float:
    """Rate compounded `frequency` times a year -> continuous rate."""
    return frequency * math.log1p(rate / frequency)


def continuous_to_compounded(rate: float, frequency: int) -> float:
    return frequency * (math.exp(rate / frequency) - 1.0)
