"""Heston stochastic volatility model.

    dS/S = (f(t) - q) dt + sqrt(v) dW1
    dv   = kappa (theta - v) dt + sigma sqrt(v) dW2,     d<W1, W2> = rho dt

* European prices by the Lewis (2001) single-integral formula on the
  characteristic function ("little Heston trap" form of Albrecher et al., 2007,
  which avoids branch-cut discontinuities).
* Calibration to an implied-volatility smile by least squares on vega-scaled
  price errors (~ implied-vol errors).
* Path simulation by full-truncation Euler on log S, for exotics.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares
from scipy.special import roots_legendre
from scipy.stats import norm

from qplat.curves.rate_curve import RateCurve
from qplat.instruments.options import ExerciseStyle, VanillaOption
from qplat.pricers.base import FiniteDifferencePricer
from qplat.pricers.black_scholes import implied_volatility_vec
from qplat.pricers.paths import observation_grid


@dataclass(frozen=True)
class HestonParams:
    v0: float      # initial variance
    kappa: float   # mean-reversion speed
    theta: float   # long-run variance
    sigma: float   # vol of variance ("vol of vol")
    rho: float     # spot / variance correlation

    def feller(self) -> float:
        """2*kappa*theta - sigma^2 (> 0 means the variance never touches zero)."""
        return 2 * self.kappa * self.theta - self.sigma**2

    def as_array(self) -> np.ndarray:
        return np.array([self.v0, self.kappa, self.theta, self.sigma, self.rho])

    @classmethod
    def from_array(cls, x) -> "HestonParams":
        return cls(*map(float, x))


# ----------------------------------------------------------------------------- characteristic function

def heston_cf(u: np.ndarray, t: float, p: HestonParams) -> np.ndarray:
    """E[exp(i u X_T)] with X_T = ln(S_T / S_0) - (r - q) T (drift removed). u may be complex."""
    iu = 1j * u
    a = p.kappa - p.rho * p.sigma * iu
    d = np.sqrt(a * a + p.sigma**2 * (iu + u * u))
    # (a - d)/sigma^2 written as -(iu + u^2)/(a + d) (a^2 - d^2 = -sigma^2 (iu + u^2)): the direct quotient cancels
    # to rounding as sigma -> 0 (an error of 2 on a call at sigma = 1e-8), this form tends to the Black-Scholes limit
    A = -(iu + u * u) / (a + d)
    g = p.sigma**2 * A / (a + d)
    edt = np.exp(-d * t)
    # log((1 - g e)/(1 - g)) = log1p(w), w = g (1 - e)/(1 - g) = sigma^2 W: divided by sigma^2 through log1p(w)/w
    W = A * (1 - edt) / ((a + d) * (1 - g))
    w = p.sigma**2 * W
    small = np.abs(w) < 1e-5
    ws = np.where(small, w, 0.0)
    wl = np.where(small, 1.0, w)
    ratio = np.where(small, 1 - ws / 2 + ws * ws / 3, np.log(1 + wl) / wl)
    c = p.kappa * p.theta * (A * t - 2.0 * W * ratio)
    dd = A * (1 - edt) / (1 - g * edt)
    return np.exp(c + dd * p.v0)


_GL_NODES, _GL_WEIGHTS = roots_legendre(400)


def _lewis_grid(t: float, p: HestonParams, x_max: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Gauss-Legendre nodes on [0, upper]. The integrand decays like exp(-v T u^2 / 2): the cut-off comes from the
    smallest plausible variance, with no cap (a cap of 3000 truncated the integral below T ~ 1e-5, +58 % on an
    at-the-money call at T = 1e-6). It oscillates like e^{i u x}: past 400 nodes, about 8 nodes per period of the
    furthest log-moneyness x_max (composite rule, 400 nodes per panel)."""
    v_min = max(min(p.v0, p.theta), 1e-4)
    upper = max(math.sqrt(2 * 40 / (v_min * t)), 100.0)
    panels = math.ceil(8 * upper * x_max / (2 * math.pi) / len(_GL_NODES))
    if upper <= 3000 and panels <= 1:
        edges = np.array([0.0, upper])                    # every listed expiry: one panel, as calibrated
    else:
        # very short expiry: panels growing by 4 from [0, 2] (the 1/(u^2 + 1/4) peak), then cut to the oscillation
        # and no panel wider than ~50 periods of e^{i u x_max} (8 nodes per period)
        geo = [0.0] + [2.0 * 4**k for k in range(12) if 2.0 * 4**k < upper] + [upper]
        width = upper / max(panels, 1)
        edges = np.unique(np.concatenate([np.linspace(lo, hi, max(math.ceil((hi - lo) / width), 1) + 1)
                                          for lo, hi in zip(geo[:-1], geo[1:])]))
    half = 0.5 * np.diff(edges)
    u = (edges[:-1, None] + half[:, None] * (_GL_NODES + 1)).ravel()
    w = (half[:, None] * _GL_WEIGHTS).ravel()
    return u, w


