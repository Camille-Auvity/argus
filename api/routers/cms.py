"""Convexity adjustments: Libor in arrears, CMS coupons, caplets and floorlets, CMS spread options."""

from __future__ import annotations

import math
from datetime import date
from functools import lru_cache
from typing import Literal, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import provenance_rates as prov
from api.routers.caps_fx import _curve, _curves_version
from api.routers.swaptions import _build
from qplat.models.sabr import implied_black_vol
from qplat.pricers.cms import (
    Smile, cms_option, cms_rate, lia_black, lia_replication, second_moment, spread_option, tsr_coefficients,
)

router = APIRouter(prefix="/api/cms", tags=["cms"])


class SmileSpec(BaseModel):
    model: Literal["normal", "black", "sabr"] = "sabr"
    vol: float = Field(0.009, gt=0, le=3, description="normal vol (normal, SABR: ATM) or Black vol")
    sabr_beta: float = Field(0.5, ge=0, le=1)
    sabr_rho: float = Field(-0.3, gt=-0.999, lt=0.999)
    sabr_nu: float = Field(0.4, ge=0, le=3)

    def smile(self) -> Smile:
        return Smile(self.model, self.vol, self.sabr_beta, self.sabr_rho, self.sabr_nu)


class CmsRequest(SmileSpec):
    currency: Literal["USD", "EUR"] = "EUR"
    fixing_months: int = Field(60, ge=3, le=240)
    tenor_years: int = Field(10, ge=1, le=30)
    frequency: Literal[1, 2] = 1
    accrual: Literal[0.25, 0.5, 1.0] = 1.0
    strike: Optional[float] = Field(None, ge=-0.05, le=0.5, description="None : taux swap forward")
    notional: float = Field(10_000_000, gt=0)


def _same_atm(kind: str, S: float, T: float, normal_vol: float, spec: SmileSpec) -> Smile:
    """The same at-the-money price expressed in another smile model (to isolate the effect of the wings)."""
    if kind == "black":
        return Smile("black", implied_black_vol(S, S, T, normal_vol * math.sqrt(T) / math.sqrt(2 * math.pi)))
    return Smile(kind, normal_vol, spec.sabr_beta, spec.sabr_rho, spec.sabr_nu)


def _check_positive(spec: SmileSpec, *rates: float) -> None:
    if spec.model != "normal" and min(rates) <= 0:
        raise HTTPException(422, "Black et SABR sans shift demandent des taux positifs : utiliser le modèle normal")


