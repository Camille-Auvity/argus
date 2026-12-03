"""ZABR (Andreasen and Huge 2011, "ZABR - Expansions for the Masses"; Advanced Derivatives, lecture 7, appendix A).

    dF = z F^beta dW,    dz = eps(z) dZ = nu alpha^(1-gamma) z^gamma dZ,    d<W, Z> = rho dt,    z_0 = alpha

gamma = 1 is SABR. The vol of vol is scaled so that eps(z)/z = nu at z = alpha: nu keeps the meaning it has in SABR.

Short-expiry expansion. With x = (F - K) / sigma_N the Bachelier implied vol, a delta-hedged option is a martingale
only if d[x] = dt as the expiry goes to 0, i.e. x(y, z) solves the eikonal equation

    z^2 x_y^2 + eps(z)^2 x_z^2 + 2 rho z eps(z) x_y x_z = 1,    x(0, z) = 0,    y = int_K^F du / sigma(u)

For SABR it has the closed form x = (1/nu) ln[(J + nu y/alpha - rho)/(1 - rho)] (Hagan's z/x(z) at order 0). For any
gamma it is solved here by characteristics: p = x_y is constant along a ray (H does not depend on y), the ray leaves
y = 0 at vol z_s with p = 1/z_s and x_z = 0; the condition H = 1 turns each ray into a one-dimensional integral (see
`_rays`). The strike's ray is the one that reaches z = alpha.

Arbitrage-free smile. The same ray gives an effective local vol sigma_loc(K) = sigma(K) z_s(K) (short-time link between
implied and local vol: x(K) = int_K^F du / sigma_loc(u), since x_y = 1/z_s along the ray). Fully implicit
finite-difference steps of the forward equation dC/dT = 1/2 sigma_loc(K)^2 d2C/dK2 from the payoff (F - K)+ to T then
give call prices whose density is positive by construction (Andreasen and Huge 2011: a single such step already is).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.linalg import solve_banded
from scipy.optimize import brentq
from scipy.stats import norm


@dataclass(frozen=True)
class ZabrParams:
    alpha: float
    beta: float
    rho: float
    nu: float
    gamma: float = 1.0
    shift: float = 0.0

    def __post_init__(self):
        if self.alpha <= 0 or self.nu < 0 or not 0 <= self.beta <= 1 or not -1 < self.rho < 1 or not 0 <= self.gamma <= 1.5:
            raise ValueError("ZABR needs alpha > 0, nu >= 0, 0 <= beta <= 1, -1 < rho < 1 and 0 <= gamma <= 1.5")


def _y_of_k(F: float, K: np.ndarray, p: ZabrParams) -> np.ndarray:
    """y = int_K^F du / (u + s)^beta."""
    f, k = F + p.shift, np.asarray(K, float) + p.shift
    if p.beta == 1:
        return np.log(f / k)
    return (f ** (1 - p.beta) - k ** (1 - p.beta)) / (1 - p.beta)


_GL_X, _GL_W = np.polynomial.legendre.leggauss(64)


def _rays(p: ZabrParams, rho: float, n: int = 1200) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Family of characteristics ending at z = alpha, on the side y > 0 (correlation rho).

    p = x_y is constant along a ray and H = 1 fixes x_z, so a ray is a curve theta -> z = z_s sin(theta) / sqrt(1 - rho^2)
    with theta increasing from acos(rho) (where x_z = 0, i.e. y = 0) and
        dx/dtheta = z_s / (eps(z) sqrt(1 - rho^2)),   dy/dtheta = z_s z sin(theta + asin rho) / (eps(z) sqrt(1 - rho^2)).
    Indexing the rays by the angle theta_e where they reach alpha (z_s = sqrt(1 - rho^2) alpha / sin theta_e) gives y, x and
    z_s for every theta_e in (acos rho, pi) by Gauss-Legendre quadrature. For SABR, x = ln tan(theta/2) / nu."""
    t0 = math.acos(rho)
    c = p.nu * p.alpha ** (1 - p.gamma)
    u = np.concatenate([np.logspace(-9, -0.3, n // 2), 1 - np.logspace(-0.3, -9, n // 2)])
    te = t0 + (math.pi - t0) * u
    half = 0.5 * (te - t0)
    th = t0 + half[:, None] * (1 + _GL_X[None, :])            # nodes on [t0, te]
    se = np.sin(te)[:, None]
    z = p.alpha * np.sin(th) / se
    eps = c * z**p.gamma
    x = half * np.sum(_GL_W * p.alpha / (se * eps), axis=1)
    y = half * np.sum(_GL_W * p.alpha * z * np.sin(th + math.asin(rho)) / (se * eps), axis=1)
    zs = math.sqrt(1 - rho * rho) * p.alpha / np.sin(te)
    return y, x, zs


def _solve_side(p: ZabrParams, ys: np.ndarray, rho: float) -> tuple[np.ndarray, np.ndarray]:
    """x and z_s at each y >= 0, by interpolation on the family of rays (y increases with theta_e)."""
    if p.nu < 1e-6:                                            # no vol of vol: local vol model, x = y / alpha
        return ys / p.alpha, np.full_like(ys, p.alpha)
    y, x, zs = _rays(p, rho)
    ok = np.isfinite(y) & np.isfinite(x)
    y, x, zs = y[ok], x[ok], zs[ok]
    keep = np.concatenate([[True], np.diff(y) > 0])            # guard: keep the increasing branch
    y, x, zs = y[keep], x[keep], zs[keep]
    if ys.max() > y[-1]:
        raise ValueError("ZABR expansion: strikes beyond the reach of the characteristics")
    yy = np.concatenate([[0.0], y])
    return np.interp(ys, yy, np.concatenate([[0.0], x])), np.exp(np.interp(ys, yy, np.log(np.concatenate([[p.alpha], zs]))))


def expansion(F: float, K, p: ZabrParams) -> tuple[np.ndarray, np.ndarray]:
    """Order-0 Bachelier implied vol and the starting vol z_s of each strike's ray (effective local vol = sigma(K) z_s)."""
    K = np.asarray(K, float)
    if p.beta > 0 and (F + p.shift <= 0 or np.any(K + p.shift <= 0)):
        raise ValueError("forward and strikes must be above -shift")
    y = _y_of_k(F, K, p)
    x, zs = np.zeros_like(y), np.full_like(y, p.alpha)
    for sign in (1, -1):
        m = sign * y > 1e-12
        if m.any():
            xi, zi = _solve_side(p, sign * y[m], sign * p.rho)
            x[m], zs[m] = sign * xi, zi
    atm = np.abs(y) <= 1e-12
    with np.errstate(divide="ignore", invalid="ignore"):
        vol = np.where(atm, p.alpha * (F + p.shift) ** p.beta, (F - K) / x)
    return vol, zs


def sabr_order0(F: float, K, p: ZabrParams) -> np.ndarray:
    """Closed form for gamma = 1 (lecture 7, eq. 61): the check of the characteristics solver."""
    K = np.asarray(K, float)
    y = _y_of_k(F, K, p) / p.alpha
    n = p.nu
    if n < 1e-12:
        x = y
    else:
        J = np.sqrt(1 - 2 * p.rho * n * y + n * n * y * y)
        x = np.log((J - p.rho + n * y) / (1 - p.rho)) / n
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.abs(y) < 1e-12, p.alpha * (F + p.shift) ** p.beta, (F - K) / x)


# ----------------------------------------------------------------------------- arbitrage-free prices (one implicit step)

@dataclass(frozen=True)
class ZabrPDE:
    strikes: np.ndarray
    calls: np.ndarray          # undiscounted
    density: np.ndarray
    local_vol: np.ndarray      # normal local vol sigma(K) z_s(K)
    normal_vol: np.ndarray     # Bachelier implied vol of the PDE prices (nan where not invertible)


def bachelier(F: float, K, T: float, vol, phi: int = 1) -> np.ndarray:
    K, sd = np.asarray(K, float), np.asarray(vol, float) * math.sqrt(T)
    d = (F - K) / sd
    return phi * (F - K) * norm.cdf(phi * d) + sd * norm.pdf(d)


def implied_normal(F: float, K: float, T: float, price: float, phi: int = 1) -> float:
    intrinsic = max(phi * (F - K), 0.0)
    if not np.isfinite(price) or price <= intrinsic + 1e-13:
        return float("nan")
    return brentq(lambda s: float(bachelier(F, K, T, s, phi)) - price, 1e-8, 1.0, xtol=1e-14)


def pde(F: float, T: float, p: ZabrParams, n: int = 1201, width: float = 12.0, vols: bool = True, steps: int = 100) -> ZabrPDE:
    """Calls from fully implicit steps of dC/dT = 1/2 sigma_loc^2 C_KK, C_KK = 0 at both ends (linear payoff kept).
    Each step is an M-matrix solve: prices stay convex and decreasing in K, mass and mean are conserved. A single step
    (steps = 1) is Andreasen and Huge's fast variant; it is arbitrage-free too but bends the smile.
    Grid: F - 12 sd (or -shift) to F + 36 sd, the right wing being the fat one. Implied vols within 5 sd of F."""
    sd = p.alpha * (F + p.shift) ** p.beta * math.sqrt(T)
    lo = F - width * sd if p.beta == 0 else max(F - width * sd, -p.shift + 1e-6 * max(F + p.shift, 1e-4))
    hi = F + 3 * width * sd
    k = np.linspace(lo, hi, n)
    _, zs = expansion(F, k, p)
    loc = (k + p.shift) ** p.beta * zs
    h = k[1] - k[0]
    a = 0.5 * (T / steps) * loc**2 / (h * h)
    a[0] = a[-1] = 0.0
    ab = np.zeros((3, n))
    ab[0, 1:] = -a[:-1]
    ab[1] = 1 + 2 * a
    ab[2, :-1] = -a[1:]
    calls = np.maximum(F - k, 0.0)
    for _ in range(steps):
        calls = solve_banded((1, 1), ab, calls)
    dens = np.zeros(n)
    dens[1:-1] = (calls[2:] - 2 * calls[1:-1] + calls[:-2]) / (h * h)
    iv = np.full(n, np.nan)
    if vols:
        for i in np.where(np.abs(k - F) <= 5 * sd)[0]:
            kk, c = k[i], calls[i]
            iv[i] = implied_normal(F, kk, T, c if kk >= F else c - (F - kk), 1 if kk >= F else -1)
    return ZabrPDE(k, calls, dens, loc, iv)


def absorbed(q: ZabrPDE) -> float:
    """Probability mass sitting on the lowest grid node (absorption at -shift when beta > 0)."""
    h = q.strikes[1] - q.strikes[0]
    return float(1 + (q.calls[1] - q.calls[0]) / h)


def alpha_for_atm(F: float, T: float, atm_normal: float, beta: float, rho: float, nu: float, gamma: float,
                  shift: float = 0.0, method: str = "pde") -> float:
    """alpha matching the ATM normal vol: closed at order 0 (alpha (F+s)^beta), by Brent for the PDE prices."""
    a0 = atm_normal / (F + shift) ** beta
    if method == "expansion":
        return a0

    def gap(a):
        q = pde(F, T, ZabrParams(a, beta, rho, nu, gamma, shift), n=1201, vols=False)
        c = float(np.interp(F, q.strikes, q.calls))
        return c - atm_normal * math.sqrt(T / (2 * math.pi))

    return brentq(gap, a0 * 0.3, a0 * 3, xtol=a0 * 1e-8)
