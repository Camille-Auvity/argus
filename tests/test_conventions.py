"""Day counts, business-day conventions, swap-leg stubs and IMM dates.

Reference: M. Henrard, *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition (2024): ch. 4 (day
counts, 2006 ISDA Definitions 4.16 and ICMA Rule 251), ch. 5 (business-day conventions), ch. 20 (swap legs),
ch. 22 (table 22.1, EUR FRA dates on TARGET)."""

from datetime import date as d

import pytest

from qplat.core.calendars import Roll, add_tenor, imm_date, leg_schedule, next_imm_dates
from qplat.core.conventions import DayCount, year_fraction
from qplat.pricers.fra import FRA

DC = DayCount


def test_act_act_isda_examples():
    """Henrard 4.12: the three examples (the guide prints the second as '0.8211...', a typo for 2/365 + 1/366)."""
    assert year_fraction(d(2010, 12, 30), d(2011, 1, 2), DC.ACT_ACT_ISDA) == pytest.approx(3 / 365)
    assert year_fraction(d(2011, 12, 30), d(2012, 1, 2), DC.ACT_ACT_ISDA) == pytest.approx(2 / 365 + 1 / 366)
    assert year_fraction(d(2010, 12, 30), d(2013, 1, 2), DC.ACT_ACT_ISDA) == pytest.approx(3 / 365 + 2)


def test_thirty_360_family():
    """Henrard 4.3-4.6: the day adjustments of each 30/360 method."""
    yf = lambda a, b, c, **k: year_fraction(a, b, c, **k) * 360
    # D1 = 31 is 30 everywhere; D2 = 31 becomes 30 in 30/360 US only when D1 is 30 or 31
    assert yf(d(2024, 1, 31), d(2024, 3, 31), DC.THIRTY_360) == 60
    assert yf(d(2024, 1, 15), d(2024, 3, 31), DC.THIRTY_360) == 76
    assert yf(d(2024, 1, 15), d(2024, 3, 31), DC.THIRTY_E_360) == 75
    # 30E+/360: D2 = 31 becomes the 1st of the next month
    assert yf(d(2024, 1, 15), d(2024, 3, 31), DC.THIRTY_E_PLUS_360) == 76
    assert yf(d(2024, 1, 31), d(2024, 3, 31), DC.THIRTY_E_PLUS_360) == 61
    # 30E/360 ISDA: a last day of the month counts as 30, a last day of February too except at the termination date
    assert yf(d(2024, 2, 29), d(2024, 8, 31), DC.THIRTY_E_360_ISDA) == 180
    assert yf(d(2024, 8, 31), d(2025, 2, 28), DC.THIRTY_E_360_ISDA) == 180
    assert yf(d(2024, 8, 31), d(2025, 2, 28), DC.THIRTY_E_360_ISDA, maturity=d(2025, 2, 28)) == 178
    assert yf(d(2024, 8, 31), d(2025, 2, 28), DC.THIRTY_E_360) == 178
    # 30/360 US with the end-of-month rule: last day of February to last day of February is a full year
    assert yf(d(2024, 2, 29), d(2025, 2, 28), DC.THIRTY_360, eom=True) == 360
    assert yf(d(2024, 2, 29), d(2025, 2, 28), DC.THIRTY_360) == 359


