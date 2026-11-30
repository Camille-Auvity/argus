"""CDS unwind (RPV01 mark-to-market, attribution) and CDS-bond basis."""

import numpy as np
import pytest

from qplat.credit import CDS, bootstrap_hazard, cds_legs
from qplat.credit.basis import (
    asset_swap_spread, cds_bond_basis, expected_package, package_npv, par_equivalent_cds, risky_bond_price, z_spread,
)
from qplat.credit.cds import ACCRUAL, HazardCurve
from qplat.credit.unwind import accrued_premium, offset_outcomes, unwind, unwind_position
from qplat.curves import FlatCurve
from qplat.instruments.fixed_income import FixedRateBond

CURVE = FlatCurve(0.03)
TENORS = [1, 2, 3, 5, 7, 10]
ENTRY = np.array([40, 55, 70, 95, 110, 120]) * 1e-4
NOW = np.array([60, 80, 100, 130, 145, 155]) * 1e-4
BOND = FixedRateBond(maturity=5.0, coupon_rate=0.05, frequency=2)


def test_textbook_close_out():
    # textbook example: 5y protection bought on Carrefour at 400 bp, spread 300 bp one year later: the buyer loses
    flat = lambda s: [s] * 6  # noqa: E731
    r, _ = unwind(5, 1, TENORS, flat(0.04), flat(0.03), CURVE)
    assert r.coupon == pytest.approx(0.04) and r.entry_value == pytest.approx(0, abs=1e-12)
    assert r.clean == pytest.approx((0.03 - 0.04) * r.rpv01, abs=1e-12) and r.clean < 0
    # independent RPV01: hand-made sum with the flat hazard implied by the first segment
    _, h = unwind(5, 1, TENORS, flat(0.04), flat(0.03), CURVE)
    t = np.arange(1, 17) / 4
    q = h.survival(np.concatenate([[0], t]))
    df = np.exp(-0.03 * t)
    by_hand = np.sum(0.25 * ACCRUAL * df * (q[1:] + 0.5 * (q[:-1] - q[1:])))
    assert r.rpv01 == pytest.approx(by_hand, rel=1e-3)
    s, _ = unwind(5, 1, TENORS, flat(0.04), flat(0.03), CURVE, buyer=False)
    assert s.clean == pytest.approx(-r.clean) and s.total == pytest.approx(-r.total)


@pytest.mark.parametrize("coupon", [None, 0.01, 0.05])
def test_attribution_adds_up(coupon):
    r, _ = unwind(5, 1.1, TENORS, ENTRY, NOW, CURVE, coupon=coupon)
    assert r.total == pytest.approx(r.carry + r.rolldown + r.spread_pnl, abs=1e-14)
    assert r.spread_pnl == pytest.approx(r.spread_linear + r.spread_convexity, abs=1e-14)
    assert r.clean == pytest.approx((r.par_now - r.coupon) * r.rpv01, abs=1e-12)
    assert r.carry == pytest.approx(-r.coupon * ACCRUAL * 1.1)
    assert r.spread_pnl > 0 and r.dirty == pytest.approx(r.clean + r.accrued)
    still, _ = unwind(5, 0, TENORS, ENTRY, ENTRY, CURVE, coupon=coupon)
    assert still.total == pytest.approx(0, abs=1e-14)


def test_accrued_premium():
    assert accrued_premium(CDS(maturity=4.0, coupon=0.01)) == pytest.approx(0, abs=1e-12)
    assert accrued_premium(CDS(maturity=3.9, coupon=0.01)) == pytest.approx(0.01 * ACCRUAL * 0.1)


def test_offset_expectation_is_the_unwind_value():
    r, h = unwind(5, 1, TENORS, ENTRY, NOW, CURVE)
    cds = CDS(maturity=r.remaining, coupon=r.coupon)
    edges = np.linspace(0, 4, 2001)
    q = h.survival(edges)
    pv = offset_outcomes(cds, r.par_now, CURVE, np.append(0.5 * (edges[:-1] + edges[1:]), 4.0))
    assert np.sum(pv[:-1] * (q[:-1] - q[1:])) + pv[-1] * q[-1] == pytest.approx(r.clean, rel=1e-4)
    assert pv[0] < pv[-1]


