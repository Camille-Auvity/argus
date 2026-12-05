import math

import numpy as np
import pytest

from qplat.credit import (
    CDS, HazardCurve, MertonSurvivalWarning, bootstrap_hazard, calibrate_merton, cds_legs, cds_risk, cds_value,
    implied_equity_vol, merton_at_equity, merton_cds_spreads, merton_equity, merton_fit, merton_hazard_curve,
)
from qplat.credit.cds import ACCRUAL
from qplat.curves import FlatCurve
from qplat.instruments import EuropeanOption
from qplat.pricers import BlackScholesPricer

CURVE = FlatCurve(0.03)
TENORS = [1, 2, 3, 5, 7, 10]
SPREADS = np.array([40, 55, 70, 95, 110, 120]) * 1e-4
BBB = SPREADS                                   # default profile of the CDS page (web/src/lib/credit.ts)
BB = [120, 160, 200, 260, 290, 310]


# ----------------------------------------------------------------------------- hazard curve and legs

def test_hazard_curve_survival():
    h = HazardCurve((1.0, 3.0), (0.01, 0.03))
    assert h.survival(0.5) == pytest.approx(math.exp(-0.005))
    assert h.survival(2.0) == pytest.approx(math.exp(-0.01 - 0.03))
    assert h.survival(5.0) == pytest.approx(math.exp(-0.01 - 0.06 - 0.06))  # flat after the last pillar
    assert h.hazard(1.0) == 0.01 and h.hazard(1.5) == 0.03


def test_protection_leg_closed_form():
    lam, r, T, R = 0.02, 0.03, 5.0, 0.4
    legs = cds_legs(CDS(maturity=T, recovery=R), HazardCurve.flat(lam), FlatCurve(r))
    assert legs.protection == pytest.approx((1 - R) * lam / (lam + r) * (1 - math.exp(-(lam + r) * T)), rel=1e-12)


def test_credit_triangle():
    # flat hazard: par spread ~ lambda (1 - R), up to the ACT/360 accrual and the discrete schedule
    legs = cds_legs(CDS(maturity=5, recovery=0.4), HazardCurve.flat(0.02), FlatCurve(0.0))
    assert legs.par_spread == pytest.approx(0.02 * 0.6 / ACCRUAL, rel=2e-3)


def test_bootstrap_reprices_every_quote():
    h = bootstrap_hazard(TENORS, SPREADS, CURVE)
    for T, s in zip(TENORS, SPREADS):
        assert cds_legs(CDS(maturity=T), h, CURVE).par_spread == pytest.approx(s, abs=1e-12)
    assert all(x > 0 for x in h.hazards)
    # an upward sloping spread curve needs higher forward hazards than the spot spreads suggest
    assert h.hazards[3] > SPREADS[3] / 0.6


def test_bootstrap_rejects_arbitrageable_curve():
    with pytest.raises(ValueError):
        bootstrap_hazard([1, 5], [0.05, 0.001], CURVE)


def test_cds_at_par_is_worth_zero_and_upfront():
    h = bootstrap_hazard(TENORS, SPREADS, CURVE)
    assert cds_value(CDS(maturity=5, coupon=SPREADS[3]), h, CURVE) == pytest.approx(0.0, abs=1e-14)
    legs = cds_legs(CDS(maturity=5), h, CURVE)
    # standard coupon 100 bp above a 95 bp par spread: the buyer receives points upfront
    assert legs.upfront(0.01) == pytest.approx(-(0.01 - SPREADS[3]) * legs.rpv01)


def test_cds_risk():
    cds = CDS(maturity=5, coupon=0.01, notional=1e7)
    buy, _ = cds_risk(cds, TENORS, SPREADS, CURVE, buyer=True)
    sell, _ = cds_risk(cds, TENORS, SPREADS, CURVE, buyer=False)
    assert sell.value == pytest.approx(-buy.value) and sell.cs01 == pytest.approx(-buy.cs01)
    assert buy.cs01 == pytest.approx(buy.rpv01 * 1e7 * 1e-4, rel=0.02)     # CS01 ~ RPV01 x notional x 1 bp
    assert buy.jump_to_default == pytest.approx(0.6 * 1e7 - buy.value)
    assert buy.rec01 > 0      # spreads held: higher recovery means higher default probability, protection worth more
    assert buy.carry_1d == pytest.approx(-1e7 * 0.01 / 360)


# ----------------------------------------------------------------------------- Merton