def test_act_365_variants_and_one_one():
    """Henrard 4.1, 4.8-4.11: the denominator (or numerator) depends on a 29 February in the period."""
    a, b = d(2024, 1, 15), d(2024, 7, 15)                    # 182 days, 29-Feb-2024 inside
    assert year_fraction(a, b, DC.ACT_365F) == pytest.approx(182 / 365)
    assert year_fraction(a, b, DC.ACT_365A) == pytest.approx(182 / 366)
    assert year_fraction(a, b, DC.NL_365) == pytest.approx(181 / 365)
    assert year_fraction(d(2023, 1, 15), d(2023, 7, 15), DC.ACT_365A) == pytest.approx(181 / 365)
    # ACT/365L: semi-annual coupons use the year of the coupon end, annual ones look for 29-Feb in (d1, d3]
    assert year_fraction(d(2023, 7, 15), d(2024, 1, 15), DC.ACT_365L, frequency=2) == pytest.approx(184 / 366)
    assert year_fraction(d(2023, 7, 15), d(2023, 10, 15), DC.ACT_365L, period_end=d(2024, 7, 15), frequency=1) == pytest.approx(92 / 366)
    assert year_fraction(d(2024, 7, 15), d(2025, 7, 15), DC.ACT_365L, frequency=1) == pytest.approx(1.0)
    assert year_fraction(d(2020, 3, 3), d(2031, 1, 9), DC.ONE_ONE) == 1.0
    assert year_fraction(d(2024, 7, 15), d(2024, 1, 15), DC.NL_365) == -year_fraction(d(2024, 1, 15), d(2024, 7, 15), DC.NL_365)


def test_act_act_icma_stubs():
    """Henrard 4.13: a regular coupon is 1/Freq whatever its length; stubs are measured against standardised periods."""
    assert year_fraction(d(2024, 1, 15), d(2024, 7, 15), DC.ACT_ACT_ICMA, frequency=2) == 0.5
    # short at start: 15-Mar to 15-Jul against the standard 15-Jan to 15-Jul
    assert year_fraction(d(2024, 3, 15), d(2024, 7, 15), DC.ACT_ACT_ICMA, frequency=2, stub="short_start") == pytest.approx(122 / 182 / 2)
    # long at start: 15-Nov-2023 to 15-Jul-2024 = one full period plus 15-Nov to 15-Jan over 15-Jul-2023 to 15-Jan-2024
    assert year_fraction(d(2023, 11, 15), d(2024, 7, 15), DC.ACT_ACT_ICMA, frequency=2, stub="long_start") == pytest.approx((61 / 184 + 1) / 2)
    assert year_fraction(d(2024, 1, 15), d(2024, 5, 15), DC.ACT_ACT_ICMA, frequency=2, stub="short_end") == pytest.approx(121 / 182 / 2)
    assert year_fraction(d(2024, 1, 15), d(2024, 9, 15), DC.ACT_ACT_ICMA, frequency=2, stub="long_end") == pytest.approx((62 / 184 + 1) / 2)
    with pytest.raises(ValueError):
        year_fraction(d(2024, 1, 15), d(2024, 7, 15), DC.ACT_ACT_ICMA)


def test_business_252():
    """Henrard 4.14: business days from and including the start, up to and excluding the end, over 252."""
    assert year_fraction(d(2026, 12, 21), d(2026, 12, 28), DC.BUS_252, calendar="TARGET") == pytest.approx(4 / 252)    # 25-Dec closed, 26-Dec a Saturday
    assert year_fraction(d(2026, 12, 21), d(2026, 12, 28), DC.BUS_252, calendar="WEEKEND") == pytest.approx(5 / 252)
    with pytest.raises(ValueError):
        year_fraction(d(2026, 12, 21), d(2026, 12, 28), DC.BUS_252)


@pytest.mark.parametrize("start, roll, expected", [
    (d(2011, 8, 18), Roll.FOLLOWING, d(2011, 9, 19)),
    (d(2011, 8, 18), Roll.PRECEDING, d(2011, 9, 16)),
    (d(2011, 6, 30), Roll.MODIFIED_FOLLOWING, d(2011, 7, 29)),
    (d(2011, 6, 30), Roll.MODIFIED_FOLLOWING_BIMONTHLY, d(2011, 7, 29)),
    (d(2011, 9, 15), Roll.MODIFIED_FOLLOWING_BIMONTHLY, d(2011, 10, 14)),
    (d(2011, 9, 15), Roll.MODIFIED_FOLLOWING, d(2011, 10, 17)),
])
def test_business_day_conventions(start, roll, expected):
    """Henrard 5.1-5.4: start date plus one month, weekends only."""
    assert add_tenor(start, 1, "WEEKEND", roll, end_of_month=False) == expected


