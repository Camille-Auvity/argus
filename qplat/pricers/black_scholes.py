"""Closed-form Black-Scholes-Merton pricer for European vanillas.

With a term-structure curve, the rate used is the zero rate to expiry, which
is exact for a European payoff under deterministic rates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

from qplat.instruments.options import ExerciseStyle, VanillaOption
from qplat.instruments.base import OptionType
from qplat.pricers.base import Pricer


def _check(opt: VanillaOption):
    if opt.exercise is not ExerciseStyle.EUROPEAN:
        raise ValueError("BlackScholesPricer only prices European exercise")


def bs_price(spot, strike, t, r, q, vol, phi):
    """Vectorised Black-Scholes-Merton price (phi=+1 call, -1 put)."""
    sqrt_t = np.sqrt(t)
    d1 = (np.log(spot / strike) + (r - q + 0.5 * vol**2) * t) / (vol * sqrt_t)
    d2 = d1 - vol * sqrt_t
    return phi * (spot * np.exp(-q * t) * norm.cdf(phi * d1) - strike * np.exp(-r * t) * norm.cdf(phi * d2))


class BlackScholesPricer(Pricer):
    name = "Black-Scholes"

    @staticmethod
    def _inputs(opt: VanillaOption):
        _check(opt)
        t = opt.expiry
        r = float(opt.curve.zero_rate(t))
        q = opt.dividend_yield
        sig = opt.vol
        sqrt_t = math.sqrt(t)
        d1 = (math.log(opt.spot / opt.strike) + (r - q + 0.5 * sig * sig) * t) / (sig * sqrt_t)
        d2 = d1 - sig * sqrt_t
        return t, r, q, sig, sqrt_t, d1, d2, opt.option_type.phi

    def price(self, opt):
        t, r, q, sig, _, d1, d2, phi = self._inputs(opt)
        v = phi * (opt.spot * math.exp(-q * t) * norm.cdf(phi * d1)
                   - opt.strike * math.exp(-r * t) * norm.cdf(phi * d2))
        return max(0.0, v)      # an option is worth >= 0: no rounding below zero, no -0.0 shown as "-0.0000"

    def delta(self, opt):
        t, _, q, _, _, d1, _, phi = self._inputs(opt)
        return phi * math.exp(-q * t) * norm.cdf(phi * d1)

    def gamma(self, opt):
        t, _, q, sig, sqrt_t, d1, _, _ = self._inputs(opt)
        return math.exp(-q * t) * norm.pdf(d1) / (opt.spot * sig * sqrt_t)

    def vega(self, opt):
        t, _, q, _, sqrt_t, d1, _, _ = self._inputs(opt)
        return opt.spot * math.exp(-q * t) * norm.pdf(d1) * sqrt_t

    def theta(self, opt):
        """-dV/dT. The rate enters through P(0,T) = e^{-r(T) T}, whose log-derivative is the instantaneous forward
        f(T) = d[r(T) T]/dT, not the zero rate r(T): the two agree only on a flat curve. Time runs forward, so the
        expiry shrinks: f is the forward just before T (left derivative, the one that matters at a pillar)."""
        t, r, q, sig, sqrt_t, d1, d2, phi = self._inputs(opt)
        s, k = opt.spot, opt.strike
        h = min(1e-6, t / 2)
        f = float(opt.curve.forward_rate(t - h, t))
        return (-s * math.exp(-q * t) * norm.pdf(d1) * sig / (2 * sqrt_t)
                - phi * f * k * math.exp(-r * t) * norm.cdf(phi * d2)
                + phi * q * s * math.exp(-q * t) * norm.cdf(phi * d1))

    def rho(self, opt):
        t, r, _, _, _, _, d2, phi = self._inputs(opt)
        return phi * opt.strike * t * math.exp(-r * t) * norm.cdf(phi * d2)


def implied_volatility(price: float, spot: float, strike: float, t: float, r: float,
                       q: float = 0.0, option_type: OptionType | str = OptionType.CALL,
                       lo: float = 1e-4, hi: float = 5.0) -> float:
    """Black-Scholes implied vol by Brent's method; NaN if outside no-arbitrage bounds."""
    phi = OptionType(option_type).phi
    fwd_disc = spot * math.exp(-q * t)
    k_disc = strike * math.exp(-r * t)
    intrinsic = max(phi * (fwd_disc - k_disc), 0.0)
    upper = fwd_disc if phi == 1 else k_disc
    if not (intrinsic - 1e-12 < price < upper) or t <= 0:
        return float("nan")
    f = lambda v: bs_price(spot, strike, t, r, q, v, phi) - price  # noqa: E731
    try:
        # price at the lowest vol, to rounding (no time value left, e.g. deep in the money at intrinsic): the vol
        # is at or below `lo`, returned as `lo` by both solvers; a price clearly below it is unreachable (NaN)
        gap, tol = f(lo), 1e-12 * upper
        if gap > tol:
            return float("nan")
        if gap >= -tol:
            return lo
        return brentq(f, lo, hi, xtol=1e-10, maxiter=200)
    except ValueError:
        return float("nan")


