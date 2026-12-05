"""Course page: options step by step, for a reader who starts from zero.

Every lesson follows one real listed contract (an at-the-money SPY call about three months out, chosen from the
latest stored chain), so the numbers on the page are today's market numbers, computed by the engine: payoff and
premium, replication in a one-period tree, the Black-Scholes formula step by step and its tree limit, and the
implied volatility found by bisection, then the Greeks and the delta hedge; the last lesson leaves options for rates (discounting, the Treasury curve
bootstrapped from par yields, a par bond and its duration). References: Hull, Options, Futures and Other Derivatives (ch. 4, 10, 13, 15, 19);
Cox, Ross and Rubinstein (1979); EDHEC Continuous-Time Finance, lecture 2.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

import numpy as np
import pandas as pd
from fastapi import APIRouter, HTTPException, Query

from api import services
from api.schemas import RateSpec
from qplat.analytics.smile import compute_smile, expiry_year_fraction
from qplat.data.market import realized_vol
from qplat.instruments import EuropeanOption, FixedRateBond
from qplat.pricers import BinomialTreePricer, BlackScholesPricer
from qplat.pricers.rates import yield_shift_profile
from qplat.pricers.black_scholes import bs_breakdown, bs_price, implied_vol_bisection, implied_volatility
from qplat.theory.hedging import bs_value_delta_gamma, one_step_hedged_pnl
from qplat.theory.replication import build_tree, expected_value_under

router = APIRouter(prefix="/api/learn", tags=["learn"])

TARGET_DAYS = 91                 # about three months: liquid, and long enough for the volatility to matter
TREE_STEPS = (1, 2, 3, 4, 5, 10, 20, 50, 100, 250, 500)


def _two_sided(df: pd.DataFrame) -> pd.DataFrame:
    return df[(df.bid > 0) & (df.ask > 0)]


@lru_cache(maxsize=8)
def _contract_cached(ticker: str, asof: str) -> dict:
    db = services.get_db()
    chain = db.latest_option_chain(ticker)
    spot = float(chain.spot.dropna().iloc[0])
    chain = chain.assign(T=[expiry_year_fraction(asof, e) for e in chain.expiry])
    quoted = _two_sided(chain[chain.option_type == "call"]).expiry.unique()   # expiries with a tradeable call
    expiries = chain[chain.expiry.isin(quoted)].groupby("expiry").T.first()
    expiries = expiries[expiries * 365 >= 30]
    if expiries.empty:
        raise HTTPException(422, "aucune échéance d'au moins 30 jours dans la chaîne d'options")
    expiry = str((expiries * 365 - TARGET_DAYS).abs().idxmin())
    calls = _two_sided(chain[(chain.expiry == expiry) & (chain.option_type == "call")])
    if calls.empty:
        raise HTTPException(422, "aucun call coté des deux côtés à cette échéance")
    row = calls.iloc[int((calls.strike - spot).abs().to_numpy().argmin())]
    K, T = float(row.strike), float(row["T"])
    puts = _two_sided(chain[(chain.expiry == expiry) & (chain.option_type == "put") & (chain.strike == K)])
    tickers = db.tickers()
    info = tickers[tickers.ticker == ticker]
    q = float(info.dividend_yield.iloc[0]) if not info.empty and pd.notna(info.dividend_yield.iloc[0]) else 0.0
    curve = services.resolve_rate(RateSpec(mode="curve", currency=services.ticker_currency(ticker, tickers)))
    closes = db.spot_history(ticker).close
    return {
        "ticker": ticker, "name": str(info.name.iloc[0]) if not info.empty and pd.notna(info.name.iloc[0]) else ticker,
        "asof": asof, "spot": spot, "strike": K, "expiry": expiry, "days": int(round(T * 365)), "T": T,
        "r": float(curve.zero_rate(T)), "q": q, "vol_realized": realized_vol(closes),
        "call": {"bid": float(row.bid), "ask": float(row.ask), "mid": float((row.bid + row.ask) / 2),
                 "vendor_iv": None if pd.isna(row.vendor_iv) else float(row.vendor_iv)},
        "put": None if puts.empty else {"bid": float(puts.bid.iloc[0]), "ask": float(puts.ask.iloc[0]),
                                        "mid": float((puts.bid.iloc[0] + puts.ask.iloc[0]) / 2)},
    }


def contract(ticker: str) -> dict:
    """The lesson contract: the expiry closest to three months, the call with a two-sided quote nearest the spot."""
    db = services.get_db()
    asof = db.latest_option_asof(ticker)
    if asof is None:
        raise HTTPException(404, "aucune chaîne d'options en base pour ce sous-jacent")
    return _contract_cached(ticker, str(asof))


@router.get("/contract")
def get_contract(ticker: str = "SPY"):
    return contract(ticker)


# ----------------------------------------------------------------------------- lesson 1: payoff and premium

@router.get("/payoff")
def payoff(ticker: str = "SPY"):
    """Payoff and profit at expiry of the call and the put bought at their market (mid) price."""
    c = contract(ticker)
    K = c["strike"]
    spots = np.linspace(0.75 * c["spot"], 1.25 * c["spot"], 101)
    call = EuropeanOption(spot=c["spot"], strike=K, expiry=c["T"], vol=0.2, option_type="call")
    put = EuropeanOption(spot=c["spot"], strike=K, expiry=c["T"], vol=0.2, option_type="put")
    cp = c["call"]["mid"]
    pp = c["put"]["mid"] if c["put"] else None
    out = {"contract": c, "spots": spots.tolist(),
           "call_payoff": [float(call.payoff(s)) for s in spots], "call_profit": [float(call.payoff(s)) - cp for s in spots],
           "call_breakeven": K + cp}
    if pp is not None:
        out |= {"put_payoff": [float(put.payoff(s)) for s in spots], "put_profit": [float(put.payoff(s)) - pp for s in spots],
                "put_breakeven": K - pp}
    # three readable scenarios: the underlying ends 10% lower, unchanged, 10% higher
    out["scenarios"] = [{"move": m, "spot": c["spot"] * (1 + m), "call_payoff": float(call.payoff(c["spot"] * (1 + m))),
                         "call_profit": float(call.payoff(c["spot"] * (1 + m))) - cp} for m in (-0.10, 0.0, 0.10)]
    return out


# ----------------------------------------------------------------------------- lesson 2: one-period tree

@router.get("/one-period")
def one_period(S0: float = Query(100.0, gt=0), u: float = Query(1.2, gt=1), d: float = Query(0.8, gt=0, lt=1),
               R: float = Query(1.05, gt=0), K: float = Query(100.0, gt=0),
               option_type: Literal["call", "put"] = "call", p: float = Query(0.5, ge=0, le=1)):
    """Replication in one period, and the 'naive' value (expected payoff under a real-world probability p)."""
    try:
        t = build_tree(S0, u, d, R, K, option_type, 1)
    except ValueError as exc:
        raise HTTPException(422, "pas d'arbitrage seulement si d < R < u") from exc
    root, dn, up = t.node(0, 0), t.node(1, 0), t.node(1, 1)
    return {
        "S0": S0, "Su": up.spot, "Sd": dn.spot, "Vu": up.payoff, "Vd": dn.payoff, "R": R, "K": K,
        "delta": root.delta, "bond": root.bond, "price": t.price, "pi": t.pi,
        "check_up": root.delta * up.spot + root.bond * R, "check_down": root.delta * dn.spot + root.bond * R,
        "p": p, "naive": expected_value_under(t, p),
        "naive_curve": [{"p": float(x), "value": expected_value_under(t, float(x))} for x in np.linspace(0, 1, 21)],
    }


# ----------------------------------------------------------------------------- lesson 3: Black-Scholes step by step

@router.get("/black-scholes")
def black_scholes(ticker: str = "SPY", vol: float | None = Query(None, gt=0.01, le=2)):
    """The lesson call priced by the formula, every step shown, and the CRR tree converging to it."""
    c = contract(ticker)
    sigma = vol or c["vol_realized"]
    b = bs_breakdown(c["spot"], c["strike"], c["T"], c["r"], c["q"], sigma, "call")
    opt = EuropeanOption(spot=c["spot"], strike=c["strike"], expiry=c["T"], vol=sigma, dividend_yield=c["q"],
                         rate=c["r"], option_type="call")
    tree = [{"steps": n, "price": BinomialTreePricer(steps=n).price(opt)} for n in TREE_STEPS]
    put = float(bs_price(c["spot"], c["strike"], c["T"], c["r"], c["q"], sigma, -1))
    return {"contract": c, "vol": sigma, "vol_source": "réalisée" if vol is None else "choisie",
            "breakdown": b.__dict__, "put": put, "tree": tree}


# ----------------------------------------------------------------------------- lesson 4: implied volatility

@router.get("/implied")
def implied(ticker: str = "SPY"):
    """From the market price back to the volatility: bisection step by step, then the smile of the same expiry."""
    c = contract(ticker)
    S, K, T, r, q = c["spot"], c["strike"], c["T"], c["r"], c["q"]
    target = c["call"]["mid"]
    model = float(bs_price(S, K, T, r, q, c["vol_realized"], 1))
    try:
        steps = implied_vol_bisection(target, S, K, T, r, q, "call")
    except ValueError as exc:
        raise HTTPException(422, "le prix de marché sort des bornes de volatilité (1 % à 100 %)") from exc
    vols = np.round(np.arange(0.05, 0.505, 0.025), 4)
    db = services.get_db()
    chain = db.latest_option_chain(ticker)
    curve = services.resolve_rate(RateSpec(mode="curve", currency=services.ticker_currency(ticker)))
    smile = compute_smile(chain, q, curve)
    smile = smile[smile.expiry == c["expiry"]]
    return {
        "contract": c, "market_price": target, "model_price": model, "vol_realized": c["vol_realized"],
        "implied": implied_volatility(target, S, K, T, r, q, "call"),
        "steps": [s.__dict__ for s in steps],
        "price_vs_vol": [{"vol": float(v), "price": float(bs_price(S, K, T, r, q, v, 1))} for v in vols],
        "smile": smile[["strike", "moneyness", "iv", "option_type"]].to_dict("records"),
    }


# ----------------------------------------------------------------------------- lesson 5: Greeks and hedging

@router.get("/greeks")
def greeks(ticker: str = "SPY"):
    """The lesson call's Greeks, each checked by a full revaluation; delta and gamma across spots and maturities;
    one day of the seller's P&L, naked and delta-hedged."""
    c = contract(ticker)
    S, K, T, r, q, sigma = c["spot"], c["strike"], c["T"], c["r"], c["q"], c["vol_realized"]
    opt = EuropeanOption(spot=S, strike=K, expiry=T, vol=sigma, dividend_yield=q, rate=r, option_type="call")
    g = BlackScholesPricer().greeks(opt)
    V = lambda s=S, t=T, rr=r, v=sigma: float(bs_price(s, K, t, rr, q, v, 1))  # noqa: E731
    day = 1 / 365
    checks = [
        {"greek": "delta", "bump": "spot +1", "predicted": g.delta + 0.5 * g.gamma, "first_order": g.delta, "actual": V(s=S + 1) - V()},
        {"greek": "vega", "bump": "vol +1", "predicted": g.vega / 100, "first_order": g.vega / 100, "actual": V(v=sigma + 0.01) - V()},
        {"greek": "theta", "bump": "1 jour", "predicted": g.theta * day, "first_order": g.theta * day, "actual": V(t=T - day) - V()},
        {"greek": "rho", "bump": "taux +1", "predicted": g.rho / 100, "first_order": g.rho / 100, "actual": V(rr=r + 0.01) - V()},
    ]
    spots = np.linspace(0.85 * S, 1.15 * S, 121)
    profiles = []
    for days in (c["days"], 30, 7):
        _, d, gm = bs_value_delta_gamma(spots, K, days / 365, r, q, sigma, 1)
        profiles.append({"days": days, "delta": d.tolist(), "gamma": gm.tolist()})
    h = one_step_hedged_pnl(S, K, T, r, q, sigma, np.linspace(-0.03, 0.03, 61), day, 1)
    return {
        "contract": c, "vol": sigma, "price": g.price,
        "greeks": {"delta": g.delta, "gamma": g.gamma, "vega": g.vega / 100, "theta": g.theta * day, "rho": g.rho / 100},
        "checks": checks, "spots": spots.tolist(), "profiles": profiles,
        # at m = 0 the hedged book makes 1/2 Gamma S^2 sigma^2 dt = -theta dt + carry (Black-Scholes PDE), where the carry
        # (r V - (r - q) Delta S) dt is the cost of financing Delta shares with the premium and a loan, net of dividends
        "hedge": {"theta_income": -g.theta * day, "carry": (r * g.price - (r - q) * g.delta * S) * day,
                  "moves": h["moves"].tolist(), "naked": h["naked"].tolist(), "hedged": h["hedged"].tolist(),
                  "approx": h["approx"].tolist(), "breakeven_move": h["breakeven_move"]},
    }