def test_end_of_month_rule():
    """Henrard 5.5 (the guide prints '31-May-2012' for the second example, a typo for 2011)."""
    assert add_tenor(d(2011, 2, 28), 1, "WEEKEND") == d(2011, 3, 31)
    assert add_tenor(d(2011, 4, 29), 1, "WEEKEND") == d(2011, 5, 31)
    assert add_tenor(d(2012, 2, 28), 1, "WEEKEND") == d(2012, 3, 28)


def test_leg_stubs():
    """Henrard ch. 20: a 15-month leg with a 6-month period pays after 3, 9 and 15 months; dates are computed
    unadjusted, then adjusted."""
    legs = leg_schedule(d(2024, 1, 10), 15, 6, "WEEKEND")
    assert [p.end_unadjusted for p in legs] == [d(2024, 4, 10), d(2024, 10, 10), d(2025, 4, 10)]
    assert [p.stub for p in legs] == ["short_start", "none", "none"]
    assert [p.end for p in leg_schedule(d(2024, 1, 10), 15, 6, "WEEKEND", stub="long_start")] == [d(2024, 10, 10), d(2025, 4, 10)]
    assert [p.stub for p in leg_schedule(d(2024, 1, 10), 15, 6, "WEEKEND", stub="long_end")] == ["none", "long_end"]
    # intermediate dates keep the day of the start, even when the maturity is rolled (5th -> Saturday -> Monday 7th)
    legs = leg_schedule(d(2024, 1, 5), 12, 3, "WEEKEND", Roll.FOLLOWING)
    assert legs[-1].end_unadjusted == d(2025, 1, 5) and legs[-1].end == d(2025, 1, 6)
    assert [p.end_unadjusted.day for p in legs] == [5, 5, 5, 5]
    # end-of-month rule from a last business day: every date is a month end
    assert [p.end for p in leg_schedule(d(2024, 2, 29), 12, 3, "WEEKEND", end_of_month=True)] == [
        d(2024, 5, 31), d(2024, 8, 30), d(2024, 11, 29), d(2025, 2, 28)]


@pytest.mark.parametrize("trade, a, b, fixing, start, end, deposit_end", [
    (d(2013, 9, 9), 1, 4, d(2013, 10, 9), d(2013, 10, 11), d(2014, 1, 13), d(2014, 1, 13)),
    (d(2013, 9, 10), 1, 4, d(2013, 10, 10), d(2013, 10, 14), d(2014, 1, 13), d(2014, 1, 14)),
    (d(2013, 9, 10), 1, 2, d(2013, 10, 10), d(2013, 10, 14), d(2013, 11, 12), d(2013, 11, 14)),
    (d(2014, 3, 14), 1, 4, d(2014, 4, 16), d(2014, 4, 22), d(2014, 7, 18), d(2014, 7, 22)),
    (d(2014, 3, 14), 1, 3, d(2014, 4, 16), d(2014, 4, 22), d(2014, 6, 18), d(2014, 6, 23)),
])
def test_fra_dates_table_22_1(trade, a, b, fixing, start, end, deposit_end):
    """Henrard table 22.1: the FRA accrual end and the end of the fixing deposit differ by up to five days."""
    fra = FRA.from_tenors(trade, "EUR", a, b)
    assert (fra.fixing, fra.start, fra.end, fra.deposit_end) == (fixing, start, end, deposit_end)


def test_imm_dates():
    """Third Wednesday of the month (Henrard ch. 10)."""
    assert imm_date(2026, 12) == d(2026, 12, 16)
    assert next_imm_dates(d(2026, 12, 16), 3) == [d(2027, 3, 17), d(2027, 6, 16), d(2027, 9, 15)]
    assert next_imm_dates(d(2026, 12, 3), 2, quarterly=False) == [d(2026, 12, 16), d(2027, 1, 20)]
