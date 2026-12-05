"""Convexity-adjusted rate products: Libor-in-arrears, CMS rates / caplets, CMS spread options.

A rate paid on a date that is not the natural one of its forward is not a martingale under the payment measure:
its expectation is shifted by a convexity adjustment. Following Advanced Derivatives, lecture 7, and Hagan (2003)
"Convexity conundrums", the adjustment is obtained by static replication on the smile (Breeden-Litzenberger):

    E[g(S)] = g(S0) + g'(S0)·0 + int_{K<S0} g''(K) Put(K) dK + int_{K>S0} g''(K) Call(K) dK

with undiscounted options under the forward's own measure, read on the smile (flat normal vol or SABR).

Libor-in-arrears: the rate L of [T, T+tau] paid at T. Value = P(0,T+tau) E^{T+tau}[tau L (1 + tau L)],
    Black closed form: tau P(0,T) F (1 + tau F e^{sigma^2 T}) / (1 + tau F).
CMS: the swap rate S fixed at T, paid at T_p. With the annuity numeraire and the linear terminal swap-rate model
P(T,T_p)/A(T) = a S + b,   E^{T_p}[S] = A(0)/P(0,T_p) E^A[S (a S + b)],   b = 1/sum(delta), a S0 + b = P(0,T_p)/A(0).
CMS spread option: Bachelier on S1 - S2 with CMS-adjusted forwards and sigma^2 = s1^2 - 2 rho s1 s2 + s2^2.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.stats import norm

from qplat.curves.rate_curve import CurveLike, RateCurve, as_curve
from qplat.models.sabr import SabrParams, alpha_from_atm, implied_black_vol, lognormal_vol
from qplat.pricers.swaption import Swaption, annuity, swap_rate


# ----------------------------------------------------------------------------- smiles

@dataclass(frozen=True)
class Smile:
    """Smile of one forward rate: flat normal (Bachelier) vol, flat Black vol, or SABR anchored on the ATM normal vol."""

    kind: Literal["normal", "black", "sabr"]
    vol: float                  # normal vol (normal, sabr: ATM) or Black vol (black)
    beta: float = 0.5
    rho: float = -0.3
    nu: float = 0.4

    def sabr_params(self, F: float, T: float) -> SabrParams:
        atm_black = implied_black_vol(F, F, T, self.vol * math.sqrt(T) / math.sqrt(2 * math.pi))
        return SabrParams(alpha_from_atm(atm_black, F, T, self.beta, self.rho, self.nu), self.beta, self.rho, self.nu)

    def options(self, F: float, K: np.ndarray, T: float, phi: int) -> np.ndarray:
        """Undiscounted calls (phi = 1) or puts (phi = -1) on the forward, under its own martingale measure."""
        K = np.asarray(K, float)
        if self.kind == "normal":
            sd = self.vol * math.sqrt(T)
            d = (F - K) / sd
            return phi * (F - K) * norm.cdf(phi * d) + sd * norm.pdf(d)
        vol = np.full_like(K, self.vol) if self.kind == "black" else lognormal_vol(F, np.maximum(K, 1e-8), T, self.sabr_params(F, T))
        sd = vol * math.sqrt(T)
        kk = np.maximum(K, 1e-12)
        d1 = (np.log(F / kk) + 0.5 * sd * sd) / sd
        out = phi * (F * norm.cdf(phi * d1) - kk * norm.cdf(phi * (d1 - sd)))
        return np.where(K <= 0, np.maximum(phi * (F - K), 0.0), out)   # lognormal rates cannot go below 0

    def sd_normal(self, F: float, T: float) -> float:
        """Order of magnitude of the rate's move in absolute terms (sets the replication grid)."""
        return self.vol * math.sqrt(T) * (F if self.kind == "black" else 1.0)

    def lower_bound(self, F: float, T: float) -> float:
        return F - 10 * self.sd_normal(F, T) if self.kind == "normal" else 0.0

    def upper_bound(self, F: float, T: float) -> float:
        """Black: 8 log standard deviations. Normal and SABR: F + 10 sd; SABR's fat right wing is cut there (the integral
        does not converge for every parameter set: Hagan's conundrum)."""
        if self.kind == "black":
            return F * math.exp(8 * self.vol * math.sqrt(T))
        return F + 10 * self.sd_normal(F, T)


def _integrate(f, lo: float, hi: float, n: int = 2001, log: bool = False) -> tuple[float, np.ndarray, np.ndarray]:
    """Simpson's rule for int_lo^hi f(K) dK, on a grid uniform in K, or in ln K (lognormal wings span decades).
    Returns the integral, the grid and f on it."""
    n += 1 - n % 2
    if hi <= lo:
        return 0.0, np.array([lo]), f(np.array([lo]))
    if log and lo > 0:
        u = np.linspace(math.log(lo), math.log(hi), n)
        k = np.exp(u)
        y = f(k)
        g, h = y * k, u[1] - u[0]
    else:
        k = np.linspace(lo, hi, n)
        y = f(k)
        g, h = y, k[1] - k[0]
    return float(h / 3 * (g[0] + g[-1] + 4 * g[1:-1:2].sum() + 2 * g[2:-1:2].sum())), k, y


