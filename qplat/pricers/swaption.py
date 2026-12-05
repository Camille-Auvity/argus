"""European swaptions: Black-76 or Bachelier on the forward swap rate, swap- or cash-settled.

With the annuity A(t) = sum_i d_i P(t, T_i) as numeraire the forward swap rate S(t) = (P(t,T_0) - P(t,T_n)) / A(t) is
a martingale (single curve), so

    swap-settled payer = N A(0) E^A[(S_T - K)+].

Cash-settled (par yield): the payout is c(S_T) (S_T - K)+ with c(S) = sum_i (1/m) / (1 + S/m)^i, paid at T_0.
  * market formula: N P(0,T_0) c(S_0) E[(S_T - K)+], which treats c as if it were the numeraire;
  * consistent value: N A(0) E^A[(P(T,T_0) / A(T)) c(S_T) (S_T - K)+], with the linear swap-rate model
    P(T,T_0) / A(T) = a S_T + b, b = 1 / sum d_i, and a set so that the expectation at time 0 is exact.
Times are ACT/365F years; accruals follow the fixed leg of the currency.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

import numpy as np
from scipy.optimize import brentq
from scipy.stats import norm

from qplat.core.calendars import PAYMENT_CALENDAR, add_months, add_tenor, adjust, spot_date
from qplat.core.conventions import DayCount, year_fraction
from qplat.curves.rate_curve import CurveLike, RateCurve, as_curve
from qplat.pricers.capfloor import Model, caplet_values

FIXED_LEG = {"EUR": DayCount.THIRTY_360, "USD": DayCount.ACT_360}
Settlement = Literal["swap", "cash"]


@dataclass(frozen=True)
class Swaption:
    expiry: float                       # option expiry
    start: float                        # swap effective date T_0
    pay: tuple[float, ...]              # fixed-leg payment dates T_1..T_n
    accruals: tuple[float, ...]
    strike: float
    kind: Literal["payer", "receiver"] = "payer"
    settlement: Settlement = "swap"
    frequency: int = 1
    notional: float = 1.0

    @property
    def phi(self) -> int:
        return 1 if self.kind == "payer" else -1

    def __post_init__(self):
        if not self.pay or len(self.pay) != len(self.accruals) or self.start < self.expiry or self.pay[0] <= self.start:
            raise ValueError("inconsistent swaption schedule")

    @classmethod
    def from_dates(cls, valuation: date, expiry: date, currency: str, tenor_years: int, frequency: int = 1, **kw) -> "Swaption":
        """Swap effective two business days after expiry, fixed leg rolled modified following."""
        cal = PAYMENT_CALENDAR[currency]
        start = spot_date(expiry, currency)
        ends = [add_tenor(start, 12 // frequency * i, cal, end_of_month=False) for i in range(1, tenor_years * frequency + 1)]
        begins = [start] + ends[:-1]
        return cls(year_fraction(valuation, expiry), year_fraction(valuation, start),
                   tuple(year_fraction(valuation, d) for d in ends),
                   tuple(year_fraction(a, b, FIXED_LEG[currency]) for a, b in zip(begins, ends)), frequency=frequency, **kw)

    def later(self, dt: float) -> "Swaption":
        return replace(self, expiry=self.expiry - dt, start=self.start - dt, pay=tuple(t - dt for t in self.pay))


def expiry_date(trade: date, months: int, currency: str) -> date:
    return adjust(add_months(trade, months), PAYMENT_CALENDAR[currency])


def annuity(sw: Swaption, curve: CurveLike) -> float:
    curve = as_curve(curve)
    return float(np.dot(sw.accruals, np.asarray(curve.discount(np.array(sw.pay)), float)))


def swap_rate(sw: Swaption, curve: CurveLike) -> float:
    curve = as_curve(curve)
    return float((curve.discount(sw.start) - curve.discount(sw.pay[-1])) / annuity(sw, curve))


def cash_annuity(rate, n: int, frequency: int):
    """Par-yield annuity c(S), as a sum (well defined at S = 0 and for negative rates)."""
    x = np.maximum(1.0 + np.asarray(rate, float) / frequency, 0.05)
    return sum(x ** -i for i in range(1, n + 1)) / frequency


def _undiscounted(F: float, K: float, T: float, vol: float, phi: int, model: Model) -> float:
    if T <= 0:
        return max(phi * (F - K), 0.0)
    return float(caplet_values(F, K, T, vol, phi, model)[0])


def _expect(payoff, F: float, K: float, T: float, vol: float, model: Model, n: int = 400) -> float:
    """E[payoff(S_T)] by Gauss-Legendre in the Gaussian variable, split at the strike (the payoff's kink)."""
    if T <= 0:
        return float(payoff(np.array([F]))[0])
    sd = vol * np.sqrt(T)
    to_s = (lambda z: F * np.exp(sd * z - 0.5 * sd * sd)) if model == "black" else (lambda z: F + sd * z)
    kink = (np.log(K / F) + 0.5 * sd * sd) / sd if model == "black" else (K - F) / sd
    x, w = np.polynomial.legendre.leggauss(n)
    total, edges = 0.0, [-9.0, float(np.clip(kink, -9, 9)), 9.0]
    for a, b in zip(edges, edges[1:]):
        z = 0.5 * (b - a) * x + 0.5 * (b + a)
        total += 0.5 * (b - a) * float(np.sum(w * payoff(to_s(z)) * norm.pdf(z)))
    return total


def price_swaption(sw: Swaption, curve: CurveLike, vol: float, model: Model = "bachelier") -> float:
    """Swap-settled: Black / Bachelier under the annuity measure. Cash-settled: the market formula."""
    curve = as_curve(curve)
    S = swap_rate(sw, curve)
    option = _undiscounted(S, sw.strike, sw.expiry, vol, sw.phi, model)
    if sw.settlement == "swap":
        return sw.notional * annuity(sw, curve) * option
    return sw.notional * float(curve.discount(sw.start)) * float(cash_annuity(S, len(sw.pay), sw.frequency)) * option


def cash_price_tsr(sw: Swaption, curve: CurveLike, vol: float, model: Model = "bachelier") -> float:
    """Cash-settled value consistent with the annuity measure (linear terminal swap rate model)."""
    curve = as_curve(curve)
    A, S, P0 = annuity(sw, curve), swap_rate(sw, curve), float(curve.discount(sw.start))
    b = 1.0 / sum(sw.accruals)
    a = (P0 / A - b) / S

    def payoff(s):
        return (a * s + b) * cash_annuity(s, len(sw.pay), sw.frequency) * np.maximum(sw.phi * (s - sw.strike), 0.0)

    return sw.notional * A * _expect(payoff, S, sw.strike, sw.expiry, vol, model)


def implied_vol(sw: Swaption, curve: CurveLike, price: float, model: Model = "bachelier") -> float:
    curve = as_curve(curve)
    lo, hi = (1e-5, 10.0) if model == "black" else (1e-7, 0.5)
    try:
        return float(brentq(lambda v: price_swaption(sw, curve, v, model) - price, lo, hi, xtol=1e-14))
    except ValueError as exc:
        raise ValueError("no volatility reprices this swaption: price below intrinsic or too high") from exc


@dataclass(frozen=True)
class SwaptionGreeks:
    price: float
    dv01: float       # +1 bp on the curve, vol held
    gamma_1bp: float
    vega: float       # per 1% lognormal or 1 bp normal
    theta: float
    hedge_ratio: float  # notional of forward swap (same schedule) per unit notional that hedges the rate move: phi N(d)


def swaption_greeks(sw: Swaption, curve: CurveLike, vol: float, model: Model = "bachelier") -> SwaptionGreeks:
    curve = as_curve(curve)
    bp, unit = 1e-4, 0.01 if model == "black" else 1e-4
    v = price_swaption(sw, curve, vol, model)
    up, dn = (price_swaption(sw, curve.shifted(s), vol, model) for s in (bp, -bp))
    vega = price_swaption(sw, curve, vol + unit / 2, model) - price_swaption(sw, curve, vol - unit / 2, model)
    later = price_swaption(sw.later(min(1 / 365, sw.expiry)), curve, vol, model)
    S = swap_rate(sw, curve)
    delta = float(sw.phi * (S > sw.strike) if sw.expiry <= 0 else caplet_values(S, sw.strike, sw.expiry, vol, sw.phi, model)[1])
    return SwaptionGreeks(v, up - v, up - 2 * v + dn, vega, later - v, delta)


# ----------------------------------------------------------------------------- caps and swaptions in one model

@dataclass(frozen=True)
class ForwardLadder:
    """Simple forwards of the swap's own periods, and the weights of S_0 = sum w_i F_i."""

    forwards: np.ndarray
    taus: np.ndarray
    weights: np.ndarray
    p_start: float


def forward_ladder(sw: Swaption, curve: CurveLike) -> ForwardLadder:
    curve = as_curve(curve)
    P = np.asarray(curve.discount(np.array((sw.start, *sw.pay))), float)
    tau = np.array(sw.accruals)
    return ForwardLadder((P[:-1] / P[1:] - 1) / tau, tau, tau * P[1:] / np.dot(tau, P[1:]), float(P[0]))


def correlation(n: int, beta: float, gap: float = 1.0) -> np.ndarray:
    i = np.arange(n)
    return np.exp(-beta * gap * np.abs(i[:, None] - i[None, :]))


def rebonato_vol(lad: ForwardLadder, vols: np.ndarray, rho: np.ndarray) -> float:
    """Black vol of the swap rate implied by lognormal forwards (frozen weights)."""
    x = lad.weights * lad.forwards * vols
    return float(np.sqrt(x @ rho @ x) / np.dot(lad.weights, lad.forwards))


def lmm_paths(lad: ForwardLadder, vols: np.ndarray, rho: np.ndarray, T: float, n_paths: int = 20_000, steps: int = 12,
              seed: int = 1) -> np.ndarray:
    """Lognormal forwards at T under the T_0-forward measure (log-Euler, predictor-corrector drift, antithetic):

        dF_i / F_i = vol_i [ sum_{j<=i} rho_ij vol_j tau_j F_j / (1 + tau_j F_j) dt + dW_i ].
    """
    if np.any(lad.forwards <= 0):
        raise ValueError("lognormal forwards need positive forward rates")
    rng, n, dt = np.random.default_rng(seed), len(vols), T / steps
    chol = np.linalg.cholesky(rho + 1e-12 * np.eye(n))
    lower = np.tril(rho)
    x = np.log(np.broadcast_to(lad.forwards, (2 * (n_paths // 2), n))).copy()

    def drift(logf):
        g = lad.taus * np.exp(logf)
        return vols * ((vols * g / (1 + g)) @ lower.T)

    for _ in range(steps):
        z = rng.standard_normal((len(x) // 2, n))
        dw = np.sqrt(dt) * np.vstack([z, -z]) @ chol.T * vols
        d0 = drift(x)
        pred = x + (d0 - 0.5 * vols ** 2) * dt + dw
        x = x + (0.5 * (d0 + drift(pred)) - 0.5 * vols ** 2) * dt + dw
    return np.exp(x)


def lmm_swap_values(lad: ForwardLadder, paths: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(swap rate, annuity) at T on each path, discount factors measured from T_0."""
    df = np.cumprod(1.0 / (1.0 + lad.taus * paths), axis=1)
    A = df @ lad.taus
    return (1.0 - df[:, -1]) / A, A


def lmm_swaption(lad: ForwardLadder, paths: np.ndarray, strike: float, phi: int = 1) -> tuple[float, float]:
    """Price per unit notional and its standard error (antithetic pairs averaged)."""
    S, A = lmm_swap_values(lad, paths)
    v = lad.p_start * A * np.maximum(phi * (S - strike), 0.0)
    h = len(v) // 2
    pair = 0.5 * (v[:h] + v[h:])
    return float(pair.mean()), float(pair.std(ddof=1) / np.sqrt(h))
