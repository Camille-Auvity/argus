"""Overnight benchmarks, OIS conventions and IBOR fallback spreads.

Reference: M. Henrard, *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition (2024):
table 6.1 (overnight indices), table 21.1 (OIS conventions), tables 8.3 and 8.4 (fixed spreads between IBOR-like
benchmarks and compounded overnight rates). Pure data: no pricing here.
"""

from __future__ import annotations

from dataclasses import dataclass

from qplat.core.conventions import DayCount


@dataclass(frozen=True)
class OvernightIndex:
    name: str
    currency: str
    day_count: DayCount
    guide_calendar: str           # calendar code of the guide (EUTA, USGS...)
    calendar: str | None          # calendar of this platform used for future dates (None: not modelled)
    publication_lag: int          # 0: published on the period start date, 1: on the period end date
    secured: bool                 # based on collateralised loans (repos)


# Table 6.1 (the benchmarks of the OIS table 21.1). SOFR follows the US government securities calendar (USGS), modelled
# here by the Federal Reserve calendar (FED): they differ on a few days (Good Friday early closes...).
OVERNIGHT_INDICES: dict[str, OvernightIndex] = {i.name: i for i in (
    OvernightIndex("AONIA", "AUD", DayCount.ACT_365F, "AUSY", None, 1, False),
    OvernightIndex("CORRA", "CAD", DayCount.ACT_365F, "CATO", None, 1, True),
    OvernightIndex("SARON", "CHF", DayCount.ACT_360, "CHZU", None, 0, True),
    OvernightIndex("ESTR", "EUR", DayCount.ACT_360, "EUTA", "TARGET", 1, False),
    OvernightIndex("SONIA", "GBP", DayCount.ACT_365F, "GBLO", None, 1, False),
    OvernightIndex("TONAR", "JPY", DayCount.ACT_365F, "JPTO", None, 1, False),
    OvernightIndex("EFFR", "USD", DayCount.ACT_360, "USNY", "FED", 1, False),
    OvernightIndex("SOFR", "USD", DayCount.ACT_360, "USGS", "FED", 1, True),
)}


@dataclass(frozen=True)
class OISConvention:
    currency: str
    index: str
    spot_lag: int                 # business days from trade to the first fixing period start
    period_months: int            # fixed and floating payment period (one payment if shorter than a year)
    fixed_day_count: DayCount
    pay_lag: int                  # business days from the last fixing publication to the payment


OIS_CONVENTIONS: dict[str, OISConvention] = {c.index: c for c in (
    OISConvention("AUD", "AONIA", 1, 12, DayCount.ACT_365F, 1),
    OISConvention("CAD", "CORRA", 0, 12, DayCount.ACT_365F, 0),
    OISConvention("CHF", "SARON", 2, 12, DayCount.ACT_360, 2),
    OISConvention("EUR", "ESTR", 2, 12, DayCount.ACT_360, 2),
    OISConvention("GBP", "SONIA", 0, 12, DayCount.ACT_365F, 0),
    OISConvention("JPY", "TONAR", 2, 12, DayCount.ACT_365F, 2),
    OISConvention("USD", "EFFR", 2, 12, DayCount.ACT_360, 2),
    OISConvention("USD", "SOFR", 2, 12, DayCount.ACT_360, 2),
)}


@dataclass(frozen=True)
class FallbackSpread:
    currency: str
    ibor: str
    tenor: str
    overnight: str
    spread_bp: float
    from_date: str                # first date the fallback applies
    fixing_date: str              # date the spread was fixed (cessation announcement)


def _rows(currency, ibor, overnight, from_date, fixing_date, pairs):
    return [FallbackSpread(currency, ibor, t, overnight, s, from_date, fixing_date) for t, s in pairs]


# Tables 8.3 and 8.4 (spreads as printed). Effective dates from the FCA announcement of 5 March 2021 (the spread
# fixing date): GBP, EUR, CHF and JPY LIBOR and the USD 1W and 2M settings ceased after 31 December 2021, the remaining
# USD settings after 30 June 2023, so the fallback applies from the next day.
FALLBACK_SPREADS: list[FallbackSpread] = [
    *_rows("CAD", "CDOR", "CORRA", "2024-07-01", "2022-05-16", [("1M", 29.547), ("2M", 30.190), ("3M", 32.138)]),
    *_rows("CHF", "LIBOR", "SARON", "2022-01-01", "2021-03-05",
           [("S/N", -5.51), ("1W", -7.05), ("1M", -5.71), ("2M", -2.31), ("3M", 0.31), ("6M", 7.41), ("12M", 20.48)]),
    *_rows("EUR", "LIBOR", "ESTR", "2022-01-01", "2021-03-05",
           [("O/N", 0.17), ("1W", 2.43), ("1M", 4.56), ("2M", 7.53), ("3M", 9.62), ("6M", 15.37), ("12M", 29.93)]),
    *_rows("GBP", "LIBOR", "SONIA", "2022-01-01", "2021-03-05",
           [("O/N", -0.24), ("1W", 1.68), ("1M", 3.26), ("2M", 6.33), ("3M", 11.93), ("6M", 27.66), ("12M", 46.44)]),
    *_rows("JPY", "LIBOR", "TONAR", "2022-01-01", "2021-03-05",
           [("S/N", -1.839), ("1W", -1.981), ("1M", -2.923), ("2M", -0.449), ("3M", 0.835), ("6M", 5.809), ("12M", 16.600)]),
    *_rows("MXN", "TIIE", "TIIE", "2025-01-01", "2022-12-20", [("28D", 24.00)]),
    *[r for t, sp in [("O/N", 0.644), ("1W", 3.839), ("1M", 11.448), ("2M", 18.456), ("3M", 26.161), ("6M", 42.826),
                      ("12M", 71.513)]
      for r in _rows("USD", "LIBOR", "SOFR", "2022-01-01" if t in ("1W", "2M") else "2023-07-01", "2021-03-05", [(t, sp)])],
]


def fallback_spread(currency: str, ibor: str, tenor: str) -> FallbackSpread:
    for f in FALLBACK_SPREADS:
        if (f.currency, f.ibor, f.tenor) == (currency, ibor, tenor):
            return f
    raise KeyError(f"no fallback spread for {currency} {ibor} {tenor}")
