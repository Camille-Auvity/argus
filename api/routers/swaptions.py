"""European swaptions: price, risk, settlement comparison, implied vols, and caps against swaptions in one model."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date
from functools import lru_cache
from typing import Literal, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import provenance_rates as prov
from api import services
from qplat.models.sabr import SabrParams, alpha_from_atm, implied_black_vol, lognormal_vol
from api.routers.caps_fx import _curve, _curves_version
from qplat.core.calendars import spot_date
from qplat.pricers.swaption import (
    Swaption, annuity, cash_annuity, cash_price_tsr, correlation, expiry_date, forward_ladder, implied_vol, lmm_paths,
    lmm_swap_values, lmm_swaption, price_swaption, rebonato_vol, swap_rate, swaption_greeks,
)

router = APIRouter(prefix="/api/swaptions", tags=["swaptions"])


class SwaptionRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    expiry_months: int = Field(24, ge=1, le=240)
    tenor_years: int = Field(5, ge=1, le=30)
    frequency: Literal[1, 2] = 1
    kind: Literal["payer", "receiver"] = "payer"
    settlement: Literal["swap", "cash"] = "swap"
    strike: Optional[float] = Field(None, ge=-0.05, le=0.5, description="None : ATM (taux swap forward)")
    model: Literal["black", "bachelier", "sabr"] = "bachelier"
    vol: float = Field(0.009, gt=0, le=3, description="Black or normal vol; with SABR, the ATM normal vol")
    sabr_beta: float = Field(0.5, ge=0, le=1)
    sabr_rho: float = Field(-0.3, gt=-0.999, lt=0.999)
    sabr_nu: float = Field(0.4, ge=0, le=3)
    notional: float = Field(10_000_000, gt=0)
    market_price: Optional[float] = Field(None, gt=0)


def _build(currency: str, months: int, tenor: int, frequency: int, **kw) -> tuple[Swaption, date]:
    today = date.today()
    expiry = expiry_date(today, months, currency)
    return Swaption.from_dates(today, expiry, currency, tenor, frequency, **kw), expiry


def _or_none(f):
    try:
        return f()
    except ValueError:
        return None


def _price(req: SwaptionRequest) -> dict:
    curve = _curve(req.currency)
    sw, expiry = _build(req.currency, req.expiry_months, req.tenor_years, req.frequency, strike=0.0, kind=req.kind,
                        settlement=req.settlement, notional=req.notional)
    S, A = swap_rate(sw, curve), annuity(sw, curve)
    sw = replace(sw, strike=S if req.strike is None else req.strike)
    sabr = None
    if req.model == "sabr":
        # alpha from the ATM normal vol; each strike is then priced with Black at the SABR vol of that strike
        if S <= 0:
            raise HTTPException(422, "le SABR sans shift demande un taux swap positif : utiliser Bachelier")
        try:
            atm_black = implied_black_vol(S, S, sw.expiry, req.vol * math.sqrt(sw.expiry) / math.sqrt(2 * math.pi))
            sabr = SabrParams(alpha_from_atm(atm_black, S, sw.expiry, req.sabr_beta, req.sabr_rho, req.sabr_nu),
                              req.sabr_beta, req.sabr_rho, req.sabr_nu)
        except ValueError as exc:
            from api.routers.sabr import alpha_error
            raise HTTPException(422, alpha_error(exc)) from exc
    model = "black" if sabr else req.model

    def vol_at(k: float) -> float:
        return float(lognormal_vol(S, max(k, 1e-6), sw.expiry, sabr)) if sabr else req.vol

    try:
        g = swaption_greeks(sw, curve, vol_at(sw.strike), model)
        swap = price_swaption(replace(sw, settlement="swap"), curve, vol_at(sw.strike), model)
        cash = price_swaption(replace(sw, settlement="cash"), curve, vol_at(sw.strike), model)
        tsr = cash_price_tsr(sw, curve, vol_at(sw.strike), model)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    other = "bachelier" if model == "black" else "black"
    unit = replace(sw, settlement="swap", notional=1.0)

    strikes = np.round(np.linspace(S - 0.025, S + 0.025, 41), 6)
    if model == "black":
        strikes = strikes[strikes > 5e-4]
    profile, smile = {"strike": strikes.tolist(), "payer": [], "receiver": []}, []
    atm_normal = _or_none(lambda: implied_vol(replace(unit, strike=S), curve, price_swaption(
        replace(unit, strike=S), curve, vol_at(S), model), "bachelier"))
    for k in strikes:
        for kind in ("payer", "receiver"):
            profile[kind].append(price_swaption(replace(sw, strike=float(k), kind=kind), curve, vol_at(float(k)), model))
        # out-of-the-money side: the implied vol is better conditioned
        x = replace(unit, strike=float(k), kind="payer" if k >= S else "receiver")
        p = price_swaption(x, curve, vol_at(float(k)), model)
        smile.append({"strike": float(k),
                      "black": _or_none(lambda: implied_vol(x, curve, p, "black")) if S > 0 and k > 0 else None,
                      "normal": _or_none(lambda: implied_vol(x, curve, p, "bachelier"))})
    return {
        "expiry": expiry.isoformat(), "start": spot_date(expiry, req.currency).isoformat(), "swap_rate": S, "strike": sw.strike,
        "annuity": A, "cash_annuity": float(curve.discount(sw.start)) * float(cash_annuity(S, len(sw.pay), sw.frequency)),
        "greeks": g.__dict__, "price_bp": g.price / req.notional * 1e4, "settlement": {"swap": swap, "cash_market": cash, "cash_tsr": tsr},
        "other_vol": _or_none(lambda: implied_vol(unit, curve, swap / req.notional, other)), "rule_normal": req.vol * S if req.model == "black" else None,
        "sabr": None if not sabr else {"alpha": sabr.alpha, "atm_black": float(lognormal_vol(S, S, sw.expiry, sabr)), "vol_at_strike": vol_at(sw.strike)},
        "atm_normal": atm_normal,
        "implied_vol": None if req.market_price is None or sabr else _or_none(lambda: implied_vol(sw, curve, req.market_price, req.model)),
        "forward_swap_value": req.notional * A * sw.phi * (S - sw.strike), "profile": profile, "smile": smile,
        "provenance": prov.swaption(req, sw, curve, S, A, g, _or_none(lambda: implied_vol(unit, curve, swap / req.notional, other)), sabr, vol_at(sw.strike)),
    }


@lru_cache(maxsize=128)
def _price_cached(payload: str, _version: str, _day: str) -> dict:
    return _price(SwaptionRequest.model_validate_json(payload))


@router.post("/price")
def price(req: SwaptionRequest):
    """One European swaption, with the three settlement values and the Black / normal vol translation."""
    return _price_cached(req.model_dump_json(), _curves_version(), date.today().isoformat())


# ----------------------------------------------------------------------------- caps vs swaptions

class ConsistencyRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    expiry_months: int = Field(60, ge=6, le=120)
    tenor_years: int = Field(10, ge=2, le=15)
    vol: float = Field(0.25, ge=0.02, le=0.8)
    beta: float = Field(0.1, ge=0, le=1)


@lru_cache(maxsize=32)
def _consistency(payload: str, _version: str, _day: str) -> dict:
    req = ConsistencyRequest.model_validate_json(payload)
    curve = _curve(req.currency)
    sw, _ = _build(req.currency, req.expiry_months, req.tenor_years, 1, strike=0.0)
    S, n = swap_rate(sw, curve), len(sw.pay)
    lad, vols = forward_ladder(sw, curve), np.full(n, req.vol)
    n_paths = 8_000 if services.config.STATIC_MODE else 20_000
    try:
        paths = lmm_paths(lad, vols, correlation(n, req.beta), sw.expiry, n_paths)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    rows = []
    for m in (0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.35, 1.5):
        k = S * m
        x = replace(sw, strike=k, kind="payer" if m >= 1 else "receiver")
        p, se = lmm_swaption(lad, paths, k, x.phi)
        vol = _or_none(lambda: implied_vol(x, curve, p, "black"))
        rows.append({"moneyness": m, "strike": k, "price_bp": p * 1e4, "se_bp": se * 1e4, "vol": vol,
                     "lo": _or_none(lambda: implied_vol(x, curve, max(p - 2 * se, 1e-12), "black")),
                     "hi": _or_none(lambda: implied_vol(x, curve, p + 2 * se, "black"))})
    rate, A = lmm_swap_values(lad, paths)
    w = A / A.sum()
    logs = np.log(rate)
    mean = float(np.sum(w * logs))
    sd = float(np.sqrt(np.sum(w * (logs - mean) ** 2)))
    betas = np.round(np.linspace(0, 0.5, 26), 3)
    atm = next(r for r in rows if r["moneyness"] == 1.0)
    return {"swap_rate": S, "cap_vol": req.vol, "rebonato": rebonato_vol(lad, vols, correlation(n, req.beta)), "atm_vol": atm["vol"],
            "n_paths": len(paths), "rows": rows, "log_skew": float(np.sum(w * ((logs - mean) / sd) ** 3)),
            "price_gap_bp": float(price_swaption(replace(sw, strike=S), curve, req.vol, "black") * 1e4 - atm["price_bp"]),
            "by_beta": {"beta": betas.tolist(), "vol": [rebonato_vol(lad, vols, correlation(n, b)) for b in betas]},
            "end_correlation": float(correlation(n, req.beta)[0, -1])}


@router.post("/consistency")
def consistency(req: ConsistencyRequest):
    """Lognormal forwards (the cap model) simulated jointly: the swaption vol they imply, by correlation and strike."""
    return _consistency(req.model_dump_json(), _curves_version(), date.today().isoformat())
