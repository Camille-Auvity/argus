"""Overnight (risk-free) rates after LIBOR: compounding in arrears, OIS swaps, overnight futures, IBOR fallbacks.

References: M. Henrard, *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition (2024), ch. 10
(overnight futures, eq. 10.1-10.4), ch. 21 (OIS), section 8.18 (fallback spreads); ECB, "Compounded €STR average
rates and index" and New York Fed, "SOFR Averages and Index" (the published values this module reproduces);
Hull and White (1990) for the futures convexity, with the G1++ formulas of Brigo and Mercurio (2006).

Compounding. A fixing r_d published for business day d applies from d to the next business day (weekends and holidays
carry the last rate). Over [S, E), with delta_d the ACT/360 accrual of each fixing,

    1 + delta r = prod_d (1 + delta_d r_d),        arithmetic average: r = (1/delta) sum_d delta_d r_d.

A start that is not a fixing date takes the preceding fixing, as in the New York Fed averages (start = publication
date minus 30, 90 or 180 calendar days). The ECB averages start on the same day one to twelve months earlier, rolled by
modified preceding (checked against every published value of the test extract).

Projection. On a deterministic curve the daily forwards compound exactly to P(S)/P(E): the unknown part of a period is
P(a)/P(b) - 1, whatever the day count. Under Hull-White the expectation under the bank-account measure is larger
(convexity of a futures contract, margined daily):

    E^Q[exp int_a^b r du] = P(a)/P(b) exp{1/2 [V(0,b) - V(0,a) + B(a,b)^2 Var x(a) + V(a,b)]}.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from qplat.core.calendars import Roll, add_business_days, add_months, adjust, imm_date, is_business_day, leg_schedule
from qplat.core.conventions import DayCount, year_fraction
from qplat.core.indices import OIS_CONVENTIONS, OVERNIGHT_INDICES
from qplat.curves.rate_curve import RateCurve

DAY = timedelta(days=1)


def _as_series(fixings) -> pd.Series:
    """Fixings indexed by datetime.date, sorted (a series already in that form is returned as is)."""
    if isinstance(fixings, pd.Series) and len(fixings) and type(fixings.index[0]) is date and fixings.dtype == float \
            and fixings.index.is_monotonic_increasing:
        return fixings
    s = pd.Series(fixings, dtype=float) if not isinstance(fixings, pd.Series) else fixings.astype(float)
    s.index = [d if isinstance(d, date) else date.fromisoformat(str(d)[:10]) for d in s.index]
    return s.sort_index()


@dataclass(frozen=True)
class Accrual:
    """Compounding of published fixings over [start, end)."""
    start: date
    end: date
    factor: float                  # prod (1 + delta_d r_d)
    average: float                 # (1/delta) sum delta_d r_d
    delta: float                   # ACT/360 (or the index day count) of [start, end)
    fixings: int                   # number of fixings used

    @property
    def rate(self) -> float:
        """Compounded rate in the index convention: (factor - 1) / delta."""
        return (self.factor - 1) / self.delta if self.delta > 0 else 0.0


def accrue(fixings, start: date, end: date, day_count: DayCount = DayCount.ACT_360) -> Accrual:
    """Compound published fixings over [start, end); every day of the period needs a fixing on or before it."""
    s = _as_series(fixings)
    if end <= start:
        return Accrual(start, end, 1.0, 0.0, 0.0, 0)
    i0 = int(s.index.searchsorted(start, side="right")) - 1       # last fixing on or before the start
    if i0 < 0:
        raise ValueError(f"no fixing on or before {start}")
    i1 = int(s.index.searchsorted(end, side="left"))               # fixings strictly before the end
    used, rates = list(s.index[i0:i1]), s.to_numpy()[i0:i1]
    factor, weighted = 1.0, 0.0
    for i, d in enumerate(used):
        a = max(d, start)
        b = used[i + 1] if i + 1 < len(used) else end
        delta = year_fraction(a, b, day_count)
        factor *= 1 + delta * float(rates[i])
        weighted += delta * float(rates[i])
    delta = year_fraction(start, end, day_count)
    return Accrual(start, end, factor, weighted / delta, delta, len(used))


def known_until(fixings, calendar: str) -> date:
    """End of the period covered by the last published fixing (the next business day)."""
    last = _as_series(fixings).index[-1]
    return add_business_days(last, 1, calendar)


# ----------------------------------------------------------------------------- periods mixing fixings and the curve

@dataclass(frozen=True)
class PeriodFactor:
    realised: float                # compounded factor of the published fixings
    bridge: float                  # last fixing carried to the valuation date (today's rate is published tomorrow)
    projected: float               # forward factor from the curve (or its Hull-White expectation)
    delta: float                   # accrual of the whole period
    known_fraction: float          # share of the period already fixed

    @property
    def factor(self) -> float:
        return self.realised * self.bridge * self.projected

    @property
    def rate(self) -> float:
        return (self.factor - 1) / self.delta


def _t(valuation: date, d: date) -> float:
    return max(year_fraction(valuation, d), 0.0)


def expected_growth(curve: RateCurve, a: float, b: float, hw=None) -> float:
    """E[exp int_a^b r du]: P(a)/P(b) on a deterministic curve, with the Hull-White convexity when `hw` is given."""
    if b <= a:
        return 1.0
    ratio = float(curve.discount(a)) / float(curve.discount(b))
    if hw is None:
        return ratio
    conv = 0.5 * (float(hw.V(0.0, b)) - float(hw.V(0.0, a)) + float(hw.B(a, b)) ** 2 * hw.var_x(a) + float(hw.V(a, b)))
    return ratio * math.exp(conv)


def period_factor(fixings, start: date, end: date, curve: RateCurve, valuation: date, calendar: str,
                  day_count: DayCount = DayCount.ACT_360, hw=None) -> PeriodFactor:
    """Compounded factor of [start, end): published fixings, then the last fixing up to the valuation date, then the
    curve (or its Hull-White expectation)."""
    s = _as_series(fixings) if fixings is not None and len(fixings) else pd.Series(dtype=float)
    delta = year_fraction(start, end, day_count)
    realised, bridge, k = 1.0, 1.0, start
    if not s.empty and start <= valuation:
        k = min(known_until(s, calendar), end)
        if k > start:
            realised = accrue(s, start, k, day_count).factor
        else:
            k = start
        if k < min(valuation, end):
            v = min(valuation, end)
            bridge = 1 + year_fraction(k, v, day_count) * float(s.iloc[-1])
            k = v
    elif start < valuation:
        k = start                   # no fixings: the past is projected like the future (curve times clipped at 0)
    projected = expected_growth(curve, _t(valuation, max(k, start)), _t(valuation, end), hw) if k < end else 1.0
    known = (k - start).days / max((end - start).days, 1)
    return PeriodFactor(realised, bridge, projected, delta, min(max(known, 0.0), 1.0))


# ----------------------------------------------------------------------------- OIS

@dataclass(frozen=True)
class OISPeriod:
    start: date
    end: date
    pay: date
    fixed_accrual: float
    float_rate: float               # expected compounded rate of the period
    known_fraction: float
    discount: float


@dataclass(frozen=True)
class OISResult:
    value: float                    # payer of the fixed rate (receives the overnight leg)
    fixed_leg: float
    float_leg: float
    annuity: float                  # sum delta_i P(pay_i), per unit notional
    par_rate: float
    dv01: float                     # value change for a parallel curve shift of -1 bp
    periods: list[OISPeriod] = field(default_factory=list)


@dataclass(frozen=True)
class OIS:
    index: str
    start: date
    end: date
    fixed_rate: float
    notional: float = 1.0

    @property
    def convention(self):
        return OIS_CONVENTIONS[self.index]

    @property
    def calendar(self) -> str:
        cal = OVERNIGHT_INDICES[self.index].calendar
        if cal is None:
            raise ValueError(f"no calendar modelled for {self.index}")
        return cal

    def schedule(self) -> list[tuple[date, date, date]]:
        """Annual periods counted back from the maturity (a single one under a year), rolled modified following; the
        payment comes `pay_lag` business days after the period end (Henrard, ch. 21, table 21.1)."""
        cal, c = self.calendar, self.convention
        months = (self.end.year - self.start.year) * 12 + self.end.month - self.start.month
        if adjust(add_months(self.start, months), cal) < self.end:     # compare rolled dates: the end is rolled
            months += 1
        periods = leg_schedule(self.start, max(months, 1), c.period_months, cal, Roll.MODIFIED_FOLLOWING, "short_start")
        out = []
        for p in periods:
            end = self.end if p is periods[-1] else p.end
            out.append((p.start, end, add_business_days(end, c.pay_lag, cal)))
        return out

    @classmethod
    def spot_starting(cls, index: str, trade: date, months: int, fixed_rate: float = 0.0, notional: float = 1.0) -> "OIS":
        c, cal = OIS_CONVENTIONS[index], OVERNIGHT_INDICES[index].calendar
        start = add_business_days(adjust(trade, cal, Roll.FOLLOWING), c.spot_lag, cal)
        return cls(index, start, adjust(add_months(start, months), cal), fixed_rate, notional)


def ois_value(ois: OIS, curve: RateCurve, valuation: date, fixings=None, hw=None) -> OISResult:
    """Value of the OIS from the payer of the fixed rate; periods already paid are dropped."""
    c, cal = ois.convention, ois.calendar
    day_count = OVERNIGHT_INDICES[ois.index].day_count

    def legs(crv):
        rows, fixed, flt, ann = [], 0.0, 0.0, 0.0
        for start, end, pay in ois.schedule():
            if pay <= valuation:
                continue
            pf = period_factor(fixings, start, end, crv, valuation, cal, day_count, hw)
            df = float(crv.discount(_t(valuation, pay)))
            acc = year_fraction(start, end, c.fixed_day_count)
            ann += acc * df
            flt += (pf.factor - 1) * df
            rows.append(OISPeriod(start, end, pay, acc, pf.rate, pf.known_fraction, df))
        return rows, flt, ann

    rows, flt, ann = legs(curve)
    n = ois.notional
    fixed = n * ois.fixed_rate * ann
    value = n * flt - fixed
    _, flt_d, ann_d = legs(curve.shifted(-1e-4))
    dv01 = (n * flt_d - n * ois.fixed_rate * ann_d) - value
    return OISResult(value, fixed, n * flt, ann, flt / ann if ann > 0 else float("nan"), dv01, rows)


# ----------------------------------------------------------------------------- overnight futures

@dataclass(frozen=True)
class RFRFuture:
    index: str
    kind: str                      # "3M" (composition, IMM to IMM) or "1M" (arithmetic average over the month)
    start: date
    end: date

    @property
    def label(self) -> str:
        return f"{self.kind} {self.start:%b%y}"


def quarterly_futures(index: str, valuation: date, n: int = 8) -> list[RFRFuture]:
    """3M contracts: accrual from the third Wednesday of a quarterly month to the next one (Henrard 10.2), named by the
    start month; the ones not yet ended."""
    y, m = valuation.year, ((valuation.month - 1) // 3) * 3 + 3      # quarterly month of the current quarter
    y, m = (y - 1, m + 6) if m <= 6 else (y, m - 6)                  # two quarters back: a contract may still accrue
    out = []
    while len(out) < n:
        start = imm_date(y, m)
        ny, nm = (y + 1, 3) if m == 12 else (y, m + 3)
        end = imm_date(ny, nm)
        if end > valuation:
            out.append(RFRFuture(index, "3M", start, end))
        y, m = ny, nm
    return out


def monthly_futures(index: str, valuation: date, n: int = 6) -> list[RFRFuture]:
    """1M contracts: arithmetic average over the calendar month (Henrard 10.1)."""
    out, first = [], date(valuation.year, valuation.month, 1)
    for k in range(n):
        s = add_months(first, k)
        out.append(RFRFuture(index, "1M", s, add_months(s, 1)))
    return out


@dataclass(frozen=True)
class FutureQuote:
    contract: RFRFuture
    forward_rate: float            # on the curve, no convexity
    futures_rate: float            # with the Hull-White convexity (= forward without a model)
    known_fraction: float

    @property
    def convexity(self) -> float:
        return self.futures_rate - self.forward_rate

    @property
    def price(self) -> float:
        """Exchange quote: 100 (1 - r)."""
        return 100 * (1 - self.futures_rate)


def _arithmetic(fut: RFRFuture, fixings, curve: RateCurve, valuation: date, calendar: str, hw) -> tuple[float, float]:
    """Expected arithmetic average: published fixings, then day by day the expected overnight rate
    (E[exp int r] - 1) / delta_d over each business day."""
    s = _as_series(fixings) if fixings is not None and len(fixings) else pd.Series(dtype=float)
    days, d = [], fut.start
    while d < fut.end:
        days.append(d)
        d += DAY
    total = (fut.end - fut.start).days / 360
    weighted, known = 0.0, 0
    last = s.index[-1] if not s.empty else None
    for d in days:
        # the rate of a calendar day is the one of the last business day on or before it: a weekend valued on Saturday
        # still runs on Friday's fixing, already set, not on a curve projection squeezed into the remaining days
        b = d
        while not is_business_day(b, calendar):
            b -= DAY
        if last is not None and b <= valuation and b <= last:
            r = float(s[[x for x in s.index if x <= b][-1]])
            known += 1
        elif last is not None and b < valuation:
            r = float(s.iloc[-1])
            known += 1
        else:
            nb = add_business_days(b, 1, calendar)
            a_t, b_t = _t(valuation, b), _t(valuation, nb)
            dd = year_fraction(b, nb, DayCount.ACT_360)
            r = (expected_growth(curve, a_t, b_t, hw) - 1) / dd if b_t > a_t else float(s.iloc[-1]) if not s.empty else 0.0
        weighted += r / 360
    return weighted / total, known / len(days)


def future_quote(fut: RFRFuture, fixings, curve: RateCurve, valuation: date, hw=None) -> FutureQuote:
    cal = OVERNIGHT_INDICES[fut.index].calendar
    if fut.kind == "3M":
        fwd = period_factor(fixings, fut.start, fut.end, curve, valuation, cal)
        fut_r = period_factor(fixings, fut.start, fut.end, curve, valuation, cal, hw=hw) if hw is not None else fwd
        return FutureQuote(fut, fwd.rate, fut_r.rate, fwd.known_fraction)
    fwd, known = _arithmetic(fut, fixings, curve, valuation, cal, None)
    fut_r = _arithmetic(fut, fixings, curve, valuation, cal, hw)[0] if hw is not None else fwd
    return FutureQuote(fut, fwd, fut_r, known)


# ----------------------------------------------------------------------------- IBOR fallback

TENOR_MONTHS = {"1M": 1, "2M": 2, "3M": 3, "6M": 6, "12M": 12}


def fallback_rate(fixings, end: date, tenor: str, spread_bp: float, calendar: str) -> tuple[float, Accrual]:
    """Fallback for an IBOR of tenor `tenor` whose period ends on `end`: the overnight rate compounded in arrears over
    the period, plus the fixed ISDA spread (Henrard 8.18). The ISDA definitions also shift the observation period two
    business days back; this is not applied here."""
    start = adjust(add_months(end, -TENOR_MONTHS[tenor]), calendar, Roll.MODIFIED_PRECEDING)
    acc = accrue(fixings, start, end)
    return acc.rate + spread_bp * 1e-4, acc