def test_merton_round_trip():
    fit = calibrate_merton(100.0, 0.5, 120.0, T=2.0, r=0.03)
    E, se = merton_equity(fit.assets, fit.asset_vol, 120.0, 2.0, 0.03)
    assert E == pytest.approx(100.0, rel=1e-10) and se == pytest.approx(0.5, rel=1e-10)
    assert fit.default_probability == pytest.approx(0.5 * math.erfc(fit.d2 / math.sqrt(2)))


def test_merton_debt_is_riskless_minus_a_put():
    fit = merton_fit(150.0, 0.3, 100.0, 1.5, 0.04)
    put = BlackScholesPricer().price(EuropeanOption(spot=150.0, strike=100.0, expiry=1.5, vol=0.3, rate=0.04,
                                                    option_type="put"))
    assert fit.debt_value == pytest.approx(100.0 * math.exp(-0.06) - put, rel=1e-10)
    assert fit.spread > 0 and 0 < fit.recovery < 1


def test_merton_spread_increases_with_leverage_and_vol():
    low = calibrate_merton(100, 0.4, 50)
    high_lev = calibrate_merton(100, 0.4, 150)
    high_vol = calibrate_merton(100, 0.8, 50)
    assert high_lev.spread > low.spread and high_vol.spread > low.spread


def test_merton_hazard_curve_matches_survival():
    fit = calibrate_merton(100, 0.6, 120, T=1.0, r=0.03)
    h = merton_hazard_curve(fit, CURVE, horizon=5.0)
    for T in (1.0, 2.5, 5.0):
        direct = merton_fit(fit.assets, fit.asset_vol, 120, T, 0.03).default_probability
        assert 1 - h.survival(T) == pytest.approx(direct, rel=1e-8)


def test_merton_hazard_curve_signals_a_rising_survival():
    """Levered firm (E = 100, D = 300, equity vol 40 %, 10 years: V < D). N(d2(T)) rises with T (model PD 53 % at 3
    months, 39 % at 10 years): it is not a survival curve and no non-negative hazard reproduces it. The floor applied
    to build the CDS curve must be signalled, not silent (revue 2026-12-04)."""
    fit = calibrate_merton(100.0, 0.4, 300.0, T=10.0, r=0.03)
    with pytest.warns(MertonSurvivalWarning, match="rises with T"):
        h = merton_hazard_curve(fit, CURVE, horizon=10.0)
    assert min(h.hazards) >= 0.0


def test_merton_hazard_curve_is_silent_when_survival_decreases():
    import warnings

    fit = calibrate_merton(100, 0.6, 120, T=1.0, r=0.03)
    with warnings.catch_warnings():
        warnings.simplefilter("error", MertonSurvivalWarning)
        merton_hazard_curve(fit, CURVE, horizon=10.0)


# ----------------------------------------------------------------------------- equity / credit link

def test_merton_at_equity_keeps_asset_vol_and_debt():
    """A share price move comes from V at fixed sigma_V and D: E(V') = E', and the equity vol rises when E falls."""
    fit = calibrate_merton(100.0, 0.4, 100.0, T=5.0, r=0.03)
    down = merton_at_equity(fit, 99.0)
    assert down.asset_vol == fit.asset_vol and down.debt_face == fit.debt_face
    assert merton_equity(down.assets, fit.asset_vol, 100.0, 5.0, 0.03)[0] == pytest.approx(99.0, rel=1e-12)
    assert down.equity_vol > fit.equity_vol and down.spread > fit.spread
    assert merton_at_equity(fit, 100.0).assets == pytest.approx(fit.assets, rel=1e-10)


def test_merton_equity_down_sensitivity_keeps_asset_vol_fixed(monkeypatch):
    """E = 100 bn, D = 100 bn, equity vol 40 %, 5 years. A 1 % fall in the share price at fixed sigma_V and D widens the
    spread by +0.98 bp (recomputed below with brentq); recalibrating at constant equity vol gave +0.19 bp."""
    from scipy.optimize import brentq

    from api.routers import credit

    monkeypatch.setattr(credit, "_curve", lambda spec: CURVE)
    monkeypatch.setattr(credit.prov, "merton", lambda *a, **k: {})
    E, vol, D, T, r = 100e9, 0.40, 100e9, 5.0, 0.03
    out = credit._merton(credit.MertonRequest(equity=E, equity_vol=vol, debt_face=D, horizon=T, currency="EUR"))
    fit = calibrate_merton(E, vol, D, T, r)
    v_down = brentq(lambda v: merton_equity(v, fit.asset_vol, D, T, r)[0] - 0.99 * E, 0.5 * fit.assets, fit.assets)
    expected = (merton_fit(v_down, fit.asset_vol, D, T, r).spread - fit.spread) * 1e4
    assert expected == pytest.approx(0.98, abs=0.01)
    assert out["spread_change_for_equity_down_1pct_bp"] == pytest.approx(expected, rel=1e-6)
    assert out["survival_floor"] is None


