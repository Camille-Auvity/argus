"""Holiday calendars, business-day conventions, schedules and FRAs."""

import math
from datetime import date, datetime
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from qplat.core.calendars import (
    Roll, add_business_days, add_tenor, adjust, business_days_between, easter, holidays, is_business_day, roll_back, spot_date,
)
from qplat.curves import FlatCurve
from qplat.data.refresh import market_is_open
from qplat.pricers.fra import FRA, forward_rate, fra_risk, fra_value, settlement
from qplat.risk.portfolio import bond_cashflows, capfloor_schedule

TODAY = date(2026, 11, 30)
CURVE = FlatCurve(0.04)


def test_easter_published_dates():
    for d in (date(2000, 4, 23), date(2008, 3, 23), date(2011, 4, 24), date(2024, 3, 31), date(2025, 4, 20), date(2026, 4, 5),
              date(2038, 4, 25)):
        assert easter(d.year) == d


def test_nyse_2026_published_holidays():
    # NYSE: 4 July 2026 is a Saturday, the exchange closes on Friday 3 July
    assert list(holidays("NYSE", 2026)) == [date(2026, *x) for x in (
        (1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25))]
    # New Year's Day 2022 fell on a Saturday: no closure on Friday 31 December 2021
    assert is_business_day(date(2021, 12, 31), "NYSE") and date(2022, 1, 1) not in holidays("NYSE", 2022)
    assert not is_business_day(date(2025, 1, 9), "NYSE")
    assert business_days_between(date(2024, 1, 1), date(2025, 1, 1), "NYSE") == 252
    assert business_days_between(date(2026, 1, 1), date(2027, 1, 1), "NYSE") == 251


def test_fed_2026_published_holidays():
    # Fed: Saturday holidays are not moved (4 July 2026), Good Friday is a business day
    assert list(holidays("FED", 2026)) == [date(2026, *x) for x in (
        (1, 1), (1, 19), (2, 16), (5, 25), (6, 19), (9, 7), (10, 12), (11, 11), (11, 26), (12, 25))]
    assert date(2023, 1, 2) in holidays("FED", 2023) and date(2027, 7, 5) in holidays("FED", 2027)      # Sunday -> Monday


def test_target_2025_and_unknown_calendar():
    assert list(holidays("TARGET", 2025)) == [date(2025, *x) for x in ((1, 1), (4, 18), (4, 21), (5, 1), (12, 25), (12, 26))]
    with pytest.raises(ValueError):
        holidays("MOON", 2025)


def test_rolling_conventions():
    sat = date(2026, 10, 31)                                         # Saturday, last day of October
    assert adjust(sat, "TARGET", Roll.FOLLOWING) == date(2026, 11, 2)
    assert adjust(sat, "TARGET", Roll.MODIFIED_FOLLOWING) == date(2026, 10, 30)
    assert adjust(sat, "TARGET", Roll.PRECEDING) == date(2026, 10, 30)
    assert adjust(sat, "TARGET", Roll.UNADJUSTED) == sat
    assert adjust(date(2026, 4, 3), "TARGET") == date(2026, 4, 7)    # Good Friday -> Tuesday after Easter Monday
    assert adjust(date(2026, 4, 3), "FED") == date(2026, 4, 3)


def test_business_day_arithmetic():
    assert add_business_days(date(2026, 4, 2), 1, "TARGET") == date(2026, 4, 7)
    assert add_business_days(date(2026, 4, 7), -1, "TARGET") == date(2026, 4, 2)
    assert spot_date(date(2026, 12, 23), "EUR") == date(2026, 12, 28)
    # month end to month end: 27 February 2026 is the last business day of the month
    assert add_tenor(date(2026, 2, 27), 1, "TARGET") == date(2026, 3, 31)
    assert add_tenor(date(2026, 2, 27), 1, "TARGET", end_of_month=False) == date(2026, 3, 27)


def test_reference_swap_dates():
    # 5y EUR swap: trade 26 Sep 2025, effective 30 Sep 2025, maturity 30 Sep 2030
    eff = spot_date(date(2025, 9, 26), "EUR")
    assert eff == date(2025, 9, 30) and add_tenor(eff, 60, "TARGET") == date(2030, 9, 30)