# ----------------------------------------------------------------------------- lesson 6: rates

BOND_MATURITIES = (2, 10, 30)


@router.get("/rates")
def rates(maturity: int = Query(10, ge=2, le=30), currency: str = "USD"):
    """The day's Treasury curve, bootstrapped from par yields, shown step by step; a par bond of the chosen maturity
    (coupon = the par yield of that tenor), its cash flows discounted on the curve, and its price against yield moves."""
    q = services.latest_quotes(currency)
    curve = services.market_curve(currency)
    if q.empty or curve is None:
        raise HTTPException(404, "aucune courbe de taux en base")
    tenors, quotes = q.tenor_years.to_numpy(float), q.rate.to_numpy(float)
    if maturity not in [int(round(t)) for t in tenors if t >= 1]:
        raise HTTPException(422, "cette maturité n'est pas un pilier de la courbe")
    pillars = [{"tenor": float(t), "par": float(r), "df": float(curve.discount(t)), "zero": float(curve.zero_rate(t)),
                "kind": "deposit" if t <= 0.5 else "par"} for t, r in zip(tenors, quotes)]
    # the two first rungs of the bootstrap, by hand: the 6-month bill (simple yield), then the 1-year par bond
    boot = None
    if np.isclose(tenors, 0.5).any() and np.isclose(tenors, 1.0).any():
        r6, c1 = float(quotes[np.isclose(tenors, 0.5)][0]), float(quotes[np.isclose(tenors, 1.0)][0])
        df6 = 1 / (1 + r6 * 0.5)
        boot = {"r6": r6, "df6": df6, "c1": c1, "df1": (1 - c1 / 2 * df6) / (1 + c1 / 2), "df1_curve": float(curve.discount(1.0))}
    grid = np.round(np.linspace(0.25, 30, 120), 4)
    coupon = float(quotes[np.isclose(tenors, maturity)][0])
    bond = FixedRateBond(maturity=float(maturity), coupon_rate=coupon, face=100.0, frequency=2)
    times, amounts = bond.cashflows()
    dfs = curve.discount(times)
    price = float(np.sum(amounts * dfs))
    prof = yield_shift_profile(bond, coupon, np.round(np.arange(-0.03, 0.03001, 0.001), 4))
    compare = []
    for m in BOND_MATURITIES:
        if m in [int(round(t)) for t in tenors]:
            c = float(quotes[np.isclose(tenors, m)][0])
            b = FixedRateBond(maturity=float(m), coupon_rate=c, face=100.0, frequency=2)
            pr = yield_shift_profile(b, c, [0.01])
            compare.append({"maturity": m, "coupon": c, "modified_duration": pr.modified_duration,
                            "change_100bp": float(pr.full[0] - pr.price)})
    return {
        "asof": str(q["asof"].iloc[0]), "source": str(q["source"].iloc[0]), "currency": currency, "pillars": pillars,
        "bootstrap": boot,
        "grid": grid.tolist(), "zero": curve.zero_rate(grid).tolist(),
        "forward": curve.forward_rate(grid[:-1], grid[1:]).tolist() + [None],
        "bond": {"maturity": maturity, "coupon": coupon, "price": price, "ytm": prof.ytm,
                 "modified_duration": prof.modified_duration, "convexity": prof.convexity,
                 "dv01": prof.modified_duration * prof.price * 1e-4,
                 "cashflows": [{"t": float(t), "amount": float(a), "df": float(d), "pv": float(a * d)}
                               for t, a, d in zip(times, amounts, dfs)]},
        "shifts": prof.shifts.tolist(), "full": prof.full.tolist(),
        "duration_approx": prof.duration_approx.tolist(), "convexity_approx": prof.convexity_approx.tolist(),
        "compare": compare,
    }
