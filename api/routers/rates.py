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
    spot_date,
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
        raise HTTPException(422, "delivery must be before bond maturity")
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
    fra = FRA(req.currency, fra.start, fra.end, fwd if req.strike is None else req.strike)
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
        "calendar": cal, "trade": _date_info(today, trade, cal), "spot": spot.isoformat(), "fixing": fra.fixing.isoformat(),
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
    frequency: Literal[1, 2, 4] = 2
    roll: Roll = Roll.MODIFIED_FOLLOWING
    end_of_month: bool = False
    rate: float = Field(0.0325, ge=-0.05, le=0.5)
    notional: float = Field(10_000_000, gt=0)


@router.post("/rates/schedule")
def schedule(req: ScheduleRequest):
    """Payment schedule of a fixed leg: dates rolled one by one, accrual under every day count."""
    if not 2000 <= req.trade.year <= 2100:
        raise HTTPException(422, "année possible : 2000 à 2100")
    cal = PAYMENT_CALENDAR[req.currency]
    trade = adjust(req.trade, cal, Roll.FOLLOWING)
    effective, step = spot_date(trade, req.currency), 12 // req.frequency
    rows, prev = [], effective
    for i in range(1, req.years * req.frequency + 1):
        target = add_months(effective, i * step)
        end = target if req.roll == Roll.UNADJUSTED else add_tenor(effective, i * step, cal, req.roll, req.end_of_month)
        rows.append({**_date_info(target, end, cal), "start": prev.isoformat(), "weekday": target.weekday(), "days": (end - prev).days,
                     "fixing": add_business_days(adjust(prev, cal), -2, cal).isoformat(),
                     **{f"tau_{k}": year_fraction(prev, end, dc) for k, dc in
                        (("act360", DayCount.ACT_360), ("act365", DayCount.ACT_365F), ("thirty360", DayCount.THIRTY_360),
                         ("actact", DayCount.ACT_ACT_ISDA))}})
        prev = end
    total = {k: sum(r[f"tau_{k}"] for r in rows) * req.rate * req.notional for k in ("act360", "act365", "thirty360", "actact")}
    return {"calendar": cal, "trade": trade.isoformat(), "effective": effective.isoformat(), "maturity": prev.isoformat(),
            "rows": rows, "interest": total, "moved": sum(r["reason"] is not None for r in rows)}
