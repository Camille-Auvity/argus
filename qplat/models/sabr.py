"""SABR stochastic volatility model (Hagan, Kumar, Lesniewski and Woodward 2002, "Managing Smile Risk").

    dF = alpha_t F^beta dW,    d alpha_t = nu alpha_t dZ,    d<W, Z> = rho dt

Hagan's asymptotic expansion gives the Black (lognormal) implied vol of a European option of strike K and expiry T:

    sigma_B = alpha / { (FK)^{(1-b)/2} [1 + (1-b)^2/24 ln^2(F/K) + (1-b)^4/1920 ln^4(F/K)] } * z / x(z)
              * { 1 + [ (1-b)^2/24 alpha^2/(FK)^{1-b} + rho b nu alpha / (4 (FK)^{(1-b)/2}) + (2 - 3 rho^2)/24 nu^2 ] T }
    z = nu/alpha (FK)^{(1-b)/2} ln(F/K),    x(z) = ln{ [sqrt(1 - 2 rho z + z^2) + z - rho] / (1 - rho) }

Shifted SABR (negative rates): F and K are replaced by F + s and K + s. Market practice (Advanced Derivatives,
lecture 7): fix beta, solve alpha from the at-the-money vol, calibrate rho and nu on the wings.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq, least_squares
from scipy.stats import norm


@dataclass(frozen=True)
class SabrParams:
    alpha: float
    beta: float
    rho: float
    nu: float
    shift: float = 0.0

    def __post_init__(self):
        if self.alpha <= 0 or self.nu < 0 or not 0 <= self.beta <= 1 or not -1 < self.rho < 1:
            raise ValueError("SABR needs alpha > 0, nu >= 0, 0 <= beta <= 1 and -1 < rho < 1")


def lognormal_vol(F: float, K, T: float, p: SabrParams) -> np.ndarray:
    """Hagan's Black implied vol (vectorised in K)."""
    f, k = F + p.shift, np.asarray(K, float) + p.shift
    if f <= 0 or np.any(k <= 0):
        raise ValueError("forward and strikes must be above -shift")
    a, b, r, n = p.alpha, p.beta, p.rho, p.nu
    lf = np.log(f / k)
    fkb = (f * k) ** ((1 - b) / 2)
    z = n / a * fkb * lf
    with np.errstate(divide="ignore", invalid="ignore"):
        x = np.log((np.sqrt(1 - 2 * r * z + z * z) + z - r) / (1 - r))
        zx = np.where(np.abs(z) < 1e-7, 1 - 0.5 * r * z, z / x)      # limit z/x(z) -> 1 - rho z / 2
    denom = fkb * (1 + (1 - b) ** 2 / 24 * lf**2 + (1 - b) ** 4 / 1920 * lf**4)
    corr = 1 + ((1 - b) ** 2 / 24 * a * a / fkb**2 + 0.25 * r * b * n * a / fkb + (2 - 3 * r * r) / 24 * n * n) * T
    return a / denom * zx * corr


def alpha_from_atm(atm_vol: float, F: float, T: float, beta: float, rho: float, nu: float, shift: float = 0.0) -> float:
    """alpha that reproduces the at-the-money Black vol: smallest positive root of Hagan's ATM cubic (West 2005).

    The root sought is the one that tends to atm_vol F^(1-beta) when nu T -> 0, the root of smallest modulus. When
    rho nu T is large, that root and its neighbour meet and become a complex pair: the real root left over is a
    spurious one (alpha of order 1, negative Hagan vols in the wings). No alpha then reproduces the ATM vol within
    the expansion, and the function says so instead of returning the spurious root."""
    f = F + shift
    if f <= 0 or atm_vol <= 0:
        raise ValueError("forward above -shift and a positive ATM vol are required")
    c3 = (1 - beta) ** 2 * T / (24 * f ** (2 - 2 * beta))
    c2 = rho * beta * nu * T / (4 * f ** (1 - beta))
    c1 = 1 + (2 - 3 * rho * rho) * nu * nu * T / 24
    c0 = -atm_vol * f ** (1 - beta)
    roots = np.roots([c3, c2, c1, c0]) if c3 > 0 else np.roots([c2, c1, c0]) if c2 != 0 else np.array([-c0 / c1])
    roots = np.atleast_1d(roots)
    real = sorted(float(z.real) for z in roots if abs(z.imag) < 1e-10 and z.real > 0)
    if not real:
        raise ValueError("no positive alpha reproduces this ATM vol")
    smallest = min(abs(z) for z in roots)
    if abs(real[0] - smallest) > 1e-9 * max(smallest, 1e-12):     # the small root has turned complex
        raise ValueError("no alpha reproduces this ATM vol within Hagan's expansion (rho nu T too large)")
    return real[0]


# ----------------------------------------------------------------------------- option prices from the smile

def black_undiscounted(F: float, K, T: float, vol, phi: int = 1, shift: float = 0.0) -> np.ndarray:
    f, k = F + shift, np.asarray(K, float) + shift
    sd = np.asarray(vol, float) * math.sqrt(T)
    d1 = (np.log(f / k) + 0.5 * sd * sd) / sd
    return phi * (f * norm.cdf(phi * d1) - k * norm.cdf(phi * (d1 - sd)))