def second_moment(F: float, T: float, smile: Smile, n: int = 2001) -> tuple[float, np.ndarray, np.ndarray]:
    """E[S^2] = F^2 + 2 int_{K<F} Put dK + 2 int_{K>F} Call dK. Returns the moment, the strikes and the OTM option prices."""
    log = smile.kind != "normal"
    ip, kp, yp = _integrate(lambda k: smile.options(F, k, T, -1), smile.lower_bound(F, T), F, n)
    ic, kc, yc = _integrate(lambda k: smile.options(F, k, T, 1), F, smile.upper_bound(F, T), n, log)
    return F * F + 2 * ip + 2 * ic, np.concatenate([kp, kc[1:]]), np.concatenate([yp, yc[1:]])


# ----------------------------------------------------------------------------- Libor in arrears

def lia_black(F: float, tau: float, T: float, sigma: float, p_start: float) -> float:
    """Value of tau L paid at T (start of the period), per unit notional: lecture 7, Black model."""
    return tau * p_start * F * (1 + tau * F * math.exp(sigma * sigma * T)) / (1 + tau * F)


def lia_replication(F: float, tau: float, T: float, smile: Smile, p_end: float) -> float:
    """Same value from the caplet smile: P(0,T+tau) tau (F + tau E[L^2]), E[L^2] replicated on the smile."""
    m2, _, _ = second_moment(F, T, smile)
    return p_end * tau * (F + tau * m2)


# ----------------------------------------------------------------------------- CMS

@dataclass(frozen=True)
class CMSRate:
    forward: float        # forward swap rate S0
    cms: float            # E^{T_p}[S]
    adjustment: float     # cms - forward
    annuity: float
    p_pay: float
    a: float
    b: float
    variance: float       # Var^A(S) replicated on the smile


def tsr_coefficients(sw: Swaption, curve: CurveLike, pay_time: float) -> tuple[float, float, float, float, float]:
    curve = as_curve(curve)
    A, S = annuity(sw, curve), swap_rate(sw, curve)
    p_pay = float(curve.discount(pay_time))
    b = 1.0 / sum(sw.accruals)
    a = (p_pay / A - b) / S
    return a, b, A, S, p_pay


def cms_rate(sw: Swaption, curve: CurveLike, pay_time: float, smile: Smile) -> CMSRate:
    curve = as_curve(curve)
    a, b, A, S, p_pay = tsr_coefficients(sw, curve, pay_time)
    m2, _, _ = second_moment(S, sw.expiry, smile)
    cms = A / p_pay * (a * m2 + b * S)
    return CMSRate(S, cms, cms - S, A, p_pay, a, b, m2 - S * S)


def cms_option(sw: Swaption, curve: CurveLike, pay_time: float, strike: float, smile: Smile, phi: int = 1, n: int = 2001) -> float:
    """CMS caplet (phi = 1) or floorlet paying (phi (S - K))+ at T_p, per unit notional and accrual:
    A(0) E^A[(a S + b)(phi (S - K))+] = A(0) [(a K + b) O(K) + 2 a phi int O(x) dx], the integral over the money side."""
    curve = as_curve(curve)
    a, b, A, S, _ = tsr_coefficients(sw, curve, pay_time)
    T = sw.expiry
    o = float(smile.options(S, np.array([strike]), T, phi)[0])
    f = lambda x: smile.options(S, x, T, phi)   # noqa: E731
    if phi == 1:
        tail = _integrate(f, strike, max(smile.upper_bound(S, T), strike), n, smile.kind != "normal" and strike > 0)[0]
    else:
        tail = _integrate(f, min(smile.lower_bound(S, T), strike), strike, n)[0]
    return A * ((a * strike + b) * o + 2 * a * phi * tail)


# ----------------------------------------------------------------------------- CMS spread options

def spread_option(f1: float, f2: float, s1: float, s2: float, rho: float, strike: float, T: float, p_pay: float, phi: int = 1) -> tuple[float, float]:
    """Bachelier on S1 - S2 (lecture 7): (value per unit notional and accrual, spread normal vol)."""
    var = s1 * s1 - 2 * rho * s1 * s2 + s2 * s2
    sig = math.sqrt(max(var, 0.0))
    fwd = f1 - f2
    if sig * math.sqrt(T) < 1e-14:
        return p_pay * max(phi * (fwd - strike), 0.0), sig
    sd = sig * math.sqrt(T)
    d = (fwd - strike) / sd
    return p_pay * (phi * (fwd - strike) * norm.cdf(phi * d) + sd * norm.pdf(d)), sig