def test_market_hours_know_holidays():
    ny = ZoneInfo("America/New_York")
    assert not market_is_open(datetime(2026, 11, 26, 11, 0, tzinfo=ny))      # Thanksgiving
    assert market_is_open(datetime(2026, 11, 27, 11, 0, tzinfo=ny))


def test_bond_payments_move_but_coupons_do_not():
    q = {"currency": "EUR", "maturity": "2028-10-31", "coupon_rate": 0.04, "frequency": 1}
    t, cf = bond_cashflows(q, date(2026, 10, 30))
    assert t[0] == pytest.approx(3 / 365) and cf.tolist() == [4, 4, 104]    # 31 Oct 2026 is a Saturday: paid on Monday 2 Nov
    t, cf = bond_cashflows(q, date(2026, 11, 1))                            # due but not paid yet: still in the price
    assert t[0] == pytest.approx(1 / 365) and len(cf) == 3
    assert len(bond_cashflows(q, date(2026, 11, 2))[0]) == 2 and len(bond_cashflows(q, date(2030, 1, 1))[0]) == 0


def test_cap_schedule_is_made_of_business_days():
    q = {"currency": "EUR", "start_date": "2026-11-30", "maturity": "2031-11-30", "frequency": 4}
    s, e = capfloor_schedule(q, TODAY)
    assert len(s) == 19 and np.allclose(s[1:], e[:-1])
    for t in e:
        assert is_business_day(date.fromordinal(TODAY.toordinal() + round(t * 365)), "TARGET")
    assert roll_back(date(2026, 1, 15), date(2027, 1, 31), 4) == [date(2026, 1, 31), date(2026, 4, 30), date(2026, 7, 31),
                                                                  date(2026, 10, 31), date(2027, 1, 31)]


def test_fra_dates():
    f = FRA.from_tenors(date(2026, 1, 29), "EUR", 1, 4)      # spot Monday 2 February
    assert (f.start, f.end) == (date(2026, 3, 2), date(2026, 6, 2)) and f.fixing == date(2026, 2, 26)
    assert f.tau == pytest.approx(92 / 360)
    with pytest.raises(ValueError):
        FRA.from_tenors(TODAY, "EUR", 6, 3)


def test_fra_forward_value_and_replication():
    f = FRA.from_tenors(TODAY, "USD", 3, 6)
    t1, t2 = f.times(TODAY)
    F = forward_rate(f, CURVE, TODAY)
    assert F == pytest.approx((math.exp(0.04 * (t2 - t1)) - 1) / f.tau)
    at = FRA("USD", f.start, f.end, F)
    assert fra_value(at, CURVE, TODAY) == pytest.approx(0, abs=1e-15)
    k = FRA("USD", f.start, f.end, 0.03)
    assert fra_value(k, CURVE, TODAY) == pytest.approx(f.tau * math.exp(-0.04 * t2) * (F - 0.03), rel=1e-12)
    r = fra_risk(k, CURVE, TODAY)
    assert r.dv01 < 0 and r.forward01 == pytest.approx(f.tau * math.exp(-0.04 * t2) * 1e-4)     # a payer gains when rates rise
    assert fra_value(k, CURVE, f.start) == 0


def test_settlement_is_the_discounted_difference():
    f = FRA("EUR", date(2027, 3, 2), date(2027, 9, 2), 0.03)
    L = np.array([0.0, 0.03, 0.05])
    assert settlement(f, L) * (1 + L * f.tau) == pytest.approx(f.tau * (L - 0.03))
    # fixing = forward at the start date: the settlement equals the value there
    F = forward_rate(f, CURVE, f.start)
    assert settlement(f, F) == pytest.approx(1 - (1 + 0.03 * f.tau) * float(CURVE.discount(f.times(f.start)[1])))


def test_consecutive_fras_chain_into_the_longer_one():
    a, b = FRA("EUR", date(2027, 3, 2), date(2027, 6, 2)), FRA("EUR", date(2027, 6, 2), date(2027, 9, 2))
    c = FRA("EUR", a.start, b.end)
    g = lambda x: 1 + forward_rate(x, CURVE, TODAY) * x.tau  # noqa: E731
    assert g(a) * g(b) == pytest.approx(g(c), rel=1e-14)