def heston_call_prices(spot: float, strikes, t: float, r: float, q: float, p: HestonParams) -> np.ndarray:
    """Lewis formula, vectorised over strikes:

    C = S e^{-qT} - sqrt(S K) e^{-(r+q)T/2} / pi * int_0^inf Re[e^{i u x} phi(u - i/2)] / (u^2 + 1/4) du,
    x = ln(S/K) + (r - q) T.
    """
    strikes = np.atleast_1d(np.asarray(strikes, dtype=float))
    x = np.log(spot / strikes) + (r - q) * t
    u, w = _lewis_grid(t, p, float(np.max(np.abs(x))))
    phi = heston_cf(u - 0.5j, t, p)                      # depends on T only: computed once per maturity
    integrand = np.real(np.exp(1j * np.outer(x, u)) * phi) / (u * u + 0.25)
    integral = integrand @ w
    calls = spot * math.exp(-q * t) - np.sqrt(spot * strikes) * math.exp(-0.5 * (r + q) * t) / math.pi * integral
    lower = np.maximum(spot * math.exp(-q * t) - strikes * math.exp(-r * t), 0.0)
    return np.maximum(calls, lower)


def heston_prices(spot, strikes, t, r, q, p: HestonParams, option_types) -> np.ndarray:
    """Calls by Lewis, puts by call-put parity."""
    calls = heston_call_prices(spot, strikes, t, r, q, p)
    strikes = np.atleast_1d(np.asarray(strikes, dtype=float))
    puts = calls - spot * math.exp(-q * t) + strikes * math.exp(-r * t)
    is_put = np.asarray([str(o) == "put" for o in np.atleast_1d(option_types)])
    return np.where(is_put, puts, calls)


class HestonPricer(FiniteDifferencePricer):
    """European vanilla under Heston. The instrument's flat `vol` is ignored; Heston parameters drive the smile.

    `vega` is redefined as the sensitivity to a parallel shift of sqrt(v0) and sqrt(theta)."""

    name = "Heston (Lewis)"

    def __init__(self, params: HestonParams, **bumps):
        super().__init__(**bumps)
        self.params = params

    def price(self, opt: VanillaOption) -> float:
        if opt.exercise is not ExerciseStyle.EUROPEAN:
            raise ValueError("HestonPricer prices European exercise only")
        r = float(opt.curve.zero_rate(opt.expiry))
        return float(heston_prices(opt.spot, [opt.strike], opt.expiry, r, opt.dividend_yield, self.params,
                                   [opt.option_type.value])[0])

    def vega(self, opt):
        h = 0.01
        p = self.params

        def shifted(dv):
            return dataclasses.replace(p, v0=(math.sqrt(p.v0) + dv) ** 2, theta=(math.sqrt(p.theta) + dv) ** 2)

        up, dn = HestonPricer(shifted(h)).price(opt), HestonPricer(shifted(-h)).price(opt)
        return (up - dn) / (2 * h)


# ----------------------------------------------------------------------------- calibration

BOUNDS_LO = np.array([1e-4, 0.05, 1e-4, 0.01, -0.99])
BOUNDS_HI = np.array([1.5, 15.0, 1.5, 3.0, 0.99])
PARAM_NAMES = ("v0", "kappa", "theta", "sigma", "rho")     # order of HestonParams.as_array()


@dataclass
class CalibrationResult:
    params: HestonParams
    rmse_vol: float               # root-mean-square implied-vol error (absolute, e.g. 0.01 = 1 vol point)
    max_error_vol: float
    n_points: int
    n_evaluations: int
    success: bool
    message: str
    errors_vol: np.ndarray        # model IV - market IV per point
    # parameters that end on a bound of the box: the optimiser converged on the constraint, not on an interior
    # optimum, and the value is the bound's (the market asks for more, e.g. rho = -0.99 or sigma = 3)
    at_bounds: tuple[str, ...] = ()


