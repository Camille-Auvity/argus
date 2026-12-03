"""Step-by-step views of each pricing method (same engine code paths as /api/price)."""

from __future__ import annotations

import dataclasses
import math
from functools import lru_cache
from typing import Literal, Optional

import numpy as np
import pandas as pd

from fastapi import APIRouter
from pydantic import Field
from scipy.stats import norm

from api import services
from api.routers.pricing import _cache_key, _price_vanilla, _vanilla
from api.schemas import VanillaRequest
from qplat.analytics import explain
from qplat.data.market import realized_vol
from qplat.instruments.base import OptionType
from qplat.pricers import BinomialTreePricer, BlackScholesPricer, MonteCarloPricer

router = APIRouter(prefix="/api/explain", tags=["methods"])


class TreeExplainRequest(VanillaRequest):
    display_steps: int = Field(6, ge=1, le=12)


class LsmExplainRequest(VanillaRequest):
    lsm_steps: int = Field(50, ge=5, le=200)
    snapshot_step: int | None = Field(None, ge=0)


class GreeksExplainRequest(VanillaRequest):
    method: Literal["tree", "mc"] = "tree"


@lru_cache(maxsize=64)
def _bs(payload: str, _curve: str):
    return explain.explain_black_scholes(_vanilla(VanillaRequest.model_validate_json(payload)))


@lru_cache(maxsize=64)
def _tree(payload: str, _curve: str):
    req = TreeExplainRequest.model_validate_json(payload)
    return explain.explain_tree(_vanilla(req), req.display_steps)


@lru_cache(maxsize=64)
def _mc(payload: str, _curve: str):
    req = VanillaRequest.model_validate_json(payload)
    return explain.explain_monte_carlo(_vanilla(req), n_paths=req.mc_paths)


@lru_cache(maxsize=64)
def _lsm(payload: str, _curve: str):
    req = LsmExplainRequest.model_validate_json(payload)
    return explain.explain_lsm(_vanilla(req), n_paths=min(req.mc_paths, 200_000), lsm_steps=req.lsm_steps,
                               snapshot_step=req.snapshot_step)


@lru_cache(maxsize=64)
def _greeks(payload: str, _curve: str):
    req = GreeksExplainRequest.model_validate_json(payload)
    return explain.explain_greeks(_vanilla(req), req.method, req.tree_steps, req.mc_paths)


@router.post("/black-scholes")
def black_scholes(req: VanillaRequest):
    """d1, d2, N(d1), N(d2), the two terms of the formula and the risk-neutral density of S_T."""
    return _bs(*_cache_key(req))


@router.post("/tree")
def tree(req: TreeExplainRequest):
    """Full small lattice (spot, value, exercise per node), u/d/p, convergence in N, exercise frontier."""
    return _tree(*_cache_key(req))


@router.post("/monte-carlo")
def monte_carlo(req: VanillaRequest):
    """Sample paths, distribution of S_T and payoffs, running estimate with 95% CI, antithetic gain."""
    return _mc(*_cache_key(req))


@router.post("/lsm")
def lsm(req: LsmExplainRequest):
    """Longstaff-Schwartz regression snapshot and estimated exercise frontier vs the tree's."""
    return _lsm(*_cache_key(req))


@router.post("/greeks")
def greeks(req: GreeksExplainRequest):
    """Bumped repricings behind each finite-difference Greek, vs closed form when available."""
    return _greeks(*_cache_key(req))


# ----------------------------------------------------------------------------- provenance of the vanilla page

class ProvenanceRequest(VanillaRequest):
    ticker: Optional[str] = Field(None, max_length=20, description="underlying whose stored data the inputs are compared with")


