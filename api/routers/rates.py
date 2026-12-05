"""Rate curves, bonds and futures."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

import numpy as np
from fastapi import APIRouter, HTTPException

from pydantic import BaseModel, Field

from api import provenance_rates as prov
from api import services
from api.schemas import (
    BondFutureRequest, BondRequest, BondResponse, CurveResponse, CurveSeries, EquityFutureRequest,
    FuturePriceResponse,
)
from qplat.core.calendars import (
    PAYMENT_CALENDAR, Roll, add_business_days, add_months, add_tenor, adjust, business_days_between, holidays,
    leg_schedule, spot_date,
)
from qplat.core.conventions import DayCount, year_fraction
from qplat.curves import Interpolation
from qplat.instruments import BondFuture, EquityFuture, FixedRateBond
from qplat.pricers.fra import FRA, forward_rate, fra_risk, fra_value, settlement
from qplat.pricers import DiscountingBondPricer, FuturesPricer

router = APIRouter(prefix="/api", tags=["rates"])

GRID = np.round(np.linspace(0.05, 30, 300), 4)


def _curve_or_404(currency: str, interpolation: str = Interpolation.LOGLINEAR_DF.value):
    curve = services.market_curve(currency, interpolation)
    if curve is None:
        raise HTTPException(404, f"no {currency} curve in database")
    return curve


@router.get("/curves/{currency}", response_model=CurveResponse)
def get_curve(currency: str):
    currency = currency.upper()
    q = services.latest_quotes(currency)
    if q.empty:
        raise HTTPException(404, f"no {currency} curve in database")
    curves = {}
    for interp in Interpolation:
        c = _curve_or_404(currency, interp.value)
        curves[interp.value] = CurveSeries(
            zero=c.zero_rate(GRID).tolist(),
            forward=c.forward_rate(GRID[:-1], GRID[1:]).tolist() + [None],
            discount=c.discount(GRID).tolist(),
        )
    return CurveResponse(
        currency=currency, asof=str(q["asof"].iloc[0]), source=str(q.source.iloc[0]),
        quote_type=str(q.quote_type.iloc[0]),
        quotes=[{"tenor": float(t), "rate": float(r)} for t, r in zip(q.tenor_years, q.rate)],
        grid=GRID.tolist(), curves=curves,
    )


@router.get("/curves/{currency}/history")
def curve_history(currency: str):
    h = services.get_db().rate_history(currency.upper())
    if h.empty:
        return {"dates": [], "series": {}}
    piv = h.pivot_table(index="asof", columns="tenor_years", values="rate").sort_index()
    return {
        "dates": piv.index.tolist(),
        "series": {f"{t:g}": [None if np.isnan(v) else float(v) for v in piv[t]] for t in piv.columns},
    }


def _bond(req: BondRequest) -> FixedRateBond:
    return FixedRateBond(maturity=req.maturity, coupon_rate=req.coupon_rate, frequency=req.frequency)


@router.post("/bonds/analytics", response_model=BondResponse)
def bond_analytics(req: BondRequest):
    curve = _curve_or_404(req.currency)
    bond = _bond(req)
    a = DiscountingBondPricer(curve).analytics(bond)
    times, amounts = bond.cashflows()
    dfs = curve.discount(times)
    return BondResponse(
        dirty_price=a.dirty_price, clean_price=a.clean_price, accrued=a.accrued, ytm=a.ytm,
        macaulay_duration=a.macaulay_duration, modified_duration=a.modified_duration, convexity=a.convexity,
        dv01=a.dv01,
        cashflows=[{"time": float(t), "amount": float(c), "discount": float(d), "pv": float(c * d)}
                   for t, c, d in zip(times, amounts, dfs)],
        provenance=prov.bond(req, a, times, amounts, np.asarray(dfs, float)),
    )


@router.post("/futures/equity", response_model=FuturePriceResponse)
def equity_future(req: EquityFutureRequest):
    db = services.get_db()
    tickers = db.tickers()
    spot = db.latest_spot(req.ticker)
    if spot is None:
        raise HTTPException(404, f"no price for {req.ticker}")
    ccy = services.ticker_currency(req.ticker, tickers)
    row = tickers[tickers.ticker == req.ticker]
    q = float(row.dividend_yield.iloc[0]) if not row.empty and row.dividend_yield.notna().iloc[0] else 0.0
    price = FuturesPricer(_curve_or_404(ccy)).price(EquityFuture(spot=spot, maturity=req.maturity, dividend_yield=q))
    spot_date = db.spot_history(req.ticker).date.iloc[-1].strftime("%Y-%m-%d")
    return FuturePriceResponse(price=price, basis=price - spot, curve_currency=ccy,
                               provenance=prov.equity_future(req.ticker, spot, spot_date, q, ccy, req.maturity, price))


@router.post("/futures/bond", response_model=FuturePriceResponse)
def bond_future(req: BondFutureRequest):
    if req.delivery >= req.maturity:
        raise HTTPException(422, "la livraison doit précéder l'échéance de l'obligation")
    fut = BondFuture(bond=_bond(req), delivery=req.delivery, conversion_factor=req.conversion_factor)
    curve = _curve_or_404(req.currency)
    price = FuturesPricer(curve).price(fut)
    return FuturePriceResponse(price=price, curve_currency=req.currency, provenance=prov.bond_future(req, fut.bond, curve, price))


# ----------------------------------------------------------------------------- FRA

FRA_STRIP = [(1, 4), (2, 5), (3, 6), (6, 9), (9, 12), (12, 15), (1, 7), (3, 9), (6, 12), (12, 18), (12, 24)]


class FRARequest(BaseModel):
    currency: Literal["USD", "EUR"] = "USD"
    start_months: int = Field(3, ge=1, le=120)
    end_months: int = Field(6, ge=2, le=132)
    strike: Optional[float] = Field(None, ge=-0.05, le=0.5, description="None : taux forward")
    notional: float = Field(10_000_000, gt=0)
    side: Literal["payer", "receiver"] = "payer"


def _date_info(target: date, actual: date, cal: str) -> dict:
    """A contract date with the calendar date before rolling, and why it moved."""
    reason = None if target == actual else ("weekend" if target.weekday() >= 5 else holidays(cal, target.year).get(target, "month_end"))
    return {"date": actual.isoformat(), "unadjusted": target.isoformat(), "reason": reason}


@router.post("/rates/fra")
def price_fra(req: FRARequest):
    """Dated FRA: market dates, forward, value, risk, settlement profile, replication and the FRA strip."""
    if req.start_months >= req.end_months:
        raise HTTPException(422, "les mois du FRA doivent vérifier 0 < début < fin")
    curve, today = _curve_or_404(req.currency), date.today()
    cal, sign = PAYMENT_CALENDAR[req.currency], 1.0 if req.side == "payer" else -1.0
    fra = FRA.from_tenors(today, req.currency, req.start_months, req.end_months)
    fwd = forward_rate(fra, curve, today)
    fra = FRA(req.currency, fra.start, fra.end, fwd if req.strike is None else req.strike, fra.index_months)
    r, n = fra_risk(fra, curve, today), req.notional * sign
    t1, t2 = fra.times(today)
    trade = adjust(today, cal)
    spot = spot_date(trade, req.currency)
    L = np.round(np.linspace(max(fwd - 0.03, -0.02), fwd + 0.03, 61), 6)
    strip = []
    for a, b in FRA_STRIP:
        x = FRA.from_tenors(today, req.currency, a, b)
        strip.append({"label": f"{a}x{b}", "start_months": a, "end_months": b, "start": x.start.isoformat(), "end": x.end.isoformat(),
                      "days": (x.end - x.start).days, "forward": forward_rate(x, curve, today)})
    # same FRA without calendar nor spot lag: whole months on a 12-equal-months year
    n1, n2 = req.start_months / 12, req.end_months / 12
    naive = float((curve.discount(n1) / curve.discount(n2) - 1) / ((n2 - n1) * 365 / 360))
    ladder = [{"shift_bp": d, "value": n * fra_value(fra, curve.shifted(d * 1e-4), today)} for d in range(-200, 201, 20)]
    return {
        "calendar": cal, "trade": _date_info(today, trade, cal), "spot": spot.isoformat(), "fixing": fra.fixing.isoformat(), "deposit_end": fra.deposit_end.isoformat(),
        "start": _date_info(add_months(spot, req.start_months), fra.start, cal),
        "end": _date_info(add_months(spot, req.end_months), fra.end, cal),
        "days": (fra.end - fra.start).days, "tau": fra.tau, "forward": fwd, "strike": fra.strike, "naive_forward": naive,
        "value": n * r.value, "dv01": n * r.dv01, "forward01": n * r.forward01, "theta": n * r.theta,
        "replication": {"p1": float(curve.discount(t1)), "p2": float(curve.discount(t2)), "n1": n, "n2": -n * (1 + fra.strike * fra.tau)},
        "settlement": {"fixing": L.tolist(), "paid": (n * settlement(fra, L)).tolist(),
                       "undiscounted": (n * fra.tau * (L - fra.strike)).tolist()},
        "ladder": ladder, "strip": strip,
        "provenance": prov.fra(req, fra, curve, today, fwd, n * r.value, naive, cal),
    }


# ----------------------------------------------------------------------------- calendars

@router.get("/rates/calendars")
def calendars(year: Optional[int] = None):
    """Holidays of the four calendars for one year."""
    year = date.today().year if year is None else year
    if not 2000 <= year <= 2100:
        raise HTTPException(422, "année possible : 2000 à 2100")
    names = {"TARGET": "EUR", "FED": "USD", "EURONEXT": "EU", "NYSE": "US"}
    return {"year": year, "calendars": [
        {"name": c, "scope": s, "kind": "payment" if c in PAYMENT_CALENDAR.values() else "exchange",
         "business_days": business_days_between(date(year, 1, 1), date(year + 1, 1, 1), c),
         "holidays": [{"date": d.isoformat(), "key": k} for d, k in holidays(c, year).items()]}
        for c, s in names.items()]}


class ScheduleRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    trade: date = date(2025, 9, 26)
    years: int = Field(5, ge=1, le=30)
    extra_months: int = Field(0, ge=0, le=11, description="mois au-delà des années : crée une période irrégulière")
    frequency: Literal[1, 2, 4] = 2
    roll: Roll = Roll.MODIFIED_FOLLOWING
    stub: Literal["short_start", "long_start", "short_end", "long_end"] = "short_start"
    end_of_month: bool = False
    rate: float = Field(0.0325, ge=-0.05, le=0.5)
    notional: float = Field(10_000_000, gt=0)


# day counts shown on the schedule (key, convention); BUS/252 and ICMA need extra inputs and are added per row
SCHEDULE_BASES = (("act360", DayCount.ACT_360), ("act365", DayCount.ACT_365F), ("thirty360", DayCount.THIRTY_360),
                  ("thirtye360", DayCount.THIRTY_E_360), ("actact", DayCount.ACT_ACT_ISDA))


@router.post("/rates/schedule")
def schedule(req: ScheduleRequest):
    """Payment schedule of a fixed leg (Henrard ch. 20): dates computed unadjusted then rolled, stub at the start or the
    end, accrual under every day count."""
    if not 2000 <= req.trade.year <= 2100:
        raise HTTPException(422, "année possible : 2000 à 2100")
    cal = PAYMENT_CALENDAR[req.currency]
    trade = adjust(req.trade, cal, Roll.FOLLOWING)
    effective, step = spot_date(trade, req.currency), 12 // req.frequency
    periods = leg_schedule(effective, 12 * req.years + req.extra_months, step, cal, req.roll, req.stub, req.end_of_month)
    maturity = periods[-1].end
    rows = []
    for p in periods:
        taus = {k: year_fraction(p.start, p.end, dc) for k, dc in SCHEDULE_BASES}
        taus["thirtye360isda"] = year_fraction(p.start, p.end, DayCount.THIRTY_E_360_ISDA, maturity=maturity)
        taus["icma"] = year_fraction(p.start_unadjusted, p.end_unadjusted, DayCount.ACT_ACT_ICMA, frequency=req.frequency, stub=p.stub)
        taus["bus252"] = year_fraction(p.start, p.end, DayCount.BUS_252, calendar=cal)
        rows.append({**_date_info(p.end_unadjusted, p.end, cal), "start": p.start.isoformat(), "weekday": p.end_unadjusted.weekday(),
                     "days": (p.end - p.start).days, "stub": p.stub,
                     "fixing": add_business_days(p.start, -2, cal).isoformat(),
                     **{f"tau_{k}": v for k, v in taus.items()}})
    keys = [k for k in rows[0] if k.startswith("tau_")]
    total = {k[4:]: sum(r[k] for r in rows) * req.rate * req.notional for k in keys}
    return {"calendar": cal, "trade": trade.isoformat(), "effective": effective.isoformat(), "maturity": maturity.isoformat(),
            "rows": rows, "interest": total, "moved": sum(r["reason"] is not None for r in rows),
            "stubs": sum(r["stub"] != "none" for r in rows)}


class DayCountRequest(BaseModel):
    start: date = date(2024, 2, 29)
    end: date = date(2024, 8, 31)
    frequency: Literal[1, 2, 4, 12] = 2
    stub: Literal["none", "short_start", "long_start", "short_end", "long_end"] = "none"
    calendar: Literal["TARGET", "FED", "NYSE", "EURONEXT", "WEEKEND"] = "TARGET"
    is_maturity: bool = Field(False, description="la date de fin est la date d'échéance (30E/360 ISDA)")


# the examples of Henrard's guide (ch. 4 and 5), recomputed by the engine; the guide prints 0.8211... for the second
# ACT/ACT example, a typo for 2/365 + 1/366
GUIDE_EXAMPLES = [
    ("actact_1", "ACT/ACT ISDA", "2010-12-30", "2011-01-02", 3 / 365),
    ("actact_2", "ACT/ACT ISDA", "2011-12-30", "2012-01-02", 2 / 365 + 1 / 366),
    ("actact_3", "ACT/ACT ISDA", "2010-12-30", "2013-01-02", 2 + 3 / 365),
]
GUIDE_ROLLS = [
    ("following", "2011-08-18", Roll.FOLLOWING, "2011-09-19"),
    ("preceding", "2011-08-18", Roll.PRECEDING, "2011-09-16"),
    ("modified_following", "2011-06-30", Roll.MODIFIED_FOLLOWING, "2011-07-29"),
    ("bimonthly", "2011-09-15", Roll.MODIFIED_FOLLOWING_BIMONTHLY, "2011-10-14"),
    ("eom_1", "2011-02-28", None, "2011-03-31"),
    ("eom_2", "2011-04-29", None, "2011-05-31"),
    ("eom_3", "2012-02-28", None, "2012-03-28"),
]


@router.post("/rates/daycount")
def daycount(req: DayCountRequest):
    """One period under every day count of Henrard's guide (ch. 4), and the guide's examples recomputed."""
    if req.end <= req.start:
        raise HTTPException(422, "la date de fin doit suivre la date de début")
    if not (2000 <= req.start.year <= 2100 and 2000 <= req.end.year <= 2100):
        raise HTTPException(422, "année possible : 2000 à 2100")
    kw = {"maturity": req.end if req.is_maturity else None, "frequency": req.frequency, "stub": req.stub, "calendar": req.calendar}
    rows = []
    for dc in DayCount:
        try:
            rows.append({"convention": dc.value, "value": year_fraction(req.start, req.end, dc, **kw)})
        except ValueError:
            rows.append({"convention": dc.value, "value": None})
    leap = any(date(y, 2, 29) > req.start and date(y, 2, 29) <= req.end for y in range(req.start.year, req.end.year + 1)
               if (y % 4 == 0 and y % 100 != 0) or y % 400 == 0)
    examples = [{"id": i, "convention": c, "start": a, "end": b, "expected": e,
                 "value": year_fraction(date.fromisoformat(a), date.fromisoformat(b), DayCount.ACT_ACT_ISDA)} for i, c, a, b, e in GUIDE_EXAMPLES]
    rolls = []
    for i, a, roll, e in GUIDE_ROLLS:
        got = add_tenor(date.fromisoformat(a), 1, "WEEKEND", roll or Roll.MODIFIED_FOLLOWING, end_of_month=roll is None)
        rolls.append({"id": i, "start": a, "expected": e, "value": got.isoformat()})
    return {"days": (req.end - req.start).days, "business_days": business_days_between(req.start, req.end, req.calendar),
            "leap_day": leap, "rows": rows, "examples": examples, "rolls": rolls}
