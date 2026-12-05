"""Callable and puttable bonds in the Hull-White tree.

References: Jamshidian (1989) for the European bond option (closed form in Hull-White); Hull, Options, Futures and Other
Derivatives (Hull-White tree); Kalotay, Williams and Fabozzi (1993) for the option-adjusted spread and the effective
duration and convexity."""

import math

import numpy as np
import pytest

from qplat.curves import FlatCurve
from qplat.curves.rate_curve import RateCurve
from qplat.instruments import CallableBond, FixedRateBond
from qplat.models.hull_white import HullWhite
from qplat.pricers.callable_bond import effective, oas, straight_price, tree_price, yield_to_date
from qplat.pricers.rates import DiscountingBondPricer


class SlopedCurve(RateCurve):
    """Upward-sloping zero curve r(T) = 3% + 0.15% T (continuous)."""

    def discount(self, t):
        t = np.asarray(t, float)
        return np.exp(-(0.03 + 0.0015 * t) * t)


HW = HullWhite(SlopedCurve(), 0.03, 0.01)
BOND = FixedRateBond(maturity=10, coupon_rate=0.05, frequency=2)
CALLS = tuple(float(t) for t in BOND.coupon_times() if 3 - 1e-9 <= t < 10 - 1e-9)


def callable_bond(price=100.0, times=CALLS):
    return CallableBond(bond=BOND, call_times=times, call_prices=(price,) * len(times))


def test_straight_bond_on_the_tree():
    """Without exercise the tree reprices the bond off the curve (coupon dates on the grid: P(0, t_m) is exact)."""
    cb = callable_bond()
    assert tree_price(HW, cb, exercise=False).price == pytest.approx(straight_price(HW.curve, BOND), rel=1e-12)
    assert straight_price(HW.curve, BOND) == pytest.approx(DiscountingBondPricer(HW.curve).dirty_price(BOND))


def test_european_call_against_jamshidian():
    """Single call date: callable = straight - call on the remaining flows struck at K, closed form by Jamshidian."""
    times, amounts = BOND.cashflows()
    for T, K in ((3.0, 100.0), (5.0, 102.0), (7.0, 98.0)):
        later = times > T + 1e-9
        closed = straight_price(HW.curve, BOND) - HW.bond_option(T, times[later], amounts[later], K, 1)
        tree = tree_price(HW, callable_bond(K, (T,)), steps_per_year=96).price
        assert tree == pytest.approx(closed, abs=4e-3), (T, K)
    # the puttable twin: straight + put
    later = times > 3 + 1e-9
    put = CallableBond(bond=BOND, put_times=(3.0,), put_prices=(100.0,))
    closed = straight_price(HW.curve, BOND) + HW.bond_option(3.0, times[later], amounts[later], 100.0, -1)
    assert tree_price(HW, put, steps_per_year=96).price == pytest.approx(closed, abs=4e-3)


def test_bounds_and_monotonicity():
    """Callable <= straight <= puttable; more dates, lower strikes or more vol make the call dearer."""
    s = straight_price(HW.curve, BOND)
    many = tree_price(HW, callable_bond()).price
    one = tree_price(HW, callable_bond(times=(3.0,))).price
    assert many < one < s
    assert tree_price(HW, callable_bond(1000.0)).price == pytest.approx(s, rel=1e-12)    # never called
    assert tree_price(HW, callable_bond(98.0)).price < many < tree_price(HW, callable_bond(102.0)).price
    prices = [tree_price(HullWhite(HW.curve, 0.03, v), callable_bond()).price for v in (0.002, 0.006, 0.01, 0.015)]
    assert all(b < a for a, b in zip(prices, prices[1:]))
    put = CallableBond(bond=BOND, put_times=CALLS, put_prices=(100.0,) * len(CALLS))
    assert tree_price(HW, put).price > s


def test_no_volatility_limit():
    """sigma -> 0: the issuer knows the future, the value is the cheapest of 'call at t_e' and 'never call'."""
    hw = HullWhite(FlatCurve(0.03), 0.05, 1e-6)
    cb = callable_bond(101.0)
    times, amounts = BOND.cashflows()
    P = FlatCurve(0.03).discount
    options = [straight_price(hw.curve, BOND)]
    for te in CALLS:
        keep = times <= te + 1e-9
        options.append(float(np.sum(amounts[keep] * P(times[keep]))) + 101.0 * float(P(te)))
    assert tree_price(hw, cb).price == pytest.approx(min(options), rel=1e-7)


def test_convergence():
    p = [tree_price(HW, callable_bond(), steps_per_year=n).price for n in (24, 48, 96, 192)]
    assert abs(p[-1] - p[-2]) < 5e-3 and abs(p[-1] - p[1]) < 1e-2


