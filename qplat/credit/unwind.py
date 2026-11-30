"""Closing out an existing CDS: mark-to-market via the RPV01, carry, and P&L attribution since the trade date.

For a protection buyer paying the coupon c, with S(t) the par spread at the remaining maturity,

    clean MTM = (S(t) - c) x RPV01(t),        dirty MTM = clean - accrued premium.

Clean follows the market quotation (the model premium leg restarts accruing today; accrued is settled apart).
A trade made at par has c = S(0): the textbook (S(t) - S(0)) x RPV01. Everything below is a fraction of the
notional; times are ACT/365F years. Premiums paid are not capitalised.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from qplat.credit.cds import ACCRUAL, CDS, HazardCurve, bootstrap_hazard, cds_legs
from qplat.curves.rate_curve import RateCurve


def accrued_premium(cds: CDS) -> float:
    """Premium accrued since the last coupon date (schedule rolled backward from maturity)."""
    elapsed = 1.0 / cds.frequency - float(cds.payment_times()[0])
    return cds.coupon * ACCRUAL * max(elapsed, 0.0)


@dataclass(frozen=True)
class UnwindResult:
    remaining: float
    coupon: float
    par_entry: float        # par spread at trade date, original maturity
    par_now: float          # par spread today, remaining maturity
    rpv01: float
    clean: float            # (S(t) - c) x RPV01
    accrued: float
    dirty: float            # cash received on unwind
    entry_value: float      # clean value at trade date (upfront paid, 0 for a par trade)
    carry: float            # premium cost since the trade date (paid + accrued)
    rolldown: float         # maturity shortens, entry spread curve unchanged
    spread_pnl: float       # spread curve moves from the entry quotes to today's, at the remaining maturity
    spread_linear: float    # of which first order: spread move x RPV01 on the entry curve
    spread_convexity: float
    total: float


def unwind(maturity: float, elapsed: float, tenors, entry_spreads, spreads, curve: RateCurve, recovery: float = 0.4,
           coupon: float | None = None, buyer: bool = True) -> tuple[UnwindResult, HazardCurve]:
    """Unwind of a CDS traded `elapsed` years ago with original maturity `maturity`. coupon=None: traded at par.

    The same discount curve is used at both dates, so no rate effect enters the attribution, which adds up exactly:
    total = clean - entry value - carry = carry effect + roll-down + spread move.
    """
    if not 0 <= elapsed < maturity:
        raise ValueError("elapsed time must be between 0 and the maturity")
    h0 = bootstrap_hazard(tenors, entry_spreads, curve, recovery)
    h1 = bootstrap_hazard(tenors, spreads, curve, recovery)
    at_entry = cds_legs(CDS(maturity=maturity, recovery=recovery), h0, curve)
    c = at_entry.par_spread if coupon is None else coupon
    now = CDS(maturity=maturity - elapsed, coupon=c, recovery=recovery)
    rolled, live = cds_legs(now, h0, curve), cds_legs(now, h1, curve)
    sign = 1.0 if buyer else -1.0
    v0, v_roll, clean = at_entry.upfront(c), rolled.upfront(c), live.upfront(c)
    carry = c * ACCRUAL * elapsed
    linear = (live.par_spread - rolled.par_spread) * rolled.rpv01
    acc = accrued_premium(now)
    return UnwindResult(
        remaining=now.maturity, coupon=c, par_entry=at_entry.par_spread, par_now=live.par_spread, rpv01=live.rpv01,
        clean=sign * clean, accrued=-sign * acc, dirty=sign * (clean - acc), entry_value=sign * v0, carry=-sign * carry,
        rolldown=sign * (v_roll - v0), spread_pnl=sign * (clean - v_roll), spread_linear=sign * linear,
        spread_convexity=sign * (clean - v_roll - linear), total=sign * (clean - v0 - carry)), h1


def offset_outcomes(cds: CDS, par_now: float, curve: RateCurve, taus) -> np.ndarray:
    """Buyer's PV, if default occurs at tau, of keeping the CDS and selling protection at `par_now`.

    The protection legs cancel: what is left is the stream par_now - c until default (or maturity). Its PV depends
    on the default time, whereas an unwind pays the clean MTM, its expectation, today.
    """
    out = []
    for tau in np.minimum(np.atleast_1d(np.asarray(taus, float)), cds.maturity):
        out.append((par_now - cds.coupon) * _annuity_until(cds, curve, float(tau)))
    return np.array(out)


def _annuity_until(cds: CDS, curve: RateCurve, tau: float) -> float:
    pay = cds.payment_times()
    starts = np.concatenate([[0.0], pay[:-1]])
    paid = pay <= tau + 1e-12
    pv = float(np.sum(ACCRUAL * (pay - starts)[paid] * np.asarray(curve.discount(pay[paid]), float)))
    if not paid.all():                                   # accrued premium settled at default
        i = int(np.argmin(paid))
        pv += ACCRUAL * (tau - starts[i]) * float(curve.discount(tau))
    return pv


def unwind_position(cds: CDS, tenors, spreads, curve: RateCurve, buyer: bool, entry_unit: float | None,
                    held: float) -> dict:
    """Unwind view of a stored position (no entry curve): price move since entry and premium carry.

    `entry_unit` is the buyer's clean value per unit of notional at entry; `held` the holding time in years.
    """
    unit = replace(cds, notional=1.0)
    legs = cds_legs(unit, bootstrap_hazard(tenors, spreads, curve, cds.recovery), curve)
    sign = 1.0 if buyer else -1.0
    clean, acc = legs.upfront(cds.coupon), accrued_premium(unit)
    price = None if entry_unit is None else sign * (clean - entry_unit)
    carry = -sign * cds.coupon * ACCRUAL * max(held, 0.0)
    return {"par_spread": legs.par_spread, "rpv01": legs.rpv01, "clean": sign * clean, "accrued": -sign * acc,
            "dirty": sign * (clean - acc), "price_pnl": price, "carry": carry,
            "total": None if price is None else price + carry}