def _price(req: CmsRequest) -> dict:
    curve = _curve(req.currency)
    sw, fixing = _build(req.currency, req.fixing_months, req.tenor_years, req.frequency, strike=0.0)
    T, pay = sw.expiry, sw.start + req.accrual
    smile = req.smile()
    try:
        a, b, A, S, p_pay = tsr_coefficients(sw, curve, pay)
        _check_positive(req, S)
        r = cms_rate(sw, curve, pay, smile)
        K = S if req.strike is None else req.strike
        cap = cms_option(sw, curve, pay, K, smile, 1)
        floor = cms_option(sw, curve, pay, K, smile, -1)
        # the normal vol that gives the same ATM price, to compare the three smiles on equal footing
        atm_normal = req.vol if req.model != "black" else math.sqrt(2 * math.pi / T) * float(smile.options(S, np.array([S]), T, 1)[0])
        by_model = {}
        for kind in ("normal", "black", "sabr"):
            if kind != "normal" and S <= 0:
                continue
            by_model[kind] = cms_rate(sw, curve, pay, _same_atm(kind, S, T, atm_normal, req)).adjustment
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # contribution of each strike to the adjustment, and the adjustment when the integral is cut at K_max
    m2, ks, opts = second_moment(S, T, smile, n=801)
    weight = A / p_pay * a                                         # adjustment = weight * Var(S)
    seg = np.concatenate([[0.0], 0.5 * (opts[1:] + opts[:-1]) * np.diff(ks)])
    right = ks >= S
    cut = np.cumsum(np.where(right, seg, 0.0))
    left_part = 2 * float(np.sum(np.where(~right, seg, 0.0)))
    step = max(1, len(ks) // 160)
    tail = {"strike": ks[right][::step].tolist(), "adjustment": (weight * (left_part + 2 * cut[right]))[::step].tolist(),
            "option": opts[::step].tolist(), "k_all": ks[::step].tolist()}

    term = {"fixing": [], "adjustment": []}
    for years in (1, 2, 3, 5, 7, 10, 15, 20):
        sw_t, _ = _build(req.currency, 12 * years, req.tenor_years, req.frequency, strike=0.0)
        try:
            term["adjustment"].append(cms_rate(sw_t, curve, sw_t.start + req.accrual, smile).adjustment)
            term["fixing"].append(years)
        except ValueError:
            continue

    # Libor in arrears on the same dates: the rate of [T0, T0 + accrual] paid at T0 instead of T0 + accrual
    tau = req.accrual
    p0, p1 = float(curve.discount(sw.start)), float(curve.discount(sw.start + tau))
    F = (p0 / p1 - 1) / tau
    lia = None
    if F > 0 or req.model == "normal":
        try:
            lia_value = lia_replication(F, tau, T, smile, p1)
            rate_in_arrears = lia_value / (p0 * tau)
            black_vol = req.vol if req.model == "black" else implied_black_vol(F, F, T, float(smile.options(F, np.array([F]), T, 1)[0])) if F > 0 else None
            lia = {"forward": F, "in_arrears": rate_in_arrears, "adjustment": rate_in_arrears - F,
                   "value": req.notional * lia_value, "value_natural": req.notional * p0 * tau * F,
                   "black_vol": black_vol, "black_closed_form": None if black_vol is None else lia_black(F, tau, T, black_vol, p0) / (p0 * tau),
                   "variance": float(second_moment(F, T, smile)[0] - F * F)}
        except ValueError:
            lia = None

    n_acc = req.notional * req.accrual
    out = {
        "fixing": fixing.isoformat(), "T": T, "pay_time": pay, "swap_rate": S, "cms_rate": r.cms, "adjustment": r.adjustment,
        "annuity": A, "p_pay": p_pay, "a": a, "b": b, "variance": r.variance, "strike": K,
        "leg_value": n_acc * p_pay * r.cms, "leg_value_naive": n_acc * p_pay * S,
        "caplet": n_acc * cap, "floorlet": n_acc * floor, "parity_rhs": n_acc * p_pay * (r.cms - K),
        "by_model": by_model, "atm_normal": atm_normal, "tail": tail, "term": term, "lia": lia,
    }
    out["provenance"] = prov.cms(req, sw, curve, out)
    return out


@lru_cache(maxsize=128)
def _price_cached(payload: str, _version: str, _day: str) -> dict:
    return _price(CmsRequest.model_validate_json(payload))


@router.post("/price")
def price(req: CmsRequest):
    """CMS coupon of a given swap tenor: convexity adjustment by replication on the smile, caplet, floorlet, LIA."""
    return _price_cached(req.model_dump_json(), _curves_version(), date.today().isoformat())


# ----------------------------------------------------------------------------- CMS spread options

class SpreadRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    fixing_months: int = Field(24, ge=3, le=120)
    tenor_long: int = Field(10, ge=2, le=30)
    tenor_short: int = Field(2, ge=1, le=29)
    accrual: Literal[0.25, 0.5, 1.0] = 1.0
    vol_long: float = Field(0.0085, gt=0, le=0.05, description="normal vol of the long swap rate")
    vol_short: float = Field(0.0095, gt=0, le=0.05)
    correlation: float = Field(0.8, ge=-1, le=1)
    strike: float = Field(0.0, ge=-0.05, le=0.05)
    option_type: Literal["call", "put"] = "call"
    notional: float = Field(10_000_000, gt=0)
    mc_paths: int = Field(100_000, ge=10_000, le=400_000)


def _spread(req: SpreadRequest) -> dict:
    if req.tenor_short >= req.tenor_long:
        raise HTTPException(422, "le taux court doit avoir un ténor plus court que le taux long")
    curve = _curve(req.currency)
    legs = {}
    for name, tenor, vol in (("long", req.tenor_long, req.vol_long), ("short", req.tenor_short, req.vol_short)):
        sw, fixing = _build(req.currency, req.fixing_months, tenor, 1, strike=0.0)
        r = cms_rate(sw, curve, sw.start + req.accrual, Smile("normal", vol))
        legs[name] = {"tenor": tenor, "vol": vol, "forward": r.forward, "cms": r.cms, "adjustment": r.adjustment}
    T, p_pay = sw.expiry, r.p_pay
    f1, f2 = legs["long"]["cms"], legs["short"]["cms"]
    phi = 1 if req.option_type == "call" else -1
    unit, sig = spread_option(f1, f2, req.vol_long, req.vol_short, req.correlation, req.strike, T, p_pay, phi)
    twin, _ = spread_option(f1, f2, req.vol_long, req.vol_short, req.correlation, req.strike, T, p_pay, -phi)
    naive, _ = spread_option(legs["long"]["forward"], legs["short"]["forward"], req.vol_long, req.vol_short,
                             req.correlation, req.strike, T, p_pay, phi)

    # Monte Carlo on the two rates (correlated normals under the payment measure), antithetic, fixed seed
    rng = np.random.default_rng(11)
    half = req.mc_paths // 2
    z1, z2 = rng.standard_normal((2, half))
    z1, z2 = np.concatenate([z1, -z1]), np.concatenate([z2, -z2])
    s1 = f1 + req.vol_long * math.sqrt(T) * z1
    s2 = f2 + req.vol_short * math.sqrt(T) * (req.correlation * z1 + math.sqrt(1 - req.correlation**2) * z2)
    pay = p_pay * np.maximum(phi * (s1 - s2 - req.strike), 0.0)
    pairs = 0.5 * (pay[:half] + pay[half:])
    mc, se = float(pay.mean()), float(pairs.std(ddof=1) / math.sqrt(half))

    rhos = np.round(np.linspace(-1, 1, 41), 3)
    by_rho = [spread_option(f1, f2, req.vol_long, req.vol_short, float(c), req.strike, T, p_pay, phi) for c in rhos]
    strikes = np.round(np.linspace(-0.01, 0.02, 31), 5)
    by_strike = {str(c): [spread_option(f1, f2, req.vol_long, req.vol_short, c, float(k), T, p_pay, phi)[0] * 1e4 for k in strikes]
                 for c in (0.5, 0.8, 0.95)}
    n_acc = req.notional * req.accrual
    out = {
        "fixing": fixing.isoformat(), "T": T, "p_pay": p_pay, "legs": legs, "spread_forward": f1 - f2,
        "spread_forward_naive": legs["long"]["forward"] - legs["short"]["forward"], "spread_vol": sig,
        "price": n_acc * unit, "price_bp": unit / p_pay * 1e4, "twin": n_acc * twin, "naive": n_acc * naive,
        "parity_rhs": n_acc * p_pay * phi * (f1 - f2 - req.strike),
        "mc": {"price": n_acc * mc, "se": n_acc * se, "paths": 2 * half},
        "by_rho": {"rho": rhos.tolist(), "price_bp": [u / p_pay * 1e4 for u, _ in by_rho], "vol": [s for _, s in by_rho]},
        "by_strike": {"strike": strikes.tolist(), **by_strike},
    }
    out["provenance"] = prov.cms_spread(req, out)
    return out


@lru_cache(maxsize=64)
def _spread_cached(payload: str, _version: str, _day: str) -> dict:
    return _spread(SpreadRequest.model_validate_json(payload))


@router.post("/spread")
def spread(req: SpreadRequest):
    """Option on the spread of two CMS rates: Bachelier on CMS-adjusted forwards, correlation profile, MC check."""
    return _spread_cached(req.model_dump_json(), _curves_version(), date.today().isoformat())