def test_stored_position_unwind():
    u = unwind_position(CDS(maturity=4, coupon=0.01, notional=1e7), TENORS, NOW, CURVE, False, -0.002, 1.0)
    legs = cds_legs(CDS(maturity=4), bootstrap_hazard(TENORS, NOW, CURVE), CURVE)
    assert u["clean"] == pytest.approx(-legs.upfront(0.01))
    assert u["total"] == pytest.approx(u["clean"] - 0.002 + 0.01 * ACCRUAL)   # seller: earns the premium
    assert unwind_position(CDS(maturity=4), TENORS, NOW, CURVE, True, None, 1.0)["total"] is None


def test_bond_spreads_round_trip():
    t, cf = BOND.cashflows()
    assert z_spread(BOND, float(np.sum(cf * np.exp(-0.05 * t))), CURVE) == pytest.approx(0.02, abs=1e-12)
    riskless = float(np.sum(cf * np.exp(-0.03 * t)))
    assert asset_swap_spread(BOND, riskless, CURVE) == pytest.approx(0, abs=1e-14)
    ann = np.sum(0.25 * ACCRUAL * np.exp(-0.03 * np.arange(1, 21) / 4))
    assert asset_swap_spread(BOND, riskless - 4, CURVE) == pytest.approx(0.04 / ann)


def test_risky_bond_price_limits():
    lam = HazardCurve.flat(0.02)
    t, cf = BOND.cashflows()
    # zero recovery: the hazard rate adds to the discount rate
    assert risky_bond_price(BOND, lam, CURVE, 0.0) == pytest.approx(np.sum(cf * np.exp(-0.05 * t)), rel=1e-12)
    d = 0.02 / 0.05 * (1 - np.exp(-0.25))
    assert risky_bond_price(BOND, lam, CURVE, 0.4) == pytest.approx(np.sum(cf * np.exp(-0.05 * t)) + 40 * d, rel=1e-12)


def test_basis_is_zero_when_the_bond_trades_at_the_cds_price():
    h = bootstrap_hazard(TENORS, ENTRY, CURVE)
    fair = risky_bond_price(BOND, h, CURVE, 0.4)
    b = cds_bond_basis(BOND, fair, h, CURVE, 0.4)
    assert b.pecs == pytest.approx(b.cds_spread, abs=1e-10)
    cheap = cds_bond_basis(BOND, fair - 2, h, CURVE, 0.4)
    assert cheap.pecs > cheap.cds_spread and cheap.z_spread > b.z_spread        # cheap bond: negative basis
    # z-spread and par CDS differ even at the fair price (away from par, day counts, recovery of face)
    assert abs(b.z_spread - b.cds_spread) < 10e-4


def test_pecs_has_no_solution_outside_the_price_bounds():
    h = bootstrap_hazard(TENORS, ENTRY, CURVE)
    for price in (130.0, 20.0):
        assert cds_bond_basis(BOND, price, h, CURVE, 0.4).pecs is None
        with pytest.raises(ValueError):
            par_equivalent_cds(BOND, price, h, CURVE, 0.4)


@pytest.mark.parametrize("hedge", [100.0, 90.0])
def test_expected_package_is_the_mispricing(hedge):
    h = bootstrap_hazard(TENORS, ENTRY, CURVE)
    fair = risky_bond_price(BOND, h, CURVE, 0.4)
    s = cds_legs(CDS(maturity=5), h, CURVE).par_spread
    # a par CDS is worth zero: on average the package earns exactly the bond's cheapness, whatever the hedge
    assert expected_package(BOND, fair - 2, s, h, CURVE, 0.4, hedge) == pytest.approx(2.0, abs=2e-3)
    assert expected_package(BOND, fair - 2, s, h, CURVE, 0.4, hedge, funding=0.01) < 0.5


def test_package_default_now_and_survival():
    npv = package_npv(BOND, 95.0, 0.01, CURVE, 0.4, 100.0, [1e-9, 6.0])
    assert npv[0] == pytest.approx(5.0, abs=1e-5)                     # face hedge: par back, whatever the recovery
    neutral = (95.0 - 40.0) / 0.6
    assert package_npv(BOND, 95.0, 0.01, CURVE, 0.4, neutral, [1e-9])[0] == pytest.approx(0, abs=1e-5)
    t, cf = BOND.cashflows()
    ann = np.sum(0.25 * ACCRUAL * np.exp(-0.03 * np.arange(1, 21) / 4))
    assert npv[1] == pytest.approx(np.sum(cf * np.exp(-0.03 * t)) - 95 - 1.0 * ann)