def test_option_adjusted_spread():
    """Round trip; for a straight bond with almost no vol, the OAS is the z-spread (continuous)."""
    cb = callable_bond()
    target = tree_price(HW, cb, spread=0.0075).price
    assert oas(HW, cb, target) == pytest.approx(0.0075, abs=1e-8)
    never = callable_bond(1000.0)
    z_price = straight_price(HW.curve, BOND, 0.012)
    assert oas(HW, never, z_price) == pytest.approx(0.012, abs=1e-8)


def test_effective_duration_and_convexity():
    """Straight bond: effective duration = -dP/dy / P from the curve; callable: shorter and negatively convex when the
    call is in the money (Kalotay, Williams and Fabozzi)."""
    cb = callable_bond()
    times, amounts = BOND.cashflows()
    pv = amounts * HW.curve.discount(times)
    duration, convexity = float(np.sum(times * pv) / np.sum(pv)), float(np.sum(times**2 * pv) / np.sum(pv))
    st = effective(HW, cb, dy=0.001, exercise=False)
    assert st.duration == pytest.approx(duration, rel=5e-5)   # central difference, dy = 10 bp: error O(dy^2)
    assert st.convexity == pytest.approx(convexity, rel=1e-3)
    st = effective(HW, cb, exercise=False)                    # default shift, 25 bp
    assert st.duration == pytest.approx(duration, rel=2e-4)
    assert st.convexity == pytest.approx(convexity, rel=1e-3)
    cl = effective(HW, cb)
    assert cl.duration < st.duration and cl.convexity < 0


def test_exercise_boundary_and_yields():
    """The issuer calls when rates are low: the boundary is a short rate below the coupon; yield to worst <= YTM."""
    r = tree_price(HW, callable_bond())
    edges = [b.critical_rate for b in r.boundary if b.critical_rate is not None]
    assert len(r.boundary) == len(CALLS) and edges and all(e < 0.06 for e in edges)
    price = r.price
    ytm = yield_to_date(BOND, price, 10.0, 100.0)
    assert ytm == pytest.approx(DiscountingBondPricer(HW.curve).yield_to_maturity(BOND, price), abs=1e-10)
    ytc = [yield_to_date(BOND, price, t, 100.0) for t in CALLS]
    assert min(ytc + [ytm]) <= ytm


def test_exercise_dates_must_be_coupon_dates():
    with pytest.raises(ValueError):
        CallableBond(bond=BOND, call_times=(3.2,), call_prices=(100.0,))
    with pytest.raises(ValueError):
        CallableBond(bond=BOND, call_times=(3.0,), call_prices=())


def test_jamshidian_bond_option_parity():
    """Call - put = forward value of the flows minus K P(0,T); a zero-coupon flow gives the zcb option."""
    times, amounts = BOND.cashflows()
    T, K = 4.0, 101.0
    later = times > T + 1e-9
    c = HW.bond_option(T, times[later], amounts[later], K, 1)
    p = HW.bond_option(T, times[later], amounts[later], K, -1)
    fwd = float(np.sum(amounts[later] * HW.curve.discount(times[later])))
    assert c - p == pytest.approx(fwd - K * float(HW.curve.discount(T)), rel=1e-10)
    assert HW.bond_option(2.0, [5.0], [1.0], 0.9, 1) == pytest.approx(HW.zcb_option(2.0, 5.0, 0.9, 1), rel=1e-12)
    assert math.isfinite(c) and c > 0 and p > 0


def test_callable_convexite_effective_stable():
    """Callable 10 ans 3,5 % annuel, rappelable au pair chaque année dès 3 ans, Hull-White a = 3 %, sigma = 1 %, courbe plate
    3 %. La convexité affichée (réglages par défaut de `effective`) doit être celle d'un choc plus large sur le même arbre,
    à 5 % près : le choc de 50 bp donne -88,4 à 48 pas et -89,1 à 192 pas. Revue du 2026-12-04, bug 3 : avec le
    choc de 10 bp d'origine, la page affichait -38,7, du bruit de l'arbre."""
    bond = FixedRateBond(maturity=10.0, coupon_rate=0.035, face=100.0, frequency=1)
    cb = CallableBond(bond=bond, call_times=tuple(float(t) for t in range(3, 10)), call_prices=(100.0,) * 7)
    hw = HullWhite(FlatCurve(0.03), 0.03, 0.01)
    shown = effective(hw, cb).convexity
    reference = effective(hw, cb, dy=0.005).convexity
    assert reference == pytest.approx(-88.4, abs=1.0)
    assert shown == pytest.approx(reference, rel=0.05), f"affichée {shown:.1f}, référence {reference:.1f}"

