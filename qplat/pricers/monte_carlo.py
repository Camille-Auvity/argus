"""Monte Carlo pricer for vanillas: exact terminal sampling for European
exercise, Longstaff-Schwartz regression for American exercise."""

from __future__ import annotations

import numpy as np

from qplat.instruments.options import ExerciseStyle, VanillaOption
from qplat.pricers.base import FiniteDifferencePricer, Greeks
from qplat.pricers.black_scholes import bs_price
from qplat.pricers.paths import antithetic_pairs, auto_theta, gbm_paths, importance_shift, standard_normals


class MonteCarloPricer(FiniteDifferencePricer):
    """Monte Carlo for vanillas. American exercise: Longstaff and Schwartz (2001), least-squares regression of the
    continuation value on a polynomial of S/K.

    Two choices on top of the paper, both for stable numbers:
    - the regressed continuation value is floored at the European price of the remaining option (an American option
      is worth at least that much alive): an exercise the regression noise would trigger below that floor is never
      optimal. A call without dividend is then never exercised early (Merton, 1973).
    - Greeks of an American option are computed with the exercise policy (regression coefficients at every date)
      frozen at its estimate for the unbumped option. Re-estimating it at every bump makes the difference of two
      prices the difference of two policies, i.e. noise (Glasserman, Monte Carlo Methods in Financial Engineering,
      section 8.6, for the frozen-policy estimator). By the envelope theorem, the policy does not move the price to
      first order.
    """

    name = "Monte Carlo"

    def __init__(self, n_paths: int = 100_000, seed: int = 42, antithetic: bool = True,
                 lsm_steps: int = 50, lsm_degree: int = 3, importance: float | str | None = None, **bumps):
        """`importance`: Girsanov drift shift theta for European payoffs (a number, or "auto": the median of S_T
        is moved to the strike); None = plain Monte Carlo."""
        super().__init__(**bumps)
        self.importance = importance
        if importance is not None:
            self.name = "Monte Carlo (échantillonnage préférentiel)"
        self.n_paths = n_paths
        self.seed = seed
        self.antithetic = antithetic
        self.lsm_steps = lsm_steps
        self.lsm_degree = lsm_degree
        self._policy: dict | None = None      # frozen exercise policy while computing American Greeks

    def price(self, opt: VanillaOption) -> float:
        return self.price_with_error(opt)[0]

    def price_with_error(self, opt: VanillaOption) -> tuple[float, float]:
        """(price, standard error). Same seed on every call => common random numbers."""
        if opt.exercise is ExerciseStyle.AMERICAN:
            pv = self._lsm_pathwise(opt)
        else:
            pv = self._european_pathwise(opt)
        return float(pv.mean()), self._std_error(pv)

    def _std_error(self, pv: np.ndarray) -> float:
        x = antithetic_pairs(pv) if self.antithetic else pv
        return float(x.std(ddof=1) / np.sqrt(len(x)))

    def terminal_spots(self, opt: VanillaOption) -> np.ndarray:
        """Simulated S_T used by the European estimator (exact one-step GBM sampling)."""
        z = standard_normals(self.n_paths, 1, self.seed, self.antithetic)
        return gbm_paths(opt.spot, opt.vol, opt.dividend_yield, opt.curve, np.array([opt.expiry]), z)[:, 0]

    def drift_shift(self, opt: VanillaOption) -> float:
        """Girsanov drift shift used for importance sampling (0 = plain Monte Carlo)."""
        if self.importance is None:
            return 0.0
        if self.importance == "auto":
            return auto_theta(opt.spot, opt.strike, opt.vol, opt.dividend_yield, opt.curve, opt.expiry)
        return float(self.importance)

    def via_parity(self, opt: VanillaOption) -> bool:
        """Price a European call as the put of the same strike plus the forward, S e^{-qT} - K P(0,T) (put-call
        parity, exact: a control variate on S_T with coefficient 1 and known mean).

        - sigma sqrt(T) > 1: Var(S_T) = F^2 (e^{sigma^2 T} - 1) explodes and the sample mean of S_T stays far below F
          (at 500 % and 30 years every path ends near 0: a call worth the spot priced 0 +/- 0, a delta above 1).
          The put payoff is bounded by K.
        - importance sampling of a call in the money (K < F): the "auto" shift aims the median at the strike, where
          nothing is rare, and the Girsanov weights explode; the put is then out of the money, the case it is made for.
        The rule does not depend on the spot for plain Monte Carlo, so the spot bumps of the Greeks never switch
        estimator."""
        if opt.option_type.phi < 0 or type(opt).payoff is not VanillaOption.payoff:
            return False
        if opt.vol * np.sqrt(opt.expiry) > 1.0:
            return True
        if self.importance is None:
            return False
        fwd = opt.spot * np.exp(-opt.dividend_yield * opt.expiry) / float(opt.curve.discount(opt.expiry))
        return opt.strike < fwd

    def _european_pathwise(self, opt: VanillaOption) -> np.ndarray:
        df = float(opt.curve.discount(opt.expiry))
        parity = self.via_parity(opt)
        if parity:      # call = put + S e^{-qT} - K P(0,T)
            payoff = lambda s: np.maximum(opt.strike - s, 0.0)  # noqa: E731
            forward_leg = opt.spot * np.exp(-opt.dividend_yield * opt.expiry) - opt.strike * df
        else:
            payoff, forward_leg = opt.payoff, 0.0
        if self.importance is None:
            return df * payoff(self.terminal_spots(opt)) + forward_leg
        times = np.array([opt.expiry])
        theta = self.drift_shift(opt)
        z, weight = importance_shift(standard_normals(self.n_paths, 1, self.seed, self.antithetic), times, theta)
        s_T = gbm_paths(opt.spot, opt.vol, opt.dividend_yield, opt.curve, times, z)[:, 0]
        return df * payoff(s_T) * weight + forward_leg

    def lsm_diagnostics(self, opt: VanillaOption, snapshot_step: int | None = None) -> dict:
        """Run Longstaff-Schwartz and return the exercise boundary and one regression snapshot."""
        record: dict = {"snapshot_step": snapshot_step if snapshot_step is not None else self.lsm_steps // 2,
                        "boundary": {}}
        pv = self._lsm_pathwise(opt, record)
        record["price"] = float(pv.mean())
        record["std_error"] = self._std_error(pv)
        return record

    def _lsm_pathwise(self, opt: VanillaOption, record: dict | None = None, policy_out: dict | None = None) -> np.ndarray:
        """Discounted cash flow of each path under the Longstaff-Schwartz policy. The policy is regressed on these
        paths, unless `self._policy` holds a frozen one; `policy_out` receives the policy used."""
        n = self.lsm_steps
        times = opt.expiry * np.arange(1, n + 1) / n
        z = standard_normals(self.n_paths, n, self.seed, self.antithetic)
        paths = gbm_paths(opt.spot, opt.vol, opt.dividend_yield, opt.curve, times, z)
        dfs = opt.curve.discount(np.concatenate([[0.0], times]))
        frozen = self._policy
        coefs_used: dict[int, np.ndarray] = {}

        cash = opt.payoff(paths[:, -1])  # value at t_n of the optimal policy
        for i in range(n - 2, -1, -1):   # exercise decisions at t_{n-1} .. t_1
            cash *= dfs[i + 2] / dfs[i + 1]  # bring back to t_{i+1}
            s = paths[:, i]
            exercise = opt.payoff(s)
            itm = exercise > 0
            if frozen is not None:
                coefs = frozen["coefs"].get(i)
            elif itm.sum() > self.lsm_degree + 1:
                coefs = np.polynomial.polynomial.polyfit(s[itm] / opt.strike, cash[itm], self.lsm_degree)
            else:
                coefs = None
            if coefs is None or not itm.any():
                continue
            coefs_used[i] = coefs
            x = s[itm] / opt.strike
            # an American option alive is worth at least the European option on the remaining period
            tau = opt.expiry - times[i]
            r_fwd = float(np.log(dfs[i + 1] / dfs[n]) / tau)
            floor = bs_price(s[itm], opt.strike, tau, r_fwd, opt.dividend_yield, opt.vol, opt.option_type.phi)
            continuation = np.maximum(np.polynomial.polynomial.polyval(x, coefs), floor)
            ex_now = exercise[itm] > continuation
            idx = np.flatnonzero(itm)[ex_now]
            if record is not None:
                self._record_step(record, i, times[i], s[itm], cash[itm], coefs, exercise[itm], ex_now, opt)
            cash[idx] = exercise[idx]
        pv = cash * dfs[1]
        immediate = float(opt.payoff(opt.spot))
        # exercising at t=0 is a deterministic decision on the whole book
        now = frozen["immediate"] if frozen is not None else immediate > pv.mean()
        if policy_out is not None:
            policy_out.update(coefs=coefs_used, immediate=now)
        return np.full_like(pv, immediate) if now else pv

    # ------------------------------------------------------------------ Greeks of an American option: frozen policy

    def _frozen(self, opt: VanillaOption, fn):
        """Run fn() with the exercise policy estimated on the unbumped option (European: plain fn())."""
        if opt.exercise is not ExerciseStyle.AMERICAN or self._policy is not None:
            return fn()
        policy: dict = {}
        self._lsm_pathwise(opt, policy_out=policy)
        self._policy = policy
        try:
            return fn()
        finally:
            self._policy = None

    def _spot_prices(self, opt):
        """American option: the spot step is at least 0.2 sigma sqrt(T) of the spot. Under a frozen policy the paths
        that cross the exercise boundary between two bumps still add noise of order 1/h^2 to the gamma; a step
        scaled to the spread of S_T keeps it small, at the cost of a bias of order h^2 (a few % at 0.2 sigma sqrt(T))."""
        if opt.exercise is not ExerciseStyle.AMERICAN:
            return super()._spot_prices(opt)
        h = opt.spot * max(self.spot_bump, 0.2 * opt.vol * np.sqrt(opt.expiry))
        up = self.price(opt.with_spot(opt.spot + h))
        mid = self.price(opt)
        down = self.price(opt.with_spot(opt.spot - h))
        return up, mid, down, h

    def delta(self, opt):
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).delta(opt))

    def gamma(self, opt):
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).gamma(opt))

    def vega(self, opt):
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).vega(opt))

    def theta(self, opt):
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).theta(opt))

    def rho(self, opt):
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).rho(opt))

    def greeks(self, opt) -> Greeks:
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).greeks(opt))

    def greek_breakdown(self, opt) -> list[dict]:
        return self._frozen(opt, lambda: super(MonteCarloPricer, self).greek_breakdown(opt))

    @staticmethod
    def _record_step(record, i, t, s_itm, cash_itm, coefs, exercise_itm, ex_now, opt) -> None:
        # boundary: the spot level separating exercise from continuation at this date
        if ex_now.any():
            exercised = s_itm[ex_now]
            record["boundary"][float(t)] = float(exercised.max() if opt.option_type.phi < 0 else exercised.min())
        if i == record["snapshot_step"]:
            record["snapshot"] = {"t": float(t), "s": s_itm, "discounted_cashflow": cash_itm, "coefs": coefs,
                                  "exercise_value": exercise_itm, "exercised": ex_now}
