"""Hull-White one-factor model fitted to the market curve (Hull and White 1990, 1994; Brigo and Mercurio 2006, ch. 3-4).

    dr = [theta(t) - a r] dt + sigma dW,      r(t) = x(t) + phi(t),   dx = -a x dt + sigma dW,  x(0) = 0

phi(t) = f(0,t) + sigma^2 / (2 a^2) (1 - e^{-a t})^2 makes the model reprice today's discount curve exactly. Bond prices
are exponential-affine in x:

    P(t,T | x) = P(0,T)/P(0,t) exp{ 1/2 [V(t,T) - V(0,T) + V(0,t)] - B(t,T) x },   B(t,T) = (1 - e^{-a(T-t)}) / a,
    V(t,T) = sigma^2/a^2 [T - t + 2/a e^{-a(T-t)} - 1/(2a) e^{-2a(T-t)} - 3/(2a)].

European options. Under the T0-forward measure the ratio R_i = P(T,T_i)/P(T,T_0) is lognormal at T, with log-vol
sigma_i = [B(T,T_i) - B(T,T_0)] sqrt(sigma^2 (1 - e^{-2aT}) / (2a)), which gives zero-coupon bond options and caplets
in closed form. A swaption is an option on a coupon bond; since every R_i decreases in x, Jamshidian's trick splits it
into a sum of bond options struck at R_i(x*), x* being the level where the swap is worth zero.

Bermudan options: Hull-White trinomial tree on x (Hull, Options, Futures and Other Derivatives, ch. "Interest rate
derivatives: models of the short rate"), shifted step by step (alpha_m) so the tree reprices P(0, t_m); at an exercise
node the underlying swap is valued with the closed-form bond prices above.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq, least_squares
from scipy.stats import norm

from qplat.curves.rate_curve import CurveLike, FlatCurve, RateCurve, as_curve


@dataclass(frozen=True)
class HullWhite:
    curve: CurveLike           # a RateCurve, or a flat continuously compounded rate
    a: float
    sigma: float

    def __post_init__(self):
        object.__setattr__(self, "curve", as_curve(self.curve))
        if self.a <= 0 or self.sigma <= 0:
            raise ValueError("Hull-White needs a > 0 and sigma > 0")

    @classmethod
    def flat(cls, rate: float, a: float, sigma: float) -> "HullWhite":
        return cls(FlatCurve(rate), a, sigma)

    # ------------------------------------------------------------------ building blocks
    def B(self, t, T):
        return -np.expm1(-self.a * (np.asarray(T, float) - t)) / self.a

    def V(self, t, T):
        """sigma^2 g(a tau) / a^3 with g(x) = x - 2(1 - e^{-x}) + (1 - e^{-2x})/2 (the formula of the module docstring).

        g(x) ~ x^3/3 for small x: the closed form then cancels to rounding (V = 0 at a = 1e-7, a swaption worth 12 times
        its Ho-Lee limit), so g is taken from its series x^3/3 - x^4/4 + 7x^5/60 - x^6/24 below x = 1e-2
        (truncation ~ x^7, relative error < 1e-9). The limit a -> 0 is Ho-Lee, V = sigma^2 tau^3 / 3."""
        a, s = self.a, self.sigma
        x = a * (np.asarray(T, float) - t)
        small = np.abs(x) < 1e-2
        xs = np.where(small, x, 0.0)
        series = xs**3 * (1 / 3 - xs / 4 + 7 * xs**2 / 60 - xs**3 / 24)
        xl = np.where(small, 1.0, x)
        closed = xl + 2 * np.expm1(-xl) - 0.5 * np.expm1(-2 * xl)
        return s * s * np.where(small, series, closed) / a**3

    def var_x(self, t: float) -> float:
        return -self.sigma**2 * math.expm1(-2 * self.a * t) / (2 * self.a)

    def phi(self, t):
        """Deterministic shift: instantaneous forward plus the convexity term."""
        t = np.asarray(t, float)
        h = 1e-5
        f = (np.log(self.curve.discount(np.maximum(t - h, 0.0))) - np.log(self.curve.discount(t + h))) / (t + h - np.maximum(t - h, 0.0))
        return f + 0.5 * self.sigma**2 * self.B(0.0, t) ** 2

    def discount(self, t: float, T, x):
        """P(t, T | x(t) = x), vectorised in T and x (broadcast)."""
        T = np.asarray(T, float)
        x = np.asarray(x, float)
        p0t = float(self.curve.discount(t)) if t > 0 else 1.0
        ratio = np.asarray(self.curve.discount(T), float) / p0t
        conv = 0.5 * (self.V(t, T) - self.V(0.0, T) + float(self.V(0.0, t)))
        return ratio * np.exp(conv - self.B(t, T) * x)

    # ------------------------------------------------------------------ closed forms
    def ratio_option(self, T: float, T0: float, Ti, X, phi: int) -> np.ndarray:
        """P(0,T0) E^{T0}[(phi (R_i - X_i))+], R_i = P(T,T_i)/P(T,T0): a bond option struck in units of P(T,T0)."""
        Ti, X = np.asarray(Ti, float), np.asarray(X, float)
        p0 = float(self.curve.discount(T0))
        R0 = np.asarray(self.curve.discount(Ti), float) / p0
        sp = (self.B(T, Ti) - float(self.B(T, T0))) * math.sqrt(self.var_x(T))
        sp = np.maximum(sp, 1e-14)
        d1 = (np.log(R0 / X) + 0.5 * sp * sp) / sp
        return p0 * phi * (R0 * norm.cdf(phi * d1) - X * norm.cdf(phi * (d1 - sp)))

    def zcb_option(self, T: float, S: float, K: float, phi: int = 1) -> float:
        """Option expiring at T on the zero-coupon bond maturing at S, strike K (call phi = 1, put phi = -1)."""
        return float(self.ratio_option(T, T, [S], [K], phi)[0])

    def caplet(self, start: float, end: float, tau: float, K: float, phi: int = 1) -> float:
        """Caplet (phi = 1) or floorlet on the simple rate of [start, end] paid at end: (1 + tau K) bond put (call)."""
        return (1 + tau * K) * self.zcb_option(start, end, 1 / (1 + tau * K), -phi)

    def bond_option(self, T: float, times, amounts, K: float, phi: int = 1) -> float:
        """Option expiring at T on the flows `amounts` paid at `times` (> T), strike K paid at T (call phi = 1). Every
        P(T, t_i | x) decreases in x, so Jamshidian splits it into zero-coupon options struck at P(T, t_i | x*), where
        sum a_i P(T, t_i | x*) = K."""
        times, amounts = np.asarray(times, float), np.asarray(amounts, float)

        def f(x):
            return float(np.dot(amounts, self.discount(T, times, x))) - K

        lo, hi = -0.5, 0.5
        while f(lo) < 0:
            lo *= 2
        while f(hi) > 0:
            hi *= 2
        xs = brentq(f, lo, hi, xtol=1e-14)
        X = self.discount(T, times, xs)
        return float(np.dot(amounts, self.ratio_option(T, T, times, X, phi)))

    def _coupons(self, sw) -> np.ndarray:
        c = sw.strike * np.asarray(sw.accruals, float)
        c[-1] += 1.0
        return c

    def critical_x(self, sw) -> float:
        """x* where the underlying swap is worth zero at expiry: sum c_i P(T,T_i|x)/P(T,T_0|x) = 1."""
        c, T = self._coupons(sw), sw.expiry

        def f(x):
            return float(np.dot(c, self.discount(T, sw.pay, x)) / self.discount(T, sw.start, x)) - 1.0

        lo, hi = -0.5, 0.5
        while f(lo) < 0:
            lo *= 2
        while f(hi) > 0:
            hi *= 2
        return brentq(f, lo, hi, xtol=1e-14)

    def swaption(self, sw) -> float:
        """Jamshidian: payer = sum c_i Put(R_i, X_i), receiver = sum c_i Call(R_i, X_i), all under the T0-forward measure."""
        xs = self.critical_x(sw)
        X = self.discount(sw.expiry, sw.pay, xs) / self.discount(sw.expiry, sw.start, xs)
        legs = self.ratio_option(sw.expiry, sw.start, sw.pay, X, -sw.phi)
        return sw.notional * float(np.dot(self._coupons(sw), legs))


# ----------------------------------------------------------------------------- trinomial tree

@dataclass(frozen=True)
class Tree:
    times: np.ndarray        # t_0 = 0 .. t_N
    dx: float
    jmax: int
    pu: np.ndarray           # per j in [-jmax, jmax]
    pm: np.ndarray
    pd: np.ndarray
    shift: np.ndarray        # k(j): middle node reached from j is j + shift
    alpha: np.ndarray        # alpha_m, r = alpha_m + j dx on [t_m, t_m+1)

    @property
    def dt(self) -> float:
        return float(self.times[1] - self.times[0])

    def x(self, m: int) -> np.ndarray:
        n = min(m, self.jmax)
        return np.arange(-n, n + 1) * self.dx


def build_tree(model: HullWhite, horizon: float, steps: int) -> Tree:
    """Hull-White (1994) two-stage construction: trinomial tree on x, then alpha_m fitted by forward induction on the
    Arrow-Debreu prices so that the tree reprices P(0, t_m) exactly."""
    a, dt = model.a, horizon / steps
    M = math.exp(-a * dt) - 1
    V = model.sigma**2 * (1 - math.exp(-2 * a * dt)) / (2 * a)
    dx = math.sqrt(3 * V)
    jmax = max(1, math.ceil(0.184 / (a * dt)))
    j = np.arange(-jmax, jmax + 1).astype(float)
    pu = 1 / 6 + (j * j * M * M + j * M) / 2
    pm = 2 / 3 - j * j * M * M
    pd = 1 / 6 + (j * j * M * M - j * M) / 2
    shift = np.zeros(len(j), int)
    top, bot = len(j) - 1, 0
    # top node branches to j, j-1, j-2; bottom node to j, j+1, j+2
    jt, jb = j[top], j[bot]
    pu[top], pm[top], pd[top] = 7 / 6 + (jt * jt * M * M + 3 * jt * M) / 2, -1 / 3 - jt * jt * M * M - 2 * jt * M, 1 / 6 + (jt * jt * M * M + jt * M) / 2
    pu[bot], pm[bot], pd[bot] = 1 / 6 + (jb * jb * M * M - jb * M) / 2, -1 / 3 - jb * jb * M * M + 2 * jb * M, 7 / 6 + (jb * jb * M * M - 3 * jb * M) / 2
    shift[top], shift[bot] = -1, 1
    times = np.linspace(0, horizon, steps + 1)
    alpha = np.zeros(steps)
    Q = np.array([1.0])
    for m in range(steps):
        n = min(m, jmax)
        jj = np.arange(-n, n + 1)
        P_next = float(model.curve.discount(times[m + 1]))
        alpha[m] = (math.log(float(np.sum(Q * np.exp(-jj * dx * dt)))) - math.log(P_next)) / dt
        disc = Q * np.exp(-(alpha[m] + jj * dx) * dt)
        n2 = min(m + 1, jmax)
        Qn = np.zeros(2 * n2 + 1)
        idx = jj + jmax
        mid = jj + shift[idx]
        for p, off in ((pu[idx], 1), (pm[idx], 0), (pd[idx], -1)):
            np.add.at(Qn, mid + off + n2, disc * p)
        Q = Qn
    return Tree(times, dx, jmax, pu, pm, pd, shift, alpha)


def rollback(tree: Tree, values: np.ndarray, m: int) -> np.ndarray:
    """Discounted expectation from step m + 1 to step m."""
    n, n1 = min(m, tree.jmax), min(m + 1, tree.jmax)
    jj = np.arange(-n, n + 1)
    idx = jj + tree.jmax
    mid = jj + tree.shift[idx] + n1
    cont = tree.pu[idx] * values[mid + 1] + tree.pm[idx] * values[mid] + tree.pd[idx] * values[mid - 1]
    return cont * np.exp(-(tree.alpha[m] + jj * tree.dx) * tree.dt)


def swap_value(model: HullWhite, sw, t: float, x: np.ndarray) -> np.ndarray:
    """Value at t (per unit notional) of the swap underlying `sw`, payer for phi = 1, given x(t) at each node."""
    c = model._coupons(sw)
    t0 = max(sw.start, t)
    pay = np.asarray(sw.pay, float)
    bonds = model.discount(t, pay[None, :], x[:, None])
    start = model.discount(t, t0, x)
    return sw.phi * (start - bonds @ c)


@dataclass(frozen=True)
class BermudanResult:
    price: float
    europeans_tree: list[float]       # each exercise date alone, priced on the same tree
    exercise_steps: list[int]
    boundary: list[float | None]      # critical x at each exercise date (exercise beyond it)
    tree: Tree

    @property
    def switch_premium(self) -> float:
        """Value of choosing the exercise date: Bermudan minus the dearest European, both on the same tree, so the
        discretisation error cancels (zero with a single date). Against the Jamshidian closed form the tree's own
        bias (-0.4 % at 48 steps a year) would show up as a negative premium."""
        return self.price - max(self.europeans_tree)


def bermudan(model: HullWhite, underlyings: list, steps_per_year: int = 48) -> BermudanResult:
    """Bermudan swaption: right to enter, at each exercise date k, the swap of `underlyings[k]` (same strike and end).
    Exercise dates are moved to the nearest tree step (at most half a step)."""
    horizon = max(sw.expiry for sw in underlyings)
    steps = max(4, int(round(horizon * steps_per_year)))
    tree = build_tree(model, horizon, steps)
    ex = [int(round(sw.expiry / tree.dt)) for sw in underlyings]
    notional = underlyings[0].notional

    def run(active: list[int]) -> tuple[float, list]:
        values = np.zeros(2 * min(steps, tree.jmax) + 1)
        bound = []
        for m in range(steps, -1, -1):
            for k in active:
                if ex[k] == m:
                    x = tree.x(m)
                    payoff = notional * swap_value(model, underlyings[k], tree.times[m], x)
                    exercise = payoff > values
                    values = np.where(exercise, payoff, values)
                    bound.append(float(x[exercise].min() if underlyings[k].phi == 1 else x[exercise].max()) if exercise.any() else None)
            if m > 0:
                values = rollback(tree, values, m - 1)
        return float(values[0]), bound[::-1]

    price, boundary = run(list(range(len(underlyings))))
    europeans = [run([k])[0] for k in range(len(underlyings))]
    return BermudanResult(price, europeans, ex, boundary, tree)


# ----------------------------------------------------------------------------- calibration

@dataclass(frozen=True)
class Calibration:
    a: float
    sigma: float
    model_prices: np.ndarray
    market_prices: np.ndarray
    rmse_bp: float                  # root mean square price error, bp of notional


def calibrate(curve: RateCurve, swaptions: list, prices, a: float | None = None, a0: float = 0.05, sigma0: float = 0.01) -> Calibration:
    """Least squares on relative swaption prices (Jamshidian). With `a` given, only sigma is fitted."""
    target = np.asarray(prices, float)

    def model_prices(p):
        aa, ss = (a, math.exp(p[0])) if a is not None else (math.exp(p[0]), math.exp(p[1]))
        hw = HullWhite(curve, aa, ss)
        return np.array([hw.swaption(sw) for sw in swaptions]), aa, ss

    def resid(p):
        return model_prices(p)[0] / target - 1

    x0 = [math.log(sigma0)] if a is not None else [math.log(a0), math.log(sigma0)]
    sol = least_squares(resid, x0, bounds=([math.log(1e-4)] * len(x0), [math.log(1.0)] * len(x0)), xtol=1e-12, ftol=1e-12)
    mp, aa, ss = model_prices(sol.x)
    notionals = np.array([sw.notional for sw in swaptions])
    return Calibration(aa, ss, mp, target, float(np.sqrt(np.mean(((mp - target) / notionals * 1e4) ** 2))))
