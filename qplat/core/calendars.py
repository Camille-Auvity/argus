"""Holiday calendars by rule, business-day conventions and payment schedules.

  TARGET    euro payments (ECB)                     EUR
  FED       Federal Reserve Banks (USD payments)    USD
  NYSE      New York Stock Exchange sessions
  EURONEXT  Euronext Paris sessions (same full-day holidays as TARGET)
  WEEKEND   weekends only (the examples of Henrard's conventions guide, ch. 5)

Rules are the ones in force today, valid from 2000 (Juneteenth: 2021 FED, 2022 NYSE); exceptional closures are
listed explicitly (NYSE; TARGET on 31 December 2001). Half-days are not modelled.
"""

from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache

DAY = timedelta(days=1)


class Roll(str, Enum):
    UNADJUSTED = "unadjusted"
    FOLLOWING = "following"
    MODIFIED_FOLLOWING = "modified_following"
    PRECEDING = "preceding"
    MODIFIED_PRECEDING = "modified_preceding"
    MODIFIED_FOLLOWING_BIMONTHLY = "modified_following_bimonthly"


def easter(year: int) -> date:
    """Western Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th given weekday of the month (Monday = 0); n = -1 for the last one."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year, month, _cal.monthrange(year, month)[1])
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _euro(year: int) -> dict[date, str]:
    e = easter(year)
    return {date(year, 1, 1): "new_year", e - 2 * DAY: "good_friday", e + DAY: "easter_monday", date(year, 5, 1): "labour_day",
            date(year, 12, 25): "christmas", date(year, 12, 26): "st_stephen"}


def _us_fixed(year: int, exchange: bool) -> dict[date, str]:
    """Fixed-date US holidays: Sunday -> Monday. A Saturday is not moved by the Fed; the NYSE closes on the Friday,
    except for New Year's Day (the Friday would belong to the previous year)."""
    days = [(date(year, 1, 1), "new_year"), (date(year, 7, 4), "independence_day"), (date(year, 12, 25), "christmas")]
    if year >= (2022 if exchange else 2021):
        days.append((date(year, 6, 19), "juneteenth"))
    if not exchange:
        days.append((date(year, 11, 11), "veterans_day"))
    out = {}
    for d, name in days:
        if d.weekday() == 6:
            out[d + DAY] = name
        elif d.weekday() == 5:
            if exchange and name != "new_year":
                out[d - DAY] = name
        else:
            out[d] = name
    return out


def _us_floating(year: int) -> dict[date, str]:
    return {nth_weekday(year, 1, 0, 3): "mlk", nth_weekday(year, 2, 0, 3): "presidents_day",
            nth_weekday(year, 5, 0, -1): "memorial_day", nth_weekday(year, 9, 0, 1): "us_labor_day",
            nth_weekday(year, 11, 3, 4): "thanksgiving"}


_NYSE_SPECIAL = {date(2001, 9, 11), date(2001, 9, 12), date(2001, 9, 13), date(2001, 9, 14), date(2004, 6, 11), date(2007, 1, 2),
                 date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5), date(2025, 1, 9)}


@lru_cache(maxsize=1024)
def holidays(name: str, year: int) -> dict[date, str]:
    """Weekday holidays of the year: date -> holiday key."""
    if name == "WEEKEND":
        return {}
    if name in ("TARGET", "EURONEXT"):
        days = _euro(year)
        if name == "TARGET" and year == 2001:
            days[date(2001, 12, 31)] = "special"     # euro cash changeover (ECB; QuantLib's TARGET: 1998, 1999 and 2001)
    elif name == "FED":
        days = {**_us_fixed(year, False), **_us_floating(year), nth_weekday(year, 10, 0, 2): "columbus_day"}
    elif name == "NYSE":
        days = {**_us_fixed(year, True), **_us_floating(year), easter(year) - 2 * DAY: "good_friday",
                **{d: "special" for d in _NYSE_SPECIAL if d.year == year}}
    else:
        raise ValueError(f"unknown calendar: {name}")
    return {d: k for d, k in sorted(days.items()) if d.weekday() < 5}


PAYMENT_CALENDAR = {"EUR": "TARGET", "USD": "FED"}
EXCHANGE_CALENDAR = {"EU": "EURONEXT", "US": "NYSE"}
SPOT_LAG = {"EUR": 2, "USD": 2}


def is_business_day(d: date, name: str) -> bool:
    return d.weekday() < 5 and d not in holidays(name, d.year)


def adjust(d: date, name: str, roll: Roll = Roll.MODIFIED_FOLLOWING) -> date:
    """Business-day convention (Henrard ch. 5). Modified following goes back when the next business day is in the next
    month; the bimonthly variant also when it crosses the 15th. Modified preceding goes forward when the previous business
    day is in the previous month (start dates of the ECB compounded €STR averages)."""
    if roll == Roll.UNADJUSTED:
        return d
    step = -DAY if roll in (Roll.PRECEDING, Roll.MODIFIED_PRECEDING) else DAY
    x = d
    while not is_business_day(x, name):
        x += step
    if roll == Roll.MODIFIED_FOLLOWING and x.month != d.month:
        return adjust(d, name, Roll.PRECEDING)
    if roll == Roll.MODIFIED_PRECEDING and x.month != d.month:
        return adjust(d, name, Roll.FOLLOWING)
    if roll == Roll.MODIFIED_FOLLOWING_BIMONTHLY and (x.month != d.month or d.day <= 15 < x.day):
        return adjust(d, name, Roll.PRECEDING)
    return x


