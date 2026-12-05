"""Cox-Ross-Rubinstein binomial tree for European and American vanillas.

The risk-neutral probability uses the curve's forward rate on each step, so a
term structure of rates is honoured without changing the tree geometry.

Delta and gamma are read on the three nodes of step 2 (Hull, Options, Futures and Other Derivatives, ch. 21,
"Delta and other Greek letters" on a tree), not by bumping the spot: a spot bump smaller than the node spacing
2 sigma sqrt(T/N) moves the terminal nodes relative to the strike and the second difference picks up that
discretisation noise (gamma twice too large at 50 % vol, or zero when no node falls within the bump).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from qplat.instruments.options import ExerciseStyle, VanillaOption
from qplat.pricers.base import FiniteDifferencePricer, Greeks


@dataclass(frozen=True)
class TreeParameters:
    dt: float
    u: float
    d: float
    p: np.ndarray           # risk-neutral up probability per step
    step_disc: np.ndarray   # P(t_i, t_{i+1}) per step


@dataclass(frozen=True)
class Lattice:
    """Full tree, level i has i+1 nodes ordered from highest to lowest spot."""

    params: TreeParameters
    spots: list[np.ndarray]
    values: list[np.ndarray]
    continuation: list[np.ndarray]  # discounted expected value (= value when not exercised)
    exercised: list[np.ndarray]     # True where early exercise is optimal (American only)


class BinomialTreePricer(FiniteDifferencePricer):
    name = "Binomial (CRR)"

    def __init__(self, steps: int = 500, **bumps):
        super().__init__(**bumps)
        if steps < 1:
            raise ValueError("steps must be >= 1")
        self.steps = steps

    @staticmethod
    def parameters(opt: VanillaOption, steps: int) -> TreeParameters:
        dt = opt.expiry / steps
        u = float(np.exp(opt.vol * np.sqrt(dt)))
        d = 1.0 / u
        dfs = opt.curve.discount(dt * np.arange(steps + 1))
        step_disc = dfs[1:] / dfs[:-1]                          # P(t_i, t_{i+1})
        growth = np.exp(-opt.dividend_yield * dt) / step_disc   # E[S_{i+1}/S_i]
        p = (growth - d) / (u - d)
        if np.any((p <= 0) | (p >= 1)):
            raise ValueError("arbitrage in tree: increase steps or check inputs")
        return TreeParameters(dt=dt, u=u, d=d, p=p, step_disc=step_disc)

    def price(self, opt: VanillaOption) -> float:
        return self._induction(opt, self.steps)[0]

    def _step2(self, opt: VanillaOption) -> tuple[float, np.ndarray, np.ndarray]:
        """Price and the (spot, value) of the three nodes of step 2: S u^2, S, S d^2."""
        price, _, level2 = self._induction(opt, self.steps, level=2)
        u = self.parameters(opt, self.steps).u
        return price, opt.spot * np.array([u * u, 1.0, 1.0 / (u * u)]), level2

    @staticmethod
    def _node_greeks(s: np.ndarray, v: np.ndarray) -> tuple[float, float]:
        delta = (v[0] - v[2]) / (s[0] - s[2])
        gamma = ((v[0] - v[1]) / (s[0] - s[1]) - (v[1] - v[2]) / (s[1] - s[2])) / (0.5 * (s[0] - s[2]))
        return float(delta), float(gamma)

    def delta(self, opt):
        if self.steps < 2:
            return super().delta(opt)
        return self._node_greeks(*self._step2(opt)[1:])[0]

    def gamma(self, opt):
        if self.steps < 2:
            return super().gamma(opt)
        return self._node_greeks(*self._step2(opt)[1:])[1]

    def greeks(self, opt):
        if self.steps < 2:
            return super().greeks(opt)
        price, s, v = self._step2(opt)
        delta, gamma = self._node_greeks(s, v)
        return Greeks(price=price, delta=delta, gamma=gamma, vega=self.vega(opt), theta=self.theta(opt), rho=self.rho(opt))

    def greek_breakdown(self, opt) -> list[dict]:
        rows = super().greek_breakdown(opt)
        if self.steps < 2:
            return rows
        _, s, v = self._step2(opt)
        delta, gamma = self._node_greeks(s, v)
        prices = {"V(S·u²)": float(v[0]), "V(S)": float(v[1]), "V(S·d²)": float(v[2])}
        node = {"delta": {"greek": "delta", "formula": "[V(S·u²) − V(S·d²)] / (S·u² − S·d²)", "value": delta},
                "gamma": {"greek": "gamma", "formula": "[Δ⁺ − Δ⁻] / ½(S·u² − S·d²)",
                          "value": gamma}}
        out = []
        for r in rows:
            if r["greek"] in node:
                r = {**node[r["greek"]], "bump": float(s[0] - s[1]), "bump_label": "écart entre nœuds (pas 2)",
                     "prices": prices}
            out.append(r)
        return out

    def lattice(self, opt: VanillaOption, steps: int | None = None) -> Lattice:
        """Same backward induction as `price`, keeping every node (for inspection)."""
        return self._induction(opt, steps or self.steps, keep=True)[1]

    def _induction(self, opt: VanillaOption, n: int, keep: bool = False, level: int | None = None):
        prm = self.parameters(opt, n)
        u, p, step_disc = prm.u, prm.p, prm.step_disc
        american = opt.exercise is ExerciseStyle.AMERICAN
        j = np.arange(n + 1)

        def node_spots(level: int) -> np.ndarray:
            # S u^(i - 2j) in logs, clipped to e^{+-700}: at 500 % vol over 30 years u^N overflows (inf price, NaN
            # Greeks). The clipped nodes lie more than 12 standard deviations out, even under the share measure that
            # weights a call's payoff, so their value does not reach the root
            x = np.log(opt.spot) + (level - 2 * j[: level + 1]) * np.log(u)
            return np.exp(np.clip(x, -700.0, 700.0))

        spots_n = node_spots(n)
        values = opt.payoff(spots_n)
        if keep:
            spots, vals, conts, exs = [spots_n], [values], [values], [np.zeros(n + 1, dtype=bool)]
        for i in range(n - 1, -1, -1):
            cont = step_disc[i] * (p[i] * values[:-1] + (1 - p[i]) * values[1:])
            values = cont
            if american or keep:
                s_i = node_spots(i)
            if american:
                exercise = opt.payoff(s_i)
                values = np.maximum(cont, exercise)
            if keep:
                spots.append(s_i)
                vals.append(values)
                conts.append(cont)
                exs.append((exercise > cont) & (exercise > 0) if american else np.zeros(i + 1, dtype=bool))
            if i == level:
                captured = values.copy()
        lattice = Lattice(prm, spots[::-1], vals[::-1], conts[::-1], exs[::-1]) if keep else None
        if level is not None:
            return float(values[0]), lattice, captured
        return float(values[0]), lattice
