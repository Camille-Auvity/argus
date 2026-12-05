"""Volatility models fitted on the latest option chain: Heston calibration, SVI surface, local vol."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Literal, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from api import provenance_credit_vol as prov
from api import services
from qplat import config
from qplat.analytics import compute_smile
from qplat.models.market_models import compare_exotics, compare_path_dependent, fit_heston, fit_surface, surface_payload

router = APIRouter(prefix="/api/models", tags=["models"])


_seen_curves: dict[str, str] = {}


def _chain_version(ticker: str) -> str:
    asof = services.get_db().latest_option_asof(ticker)
    if asof is None:
        reason = ("Yahoo Finance ne diffuse pas de chaînes d'options pour ce marché"
                  if config.market_of(ticker).name == "EU" else "aucune chaîne d'options en base")
        raise HTTPException(404, reason)
    _drop_fits_on_a_new_curve(services.ticker_currency(ticker))
    return asof


def _drop_fits_on_a_new_curve(ccy: str) -> None:
    """The caches below are keyed on the option snapshot; a new rate curve (same snapshot) changes the implied vols they
    are fitted to, so they are emptied when the stored curve of the currency changes."""
    from api.routers.pricing import _curve_version
    from api.schemas import RateSpec

    version = _curve_version(RateSpec(mode="curve", currency=ccy))
    if _seen_curves.get(ccy, version) != version:
        for cached in (_market, _heston, _surface, _exotics, _path_dependent):
            cached.cache_clear()
    _seen_curves[ccy] = version


@lru_cache(maxsize=16)
def _market(ticker: str, _asof: str):
    db = services.get_db()
    chain = db.latest_option_chain(ticker)
    ccy = services.ticker_currency(ticker)
    curve = services.market_curve(ccy)
    if curve is None:
        raise HTTPException(409, f"pas de courbe {ccy} en base")
    tickers = db.tickers()
    row = tickers[tickers.ticker == ticker]
    q = float(row.dividend_yield.iloc[0]) if not row.empty and row.dividend_yield.notna().iloc[0] else 0.0
    spot = float(chain.spot.dropna().iloc[0])
    return compute_smile(chain, q, curve), spot, q, curve


@lru_cache(maxsize=16)
def _heston(ticker: str, asof: str):
    smile, spot, q, curve = _market(ticker, asof)
    try:
        return fit_heston(smile, spot, q, curve)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@lru_cache(maxsize=16)
def _surface(ticker: str, asof: str):
    smile, spot, q, curve = _market(ticker, asof)
    try:
        return fit_surface(smile, spot, q, curve)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/{ticker}/heston")
def heston(ticker: str):
    """Heston parameters calibrated on the liquid part of the smile, fit quality per expiry."""
    asof = _chain_version(ticker)
    fit = _heston(ticker, asof)
    _, spot, q, _ = _market(ticker, asof)
    p = fit.result.params
    out = {
        "asof": asof, "spot": spot, "dividend_yield": q,
        "params": {"v0": p.v0, "kappa": p.kappa, "theta": p.theta, "sigma": p.sigma, "rho": p.rho},
        "derived": {"vol_initiale": p.v0 ** 0.5, "vol_long_terme": p.theta ** 0.5, "feller": p.feller(),
                    "demi_vie_ans": 0.6931 / p.kappa},
        "quality": {"rmse_vol": fit.result.rmse_vol, "max_error_vol": fit.result.max_error_vol,
                    "n_points": fit.result.n_points, "n_evaluations": fit.result.n_evaluations,
                    "elapsed_s": fit.elapsed_s, "success": fit.result.success,
                    "at_bounds": list(fit.result.at_bounds)},
        "curves": fit.curves,
    }
    out["provenance"] = prov.heston(ticker, asof, spot, q, fit)
    return out


@router.get("/{ticker}/surface")
def surface(ticker: str):
    """SVI slices, no-arbitrage report, implied and Dupire local vol grids."""
    asof = _chain_version(ticker)
    smile, spot, q, _ = _market(ticker, asof)
    payload = surface_payload(_surface(ticker, asof), smile)
    return {"asof": asof, "spot": spot, **payload, "provenance": prov.surface(ticker, asof, spot, payload)}


@router.get("/{ticker}/surface/history")
def surface_history(ticker: str):
    """One SVI surface per day: constant-maturity ATM vols, 3-month skew and a coarse grid of the whole surface."""
    df = services.get_db().vol_surface_history(ticker)
    if df.empty:
        _chain_version(ticker)          # 404 with the reason when the ticker has no options at all
        raise HTTPException(404, "pas encore d'historique de surface pour ce titre")
    grids = [json.loads(g) for g in df["grid"]]
    num = lambda col: [None if pd.isna(v) else float(v) for v in df[col]]  # noqa: E731
    return {
        "ticker": ticker, "dates": df["date"].tolist(), "spot": num("spot"),
        "atm": {key: num(key) for key in ("atm_1m", "atm_3m", "atm_6m", "atm_1y")},
        "skew_3m": num("skew_3m"), "rmse": num("rmse"),
        "moneyness": grids[-1]["moneyness"], "days": grids[-1]["days"], "grids": [g["iv"] for g in grids],
    }


class BarrierSpec(BaseModel):
    expiry: float = Field(1.0, gt=0.05, le=3)
    strike_pct: float = Field(1.0, gt=0)
    barrier_pct: float = Field(0.8, gt=0)
    barrier_type: Literal["down-and-out", "down-and-in", "up-and-out", "up-and-in"] = "down-and-out"
    option_type: Literal["call", "put"] = "call"


class AutocallSpec(BaseModel):
    maturity: float = Field(3.0, gt=0.25, le=5)
    frequency: Literal[1, 2, 4, 12] = 4
    coupon_rate: float = Field(0.02, ge=0, le=0.5)
    autocall_barrier: float = Field(1.0, gt=0)
    coupon_barrier: float = Field(0.7, ge=0)
    protection_barrier: float = Field(0.6, ge=0)
    memory: bool = True

    @model_validator(mode="after")
    def whole_periods(self):
        n = self.maturity * self.frequency
        if abs(n - round(n)) > 1e-9:
            raise ValueError("la maturité doit compter un nombre entier de périodes d'observation")
        return self


class ExoticsRequest(BaseModel):
    barrier: BarrierSpec = BarrierSpec()
    autocall: AutocallSpec = AutocallSpec()
    n_paths: int = Field(40_000, ge=5_000, le=200_000)


@lru_cache(maxsize=32)
def _exotics(ticker: str, asof: str, payload: str):
    req = ExoticsRequest.model_validate_json(payload)
    _, spot, q, curve = _market(ticker, asof)
    b = req.barrier
    return compare_exotics(
        spot, q, curve, _heston(ticker, asof).result.params, _surface(ticker, asof),
        {"expiry": b.expiry, "strike": b.strike_pct * spot, "barrier": b.barrier_pct * spot,
         "barrier_type": b.barrier_type, "option_type": b.option_type},
        req.autocall.model_dump(), n_paths=req.n_paths)


@router.post("/{ticker}/exotics")
def exotics(ticker: str, req: ExoticsRequest):
    """The same barrier and autocall priced under flat BS vol, Heston and Dupire local vol."""
    asof = _chain_version(ticker)
    return _exotics(ticker, asof, req.model_dump_json())


class DigitalSpec(BaseModel):
    expiry: float = Field(0.5, gt=0.05, le=3)
    strike_pct: float = Field(1.0, gt=0)
    option_type: Literal["call", "put"] = "call"


class AsianSpec(BaseModel):
    expiry: float = Field(1.0, gt=0.05, le=3)
    strike_pct: float = Field(1.0, gt=0)
    n_fixings: int = Field(12, ge=1, le=260)
    option_type: Literal["call", "put"] = "call"


class CliquetSpec(BaseModel):
    maturity: float = Field(2.0, gt=0.25, le=5)
    frequency: Literal[1, 2, 4, 12] = 4
    local_floor: Optional[float] = Field(-0.05, ge=-1)
    local_cap: Optional[float] = Field(0.05, ge=-1)
    global_floor: Optional[float] = 0.0
    global_cap: Optional[float] = None


class PathDependentRequest(BaseModel):
    digital: DigitalSpec = DigitalSpec()
    asian: AsianSpec = AsianSpec()
    cliquet: CliquetSpec = CliquetSpec()
    n_paths: int = Field(40_000, ge=5_000, le=200_000)


@lru_cache(maxsize=32)
def _path_dependent(ticker: str, asof: str, payload: str):
    req = PathDependentRequest.model_validate_json(payload)
    _, spot, q, curve = _market(ticker, asof)
    d, a = req.digital, req.asian
    return compare_path_dependent(
        spot, q, curve, _heston(ticker, asof).result.params, _surface(ticker, asof),
        {"expiry": d.expiry, "strike": d.strike_pct * spot, "option_type": d.option_type},
        {"expiry": a.expiry, "strike": a.strike_pct * spot, "n_fixings": a.n_fixings, "option_type": a.option_type},
        req.cliquet.model_dump(), n_paths=req.n_paths)


@router.post("/{ticker}/path-dependent")
def path_dependent(ticker: str, req: PathDependentRequest):
    """Digital, Asian and cliquet priced under flat BS vol, Heston and Dupire local vol."""
    asof = _chain_version(ticker)
    return _path_dependent(ticker, asof, req.model_dump_json())