def _ticker_inputs(ticker: str | None) -> dict:
    """What the page proposes by default for this underlying, and where each value comes from."""
    if not ticker:
        return {}
    db = services.get_db()
    tickers = db.tickers()
    history = db.spot_history(ticker)
    if history.empty:
        return {}
    closes = history.close.astype(float)
    rets = np.log(closes).diff().dropna().tail(252)
    row = tickers[tickers.ticker == ticker]
    get = (lambda col: row[col].iloc[0] if not row.empty and pd.notna(row[col].iloc[0]) else None)
    rv = realized_vol(closes) if len(closes) > 30 else None
    return {
        "spot": float(closes.iloc[-1]), "spot_date": history.date.iloc[-1].strftime("%Y-%m-%d"),
        "vol": None if rv is None or not np.isfinite(rv) else float(rv), "vol_returns": int(len(rets)),
        "vol_from": history.date.iloc[-len(rets) - 1].strftime("%Y-%m-%d") if len(rets) else None,
        "dividend_yield": float(get("dividend_yield") or 0.0), "dividend_updated": get("updated_at"),
    }


@lru_cache(maxsize=64)
def _provenance(payload: str, _curve: str) -> dict:
    req = ProvenanceRequest.model_validate_json(payload)
    opt = _vanilla(req)
    T, curve = opt.expiry, opt.curve
    r, P = float(curve.zero_rate(T)), float(curve.discount(T))
    if req.rate.mode == "curve":
        q = services.latest_quotes(req.rate.currency)
        rate = {"mode": "curve", "currency": req.rate.currency, "source": str(q.source.iloc[0]), "asof": str(q["asof"].iloc[0]),
                "quote_type": str(q.quote_type.iloc[0]), "pillars": [float(t) for t in q.tenor_years]}
    else:
        rate = {"mode": "flat"}
    rate.update(zero=r, discount=P)

    bs = explain.explain_black_scholes(opt)
    eu = explain.as_european(opt)
    bs_greeks = services.scaled_greeks(BlackScholesPricer().greeks(eu)).model_dump()
    s, k, qy = opt.spot, opt.strike, opt.dividend_yield
    d1 = next(x["value"] for x in bs["steps"] if x["label"] == "d₁")
    parity = {"call": BlackScholesPricer().price(explain.as_european(dataclasses.replace(eu, option_type=OptionType.CALL))),
              "put": BlackScholesPricer().price(explain.as_european(dataclasses.replace(eu, option_type=OptionType.PUT))),
              "forward_value": s * math.exp(-qy * T) - k * P}

    results = {m.method: m for m in _price_vanilla(*_cache_key(VanillaRequest.model_validate_json(payload))).results}
    tree_name, mc_name = BinomialTreePricer.name, MonteCarloPricer.name
    tp = BinomialTreePricer.parameters(opt, req.tree_steps)
    mc = results[mc_name]
    return {
        "inputs": {"spot": s, "strike": k, "T": T, "vol": opt.vol, "dividend_yield": qy, "option_type": req.option_type,
                   "exercise": req.exercise, "market": _ticker_inputs(req.ticker), "rate": rate},
        "black_scholes": {"steps": bs["steps"], "d1": d1, "n_d1": float(norm.pdf(d1)), "forward": bs["forward"],
                          "prob_itm": bs["prob_itm"], "price": bs["price"], "greeks": bs_greeks, "european_only": req.exercise == "american"},
        "tree": {"steps": req.tree_steps, "dt": tp.dt, "u": tp.u, "d": tp.d, "p": float(tp.p[0]), "p_last": float(tp.p[-1]),
                 "step_discount": float(tp.step_disc[0]), "price": results[tree_name].greeks.price},
        "monte_carlo": {"paths": req.mc_paths, "price": mc.greeks.price, "std_error": mc.std_error, "antithetic": True, "seed": 42,
                        "lsm_steps": 50 if req.exercise == "american" else None, "lsm_degree": 3 if req.exercise == "american" else None},
        "bumps": {"spot_rel": 0.01, "vol_abs": 0.01, "rate_abs": 1e-4, "days": 1},
        "checks": {"parity": parity, "intrinsic": max((s - k) if req.option_type == "call" else (k - s), 0.0)},
    }


@router.post("/vanilla/provenance")
def vanilla_provenance(req: ProvenanceRequest):
    """Where every number of the vanilla page comes from: inputs and their source, the closed-form calculation with
    today's numbers, the settings of each numerical method, and consistency checks."""
    return _provenance(*_cache_key(req))