def implied_volatility_vec(prices, spot, strikes, t, r, q, option_types, lo: float = 1e-4, hi: float = 5.0,
                           iterations: int = 70) -> np.ndarray:
    """Vectorised implied vol by bisection (all options solved at once); NaN outside no-arbitrage bounds.

    Same answer as `implied_volatility` (to ~1e-10 after 70 halvings of [1e-4, 5]) but without a
    Python-level loop: this is what keeps the smile fast in the browser (Pyodide).
    """
    prices = np.asarray(prices, float)
    strikes = np.asarray(strikes, float)
    t = np.broadcast_to(np.asarray(t, float), prices.shape)
    r = np.broadcast_to(np.asarray(r, float), prices.shape)
    q = np.broadcast_to(np.asarray(q, float), prices.shape)
    types = [option_types] if isinstance(option_types, str) else list(np.ravel(np.asarray(option_types, dtype=object)))
    phi = np.array([float(OptionType(o).phi) for o in types])   # "put" or OptionType.PUT
    phi = np.broadcast_to(phi, prices.shape)
    fwd_disc = spot * np.exp(-q * t)
    k_disc = strikes * np.exp(-r * t)
    intrinsic = np.maximum(phi * (fwd_disc - k_disc), 0.0)
    upper = np.where(phi > 0, fwd_disc, k_disc)
    valid = (prices > intrinsic - 1e-12) & (prices < upper) & (t > 0)
    a = np.full(prices.shape, lo)
    b = np.full(prices.shape, hi)
    with np.errstate(all="ignore"):
        tol = 1e-12 * upper
        gap = bs_price(spot, strikes, t, r, q, a, phi) - prices
        valid &= gap <= tol                         # bracketed from below, as in the scalar solver
        at_lo = gap >= -tol                         # no time value left: the vol is at or below lo
        for _ in range(iterations):
            mid = 0.5 * (a + b)
            above = bs_price(spot, strikes, t, r, q, mid, phi) > prices
            b = np.where(above, mid, b)
            a = np.where(above, a, mid)
    out = np.where(at_lo, lo, 0.5 * (a + b))
    # the bracket can't reach hi: treat as no solution, like the scalar solver
    return np.where(valid & (out < hi - 1e-6), out, np.nan)


# ----------------------------------------------------------------------------- step-by-step (course page)

@dataclass(frozen=True)
class BSBreakdown:
    """Every intermediate quantity of the Black-Scholes-Merton formula (Hull, Options, Futures and Other
    Derivatives, ch. 15), so that a price can be followed by hand:

        d1 = [ln(S/K) + (r - q + sigma^2/2) T] / (sigma sqrt T),   d2 = d1 - sigma sqrt T
        V  = phi [S e^{-qT} N(phi d1) - K e^{-rT} N(phi d2)]

    `share_leg` = S e^{-qT} N(phi d1) and `cash_leg` = K e^{-rT} N(phi d2): the call is long the first and short
    the second (the put the reverse). N(d2) is the risk-neutral probability that a call ends in the money."""
    spot: float
    strike: float
    t: float
    r: float
    q: float
    vol: float
    phi: int
    log_moneyness: float      # ln(S/K)
    drift_term: float         # (r - q + sigma^2/2) T
    vol_sqrt_t: float         # sigma sqrt T
    d1: float
    d2: float
    n_d1: float               # N(phi d1)
    n_d2: float               # N(phi d2)
    disc_q: float             # e^{-qT}
    disc_r: float             # e^{-rT}
    forward: float            # S e^{(r-q)T}
    share_leg: float
    cash_leg: float
    price: float
    delta: float              # phi e^{-qT} N(phi d1)


def bs_breakdown(spot: float, strike: float, t: float, r: float, q: float, vol: float,
                 option_type: OptionType | str = OptionType.CALL) -> BSBreakdown:
    """Black-Scholes-Merton price with all its intermediate steps (see BSBreakdown)."""
    if spot <= 0 or strike <= 0 or t <= 0 or vol <= 0:
        raise ValueError("spot, strike, maturity and volatility must be positive")
    phi = OptionType(option_type).phi
    vst = vol * math.sqrt(t)
    lm = math.log(spot / strike)
    drift = (r - q + 0.5 * vol * vol) * t
    d1 = (lm + drift) / vst
    d2 = d1 - vst
    n1, n2 = float(norm.cdf(phi * d1)), float(norm.cdf(phi * d2))
    dq, dr = math.exp(-q * t), math.exp(-r * t)
    share, cash = spot * dq * n1, strike * dr * n2
    return BSBreakdown(spot, strike, t, r, q, vol, phi, lm, drift, vst, d1, d2, n1, n2, dq, dr,
                       spot * math.exp((r - q) * t), share, cash, phi * (share - cash), phi * dq * n1)


@dataclass(frozen=True)
class BisectionStep:
    lo: float
    hi: float
    mid: float
    price_mid: float          # Black-Scholes price at the mid volatility
    target: float


def implied_vol_bisection(price: float, spot: float, strike: float, t: float, r: float, q: float = 0.0,
                          option_type: OptionType | str = OptionType.CALL, lo: float = 0.01, hi: float = 1.0,
                          tol: float = 1e-4, max_iter: int = 60) -> list[BisectionStep]:
    """Implied volatility by bisection, keeping every step: the price increases with the volatility (vega > 0),
    so a market price inside [V(lo), V(hi)] is reached by halving the bracket until it is narrower than `tol`.
    Same root as `implied_volatility` (Brent), slower but readable step by step."""
    phi = OptionType(option_type).phi
    f = lambda v: float(bs_price(spot, strike, t, r, q, v, phi))  # noqa: E731
    if not f(lo) <= price <= f(hi):
        raise ValueError("the price is outside the bracket of volatilities")
    steps = []
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        pm = f(mid)
        steps.append(BisectionStep(lo, hi, mid, pm, price))
        if pm > price:
            hi = mid
        else:
            lo = mid
        if hi - lo < tol:
            break
    return steps