def test_merton_spread_rises_when_equity_falls_with_debt_fixed(monkeypatch):
    """Levered firm (E = 12 bn, D = 60 bn, equity vol 35 %, 5 years). At fixed debt and asset vol the spread decreases
    in V, hence in E: a fall in the share price must widen it, on the sensitivity and on the whole curve. Its survival
    N(d2(T)) rises at long maturities, so the response also reports the floor of the implied CDS curve."""
    from api.routers import credit

    monkeypatch.setattr(credit, "_curve", lambda spec: CURVE)
    monkeypatch.setattr(credit.prov, "merton", lambda *a, **k: {})
    out = credit._merton(credit.MertonRequest(equity=12e9, equity_vol=0.35, debt_face=60e9, horizon=5.0, currency="EUR"))
    spreads = [r["spread_bp"] for r in out["by_equity"]]
    assert out["spread_change_for_equity_down_1pct_bp"] > 0
    assert all(a > b for a, b in zip(spreads, spreads[1:]))
    assert out["survival_floor"]["max_pd_gap"] > 0


def test_merton_inputs_with_a_missing_short_term_debt_line(monkeypatch):
    """A debt line missing from the Yahoo balance sheet is NULL in the database (NaN): it counts as 0, and the KMV
    default point is then half the long-term debt (float(nan or 0.0) used to stay NaN)."""
    import pandas as pd

    from api.routers import credit

    class FakeDB:
        def tickers(self):
            return pd.DataFrame([{"ticker": "XYZ", "name": "XYZ SA", "currency": "USD", "shares_outstanding": 1e9,
                                  "short_term_debt": np.nan, "long_term_debt": 10e9, "total_debt": np.nan,
                                  "financial_currency": "USD", "fundamentals_at": "2026-12-03T14:30:00+00:00"}])

        def spot_history(self, ticker):
            return pd.DataFrame({"date": pd.date_range("2026-10-01", periods=40, tz="UTC"), "close": np.full(40, 100.0)})

    monkeypatch.setattr(credit.services, "get_db", lambda: FakeDB())
    monkeypatch.setattr(credit.services, "ticker_currency", lambda ticker, tickers=None: "USD")
    monkeypatch.setattr(credit, "_equity_vol", lambda ticker, history: (0.3, "test"))
    out = credit.merton_inputs("XYZ")
    assert out["short_term_debt"] == 0.0 and out["total_debt"] == pytest.approx(10e9)
    assert out["kmv_default_point"] == pytest.approx(5e9)


def test_implied_equity_vol_round_trip():
    fit = calibrate_merton(100, 0.55, 120, T=1.0, r=0.03)
    target = merton_cds_spreads(fit, CURVE, [5.0])[0]
    assert implied_equity_vol(100, 120, CURVE, target, 5.0) == pytest.approx(0.55, abs=1e-4)


def test_cds_risk_prices_default_profile_at_the_maximum_recovery_of_the_form():
    """Page CDS, profil BBB par défaut, recouvrement 95 % (maximum du champ). Le bootstrap réussit à R = 95 % :
    la valeur, le spread au pair et le CS01 existent. Seul rec01 (R + 1 %) n'a pas de solution."""
    assert all(x > 0 for x in bootstrap_hazard(TENORS, BBB, CURVE, 0.95).hazards)      # la courbe existe
    risk, _ = cds_risk(CDS(maturity=5.0, coupon=0.01, recovery=0.95, notional=1e7), TENORS, BBB, CURVE)
    assert risk.par_spread == pytest.approx(0.0095, abs=1e-10)


def test_bootstrap_does_not_blame_inversion_for_an_upward_or_flat_curve():
    messages = []
    for spreads, recovery in ((BBB, 0.97), ([0.5] * 6, 0.95)):
        try:
            bootstrap_hazard(TENORS, spreads, CURVE, recovery)
        except ValueError as exc:
            messages.append(str(exc))
    assert not any("inverted" in m for m in messages), messages


def test_cds_provenance_checks_pass_on_the_page_presets():
    """Profil « Crossover (BB) » du menu, coupon 100 bp par défaut, courbe de taux plate pour ne pas lire la base."""
    from api.routers import credit
    from api.schemas import RateSpec

    out = credit._cds(credit.CDSRequest(spreads_bp=BB, recovery=0.4, rate=RateSpec(mode="flat", flat_rate=0.03)))
    failed = [(c["label"], c["values"]) for c in out["provenance"]["checks"] if not c["ok"]]
    assert not failed, failed