def add_business_days(d: date, n: int, name: str) -> date:
    step = DAY if n >= 0 else -DAY
    for _ in range(abs(n)):
        d += step
        while not is_business_day(d, name):
            d += step
    return d


def add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, _cal.monthrange(y, m + 1)[1]))


def is_month_end(d: date, name: str) -> bool:
    """Last business day of its month."""
    return add_business_days(d, 1, name).month != d.month


def add_tenor(d: date, months: int, name: str, roll: Roll = Roll.MODIFIED_FOLLOWING, end_of_month: bool = True) -> date:
    """Market tenor from d: same day `months` later, rolled; from a month end, month end to month end."""
    x = add_months(d, months)
    if end_of_month and months and is_month_end(d, name):
        return adjust(date(x.year, x.month, _cal.monthrange(x.year, x.month)[1]), name, Roll.PRECEDING)
    return adjust(x, name, roll)


def spot_date(trade: date, currency: str) -> date:
    return add_business_days(trade, SPOT_LAG[currency], PAYMENT_CALENDAR[currency])


def roll_back(start: date, maturity: date, frequency: int) -> list[date]:
    """Unadjusted period ends in (start, maturity], counted back from maturity."""
    out, i = [], 0
    while (d := add_months(maturity, -i * (12 // frequency))) > start:
        out.append(d)
        i += 1
    return out[::-1]


def business_days_between(start: date, end: date, name: str) -> int:
    """Business days in [start, end)."""
    return sum(is_business_day(start + timedelta(days=i), name) for i in range((end - start).days))


def imm_date(year: int, month: int) -> date:
    """Third Wednesday of the month: start and end of the 3M STIR futures periods (Henrard ch. 10)."""
    return nth_weekday(year, month, 2, 3)


def next_imm_dates(d: date, n: int, quarterly: bool = True) -> list[date]:
    """The n IMM dates strictly after d (March, June, September, December if quarterly, else every month)."""
    out, y, m = [], d.year, d.month
    while len(out) < n:
        x = imm_date(y, m)
        if x > d and (not quarterly or m % 3 == 0):
            out.append(x)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


@dataclass(frozen=True)
class LegPeriod:
    start: date              # adjusted
    end: date                # adjusted
    start_unadjusted: date
    end_unadjusted: date
    stub: str                # "none" for a regular period, else the stub type of this period


def leg_schedule(start: date, months: int, period: int, name: str, roll: Roll = Roll.MODIFIED_FOLLOWING,
                 stub: str = "short_start", end_of_month: bool = False) -> list[LegPeriod]:
    """Swap leg dates (Henrard ch. 20): the maturity is start + tenor; the other dates are spaced by the period, counted
    back from the maturity for a stub at the start (forward from the start for a stub at the end). A short stub is
    shorter than one period, a long one merges it with the next. All dates are computed unadjusted, then adjusted;
    with the end-of-month rule and a start on the last business day of its month, every date is a month end."""
    if months <= 0 or period <= 0:
        raise ValueError("tenor and period must be positive")
    eom = end_of_month and is_month_end(start, name)

    def shift(k: int) -> date:
        x = add_months(start, k)
        return date(x.year, x.month, _cal.monthrange(x.year, x.month)[1]) if eom else x

    if stub in ("short_start", "long_start"):
        marks = sorted({months - k * period for k in range(months // period + 1)} | {0})
        marks = [m for m in marks if m >= 0]
        if stub == "long_start" and len(marks) > 2 and marks[1] % period:
            marks.pop(1)
    elif stub in ("short_end", "long_end"):
        marks = sorted(set(range(0, months, period)) | {months})
        if stub == "long_end" and len(marks) > 2 and (months - marks[-2]) % period:
            marks.pop(-2)
    else:
        raise ValueError(f"unknown stub: {stub}")
    raw = [start] + [shift(m) for m in marks[1:]]
    adj = [adjust(x, name, roll) for x in raw]
    out = []
    at_end = stub.endswith("_end")
    last = len(raw) - 2
    for i in range(len(raw) - 1):
        length = marks[i + 1] - marks[i]
        # the irregular period is the first one for a stub at the start, the last one for a stub at the end; with a
        # single period both are the same, so the requested side decides (ACT/ACT ICMA uses a different formula)
        side = "_end" if (i == last and (at_end or i > 0)) else "_start"
        kind = "none" if length == period else ("short" if length < period else "long") + side
        out.append(LegPeriod(adj[i], adj[i + 1], raw[i], raw[i + 1], kind))
    return out
