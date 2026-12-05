"""Risk-neutral GBM path generation shared by every Monte Carlo pricer."""

from __future__ import annotations

import numpy as np

from qplat.curves.rate_curve import RateCurve


def standard_normals(n_paths: int, n_steps: int, seed: int | None, antithetic: bool,
                     from_end: bool = False) -> np.ndarray:
    """(n_paths, n_steps) N(0,1) draws; antithetic pairs stacked as [Z, -Z].

    `from_end`: the draws are made date by date from the last one backwards, so that the column of the k-th date
    before maturity does not depend on the number of dates. A product that loses its first date (a fixing passed
    during the one-day theta shift, one step fewer on a daily grid) then keeps the same draws on every other date:
    the theta keeps its common random numbers."""
    rng = np.random.default_rng(seed)
    rows = (n_paths + 1) // 2 if antithetic else n_paths
    if from_end:
        z = rng.standard_normal((n_steps, rows))[::-1].T
    else:
        z = rng.standard_normal((rows, n_steps))
    if antithetic:
        return np.vstack([z, -z])[:n_paths]
    return z


def antithetic_pairs(x: np.ndarray) -> np.ndarray:
    """Average of each antithetic pair, i.i.d. samples for the standard error. `standard_normals` stacks
    [Z, -Z][:n]: path i pairs with path i + ceil(n/2); with an odd n the last Z has no partner and is dropped."""
    first = (len(x) + 1) // 2
    k = len(x) - first
    return 0.5 * (x[:k] + x[first:first + k])


def gbm_paths(spot: float, vol: float, dividend_yield: float, curve: RateCurve,
              times: np.ndarray, normals: np.ndarray) -> np.ndarray:
    """Exact GBM simulation at `times` (excluding t=0), returns (n_paths, len(times)).

    Drift between t_{i-1} and t_i is the curve forward rate minus the dividend
    yield, so E[S_t] = S_0 e^{-qt} / P(0,t) for any curve.
    """
    times = np.asarray(times, dtype=float)
    grid = np.concatenate([[0.0], times])
    dt = np.diff(grid)
    dfs = curve.discount(grid)
    log_growth = np.log(dfs[:-1] / dfs[1:]) - dividend_yield * dt  # int (f - q) dt
    increments = log_growth - 0.5 * vol**2 * dt + vol * np.sqrt(dt) * normals
    return spot * np.exp(np.cumsum(increments, axis=1))


def importance_shift(normals: np.ndarray, times: np.ndarray, theta: float) -> tuple[np.ndarray, np.ndarray]:
    """Girsanov change of measure for importance sampling.

    Under the sampling measure Q the Brownian motion gets a drift theta: each increment sqrt(dt) z becomes
    sqrt(dt) (z + theta sqrt(dt)). Returns the shifted normals and the likelihood ratio of each path

        dP/dQ = exp(-theta W_T + theta^2 T / 2),     W_T = sum sqrt(dt) z_shifted,

    so that E_P[f(W)] = E_Q[f(W) dP/dQ] for any payoff f.
    """
    times = np.asarray(times, dtype=float)
    dt = np.diff(np.concatenate([[0.0], times]))
    shifted = normals + theta * np.sqrt(dt)
    w_T = shifted @ np.sqrt(dt)
    T = float(times[-1])
    return shifted, np.exp(-theta * w_T + 0.5 * theta * theta * T)


def auto_theta(spot: float, target: float, vol: float, dividend_yield: float, curve: RateCurve, T: float) -> float:
    """Drift shift that moves the median of S_T to `target` (strike or barrier): rare payoffs become typical."""
    fwd = spot * np.exp(-dividend_yield * T) / float(curve.discount(T))
    return float((np.log(target / fwd) + 0.5 * vol * vol * T) / (vol * T))


def observation_grid(times, steps_per_year: int) -> tuple[np.ndarray, list[int]]:
    """Simulation grid through the observation dates, and the grid index of each date.

    Each interval between two dates is cut into ceil(length x steps_per_year) equal steps: the number of steps
    (hence the random numbers drawn) does not move when the dates shrink by a day, so a theta keeps common random
    numbers. A union with a uniform grid added near-duplicate dates and shifted every later draw."""
    edges = np.concatenate([[0.0], np.asarray(times, float)])
    grid, obs = [0.0], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = max(int(np.ceil((hi - lo) * steps_per_year - 1e-9)), 1)
        grid.extend(lo + (hi - lo) * np.arange(1, m + 1) / m)
        grid[-1] = hi
        obs.append(len(grid) - 1)
    return np.asarray(grid), obs