def normal_vol(F: float, K: float, T: float, black_vol: float, shift: float = 0.0) -> float:
    """Bachelier vol giving the same price as the Black vol (out-of-the-money side, solved by Brent)."""
    phi = 1 if K >= F else -1
    target = float(black_undiscounted(F, K, T, black_vol, phi, shift))

    def bachelier(s):
        sd = s * math.sqrt(T)
        d = (F - K) / sd
        return phi * (F - K) * norm.cdf(phi * d) + sd * norm.pdf(d)

    return brentq(lambda s: bachelier(s) - target, 1e-9, 1.0, xtol=1e-14)


def density(F: float, T: float, p: SabrParams, strikes: np.ndarray) -> np.ndarray:
    """Risk-neutral density implied by the Hagan smile: d2C/dK2 of undiscounted calls (Breeden-Litzenberger).
    Negative values flag where the expansion breaks down (low strikes, long expiries, high nu)."""
    k = np.asarray(strikes, float)
    h = 1e-4 * max(F + p.shift, 1e-6)
    c = [black_undiscounted(F, k + d, T, lognormal_vol(F, k + d, T, p), 1, p.shift) for d in (-h, 0.0, h)]
    return (c[0] - 2 * c[1] + c[2]) / (h * h)


# ----------------------------------------------------------------------------- calibration

@dataclass(frozen=True)
class SabrFit:
    params: SabrParams
    rmse_vol: float
    max_error_vol: float
    errors: np.ndarray     # model - market Black vols
    n_points: int


def calibrate(F: float, T: float, strikes, vols, beta: float, shift: float = 0.0, atm_vol: float | None = None,
              weights=None) -> SabrFit:
    """Least squares on Black vols, beta fixed. With `atm_vol`, alpha is solved from it at each step (market practice),
    so only rho and nu are fitted; otherwise alpha is fitted too."""
    k, v = np.asarray(strikes, float), np.asarray(vols, float)
    w = np.ones_like(v) if weights is None else np.asarray(weights, float)
    if len(k) < (2 if atm_vol else 3):
        raise ValueError("not enough points to calibrate SABR")
    f = F + shift
    a0 = float(np.interp(0.0, np.log((k + shift) / f), v)) * f ** (1 - beta)

    def params(x):
        rho, nu = math.tanh(x[0]), math.exp(x[1])
        a = alpha_from_atm(atm_vol, F, T, beta, rho, nu, shift) if atm_vol else math.exp(x[2])
        return SabrParams(a, beta, rho, nu, shift)

    def resid(x):
        try:
            return w * (lognormal_vol(F, k, T, params(x)) - v)
        except ValueError:
            return np.full_like(v, 1.0)

    x0 = [-0.3, math.log(0.5)] + ([] if atm_vol else [math.log(a0)])
    best = None
    for start in (x0, [0.0, math.log(0.3)] + x0[2:], [-0.7, math.log(1.0)] + x0[2:]):
        sol = least_squares(resid, start, xtol=1e-12, ftol=1e-12, max_nfev=2000)
        if best is None or sol.cost < best.cost:
            best = sol
    p = params(best.x)
    err = lognormal_vol(F, k, T, p) - v
    return SabrFit(p, float(np.sqrt(np.mean(err**2))), float(np.max(np.abs(err))), err, len(k))


# ----------------------------------------------------------------------------- Monte Carlo (check of the expansion)

def simulate(F: float, T: float, p: SabrParams, n_paths: int = 100_000, steps: int = 200, seed: int = 7) -> np.ndarray:
    """Forward at T. alpha is simulated exactly (lognormal); F by an Euler step on the shifted forward, absorbed at 0
    (for beta < 1, as in the original model). Antithetic draws."""
    rng = np.random.default_rng(seed)
    dt = T / steps
    half = n_paths // 2
    f = np.full(2 * half, F + p.shift)
    a = np.full(2 * half, p.alpha)
    alive = np.ones(2 * half, bool)
    for _ in range(steps):
        z1, z2 = rng.standard_normal((2, half))
        z1, z2 = np.concatenate([z1, -z1]), np.concatenate([z2, -z2])
        dw = math.sqrt(dt) * z1
        dz = math.sqrt(dt) * (p.rho * z1 + math.sqrt(1 - p.rho**2) * z2)
        if p.beta == 1:
            f = f * np.exp(a * dw - 0.5 * a * a * dt)
        else:
            f = np.where(alive, f + a * np.power(np.maximum(f, 0.0), p.beta) * dw, 0.0)
            alive &= f > 0
            f = np.maximum(f, 0.0)
        a = a * np.exp(p.nu * dz - 0.5 * p.nu**2 * dt)
    return f - p.shift


def implied_black_vol(F: float, K: float, T: float, undiscounted_price: float, phi: int = 1, shift: float = 0.0) -> float:
    return brentq(lambda s: float(black_undiscounted(F, K, T, s, phi, shift)) - undiscounted_price, 1e-6, 5.0, xtol=1e-12)