def calibrate_heston(spot: float, strikes, maturities, option_types, market_ivs, rates, q: float,
                     initial: HestonParams | None = None, max_nfev: int = 300) -> CalibrationResult:
    """Least squares on (model price - market price) / BS vega, i.e. first-order implied-vol errors."""
    strikes = np.asarray(strikes, float)
    maturities = np.asarray(maturities, float)
    market_ivs = np.asarray(market_ivs, float)
    rates = np.asarray(rates, float)
    types = np.asarray([str(o) for o in option_types])
    phi = np.where(types == "call", 1, -1)

    sqrt_t = np.sqrt(maturities)
    d1 = (np.log(spot / strikes) + (rates - q + 0.5 * market_ivs**2) * maturities) / (market_ivs * sqrt_t)
    d2 = d1 - market_ivs * sqrt_t
    market = phi * (spot * np.exp(-q * maturities) * norm.cdf(phi * d1) - strikes * np.exp(-rates * maturities) * norm.cdf(phi * d2))
    vega = np.maximum(spot * np.exp(-q * maturities) * norm.pdf(d1) * sqrt_t, 1e-3 * spot * np.sqrt(maturities))

    groups = [(t, np.flatnonzero(maturities == t)) for t in np.unique(maturities)]

    def model_prices(x):
        p = HestonParams.from_array(x)
        out = np.empty_like(strikes)
        for t, idx in groups:
            out[idx] = heston_prices(spot, strikes[idx], t, rates[idx][0], q, p, types[idx])
        return out

    def residuals(x):
        return (model_prices(x) - market) / vega

    if initial is None:
        short = market_ivs[maturities == maturities.min()]
        long_ = market_ivs[maturities == maturities.max()]
        initial = HestonParams(v0=float(np.median(short)) ** 2, kappa=2.0, theta=float(np.median(long_)) ** 2,
                               sigma=0.6, rho=-0.6)
    x0 = np.clip(initial.as_array(), BOUNDS_LO + 1e-6, BOUNDS_HI - 1e-6)
    sol = least_squares(residuals, x0, bounds=(BOUNDS_LO, BOUNDS_HI), x_scale="jac", max_nfev=max_nfev,
                        diff_step=1e-4)
    params = HestonParams.from_array(sol.x)

    # exact implied-vol errors at the solution (not the first-order proxy)
    prices = model_prices(sol.x)
    model_ivs = implied_volatility_vec(prices, spot, strikes, maturities, rates, q, types)
    err = model_ivs - market_ivs
    ok = np.isfinite(err)
    return CalibrationResult(
        params=params,
        rmse_vol=float(np.sqrt(np.mean(err[ok] ** 2))) if ok.any() else float("nan"),
        max_error_vol=float(np.max(np.abs(err[ok]))) if ok.any() else float("nan"),
        n_points=int(len(strikes)), n_evaluations=int(sol.nfev), success=bool(sol.success),
        message=str(sol.message), errors_vol=err, at_bounds=parameters_at_bounds(sol.x),
    )


def parameters_at_bounds(x, rel_tol: float = 1e-4) -> tuple[str, ...]:
    """Names of the parameters within `rel_tol` of the box width from a calibration bound."""
    width = BOUNDS_HI - BOUNDS_LO
    x = np.asarray(x, float)
    hit = ((x - BOUNDS_LO) <= rel_tol * width) | ((BOUNDS_HI - x) <= rel_tol * width)
    return tuple(n for n, h in zip(PARAM_NAMES, hit) if h)


def heston_implied_vols(spot: float, strikes, t: float, r: float, q: float, p: HestonParams) -> np.ndarray:
    """Model smile: OTM prices (puts below the forward, calls above) inverted with Black-Scholes."""
    strikes = np.atleast_1d(np.asarray(strikes, float))
    fwd = spot * math.exp((r - q) * t)
    types = np.where(strikes < fwd, "put", "call")
    prices = heston_prices(spot, strikes, t, r, q, p, types)
    return implied_volatility_vec(prices, spot, strikes, t, r, q, types)


# ----------------------------------------------------------------------------- simulation

@dataclass(frozen=True)
class HestonPathModel:
    """Path generator plugged into the Monte Carlo exotic pricers (barrier, autocall)."""

    params: HestonParams
    steps_per_year: int = 252
    name: str = "Heston"

    def simulate(self, spot: float, dividend_yield: float, curve: RateCurve, times: np.ndarray, n_paths: int,
                 seed: int | None, antithetic: bool = True) -> np.ndarray:
        """Spot at `times` (excluding 0), shape (n_paths, len(times)). Full-truncation Euler on (ln S, v)."""
        p = self.params
        times = np.asarray(times, float)
        grid, obs = observation_grid(times, self.steps_per_year)
        rng = np.random.default_rng(seed)
        half = (n_paths + 1) // 2 if antithetic else n_paths
        dfs = curve.discount(grid)
        log_s = np.full(half * (2 if antithetic else 1), math.log(spot))
        v = np.full_like(log_s, p.v0)
        out = np.empty((len(log_s), len(times)))
        targets = {i: j for j, i in enumerate(obs)}
        rho_c = math.sqrt(1 - p.rho**2)
        for i in range(1, len(grid)):
            dt = grid[i] - grid[i - 1]
            z1 = rng.standard_normal(half)
            z2 = rng.standard_normal(half)
            if antithetic:
                z1, z2 = np.concatenate([z1, -z1]), np.concatenate([z2, -z2])
            vp = np.maximum(v, 0.0)
            sq = np.sqrt(vp * dt)
            drift = math.log(dfs[i - 1] / dfs[i]) - dividend_yield * dt   # int (f - q) dt
            log_s += drift - 0.5 * vp * dt + sq * z1
            v += p.kappa * (p.theta - vp) * dt + p.sigma * sq * (p.rho * z1 + rho_c * z2)
            j = targets.get(i)
            if j is not None:
                out[:, j] = np.exp(log_s)
        return out[:n_paths]
