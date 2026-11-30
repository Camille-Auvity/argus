"""CDS-bond basis: z-spread, par asset-swap spread, par-equivalent CDS spread, and the basis package.

Convention: basis = CDS par spread (at the bond's maturity) - bond spread. Bond and CDS share the same discount
curve, recovery (a fraction of face, accrued interest not recovered) and, for the model price, the same hazard curve.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from qplat.credit.cds import CDS, GRID_STEP, HazardCurve, cds_legs
from qplat.credit.unwind import _annuity_until
from qplat.curves.rate_curve import RateCurve
from qplat.instruments.fixed_income import FixedRateBond


def z_spread(bond: FixedRateBond, dirty: float, curve: RateCurve) -> float:
    """Continuously compounded parallel spread over the zero curve that reprices the bond."""
    t, cf = bond.cashflows()
    pv = cf * np.asarray(curve.discount(t), float)
    return brentq(lambda z: float(np.sum(pv * np.exp(-z * t))) - dirty, -0.5, 5.0, xtol=1e-14)


def swap_annuity(maturity: float, curve: RateCurve) -> float:
    """Risk-free annuity of the floating leg spread: quarterly, ACT/360, same schedule as the CDS premium."""
    return _annuity_until(CDS(maturity=maturity), curve, maturity)


def asset_swap_spread(bond: FixedRateBond, dirty: float, curve: RateCurve) -> float:
    """Par asset swap: pay 100 for bond + swap, receive floating + spread: (risk-free PV - dirty) / (face x annuity)."""
    t, cf = bond.cashflows()
    riskless = float(np.sum(cf * np.asarray(curve.discount(t), float)))
    return (riskless - dirty) / (bond.face * swap_annuity(bond.maturity, curve))


def risky_bond_price(bond: FixedRateBond, hazard: HazardCurve, curve: RateCurve, recovery: float) -> float:
    """Dirty price implied by the CDS curve: surviving cash flows + recovery of face at default."""
    t, cf = bond.cashflows()
    alive = float(np.sum(cf * np.asarray(curve.discount(t), float) * hazard.survival(t)))
    default_pv = cds_legs(CDS(maturity=bond.maturity, recovery=0.0), hazard, curve).protection   # PV of 1 at default
    return alive + recovery * bond.face * default_pv


def par_equivalent_cds(bond: FixedRateBond, dirty: float, hazard: HazardCurve, curve: RateCurve, recovery: float) -> float:
    """Par CDS spread (bond maturity) of the hazard curve scaled by the factor that reprices the bond (PECS)."""
    def scaled(k):
        return HazardCurve(hazard.pillars, tuple(k * h for h in hazard.hazards))

    def gap(k):
        return risky_bond_price(bond, scaled(k), curve, recovery) - dirty

    lo, hi = 1e-9, 1.0
    if gap(lo) <= 0:
        raise ValueError("bond dearer than its risk-free price: no positive default intensity reprices it")
    while gap(hi) > 0:
        hi *= 2
        if hi * max(hazard.hazards) > 50:
            raise ValueError("bond below its recovery value: no default intensity reprices it")
    k = brentq(gap, lo, hi, xtol=1e-14)
    return cds_legs(CDS(maturity=bond.maturity, recovery=recovery), scaled(k), curve).par_spread


@dataclass(frozen=True)
class BasisResult:
    cds_spread: float
    z_spread: float
    asset_swap: float
    pecs: float | None           # None when no hazard curve reprices the bond
    dirty: float
    accrued: float
    model_price: float           # dirty price implied by the CDS curve
    riskless_price: float


def cds_bond_basis(bond: FixedRateBond, dirty: float, hazard: HazardCurve, curve: RateCurve, recovery: float) -> BasisResult:
    if dirty <= 0:
        raise ValueError("bond price must be positive")
    try:
        pecs = par_equivalent_cds(bond, dirty, hazard, curve, recovery)
    except ValueError:
        pecs = None
    t, cf = bond.cashflows()
    return BasisResult(
        cds_spread=cds_legs(CDS(maturity=bond.maturity, recovery=recovery), hazard, curve).par_spread,
        z_spread=z_spread(bond, dirty, curve), asset_swap=asset_swap_spread(bond, dirty, curve), pecs=pecs, dirty=dirty,
        accrued=bond.accrued_interest(), model_price=risky_bond_price(bond, hazard, curve, recovery),
        riskless_price=float(np.sum(cf * np.asarray(curve.discount(t), float))))


def package_npv(bond: FixedRateBond, dirty: float, cds_spread: float, curve: RateCurve, recovery: float,
                hedge: float, taus, funding: float = 0.0) -> np.ndarray:
    """PV of: buy the bond, buy `hedge` of protection at par, if default occurs at tau (tau >= maturity: no default).

    The position is financed at the curve + `funding` (continuous spread) until it ends: flows are discounted at
    that rate, and the bond purchase is the initial outlay.
    """
    funded = curve.shifted(funding)
    t, cf = bond.cashflows()
    cds = CDS(maturity=bond.maturity, recovery=recovery)
    out = []
    for tau in np.atleast_1d(np.asarray(taus, float)):
        defaulted = tau < bond.maturity
        got = t <= (tau if defaulted else np.inf)
        pv = float(np.sum(cf[got] * np.asarray(funded.discount(t[got]), float)))
        if defaulted:
            pv += (recovery * bond.face + (1 - recovery) * hedge) * float(funded.discount(tau))
        pv -= cds_spread * hedge * _annuity_until(cds, funded, min(float(tau), bond.maturity))
        out.append(pv - dirty)
    return np.array(out)


def expected_package(bond: FixedRateBond, dirty: float, cds_spread: float, hazard: HazardCurve, curve: RateCurve,
                     recovery: float, hedge: float, funding: float = 0.0) -> float:
    """Risk-neutral expectation of `package_npv` over the default time (fine mid-point grid)."""
    edges = np.arange(0.0, bond.maturity, GRID_STEP / 8)
    edges = np.unique(np.concatenate([edges, bond.cashflows()[0], [bond.maturity]]))
    q = hazard.survival(edges)
    mid = 0.5 * (edges[:-1] + edges[1:])
    npv = package_npv(bond, dirty, cds_spread, curve, recovery, hedge, np.append(mid, bond.maturity + 1.0), funding)
    return float(np.sum(npv[:-1] * (q[:-1] - q[1:])) + npv[-1] * q[-1])
