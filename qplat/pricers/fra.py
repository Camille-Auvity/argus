"""Forward rate agreement: dates by market convention, value on a single curve, settlement and replication.

A payer FRA a x b of notional N and strike K exchanges, for the period [T1, T2] (accrual tau, ACT/360),

    settlement paid at T1:  N tau (L - K) / (1 + L tau),          L fixed two business days before T1

which is worth N tau (L - K) paid at T2. On a single curve: F = (P(T1) / P(T2) - 1) / tau and

    V = N tau P(T2) (F - K) = N [P(T1) - (1 + K tau) P(T2)].
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np

from qplat.core.calendars import PAYMENT_CALENDAR, SPOT_LAG, Roll, add_business_days, add_tenor, adjust, spot_date
from qplat.core.conventions import DayCount, year_fraction
from qplat.curves.rate_curve import RateCurve


@dataclass(frozen=True)
class FRA:
    """Dated contract, seen from the payer of the fixed rate (gains when rates rise)."""

    currency: str
    start: date
    end: date
    strike: float = 0.0
    index_months: int | None = None    # tenor of the fixing index (Euribor 3M...): its deposit may end on another day

    def __post_init__(self):
        if self.end <= self.start:
            raise ValueError("FRA end must be after its start")

    @property
    def fixing(self) -> date:
        return add_business_days(self.start, -SPOT_LAG[self.currency], PAYMENT_CALENDAR[self.currency])

    @property
    def deposit_end(self) -> date | None:
        """End of the deposit underlying the fixing: start + index tenor, rolled on its own. It can differ from the FRA
        end by a few days (Henrard, ch. 22, table 22.1)."""
        if self.index_months is None:
            return None
        return add_tenor(self.start, self.index_months, PAYMENT_CALENDAR[self.currency])

    @property
    def tau(self) -> float:
        return year_fraction(self.start, self.end, DayCount.ACT_360)

    @classmethod
    def from_tenors(cls, trade: date, currency: str, start_months: int, end_months: int, strike: float = 0.0) -> "FRA":
        """Both dates are counted from spot and rolled modified following (month end to month end)."""
        if not 0 < start_months < end_months:
            raise ValueError("FRA tenors must satisfy 0 < start < end")
        cal = PAYMENT_CALENDAR[currency]
        trade = adjust(trade, cal, Roll.FOLLOWING)   # a trade date is never in the past: a month-end weekend goes forward
        spot = spot_date(trade, currency)
        return cls(currency, add_tenor(spot, start_months, cal), add_tenor(spot, end_months, cal), strike, end_months - start_months)

    def times(self, valuation: date) -> tuple[float, float]:
        return year_fraction(valuation, self.start), year_fraction(valuation, self.end)


def forward_rate(fra: FRA, curve: RateCurve, valuation: date) -> float:
    t1, t2 = fra.times(valuation)
    return float((curve.discount(t1) / curve.discount(t2) - 1.0) / fra.tau)


def fra_value(fra: FRA, curve: RateCurve, valuation: date, shift_days: float = 0.0) -> float:
    """Payer value per unit notional; 0 once settled (start date reached). `shift_days`: time passed, curve unchanged."""
    t1, t2 = fra.times(valuation)
    t1, t2 = t1 - shift_days / 365, t2 - shift_days / 365
    if t1 <= 0:
        return 0.0
    return float(curve.discount(t1) - (1 + fra.strike * fra.tau) * curve.discount(t2))


def settlement(fra: FRA, fixing) -> np.ndarray:
    """Cash paid at the start date to the payer, per unit notional, for a given fixing."""
    L = np.asarray(fixing, float)
    return fra.tau * (L - fra.strike) / (1 + L * fra.tau)


@dataclass(frozen=True)
class FRARisk:
    forward: float
    value: float
    dv01: float            # value change for -1 bp on the whole curve (bond convention)
    forward01: float       # value change for +1 bp on the forward rate alone, P(T2) unchanged
    theta: float           # one calendar day later, same curve


def fra_risk(fra: FRA, curve: RateCurve, valuation: date) -> FRARisk:
    bp = 1e-4
    v = fra_value(fra, curve, valuation)
    t2 = fra.times(valuation)[1]
    dv01 = (fra_value(fra, curve.shifted(-bp), valuation) - fra_value(fra, curve.shifted(bp), valuation)) / 2
    return FRARisk(forward_rate(fra, curve, valuation), v, dv01, fra.tau * float(curve.discount(t2)) * bp,
                   fra_value(fra, curve, valuation, 1.0) - v)
