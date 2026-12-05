"""Callable and puttable bonds in the Hull-White model: trinomial tree, option-adjusted spread, effective duration.

References: Hull, *Options, Futures, and Other Derivatives*, ch. "Interest rate derivatives: models of the short rate"
(Hull-White trinomial tree, bond options); Hull and White (1994) for the tree construction; Brigo and Mercurio (2006),
ch. 3 (closed-form bond prices at the nodes); Kalotay, Williams and Fabozzi (1993) for the option-adjusted spread and the
effective duration and convexity of bonds with embedded options.

Grid. The tree step divides the coupon period (dt = period / k), so every coupon date sits at the same offset
delta in [0, dt) after a step t_m. V_m(x) is the value at t_m of the flows paid at or after t_m:

    V_m = E[e^{-(r + s) dt} V_{m+1}] + sum_{t_c in [t_m, t_{m+1})} c P(t_m, t_c | x) e^{-s (t_c - t_m)}

with P(t, T | x) the Hull-White bond price and s the option-adjusted spread (0 for the model price). On a call date
t_e the issuer pays the strike K (clean) plus the coupon of t_e and cancels the later flows:

    V_m = min(V_m, (K + c_e) P(t_m, t_e | x) e^{-s (t_e - t_m)})       (put: max, holder's choice)

The decision is taken at t_m, at most one step before t_e (exactly at t_e when delta = 0).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np
from scipy.optimize import brentq

from qplat.instruments.fixed_income import CallableBond, FixedRateBond
from qplat.models.hull_white import HullWhite, build_tree, rollback


@dataclass(frozen=True)
class ExerciseNode:
    time: float
    strike: float
    kind: str                           # "call" or "put"
    critical_rate: float | None         # short rate r = alpha_m + x at the edge of the exercise region (None: never)


@dataclass(frozen=True)
class TreePrice:
    price: float                        # dirty value at t = 0
    boundary: list[ExerciseNode] = field(default_factory=list)
    steps: int = 0
    dt: float = 0.0


def _grid(bond: FixedRateBond, steps_per_year: int) -> tuple[float, int]:
    k = max(1, round(steps_per_year / bond.frequency))
    dt = bond.period / k
    return dt, int(math.floor(bond.maturity / dt + 1e-9)) + 1


def tree_price(model: HullWhite, cb: CallableBond, steps_per_year: int = 48, spread: float = 0.0,
               exercise: bool = True, only: tuple[float, ...] | None = None) -> TreePrice:
    """Dirty price of the bond with its options (`exercise=False`: the straight bond on the same tree). `only` keeps the
    exercise dates listed (a single date gives the European option)."""
    bond = cb.bond
    dt, N = _grid(bond, steps_per_year)
    tree = build_tree(model, N * dt, N)
    times, amounts = bond.cashflows()
    flows: dict[int, list[tuple[float, float]]] = {}
    for t, a in zip(times, amounts):
        flows.setdefault(int(math.floor(t / dt + 1e-9)), []).append((float(t), float(a)))
    coupon = {round(float(t), 6): float(a) for t, a in zip(times, amounts)}
    events: dict[int, list[tuple[float, float, str]]] = {}
    if exercise:
        for kind, ts, ks in (("put", cb.put_times, cb.put_prices), ("call", cb.call_times, cb.call_prices)):
            for t, K in zip(ts, ks):
                if only is not None and not any(abs(t - o) < 1e-9 for o in only):
                    continue
                events.setdefault(int(math.floor(t / dt + 1e-9)), []).append((float(t), float(K), kind))
    values = np.zeros(2 * min(N, tree.jmax) + 1)
    boundary = []
    grow = math.exp(-spread * dt)
    for m in range(N - 1, -1, -1):
        values = rollback(tree, values, m) * grow
        tm, x = float(tree.times[m]), tree.x(m)
        for t, a in flows.get(m, []):
            values = values + a * model.discount(tm, t, x) * math.exp(-spread * (t - tm))
        for t, K, kind in events.get(m, []):
            c_e = coupon[round(t, 6)] - (bond.face if abs(t - bond.maturity) < 1e-9 else 0.0)
            ex = (K * bond.face / 100 + c_e) * model.discount(tm, t, x) * math.exp(-spread * (t - tm))
            hit = ex < values if kind == "call" else ex > values
            values = np.where(hit, ex, values)
            r = tree.alpha[m] + x
            # call: exercised when rates are low (bond dear) -> highest rate still exercised; put: lowest
            edge = (float(r[hit].max()) if kind == "call" else float(r[hit].min())) if hit.any() else None
            boundary.append(ExerciseNode(t, K, kind, edge))
    return TreePrice(float(values[0]), sorted(boundary, key=lambda b: (b.time, b.kind)), N, dt)


def straight_price(curve, bond: FixedRateBond, spread: float = 0.0) -> float:
    times, amounts = bond.cashflows()
    return float(np.sum(amounts * np.asarray(curve.discount(times)) * np.exp(-spread * times)))


def oas(model: HullWhite, cb: CallableBond, dirty_price: float, steps_per_year: int = 48) -> float:
    """Option-adjusted spread: constant spread over the Hull-White short rate that matches the dirty price."""
    f = lambda s: tree_price(model, cb, steps_per_year, s).price - dirty_price
    return brentq(f, -0.05, 0.25, xtol=1e-10)


@dataclass(frozen=True)
class Effective:
    duration: float                    # -(P+ - P-) / (2 P dy)
    convexity: float                   # (P+ + P- - 2P) / (P dy^2)


def effective(model: HullWhite, cb: CallableBond, spread: float = 0.0, dy: float = 0.0025, steps_per_year: int = 48,
              exercise: bool = True) -> Effective:
    """Parallel shifts of the curve, the option-adjusted spread held fixed (Kalotay, Williams and Fabozzi 1993).

    dy = 25 bp: the convexity is a second difference divided by dy^2, so a 10 bp shift amplifies the discretisation
    noise of the tree (the exercise boundary jumps between nodes) by a factor 6 relative to 25 bp; at 25 bp the
    value agrees with 50 bp and with a tree four times finer to a few percent."""
    p = tree_price(model, cb, steps_per_year, spread, exercise).price
    up = tree_price(replace(model, curve=model.curve.shifted(dy)), cb, steps_per_year, spread, exercise).price
    dn = tree_price(replace(model, curve=model.curve.shifted(-dy)), cb, steps_per_year, spread, exercise).price
    return Effective((dn - up) / (2 * p * dy), (up + dn - 2 * p) / (p * dy * dy))


def yield_to_date(bond: FixedRateBond, dirty_price: float, end: float, redemption: float) -> float:
    """Yield (compounded at the bond frequency) of the flows up to `end`, the face replaced by `redemption` (clean price
    per 100) at `end`: yield to maturity when end = maturity and redemption = 100, yield to call otherwise."""
    times, amounts = bond.cashflows()
    keep = times <= end + 1e-9
    t, a = times[keep], amounts[keep].copy()
    a[-1] = bond.face * bond.coupon_rate / bond.frequency + redemption * bond.face / 100
    f = bond.frequency
    return brentq(lambda y: float(np.sum(a * (1 + y / f) ** (-f * t))) - dirty_price, -0.5, 2.0, xtol=1e-12)
