"""Discounting pricers for bonds and futures off a ``RateCurve``."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from qplat.curves.rate_curve import CurveLike, RateCurve, as_curve
from qplat.instruments.fixed_income import BondFuture, EquityFuture, FixedRateBond


@dataclass(frozen=True)
class BondAnalytics:
    dirty_price: float
    clean_price: float
    accrued: float
    ytm: float                 # compounded at the bond frequency
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float                # price change for -1bp parallel curve shift


class DiscountingBondPricer:
    def __init__(self, curve: CurveLike):
        self.curve = as_curve(curve)          # a float is a flat continuously compounded rate

    def dirty_price(self, bond: FixedRateBond, curve: RateCurve | None = None) -> float:
        times, amounts = bond.cashflows()
        return float(np.sum(amounts * (curve or self.curve).discount(times)))

    def clean_price(self, bond: FixedRateBond) -> float:
        return self.dirty_price(bond) - bond.accrued_interest()

    @staticmethod
    def price_from_yield(bond: FixedRateBond, ytm: float) -> float:
        times, amounts = bond.cashflows()
        return float(np.sum(amounts * (1 + ytm / bond.frequency) ** (-bond.frequency * times)))

    def yield_to_maturity(self, bond: FixedRateBond, dirty_price: float | None = None) -> float:
        target = self.dirty_price(bond) if dirty_price is None else dirty_price
        return brentq(lambda y: self.price_from_yield(bond, y) - target, -0.5, 2.0, xtol=1e-12)

    def analytics(self, bond: FixedRateBond) -> BondAnalytics:
        dirty = self.dirty_price(bond)
        y = self.yield_to_maturity(bond, dirty)
        times, amounts = bond.cashflows()
        f = bond.frequency
        disc = (1 + y / f) ** (-f * times)
        pv = amounts * disc
        mac = float(np.sum(times * pv) / dirty)
        mod = mac / (1 + y / f)
        conv = float(np.sum(pv * times * (times + 1 / f)) / (dirty * (1 + y / f) ** 2))
        bp = 1e-4
        dv01 = (self.dirty_price(bond, self.curve.shifted(-bp)) - self.dirty_price(bond, self.curve.shifted(bp))) / 2
        acc = bond.accrued_interest()
        return BondAnalytics(dirty, dirty - acc, acc, y, mac, mod, conv, dv01)


class FuturesPricer:
    """Forward-based futures pricing (deterministic rates => futures = forwards)."""

    def __init__(self, curve: CurveLike):
        self.curve = as_curve(curve)          # a float is a flat continuously compounded rate

    def price(self, fut: EquityFuture | BondFuture) -> float:
        if isinstance(fut, EquityFuture):
            return fut.spot * np.exp(-fut.dividend_yield * fut.maturity) / self.curve.discount(fut.maturity)
        if isinstance(fut, BondFuture):
            bond, td = fut.bond, fut.delivery
            times, amounts = bond.cashflows()
            dirty_now = float(np.sum(amounts * self.curve.discount(times)))
            before = times <= td + 1e-12          # same tolerance as accrued_interest: a coupon paid on the delivery day
            pv_coupons = float(np.sum(amounts[before] * self.curve.discount(times[before])))
            fwd_dirty = (dirty_now - pv_coupons) / self.curve.discount(td)
            fwd_clean = fwd_dirty - bond.accrued_interest(td)
            return fwd_clean / fut.conversion_factor
        raise TypeError(f"unsupported future: {type(fut).__name__}")


@dataclass(frozen=True)
class YieldShiftProfile:
    """A bond repriced after parallel moves of its own yield, next to the duration and convexity approximations."""

    ytm: float
    price: float
    modified_duration: float
    convexity: float
    shifts: np.ndarray          # yield moves, in decimal (0.01 = +100 bp)
    full: np.ndarray            # exact price at y + shift
    duration_approx: np.ndarray  # P (1 - D_mod dy)
    convexity_approx: np.ndarray  # P (1 - D_mod dy + C dy^2 / 2)


def yield_shift_profile(bond: FixedRateBond, ytm: float, shifts) -> YieldShiftProfile:
    """Price-yield relation of a bullet bond and its second-order Taylor expansion around ``ytm`` (compounded at the
    bond frequency): dP / P = -D_mod dy + C dy^2 / 2. Same duration and convexity as ``DiscountingBondPricer.analytics``.

    Reference: Hull, Options, Futures and Other Derivatives, ch. 4 (duration and convexity); Fabozzi, Bond Markets,
    Analysis and Strategies, ch. 4."""
    dy = np.asarray(shifts, dtype=float)
    times, amounts = bond.cashflows()
    f = bond.frequency
    pv = amounts * (1 + ytm / f) ** (-f * times)
    price = float(pv.sum())
    mod = float(np.sum(times * pv) / price) / (1 + ytm / f)
    conv = float(np.sum(pv * times * (times + 1 / f)) / (price * (1 + ytm / f) ** 2))
    full = np.array([DiscountingBondPricer.price_from_yield(bond, ytm + s) for s in dy])
    return YieldShiftProfile(ytm, price, mod, conv, dy, full, price * (1 - mod * dy), price * (1 - mod * dy + 0.5 * conv * dy**2))
