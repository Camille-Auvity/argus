# QPLAT technical documentation

This document describes how every number shown by the platform is computed: conventions, models, algorithms, numerical parameters and data sources. Each section points to the code file that implements it. (English version of `docs/METHODOLOGIE.md`; the two are kept in step.)

---

## 1. Architecture

The platform is organised in four layers, each unaware of how the others work:

| Layer | Folder | Role |
|---|---|---|
| Computing engine | `qplat/core`, `qplat/curves`, `qplat/instruments`, `qplat/pricers`, `qplat/models`, `qplat/credit`, `qplat/fx`, `qplat/allocation`, `qplat/research`, `qplat/theory`, `qplat/risk`, `qplat/analytics` | Conventions, rate curves, instruments, pricing methods. Pure Python (numpy, scipy). |
| Data | `qplat/data` | Downloads markets, balance sheets, rates and news; SQLite storage; sentiment scoring by Claude. |
| Interface | `api/` (FastAPI), `web/` (React) | The API exposes the engine and the database; the web interface calls it. |
| Orchestration | `scripts/refresh.py`, crontab | Automatic refresh during market hours. |

**Online version.** On GitHub Pages, the same FastAPI application runs in the visitor's browser through Pyodide (Python compiled to WebAssembly), on a slimmed-down copy of the database republished every hour by GitHub Actions. Every calculation described in this document is therefore done on the visitor's machine, with the same code.

**Instrument / pricer separation.** An instrument (`EuropeanOption`, `BarrierOption`, `Autocallable`, `FixedRateBond`…) is an immutable data container: it does not know how to price itself. A pricer receives the instrument and exposes the same interface: `price`, `delta`, `gamma`, `vega`, `theta`, `rho`, `greeks()`. The same object can thus be priced by several methods without duplication.

**Traceable results.** Every pricing page (vanilla options, exotics, structured products, implied volatility, Heston, SVI, variance swaps, bonds, futures, FRA, caps, swaptions, FX, CDS, unwind, basis, Merton, portfolio and risk) carries a "Where do these numbers come from?" panel. For the current input, it gives:
- the source of each parameter: market (with the date of the data), estimated, typed, contract, model or assumption;
- the calculation redone with those numbers;
- the method, its actual settings, how the Greeks are obtained, and its limits;
- checks that depend on no model (parities, bounds, agreement between methods).

The panel is built by the API from the same objects as the prices shown (the `provenance` field of the responses, `api/provenance*.py`), not from separately written text. A value is called "market" or "estimated" when it equals the one stored for the selected underlying; otherwise it is "typed".

---

## 2. Conventions

*File: `qplat/core/conventions.py`*

### 2.1 Time

Every duration handled by the engine is an **ACT/365 Fixed year fraction** measured from the valuation date:

$$
\tau(d_1, d_2) = \frac{d_2 - d_1}{365} \quad \text{(in calendar days)}
$$

The other conventions are used only to convert market data on the way in:

| Convention | Year fraction |
|---|---|
| ACT/365F | $\dfrac{\text{days}}{365}$ |
| ACT/360 | $\dfrac{\text{days}}{360}$ |
| 30/360 (US) | $\dfrac{360(Y_2-Y_1) + 30(M_2-M_1) + (D_2-D_1)}{360}$, with $D_1 \leftarrow \min(D_1,30)$ and $D_2 \leftarrow 30$ if $D_1 = 30$ and $D_2 = 31$ |
| ACT/ACT ISDA | sum, year by year, of $\dfrac{\text{days in the year}}{365 \text{ or } 366}$ |

### 2.2 Rates

All internal rates are **continuously compounded** on the ACT/365F axis. The conversions used:

$$
r_c = \frac{\ln(1 + R\,\tau)}{\tau} \quad \text{(simple rate } R \text{ over a period } \tau)
$$

$$
r_c = m \ln\!\left(1 + \frac{R_m}{m}\right) \quad \text{(rate compounded } m \text{ times a year)}
$$

### 2.3 Greek units

The engine computes raw derivatives:

| Greek | Definition | Engine unit | Displayed unit |
|---|---|---|---|
| Delta $\Delta$ | $\partial V / \partial S$ | — | — |
| Gamma $\Gamma$ | $\partial^2 V / \partial S^2$ | — | — |
| Vega $\nu$ | $\partial V / \partial \sigma$ | per 1.00 of vol | per 1% ($\nu/100$) |
| Theta $\Theta$ | $\partial V / \partial t$ (time passes) | per year | per day ($\Theta/365$) |
| Rho $\rho$ | $\partial V / \partial r$ (parallel shift of the curve) | per 1.00 of rate | per 1% ($\rho/100$) |

### 2.4 Calendars and schedules

*File: `qplat/core/calendars.py`*

Holidays are computed by rule (Easter algorithm, "3rd Monday"…), with no external source:

| Calendar | Use | Specifics |
|---|---|---|
| TARGET | EUR payments | 1 January, Good Friday, Easter Monday, 1 May, 25 and 26 December |
| FED | USD payments | a Sunday holiday moves to Monday, a Saturday one is not moved; Good Friday is a business day |
| NYSE | US sessions | a Saturday holiday closes the Friday (except 1 January); Good Friday closed; Columbus Day and Veterans Day open |
| EURONEXT | Paris sessions | same holidays as TARGET |

**Rolling** of a non-business date:
- *following*: next business day;
- *modified following*: same, unless the month changes, in which case it moves back;
- *preceding*: previous business day.

**Spot**: 2 business days after the trade. **End of month**: a tenor counted from the last business day of a month falls on the last business day of the target month.

**Where it is used**: FRAs, portfolio caps and floors (schedule rolled back, *modified following*), portfolio bonds (*following* payment, full coupon), market opening hours. Pricers quoted in years, CDS and the bootstrap keep a regular schedule. No half-days; every European exchange follows the Paris calendar.

**Edge cases.** A leg with a single period keeps the requested stub side ("long at the end" stays `long_end`, and ACT/ACT ICMA uses the end-stub formula). TARGET was closed on 31 December 2001, the one-off closing day of the euro changeover.

### 2.5 Complete market conventions

*Files: `qplat/core/conventions.py`, `qplat/core/calendars.py`; reference: Henrard, *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition, chapters 4, 5, 20 and 22*

**Day counts.** The thirteen day counts of the guide (2006 ISDA Definitions, 4.16, and ICMA Rule 251). The 30/360 methods all compute

$$
\frac{360(Y_2-Y_1) + 30(M_2-M_1) + (D_2-D_1)}{360}
$$

and differ only in how the days are adjusted:

| Day count | Adjustment or formula |
|---|---|
| 1/1 | always 1 |
| 30/360 (US, bond basis) | $D_1 = 31 \to 30$; $D_2 = 31 \to 30$ if $D_1 \in \{30, 31\}$; end-of-month option: end of February to end of February counts as 30 to 30 |
| 30E/360 (Eurobond basis) | every 31 becomes 30 |
| 30E/360 ISDA | last day of the month in $D_1 \to 30$; $D_2 = 31$, or end of February other than at maturity, $\to 30$ |
| 30E+/360 | $D_1 = 31 \to 30$; $D_2 = 31 \to$ the 1st of the next month |
| ACT/360, ACT/365F | actual days over 360 or 365 |
| ACT/365A | days over 366 if a 29 February falls in $(d_1, d_2]$, else 365 |
| NL/365 | days minus the 29 Februarys of $(d_1, d_2]$, over 365 |
| ACT/365L | coupon: days over 366 if the year of the coupon end $d_3$ is a leap year; annual coupon: if a 29 February falls in $(d_1, d_3]$ |
| ACT/ACT ISDA | each day counts $1/365$ or $1/366$ depending on its year |
| ACT/ACT ICMA | $\text{Adjustment}/\text{Freq}$, see below |
| BUS/252 | business days of $[d_1, d_2)$ in a calendar, over 252 |

For ACT/ACT ICMA, a regular coupon is worth $1/\text{Freq}$ whatever its length in days. A stub is measured against the standard periods, with $m = 12/\text{Freq}$ months:

- short at start: days of the period / days of $[d_2 - m, d_2]$;
- long at start: with $s_1 = d_2 - m$ and $s_2 = d_2 - 2m$, add 1 to days$(d_1, s_1)$ / days$(s_2, s_1)$;
- short and long at end: symmetric, from $d_1 + m$ and $d_1 + 2m$.

**Business-day rolls.** *Following*, *preceding* and *modified following* are kept (section 2.4), and *modified following bimonthly* is added: it also goes back when the next business day crosses the 15th of the month. The end-of-month rule is the one of section 2.4, with the month end taken in business days: in 2012, a leap year, 28 February is not a month end.

**Legs and stubs.** The maturity is the start date plus the tenor. The other dates are spaced by the period, counted back from the maturity when the stub is at the start, and forward from the start when it is at the end. A short stub lasts less than one period; a long stub merges with the next period. All dates are first computed unadjusted, then rolled: a swap starting on the 5th pays on the 5th of the intermediate months, even if its maturity is rolled to the 7th.

**IMM dates.** These are the third Wednesdays of March, June, September and December. They bound the periods of 3-month short-rate futures.

**FRA and index deposit.** The period of an $a \times b$ FRA runs from spot $+\,a$ months to spot $+\,b$ months. The deposit underlying the fixing runs from the period start to the start $+\,(b-a)$ months, rolled on its own. The two ends can differ by several days: the guide's table 22.1 gives five EUR cases, with gaps of up to five days.

**What the page shows** (Curves and bonds, Calendars and schedules tab):
- the schedule, with a length in years and months, the choice of stub and eight day counts, including ACT/ACT ICMA and BUS/252;
- a period computed under the thirteen day counts, with the rule of each;
- the guide's examples recomputed by the engine;
- the markets that use each day count, from the guide's tables 6.1, 21.1 and 23.1.

**Limits.**
- The engine still values in ACT/365F only (section 2.1); these day counts serve coupon amounts and schedules.
- The ways of compounding a spread (compounding, flat compounding) are not handled.
- Two typos of the guide are not carried over: the ACT/ACT example from 30/12/2011 to 02/01/2012 is $2/365 + 1/366 \approx 0.00821$ (the guide prints "0.8211…"); the end-of-month example starting 29 April 2011 lands on 31 May 2011 (the guide prints 2012).

**30/360 US and FRA trade date.** 30/360 US follows the SIA end-of-February rules: with the end-of-month rule, $D_1 = 30$ if the start date is the last day of February, and $D_2 = 30$ if both dates are; then $D_2 = 31 \to 30$ if $D_1 \geq 30$, and $D_1 = 31 \to 30$. A FRA trade date falling on a non-business day rolls *following*: Saturday 30 January trades on Monday 1 February, never on the Friday before, already past (as `OIS.spot_starting` and the schedule do).

---

## 3. Rate curves

*Files: `qplat/curves/rate_curve.py`, `qplat/curves/bootstrap.py`, `qplat/data/market.py`*

### 3.1 Quantities

A curve is defined by its discount factors $P(0,t)$. From them:

$$
z(t) = -\frac{\ln P(0,t)}{t} \qquad \text{(continuous zero-coupon rate)}
$$

$$
f(t_1, t_2) = \frac{1}{t_2 - t_1} \ln\frac{P(0,t_1)}{P(0,t_2)} \qquad \text{(continuous forward rate)}
$$

A **parallel shift** of $h$ (used for rho and DV01) multiplies each discount factor:

$$
P^{(h)}(0,t) = P(0,t)\, e^{-h t} \quad \Longleftrightarrow \quad z^{(h)}(t) = z(t) + h
$$

A constant rate $r$ is treated as a flat curve: $P(0,t) = e^{-rt}$.

### 3.2 Interpolation between pillars

Pillars are pairs $(t_k, P_k)$. Two methods are available:

- **Linear on zero rates**: $z(t)$ is interpolated linearly between pillars and extrapolated flat beyond. Simple, but the resulting forwards are saw-toothed (visible on the "Curves" page).
- **Log-linear on discount factors** (default): $\ln P$ is interpolated linearly, with the anchor point $(0, 0)$. Forwards are then **piecewise constant**:

$$
f(t) = \frac{\ln P_{k} - \ln P_{k+1}}{t_{k+1} - t_k} \quad \text{for } t \in [t_k, t_{k+1}]
$$

Beyond the last pillar, the last forward is extended.

### 3.3 Bootstrap

Quotes are sorted by maturity and solved one at a time: for each quote we look for the factor $P(T_k)$ that reprices it exactly, given the pillars already set and the interpolation chosen for intermediate dates. The solver is Brent's method on $P(T_k) \in [10^{-6}, 2]$ with a tolerance of $10^{-14}$.

**Deposit** (simple rate $R$, maturity $T$):

$$
P(T) = \frac{1}{1 + R \cdot \tau_{acc}}, \qquad \tau_{acc} = T \times \text{basis}
$$

with basis $= 365/360$ for an ACT/360 money-market deposit.

**Swap rate or par bond yield** (coupon $c$, frequency $m$, dates $t_1 < \dots < t_n = T$ built backwards from $T$, $\tau_i = t_i - t_{i-1}$):

$$
c \sum_{i=1}^{n} \tau_i\, P(t_i) + P(t_n) = 1
$$

This is the condition for a bond with coupon $c$ to be worth exactly 100%.

**Number of periods of a par-rate quote.** The number of coupons is the ceiling of $T \cdot f$: periods are counted back from the maturity and the first one may be short. A maturity that is not a multiple of the period is no longer rounded to a coupon count that drops one.

### 3.4 USD curve (Treasury)

The data are the constant-maturity *par yields* published daily by the US Treasury (CSV file of the current year, the same series as FRED): 1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y. If the Treasury is unavailable, the platform tries FRED, then yfinance (^IRX, ^FVX, ^TNX, ^TYX). A source more than 5 days behind another one is ignored, so the platform never stays stuck on a frozen curve.

- Maturities ≤ 6 months (bills): treated as simple-rate deposits on ACT/365F (basis = 1).
- Maturities ≥ 1 year: par bonds with a semi-annual coupon ($m = 2$).

### 3.5 EUR curve (ECB)

The ECB publishes the curve of AAA-rated euro-area government bonds, fitted with the Svensson model:

$$
z(t) = \beta_0 + \beta_1 \frac{1 - e^{-t/\tau_1}}{t/\tau_1} + \beta_2 \left(\frac{1 - e^{-t/\tau_1}}{t/\tau_1} - e^{-t/\tau_1}\right) + \beta_3 \left(\frac{1 - e^{-t/\tau_2}}{t/\tau_2} - e^{-t/\tau_2}\right)
$$

The platform downloads the continuous zero rates directly (3M to 30Y) and uses them as pillars without a bootstrap: $P(0,t_k) = e^{-z_k t_k}$.

---

## 4. Bonds and futures

*Files: `qplat/instruments/fixed_income.py`, `qplat/pricers/rates.py`*

### 4.1 Fixed-rate bond

Notional $N$, annual coupon $c$, frequency $m$, maturity $T$. Coupon dates are built backwards from maturity, with a step of $1/m$:

$$
CF_i = \frac{N c}{m} \quad (i < n), \qquad CF_n = \frac{N c}{m} + N
$$

**Dirty price** discounted on the curve:

$$
P_{dirty} = \sum_{i} CF_i \, P(0, t_i)
$$

**Accrued interest**, with $t_{next}$ the date of the next coupon:

$$
AI = N c \left(\frac{1}{m} - t_{next}\right)
$$

**Clean price**: $P_{clean} = P_{dirty} - AI$.

**Yield to maturity** $y$, compounded $m$ times a year, solved by Brent on $[-0.5,\,2]$ from:

$$
\sum_i CF_i \left(1 + \frac{y}{m}\right)^{-m t_i} = P_{dirty}
$$

**Durations and convexity** (with $PV_i = CF_i (1 + y/m)^{-m t_i}$):

$$
D_{Mac} = \frac{\sum_i t_i\, PV_i}{P_{dirty}}, \qquad D_{mod} = \frac{D_{Mac}}{1 + y/m}, \qquad C = \frac{\sum_i PV_i\, t_i (t_i + 1/m)}{P_{dirty}\,(1 + y/m)^2}
$$

**DV01**, the price change for a 1 basis point fall of the whole curve (central difference):

$$
DV01 = \frac{P_{dirty}(\text{curve} - 1\,bp) - P_{dirty}(\text{curve} + 1\,bp)}{2}
$$

**Flat rate and DV01 check.** Bond and future pricers accept a rate (float) as well as a curve (`as_curve`). The DV01 shifts the continuously compounded zero rates: to first order it equals $D_{Mac} \cdot P \cdot 10^{-4}$, the Macaulay duration, not the modified duration, smaller by a factor $1 + y/m$ (with $y_c = m \ln(1 + y/m)$, $\partial P/\partial y_c = D_{Mac} P$). The page's check therefore compares the DV01 with $D_{Mac} P \cdot 10^{-4}$; the former check failed on an annual bond as soon as $y > 5\,\%$.

### 4.2 Future on a stock or an index

With deterministic rates, the price of a future equals that of a forward. By cost of carry:

$$
F = \frac{S\, e^{-qT}}{P(0,T)}
$$

### 4.3 Bond future (single deliverable)

The bond is carried until delivery $T_d$: bought at the dirty price, the coupons paid before delivery are collected, then it is delivered.

$$
F_{dirty} = \frac{P_{dirty}(0) - \sum_{t_i \le T_d} CF_i\, P(0,t_i)}{P(0,T_d)}, \qquad F = \frac{F_{dirty} - AI(T_d)}{CF}
$$

where $CF$ is the conversion factor. Simplifications: a single deliverable bond (no *cheapest-to-deliver* option), no timing option, no convexity adjustment between future and forward.

**Coupon on the delivery day.** A coupon paid on the delivery date (to within $10^{-12}$ year) counts among the flows already paid: the future price is continuous on both sides of a coupon date.

### 4.4 FRA

*File: `qplat/pricers/fra.py`*

An $a \times b$ FRA fixes the simple rate $K$ of the period $[T_1, T_2]$, of ACT/360 length $\tau$. Both dates are counted in months from spot and rolled *modified following*; the fixing takes place 2 business days before $T_1$. Settlement at $T_1$ for the payer of the fixed rate:

$$
\frac{N\,\tau\,(L - K)}{1 + L\,\tau}
$$

On a single curve, the forward rate and the value are:

$$
F = \frac{1}{\tau}\left(\frac{P(0,T_1)}{P(0,T_2)} - 1\right), \qquad V = N\,\tau\,P(0,T_2)\,(F - K) = N\left[P(0,T_1) - (1 + K\tau)\,P(0,T_2)\right]
$$

The second form is the replication: buy $N$ zero-coupon bonds maturing at $T_1$ and sell $N(1 + K\tau)$ maturing at $T_2$. On a single curve, the value needs no rate model.

**In the portfolio**, the FRA is valued on the curve until $T_1$, then is worth zero. Fixings are not stored: between fixing and settlement the curve forward stands in for the observed rate, and the final settled P&L is not kept.

**Limit.** The curve is the government curve: the forward is not a quoted Euribor or Term SOFR FRA.

---

## 5. Black-Scholes-Merton model

*File: `qplat/pricers/black_scholes.py`*

### 5.1 Dynamics

Under the risk-neutral probability $\mathbb{Q}$, the underlying follows a geometric Brownian motion whose drift is the forward rate of the curve minus the dividend yield:

$$
\frac{dS_t}{S_t} = \big(f(t) - q\big)\,dt + \sigma\, dW_t
$$

which gives, for an expiry $T$:

$$
S_T = \frac{S_0\, e^{-qT}}{P(0,T)} \exp\!\left(-\tfrac{1}{2}\sigma^2 T + \sigma \sqrt{T}\, Z\right), \qquad Z \sim \mathcal{N}(0,1)
$$

$\ln S_T$ is therefore Gaussian and $\mathbb{E}^{\mathbb{Q}}[S_T]$ equals the forward. For a European payoff, the curve enters only through the zero rate to expiry $r = z(T)$.

### 5.2 Price formula

With $\varphi = +1$ for a call and $\varphi = -1$ for a put:

$$
d_1 = \frac{\ln(S/K) + (r - q + \tfrac{1}{2}\sigma^2)\,T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}
$$

$$
V = \varphi \left[ S e^{-qT} N(\varphi d_1) - K e^{-rT} N(\varphi d_2) \right]
$$

$N$ is the standard normal cumulative distribution function and $n$ its density. $N(\varphi d_2)$ is the risk-neutral probability of ending in the money.

**Put-call parity**: $C - P = S e^{-qT} - K e^{-rT}$.

### 5.3 Closed-form Greeks

$$
\Delta = \varphi\, e^{-qT} N(\varphi d_1) \qquad\qquad \Gamma = \frac{e^{-qT}\, n(d_1)}{S \sigma \sqrt{T}}
$$

$$
\nu = S e^{-qT} n(d_1) \sqrt{T} \qquad\qquad \rho = \varphi\, K T e^{-rT} N(\varphi d_2)
$$

$$
\Theta = -\frac{S e^{-qT} n(d_1)\, \sigma}{2\sqrt{T}} - \varphi\, r K e^{-rT} N(\varphi d_2) + \varphi\, q S e^{-qT} N(\varphi d_1)
$$

Theta assumes the zero rate stays constant as time passes.

**Theta with a curve.** The rate enters through $P(0,T) = e^{-r(T) T}$, whose log-derivative is the instantaneous forward $f(T) = \partial [r(T)T]/\partial T$, not the zero rate $r(T)$: in the term $-\varphi\, r K e^{-rT} N(\varphi d_2)$, $r$ becomes $f(T)$, taken just before $T$ (time runs forward, the expiry shrinks; that derivative is the one that matters at a pillar). On a flat curve $f = r$. The price is floored at 0: never a $-0$ shown as "−0.0000".

### 5.4 Implied volatility

*File: `qplat/pricers/black_scholes.py` (`implied_volatility`)*

We look for $\sigma_{imp}$ such that $V_{BS}(\sigma_{imp}) = V_{market}$, by Brent's method on $[10^{-4},\,5]$ with a tolerance of $10^{-10}$. The price must first satisfy the no-arbitrage bounds, otherwise the function returns NaN:

$$
\max\!\big(\varphi(S e^{-qT} - K e^{-rT}),\, 0\big) < V < \begin{cases} S e^{-qT} & \text{call} \\ K e^{-rT} & \text{put} \end{cases}
$$

**No time value.** A price equal, to rounding ($10^{-12}$ of the upper bound), to the price at the minimum vol $10^{-4}$ (for instance a deep in-the-money call quoted at its discounted intrinsic value) does not determine the vol: both solvers, scalar and vectorised, return the bound $10^{-4}$; a price clearly below it returns NaN. The vectorised solver accepts the option type as text or as an `OptionType`.


### 5.5 The Course page: the calculation shown step by step

*Files: `qplat/pricers/black_scholes.py` (`bs_breakdown`, `implied_vol_bisection`), `qplat/theory/replication.py` (`expected_value_under`), `qplat/theory/hedging.py` (`one_step_hedged_pnl`), `qplat/pricers/rates.py` (`yield_shift_profile`), `api/routers/learn.py`*

The Course page follows a single real contract from one lesson to the next. In the latest stored SPY option chain, it takes the expiry closest to 91 days (at least 30), then the call with a two-sided quote whose strike is closest to the spot. Its market price is the bid/ask mid. $T$ runs in ACT/365F to the 4 pm New York close, $r$ is the zero rate of the USD curve at $T$, $q$ the dividend yield and $\sigma$ the one-year realised volatility (section 22.2).

**The formula, broken down.** Every intermediate step is returned:

$$
d_1 = \frac{\ln(S/K) + (r - q + \sigma^2/2)\,T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}, \qquad C = \underbrace{S e^{-qT} N(d_1)}_{\text{share leg}} - \underbrace{K e^{-rT} N(d_2)}_{\text{cash leg}}
$$

The share leg is the hedge, $\Delta = e^{-qT} N(d_1)$ share per call; $N(d_2)$ is the risk-neutral probability that the call ends in the money.

**Naive value.** To show that the price does not depend on the real probability $p$ of a rise, the discounted expectation under $p$ is computed as well:

$$
V_p = \frac{1}{R^N} \sum_{j=0}^{N} \binom{N}{j} p^j (1-p)^{N-j}\, \text{payoff}_j
$$

It equals the replication price only for $p = \pi = (R - d)/(u - d)$.

**Implied volatility by bisection.** A call's price increases with $\sigma$ (positive vega). The root is therefore bracketed in $[1\%,\,100\%]$; the price is evaluated at the middle and the half containing the quoted price is kept, until the bracket is narrower than $10^{-4}$: 14 iterations, since $0.99 / 2^{14} < 10^{-4}$. The root is that of Brent's method (section 5.4), to within $10^{-4}$. Each row of the table shows the bracket before it is halved; the interval left after the last try is half of it, below $10^{-4}$.

**Greeks and hedging (lesson 5).** The call's Greeks are those of `BlackScholesPricer` in desk units (vega and rho per point, theta per day). Each one is compared with a full revaluation: spot $+\$1$ (forecast $\Delta + \tfrac12\Gamma$), volatility $+1$ point, one day less, rate $+1$ point. For the hedged seller's day, the call is sold at $V_0$, $\Delta_0$ shares are bought and financed at rate $r$, and everything is revalued after a move $m$ over $dt = 1/365$:

$$
\text{P\&L}_{\text{hedged}} = (V_0 - \Delta_0 S)\,e^{r\,dt} + \Delta_0 S(1+m) + \Delta_0 S\,(e^{q\,dt} - 1) - V(S(1+m),\,T - dt) \;\approx\; \tfrac12\,\Gamma S^2\left(\sigma^2 dt - m^2\right)
$$

The hedged seller makes money as long as $|m| < \sigma\sqrt{dt}$ and loses beyond it (Hull, chapter 19; Derman and Kamal, 1999). With no move, the gain is not the theta alone. The Black-Scholes equation gives:

$$
\tfrac12\,\Gamma S^2 \sigma^2\,dt = -\Theta\,dt + \big(rV - (r - q)\,\Delta S\big)\,dt
$$

That is the theta minus the carry of the hedge: the interest on the money borrowed to buy the $\Delta$ shares, net of their dividend and of the invested premium. For a call, $\Delta S > V$: the carry is a cost. The page shows both terms. The naked seller makes $V_0 e^{r\,dt} - V(S(1+m), T - dt)$.

**Rates and duration (lesson 6).** The lesson follows the latest US Treasury par yield curve (section 3). The first two rungs of the bootstrap are redone by hand: the 6-month bill at a simple rate, $P(0;0.5) = 1/(1 + r_{6M} \times 0.5)$, then the 1-year par bond, whose two coupons leave a single unknown:

$$
P(0;1) = \frac{1 - \tfrac{c}{2}\,P(0;0.5)}{1 + \tfrac{c}{2}}
$$

The result matches the discount factor of the engine's curve. A 2, 10 or 30-year par bond (semi-annual coupon equal to the pillar's par yield) is then discounted flow by flow and is worth 100. Its price after a move $\Delta y$ of its yield (compounded twice a year) is compared with the Taylor expansion $\Delta P / P \approx -D_{\text{mod}}\,\Delta y + \tfrac12 C\,(\Delta y)^2$, using the modified duration and convexity of `DiscountingBondPricer.analytics` (Hull, chapter 4; Fabozzi, chapter 4).

References: Hull, *Options, Futures and Other Derivatives*, chapters 13 and 15; Cox, Ross and Rubinstein (1979); EDHEC Continuous-Time Finance course, lecture 2.

---

## 6. Cox-Ross-Rubinstein binomial tree

*File: `qplat/pricers/binomial.py` — default: 500 steps*

### 6.1 Construction

$[0, T]$ is cut into $N$ steps of $\Delta t = T/N$:

$$
u = e^{\sigma \sqrt{\Delta t}}, \qquad d = \frac{1}{u}, \qquad S_{i,j} = S_0\, u^{\,i - 2j} \quad (j = 0, \dots, i)
$$

On each step, the discount factor and the risk-neutral probability come from the curve:

$$
P_i = \frac{P(0, t_{i+1})}{P(0, t_i)}, \qquad p_i = \frac{e^{-q\Delta t}/P_i - d}{u - d}
$$

This choice of $p_i$ guarantees $\mathbb{E}[S_{i+1} \mid S_i] = S_i\, e^{-q\Delta t}/P_i$, that is growth at the forward rate. If $p_i \notin\, ]0,1[$, the tree is rejected for arbitrage.

**At the bounds.** Node spots $S u^{i-2j}$ are computed in logs and clipped to $e^{\pm 700}$: at 500 % vol over 30 years $u^N$ overflows (infinite price, NaN Greeks). The clipped nodes lie more than 12 standard deviations out, even under the share measure that weights a call's payoff: their value does not reach the root.

### 6.2 Backward induction

At expiry, $V_{N,j} = \text{payoff}(S_{N,j})$. Then for $i = N-1, \dots, 0$:

$$
C_{i,j} = P_i \left[ p_i\, V_{i+1,j} + (1 - p_i)\, V_{i+1,j+1} \right]
$$

$$
V_{i,j} = \begin{cases} C_{i,j} & \text{European exercise} \\ \max\!\big(C_{i,j},\, \text{payoff}(S_{i,j})\big) & \text{American exercise} \end{cases}
$$

The price is $V_{0,0}$. For an American option, a node is flagged "optimal exercise" when $\text{payoff}(S_{i,j}) > C_{i,j}$.

### 6.3 Exercise boundary and convergence

For an American put, the **exercise boundary** at date $t_i$ is the highest spot where exercise is optimal (for a call, the lowest). Only even steps are kept, because CRR nodes alternate between two price grids, which would make the boundary zigzag.

The CRR price converges to Black-Scholes at speed $O(1/N)$, with an oscillation depending on the parity of $N$ (visible on the convergence chart).

The tree's delta and gamma are read on the three nodes of step 2, $S u^2$, $S$ and $S d^2$ (Hull, chapter 21):

$$
\Delta = \frac{V_{u^2} - V_{d^2}}{S u^2 - S d^2}, \qquad \Gamma = \frac{\dfrac{V_{u^2} - V_S}{S u^2 - S} - \dfrac{V_S - V_{d^2}}{S - S d^2}}{\tfrac12 (S u^2 - S d^2)}
$$

A 1% spot bump is smaller than the node spacing $2\sigma\sqrt{T/N}$ as soon as vol is high: it moves the terminal nodes relative to the strike, and the second difference picks up that noise (gamma twice too large on NVDA at 50% vol, or zero when no node falls within the bump). Read on the nodes, gamma stays within 1% of Black-Scholes from 100 to 2,000 steps. Vega, theta and rho are still computed by finite differences (section 9).

---

## 7. Monte Carlo

*Files: `qplat/pricers/paths.py`, `qplat/pricers/monte_carlo.py` — default: 100,000 paths, seed 42*

### 7.1 Exact simulation

Between two dates $t_{k-1}$ and $t_k$ (step $\Delta_k$), the simulation is exact (no discretisation error):

$$
S_{t_k} = S_{t_{k-1}} \exp\!\left( \ln\frac{P(0,t_{k-1})}{P(0,t_k)} - q\Delta_k - \tfrac{1}{2}\sigma^2 \Delta_k + \sigma\sqrt{\Delta_k}\, Z_k \right)
$$

For a European option, a single step (from $0$ to $T$) is enough.

### 7.2 Estimator and confidence interval

$$
\hat V = P(0,T)\, \frac{1}{M} \sum_{m=1}^{M} \text{payoff}\big(S_T^{(m)}\big)
$$

**Antithetic variables.** Draws come in pairs $(Z, -Z)$. The standard error is computed on the $\lfloor M/2 \rfloor$ pair averages $\bar Y_k = \tfrac{1}{2}\big(Y(Z_k) + Y(-Z_k)\big)$; with an odd number of paths, the last $Z$, which has no partner, is left out of this computation:

$$
SE = \frac{\text{std}(\bar Y)}{\sqrt{M/2}}, \qquad CI_{95\%} = \hat V \pm 1.96 \cdot SE
$$

The error decays in $1/\sqrt{M}$: halving the error costs four times more paths.

**Common random numbers.** Every call uses the same seed. The "bumped" prices used for the Greeks therefore share the same $Z$, and the noise cancels in the difference.

For products with several dates (barriers, Asians, cliquets, autocalls), the draws are made date by date **starting from maturity**. The $k$-th $Z$ before maturity therefore does not depend on the number of dates. The one-day theta shift can make a fixing pass or remove a step of the daily grid: only that date's column disappears, every other one keeps its draws. For a continuously monitored barrier, theta also keeps today's number of steps: the two prices differ only by the length of the steps.

**Call through parity.** A European call is valued as the put of the same strike plus the forward, $C = P + S e^{-qT} - K P(0,T)$ (exact parity: a control variate on $S_T$ with coefficient 1 and known mean), in two cases. If $\sigma\sqrt T > 1$, $\mathrm{Var}(S_T) = F^2(e^{\sigma^2 T} - 1)$ explodes and the sample mean of $S_T$ stays far from $F$: at 500 % vol over 30 years every path ends near 0 and the call, worth the spot, came out at 0 ± 0, with a delta above 1; the put payoff is bounded by $K$. And under importance sampling of an in-the-money call ($K < F$), where the automatic shift would aim at a strike that is not rare at all (section 7.3). The rule does not depend on the spot in plain Monte Carlo: the spot bumps of the Greeks never switch estimator.

### 7.3 Importance sampling (Girsanov)

`importance` option of the Monte Carlo pricers (European vanillas and exotics, Black-Scholes paths). The Brownian motion is simulated with a drift $\theta$: each increment $\sqrt{\Delta t}\,z$ becomes $\sqrt{\Delta t}\,(z + \theta\sqrt{\Delta t})$. Each path is then reweighted by the Radon-Nikodym derivative:

$$
\frac{dP}{dQ} = \exp\left(-\theta W_T + \tfrac12 \theta^2 T\right), \qquad \mathbb E_P[\text{payoff}] = \mathbb E_Q\left[\text{payoff} \cdot \frac{dP}{dQ}\right]
$$

With `importance="auto"`, $\theta^* = \left(\ln(K/F) + \tfrac12\sigma^2 T\right)/(\sigma T)$ puts the median of $S_T$ at the strike. The estimator stays unbiased. For a far out-of-the-money option, the variance is divided by several hundreds or thousands: about 1,600 for a call at 150% of spot with 6 months to expiry. For an at-the-money option there is almost nothing to gain (section 19.5).

### 7.4 Longstaff-Schwartz (American exercise)

Default: 50 exercise dates, degree-3 polynomial regression on $x = S/K$.

1. Simulate the paths at dates $t_1, \dots, t_M$; initialise $CF = \text{payoff}(S_{t_M})$.
2. For $k = M-1, \dots, 1$:
   - discount the cash flows by one step: $CF \leftarrow CF \cdot P(0,t_{k+1})/P(0,t_k)$;
   - among the paths **in the money** at $t_k$, regress $CF$ on $(1, x, x^2, x^3)$ to get the estimated continuation $\hat C(x)$;
   - for these paths, if $\text{payoff}(S_{t_k}) > \hat C(x)$, exercise: $CF \leftarrow \text{payoff}(S_{t_k})$.
3. Price $= P(0, t_1) \cdot \overline{CF}$, or the immediate exercise value if it is higher.

Using the same paths for the regression and the valuation creates a slight bias. The estimated exercise boundary is approximate, but the price stays accurate: a wrong decision near the boundary, where exercising and continuing are worth almost the same, costs almost nothing.

**European floor.** A live American option is worth at least the European option with the same strike over the remaining period. The estimated continuation is therefore replaced by $\max\big(\hat C(x),\ V^{BS}(S_{t_k}, T - t_k)\big)$, with the curve's forward rate between $t_k$ and $T$. Regression noise can no longer trigger an exercise that is never optimal: a call without dividend is never exercised and is worth the European call (Merton, 1973), whereas the regression alone put it 0.7% below on average.

**Greeks with a frozen policy.** The Greeks reuse the exercise policy (regression coefficients at every date, decision at $t = 0$) estimated on the unbumped option (Glasserman, *Monte Carlo Methods in Financial Engineering*, section 8.6). Re-estimating the regression at every bump changed the exercise rule between two prices: a rho of +0.59 instead of −0.16, a call gamma from 0.029 to 0.064 instead of 0.0157. With a frozen policy, the change of rule has no first-order effect (envelope theorem). The spot step of delta and gamma is $h = S \max(1\%,\ 0.2\,\sigma\sqrt{T})$: the paths that cross the boundary between two bumps add noise in $1/h^2$ to the gamma, which a step on the scale of the spread of $S_T$ keeps small, at the cost of a bias in $h^2$ of a few percent. On the Longstaff-Schwartz put ($S = 36$), delta, gamma, vega and rho stay within 3, 10, 6 and 12% of the 1,000-step tree; theta, within 25%, is the least accurate (50 exercise dates against continuous exercise).

---

## 8. Barrier options

*File: `qplat/pricers/barrier.py`*

### 8.1 Definitions

A barrier $H$ activates (*in*) or deactivates (*out*) a vanilla option with strike $K$ if the underlying touches it (*down*: from above, *up*: from below). The **rebate** $R$ is paid at the touch for an *out*, or at expiry for an *in* that was never activated.

**In/out parity**: $V_{in} + V_{out} = V_{vanilla}$ (without rebate).

### 8.2 Reiner-Rubinstein closed form (continuous monitoring)

With $b = r - q$, $\varphi = \pm 1$ (call/put) and $\eta = +1$ (down) or $-1$ (up):

$$
\mu = \frac{b - \sigma^2/2}{\sigma^2}, \qquad \lambda = \sqrt{\mu^2 + \frac{2r}{\sigma^2}}
$$

$$
x_1 = \frac{\ln(S/K)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad x_2 = \frac{\ln(S/H)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T
$$

$$
y_1 = \frac{\ln(H^2/(SK))}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad y_2 = \frac{\ln(H/S)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad z = \frac{\ln(H/S)}{\sigma\sqrt T} + \lambda\sigma\sqrt T
$$

The six building blocks:

$$
A = \varphi S e^{(b-r)T} N(\varphi x_1) - \varphi K e^{-rT} N(\varphi x_1 - \varphi\sigma\sqrt T)
$$

$$
B = \varphi S e^{(b-r)T} N(\varphi x_2) - \varphi K e^{-rT} N(\varphi x_2 - \varphi\sigma\sqrt T)
$$

$$
C = \varphi S e^{(b-r)T} (H/S)^{2(\mu+1)} N(\eta y_1) - \varphi K e^{-rT} (H/S)^{2\mu} N(\eta y_1 - \eta\sigma\sqrt T)
$$

$$
D = \varphi S e^{(b-r)T} (H/S)^{2(\mu+1)} N(\eta y_2) - \varphi K e^{-rT} (H/S)^{2\mu} N(\eta y_2 - \eta\sigma\sqrt T)
$$

$$
E = R e^{-rT} \left[ N(\eta x_2 - \eta\sigma\sqrt T) - (H/S)^{2\mu} N(\eta y_2 - \eta\sigma\sqrt T) \right]
$$

$$
F = R \left[ (H/S)^{\mu+\lambda} N(\eta z) + (H/S)^{\mu-\lambda} N(\eta z - 2\eta\lambda\sigma\sqrt T) \right]
$$

Combinations by type:

| Type | $K > H$ | $K < H$ |
|---|---|---|
| Down-and-in call | $C + E$ | $A - B + D + E$ |
| Up-and-in call | $A + E$ | $B - C + D + E$ |
| Down-and-in put | $B - C + D + E$ | $A + E$ |
| Up-and-in put | $A - B + D + E$ | $C + E$ |
| Down-and-out call | $A - C + F$ | $B - D + F$ |
| Up-and-out call | $F$ | $A - B + C - D + F$ |
| Down-and-out put | $A - B + C - D + F$ | $F$ |
| Up-and-out put | $B - D + F$ | $A - C + F$ |

If the barrier has already been crossed, an *in* is worth the Black-Scholes vanilla and an *out* is worth the rebate. With a curve, $r = z(T)$.

**Computing at the edges.** The reflected terms $(H/S)^{p}\,N(x)$ are computed in logarithms, $\exp\big(p\ln(H/S) + \ln N(x)\big)$: at a very low vol, $p \sim 1/\sigma^2$ overflows while $N(x)$ vanishes, and the product stays finite. $\lambda = \sqrt{\mu^2 + 2r/\sigma^2}$ only serves the rebate of an *out*. It is computed only when there is a rebate, and the formula refuses that case alone when $\mu^2 + 2r/\sigma^2 < 0$ (negative rate and carry). More generally, an arithmetic error at the edge of a form answers 422 with a message, never 500.

**Limit with a steep curve.** There is no closed form for a barrier under time-dependent rates: $r = z(T)$ is an approximation. On a very steep curve (0 % at 3 months, 5 % at 3 years) it moves about a point away from the Monte Carlo, which follows the forwards, and the page's "Monte Carlo against formula" check flags it instead of hiding it.

### 8.3 Discrete monitoring: Broadie-Glasserman-Kou correction

A barrier monitored $m$ times a year is approximated by a continuous barrier shifted away from the spot:

$$
H' = H\, e^{\pm \beta \sigma \sqrt{\Delta t}}, \qquad \Delta t = \frac{1}{m}, \qquad \beta = -\frac{\zeta(1/2)}{\sqrt{2\pi}} \approx 0.5826
$$

($+$ for an up barrier, $-$ for a down barrier).

### 8.4 Monte Carlo

- **Discrete monitoring**: the paths are simulated exactly at the monitoring dates and the barrier is tested at each date. The rebate of an *out* is discounted from the touch date.
- **Continuous monitoring** (252 steps a year): between two simulated points on the same side of the barrier, the probability that the Brownian bridge touched it is

$$
p_k = \exp\!\left( -\frac{2 \ln(H/S_k)\, \ln(H/S_{k+1})}{\sigma^2 \Delta t} \right)
$$

From it, the *out* value $= P(0,T) \cdot \mathbb{E}\big[\text{payoff} \cdot \prod_k (1 - p_k)\big]$, then the *in* value $=$ vanilla − *out*.

- **Barrier already crossed**: if the spot is already beyond the barrier, an *out* is worth its rebate paid at once and an *in* is worth the vanilla, as in the closed form.

---

## 9. Greeks by finite differences

*File: `qplat/pricers/base.py` (`FiniteDifferencePricer`)*

Every numerical method (tree, Monte Carlo, barrier, autocall) inherits a single bump-and-reprice implementation; the tree, however, reads its delta and gamma on its nodes (section 6):

| Greek | Formula | Bump |
|---|---|---|
| Delta | $\dfrac{V(S+h) - V(S-h)}{2h}$ | $h = 1\% \times S$ |
| Gamma | $\dfrac{V(S+h) - 2V(S) + V(S-h)}{h^2}$ | $h = 1\% \times S$ |
| Vega | $\dfrac{V(\sigma+h) - V(\sigma-h)}{2h}$ | $h = \min(0.01,\ \sigma/2)$ |
| Theta | $\dfrac{V(t+\delta) - V(t)}{\delta}$ | $\delta = \min(1/365,\ T/2)$; every date is shortened by $\delta$ |
| Rho | $\dfrac{V(r+h) - V(r-h)}{2h}$ | $h = 1$ bp, parallel shift of the curve |

For an autocall, the initial level (reference strike) stays frozen during the spot bump: the underlying moves, not the barriers.

**Exceptions to the 1% spot step.**

- **Live barrier** (closed form and Monte Carlo): $h = \min(1\%\, S,\ \tfrac12 |S - H|)$, so that $S \pm h$ stay on the live side. A centred difference across the barrier mixes the live option and the knocked-out one, and gives the delta of neither: at 0.5% from the barrier, the Monte Carlo delta of an up-and-out came out positive (+0.48) instead of −0.04.
- **American option by Monte Carlo**: $h = S \max(1\%,\ 0.2\,\sigma\sqrt{T})$ and a frozen exercise policy (section 7.4).

---

## 10. Phoenix / Athena autocall

*Files: `qplat/instruments/structured.py`, `qplat/pricers/autocall.py` — default: 100,000 paths*

### 10.1 Parameters

Notional $N$, observation dates $t_1 < \dots < t_n$, initial level $S_{init}$, coupon $c$ per period, barriers (in % of $S_{init}$): autocall $B_{ac}$, coupon $B_c$, protection $B_p$, memory effect.

The maturity must be a whole number of observation periods: a 2.5-year maturity with annual observations is rejected (engine, API schema and models) instead of being silently rounded.

### 10.2 Payoff along a path

Performance at each date: $\pi_k = S_{t_k} / S_{init}$. While the product is alive, at each date $t_k$:

1. **Coupon**: if $\pi_k \ge B_c$, payment of $c N (1 + m_k)$, where $m_k$ is the number of coupons missed since the last payment (0 without memory effect). Otherwise $m_{k+1} = m_k + 1$.
2. **Early redemption** ($k < n$): if $\pi_k \ge B_{ac}$, payment of $N$ and the product ends.
3. **Maturity** ($k = n$): payment of $N$ if $\pi_n \ge B_p$, otherwise of $N \pi_n$ (capital loss).

The value is the expectation of the sum of discounted flows $\sum_k \text{flow}_k\, P(0, t_k)$. Since the payoff depends only on the observation dates, exact simulation at those dates alone is enough.

An **Athena** is the case $B_c = B_{ac}$.

### 10.3 Indicators

- Probability of redemption at each date, probability of paying a coupon at each date.
- Loss probability: $\mathbb{Q}(\text{alive at } t_n \text{ and } \pi_n < B_p)$.
- Expected life: $\mathbb{E}[\text{redemption date}]$.
- **Par coupon**: the value of $c$ that gives a price of 100%, found by Brent on $[0,\,0.5]$. Since the random numbers are common, the price is a smooth function of $c$.

**Reading the Greeks.** The holder is usually short volatility ($\nu < 0$), because they have sold an implicit down-and-in put. Delta can be negative when coupons are high relative to rates: a rise in the underlying speeds up a call that is unfavourable to the holder.

---

## 11. Digital, Asian and cliquet options

*Files: `qplat/instruments/exotics.py`, `qplat/pricers/exotics.py`*

The three products expose the same Monte Carlo interface: observation dates and a payoff computed on the spots simulated at those dates. A single engine (`MonteCarloExoticPricer`) therefore prices them under Black-Scholes, Heston or local volatility. As everywhere, the Greeks come from finite differences (section 9), with common random numbers for Monte Carlo.

### 11.1 Digitals

A **cash-or-nothing** digital pays an amount $Q$ if the option ends in the money; an **asset-or-nothing** pays $S_T$. With the Black-Scholes $d_{1,2}$:

$$
\text{CoN}_{call} = Q\, e^{-rT} N(d_2), \qquad \text{CoN}_{put} = Q\, e^{-rT} N(-d_2)
$$

$$
\text{AoN}_{call} = S e^{-qT} N(d_1), \qquad \text{AoN}_{put} = S e^{-qT} N(-d_1)
$$

**Relations checked by the tests**: $\text{CoN}_{call} + \text{CoN}_{put} = Q e^{-rT}$, and a vanilla decomposes as $C = \text{AoN}_{call} - K \cdot \text{CoN}_{call}/Q$.

**Call-spread replication.** A cash digital is the derivative of the call price with respect to the strike:

$$
\text{CoN}_{call} = -Q\, \frac{\partial C}{\partial K} = \lim_{w \to 0} \frac{Q}{w} \left[ C(K - w/2) - C(K + w/2) \right]
$$

The interface shows the convergence of the call spread to the digital as its width $w$ shrinks.

**Greeks.** The delta $Q e^{-rT} n(d_2) / (S\sigma\sqrt T)$ becomes a spike around $K$ near expiry, and gamma changes sign at $K$. The vega, $-Q e^{-rT} n(d_2)\, d_1 / \sigma$, is negative when the call is in the money: more volatility pulls the probability of ending above the strike away from 1.

**Smile correction.** With a smile $\sigma(K)$, the call price is $C(K) = C_{BS}(K, \sigma(K))$. Differentiating:

$$
\text{CoN}_{call} = Q \left[ D_{BS}(\sigma(K)) - \mathcal{V}_{BS}(K)\, \frac{\partial \sigma}{\partial K} \right]
$$

With a negative skew ($\partial\sigma/\partial K < 0$), the digital call is more expensive than the Black-Scholes price. The computation is a central difference of $C(K)$ on the SVI surface. Under Heston, the digital is the same difference applied to the prices of the Lewis formula.

### 11.2 Asian options

Payoff $(\varphi(A - K))^+$ paid at the last fixing, where $A$ is the arithmetic or geometric average of $S$ over $n$ evenly spaced fixings $t_1 < \dots < t_n$.

**Geometric average: exact closed form.** With $g_i = \int_0^{t_i} (f(s) - q)\,ds = -\ln P(0, t_i) - q t_i$, $\ln G = \frac1n \sum_i \ln S_{t_i}$ is Gaussian:

$$
m = \ln S + \frac1n \sum_i \left( g_i - \tfrac12 \sigma^2 t_i \right), \qquad v = \frac{\sigma^2}{n^2} \sum_{i,j} \min(t_i, t_j)
$$

$$
V_{geo} = P(0, t_n) \cdot \varphi \left[ e^{m + v/2} N(\varphi d_1) - K N(\varphi d_2) \right], \qquad d_1 = \frac{m - \ln K + v}{\sqrt v}, \quad d_2 = d_1 - \sqrt v
$$

With a single fixing this is Black-Scholes. As $n \to \infty$, it becomes the continuous Kemna-Vorst formula (vol $\sigma/\sqrt3$).

**Arithmetic average: Lévy approximation (1992).** A sum of lognormals is not lognormal. It is approximated by a lognormal with the same first two moments. With $F_i = S e^{g_i}$:

$$
M_1 = \frac1n \sum_i F_i, \qquad M_2 = \frac{1}{n^2} \sum_{i,j} F_i F_j\, e^{\sigma^2 \min(t_i, t_j)}
$$

$$
V_{Lévy} = P(0, t_n) \cdot \text{Black}\left(M_1, K, \ \Sigma^2 = \ln(M_2 / M_1^2)\right)
$$

The approximation slightly overprices when volatility is high (right tail too fat).

**Monte Carlo with a control variate.** The geometric Asian $Y$, computed on the same paths as the arithmetic $X$, has an exact price $\mathbb{E}[Y]$ and is highly correlated with it:

$$
\hat V = \overline{X} - \beta \left( \overline{Y} - \mathbb{E}[Y] \right), \qquad \beta = \frac{\text{Cov}(X, Y)}{\text{Var}(Y)}
$$

The variance is divided by $1/(1 - \rho_{XY}^2)$, typically several hundreds for an ATM call: for the same accuracy, hundreds of times fewer paths are needed. Antithetic pairs are averaged before $\beta$ is estimated.

**Greeks.** The delta of an Asian call is lower than that of the vanilla, and so is the vega: the average has a reduced effective volatility (about $\sigma/\sqrt3$ in continuous time).

### 11.3 Cliquets

Reset dates $t_0 = 0 < t_1 < \dots < t_n$, period returns $R_i = S_{t_i} / S_{t_{i-1}} - 1$, local floor and cap $f, c$, global floor and cap $F, C$ (each optional):

$$
\text{payoff} = N \cdot \min\left( \max\left( \sum_{i=1}^n \min(\max(R_i, f), c),\ F \right),\ C \right) \quad \text{paid at } t_n
$$

**Without global bounds: closed form.** Under Black-Scholes, $1 + R_i$ is lognormal with mean $\Phi_i = \frac{P(0,t_{i-1})}{P(0,t_i)} e^{-q(t_i - t_{i-1})}$ and variance $\sigma^2 (t_i - t_{i-1})$, independently of the level of $S$. Each period is a forward-start call spread:

$$
\mathbb{E}[\min(\max(R_i, f), c)] = f + C_{Bl}(\Phi_i, 1 + f) - C_{Bl}(\Phi_i, 1 + c)
$$

($C_{Bl}$: undiscounted Black call), hence $V = N\, P(0, t_n) \sum_i \mathbb{E}[\cdot]$. The global floor is an option on the sum: Monte Carlo is needed.

**Greeks.** The payoff depends only on returns: **delta and gamma are zero** under Black-Scholes, and the engine recovers them exactly (numerical zero). Vega is often **negative**: with local caps, more volatility loses more performance on the capped periods than it gains. The chart of the price against volatility shows this profile, sometimes non-monotonic (the global floor itself is long vol).

**Model risk.** The price depends only on **forward volatilities** and the forward smile. Local volatility, calibrated on today's vanillas, produces a forward skew that flattens. Heston keeps a forward skew close to today's skew. The two models reproduce the same vanillas but give different cliquet prices: the classic example of model risk (*Volatility models → Digital, Asian, cliquet* tab).

---

## 12. Variance and volatility swaps

*Files: `qplat/pricers/variance.py`, `api/routers/variance.py`*

### 12.1 The contract

A variance swap pays at expiry $N_{var}\,(\sigma_R^2 - K_{var})$, where $\sigma_R^2$ is the realised variance of daily log returns, annualised and not demeaned (market convention):

$$
\sigma_R^2 = \frac{252}{n} \sum_{i=1}^{n} \ln^2\!\frac{S_i}{S_{i-1}}
$$

Vols are quoted in points (100 σ). The variance notional follows from the vega notional: $N_{var} = N_{vega} / (2 K_{vol})$. Near the strike, one point of realised vol above $K_{vol}$ therefore pays about $N_{vega}$.

The **volatility** swap pays $N_{vega}(\sigma_R - K_{vol})$: a payoff linear in vol, whereas the variance swap is convex.

### 12.2 Fair strike by static replication

For a continuous path, Itô's lemma applied to $\ln S$ gives

$$
\int_0^T \sigma_t^2\, dt = 2 \int_0^T \frac{dS_t}{S_t} - 2 \ln\frac{S_T}{S_0}
$$

The realised variance is therefore a log contract, delta-hedged by the dynamic position $2/S_t$. The log contract decomposes into a strip of out-of-the-money options weighted in $1/K^2$ (Carr and Madan; Demeterfi, Derman, Kamal and Zou, 1999). With $F$ the forward and $P(0,T)$ the discount factor:

$$
K_{var} = \frac{2}{T\, P(0,T)} \left[ \int_0^F \frac{\text{Put}(K)}{K^2}\, dK + \int_F^\infty \frac{\text{Call}(K)}{K^2}\, dK \right]
$$

The fair strike depends only on **today's smile**: no model is involved, provided the paths are continuous.

**Implementation.** The integral is computed in log-moneyness $k = \ln(K/F)$, since $dK/K^2 = e^{-k}\,dk/F$. It spans ±10 ATM standard deviations (4,001 points), with Black prices from the SVI surface (section 15). The page shows the contribution of each strike: puts carry most of the variance (77% on SPY), which puts $\sqrt{K_{var}}$ well above the ATM vol.

**Validation by Heston.** Under Heston, the expected realised variance has a closed form:

$$
\mathbb{E}\left[ \frac{1}{T}\int_0^T v_t\, dt \right] = \theta + (v_0 - \theta)\, \frac{1 - e^{-\kappa T}}{\kappa T}
$$

Replicating the smile produced by Heston recovers this value to within $10^{-4}$ in relative terms (automated test).

### 12.3 Listed strikes: the VIX formula

The CBOE applies the same formula to listed strikes:

$$
\sigma^2 = \frac{2}{T} \sum_i \frac{\Delta K_i}{K_i^2}\, e^{rT}\, Q(K_i) - \frac{1}{T}\left( \frac{F}{K_0} - 1 \right)^2
$$

- $Q(K_i)$ is the mid quote of the out-of-the-money option (average of the call and the put at $K_0$).
- $K_0$ is the first strike below the forward.
- The strip stops after two consecutive zero bids.
- The forward comes from put-call parity: the platform takes the median of the implied forwards within ±10% of spot, more robust to stale quotes on far strikes than the rule of the strike minimising $|C - P|$.

The VIX then interpolates linearly in time the total variances of the two expiries around 30 days, and annualises.

**Validation.** This formula is applied every day to the stored SPY chains and compared with the official VIX (`^VIX`, downloaded with the rates). Over the 35 stored days from 12 October to 4 December 2026, the median gap is 0.48 point, and 31 days out of 35 are within one point; these chains are frozen in `tests/data/vix_spy_chains.json.gz` and the test `test_recomputed_vix_against_the_official_vix_on_stored_spy_chains` recomputes this figure. The remaining gaps come from:
- SPY instead of the S&P 500 index;
- the snapshot time, compared with the VIX close;
- American options instead of European ones.

The listed strip stops where quotes disappear. It therefore slightly underestimates the variance compared with the SVI surface, which extrapolates the wings.

The strike strip walks every listed strike, zero bids included: filtering zero bids out before the loop hid the two consecutive zero bids at which the white paper stops the strip, which then resumed further out.

### 12.4 Volatility swap and convexity

$\sqrt{\cdot}$ is concave, so by Jensen's inequality $\mathbb{E}[\sigma_R] = \mathbb{E}\left[\sqrt{\sigma_R^2}\right] \le \sqrt{\mathbb{E}[\sigma_R^2]} = \sqrt{K_{var}}$. The gap, or **convexity**, depends on the variance of the realised variance: a model is needed.

The page compares several approaches:
- **Black-Scholes** (constant vol): the convexity is almost zero; only daily sampling noise remains.
- **Heston**: the integrated variance $\frac1T\int v\,dt$ is simulated with a full-truncation Euler scheme; the realised variance of daily paths is computed as well.
- **Local volatility**: realised variance of the simulated paths. It must recover the replication, since it reprices every vanilla.

The second-order approximation $\mathbb{E}[\sqrt V] \approx \sqrt{\mathbb{E}V} - \text{Var}(V)/(8\,\mathbb{E}[V]^{3/2})$ is shown for comparison. It degrades when the vol of variance is high.

### 12.5 Value and risks of a seasoned swap

At date $t$, the expected total variance combines the realised part (read from history) and the remaining implied part:

$$
\mathbb{E}[\sigma_R^2] = \frac{t}{T}\, \sigma^2_{R}(0,t) + \frac{T-t}{T}\, K_{var}(t,T), \qquad V_t = P(t,T)\, N_{var} \left( \mathbb{E}[\sigma_R^2] - K_{vol}^2 \right)
$$

The **vega**, per point of implied vol over the remaining life, is $P(t,T)\, N_{var}\, \frac{T-t}{T}\, 2\sigma_{impl}$; at the money and at inception it equals $N_{vega}$. The payoff profile (variance against vol) illustrates the convexity.

### 12.6 Variance risk premium

The VIX of date $t$ is compared with the SPY realised vol over the following 21 sessions, that is what a one-month variance swap struck at $t$ pays. The history covers 2 years.

The page shows:
- the share of days where implied exceeds realised;
- the mean premium in vol points;
- the P&L of selling a monthly variance swap with vega notional 1: $(K^2 - \sigma_R^2)/(2K)$.

The profile is that of a sold insurance policy: a small premium earned almost every month, and large losses in volatility shocks (Carr and Wu, 2009).

---

## 13. Implied volatility smile

*Files: `qplat/analytics/smile.py`, `qplat/data/market.py`*

1. **Expiry selection**: for each target horizon (7, 14, 30, 60, 90, 180, 270, 365 and 545 days), the closest listed expiry is kept.
2. **Time to expiry**: measured to the second, from the snapshot time to 4:00 pm (New York) on expiration day, divided by 365 days.
3. **Price used**: the mid $(bid + ask)/2$ when there is a two-sided quote, otherwise the last traded price.
4. **Filters**: out-of-the-money options only (puts below spot, calls above), moneyness $K/S \in [0.7,\,1.3]$, more than 2 days before expiry.
5. **Inversion**: implied volatility by Brent (section 5.4), with the zero rate $z(T)$ of the curve and the underlying's dividend.
6. **ATM term structure**: for each expiry, the implied volatility of the strike closest to the money.

---

## 14. Heston model (stochastic volatility)

*Files: `qplat/models/heston.py`, `qplat/models/market_models.py`*

### 14.1 Dynamics

$$
\frac{dS_t}{S_t} = \big(f(t) - q\big)\,dt + \sqrt{v_t}\, dW^1_t, \qquad dv_t = \kappa(\theta - v_t)\,dt + \sigma\sqrt{v_t}\, dW^2_t, \qquad d\langle W^1, W^2\rangle_t = \rho\, dt
$$

| Parameter | Role |
|---|---|
| $v_0$ | initial variance ($\sqrt{v_0}$ = short vol) |
| $\theta$ | long-run variance |
| $\kappa$ | mean-reversion speed (half-life $\ln 2 / \kappa$): slope of the term structure |
| $\sigma$ | volatility of variance: smile convexity |
| $\rho$ | spot / variance correlation: $\rho < 0$ creates the downside skew |

The **Feller condition** $2\kappa\theta > \sigma^2$ guarantees that the variance never reaches zero. It is often violated by equity calibrations.

### 14.2 Characteristic function

Write $X_T = \ln(S_T/S_0) - (r - q)T$. In the "little Heston trap" form (Albrecher et al., 2007), which avoids the discontinuities of the complex logarithm:

$$
a = \kappa - \rho\sigma i u, \qquad d = \sqrt{a^2 + \sigma^2 (iu + u^2)}, \qquad g = \frac{a - d}{a + d}
$$

$$
C(u) = \frac{\kappa\theta}{\sigma^2}\left[(a - d)T - 2\ln\frac{1 - g e^{-dT}}{1 - g}\right], \qquad D(u) = \frac{a - d}{\sigma^2}\cdot\frac{1 - e^{-dT}}{1 - g e^{-dT}}
$$

$$
\varphi_T(u) = \mathbb{E}\big[e^{iuX_T}\big] = \exp\big(C(u) + D(u)\, v_0\big)
$$

**Vanishing vol of vol.** $(a - d)/\sigma^2$ is written $A = -(iu + u^2)/(a + d)$, since $a^2 - d^2 = -\sigma^2(iu + u^2)$, and the logarithm as $\ln(1 + w)$ with $w = g(1 - e^{-dT})/(1 - g) = \sigma^2 W$, divided by $\sigma^2$ through $\ln(1+w)/w$ (series $1 - w/2 + w^2/3$ below $10^{-5}$). The direct quotient cancelled to rounding as $\sigma \to 0$ (an error of 2 on a call at $\sigma = 10^{-8}$); this form tends to Black-Scholes.

### 14.3 European price: Lewis formula

$$
C(K) = S e^{-qT} - \frac{\sqrt{SK}\, e^{-(r+q)T/2}}{\pi} \int_0^{\infty} \mathrm{Re}\!\left[e^{iux}\, \varphi_T\!\left(u - \tfrac{i}{2}\right)\right] \frac{du}{u^2 + 1/4}, \qquad x = \ln\frac{S}{K} + (r-q)T
$$

The integral is computed by Gauss-Legendre quadrature (400 nodes) on $[0, U]$, with $U = \sqrt{80 / (v_{min} T)}$ bounded between 100 and 3000. The integrand decays like $e^{-vTu^2/2}$. The characteristic function depends only on $T$: it is evaluated once per expiry for all strikes. Puts follow from put-call parity.

**Checks**: with an almost zero vol of vol and $v_0 = \theta$, the price gives back Black-Scholes to within $10^{-5}$. It also agrees with Heston Monte Carlo simulation.

**Very short expiries.** The integration bound $\sqrt{80/(v_{\min} T)}$ is no longer capped at 3,000 (the cap truncated the integral below $T \approx 10^{-5}$: +58 % on an at-the-money call at $T = 10^{-6}$). Beyond it, the integral is split into panels of 400 nodes: panels growing by a factor 4 from $[0, 2]$ (the peak of $1/(u^2 + 1/4)$), none wider than about fifty periods of $e^{iux}$ for the furthest log-moneyness. Every listed expiry keeps the single panel used for calibration.

### 14.4 Calibration

Points used: the liquid part of the smile, that is expiries of 14 days or more, the region $|\ln(K/S)| \le \max(0.08,\,0.35\sqrt{T})$, and at most 25 options per expiry.

Bounded least squares (Trust Region Reflective) minimise the price errors normalised by the Black-Scholes vega, which are to first order implied volatility errors:

$$
\min_{v_0,\kappa,\theta,\sigma,\rho} \sum_j \left(\frac{V^{Heston}_j - V^{market}_j}{\nu^{BS}_j}\right)^2
$$

Bounds: $v_0, \theta \in [10^{-4}, 1.5]$, $\kappa \in [0.05, 15]$, $\sigma \in [0.01, 3]$, $\rho \in [-0.99, 0.99]$. Starting point: $v_0$ and $\theta$ from the implied vols of the shortest and longest expiries, $\kappa = 2$, $\sigma = 0.6$, $\rho = -0.6$.

**Parameters at a bound.** A parameter that ends within $10^{-4}$ times the width of its interval from a bound is flagged. The optimiser then stopped on the constraint, not at an interior optimum: the market asks for a value outside the allowed domain (for instance $\kappa = 15$ or $\sigma = 3$ on a very volatile stock), and the parameter shown equals the bound. The page says so next to the parameter and in the checks; the calibration is not declared failed for all that, since the volatility error is still measured and shown.

The quality shown (RMSE and maximum error) is the **exact** implied volatility gap after inverting the model prices. On synthetic data, the calibration recovers the parameters to within $10^{-3}$ in relative terms.

### 14.5 Simulation (exotics under Heston)

Full-truncation Euler scheme on $(\ln S, v)$, with 252 steps a year and antithetic variables. Write $v^+ = \max(v, 0)$:

$$
\ln S_{t+\Delta} = \ln S_t + \ln\frac{P(0,t)}{P(0,t+\Delta)} - q\Delta - \tfrac{1}{2}v_t^+\Delta + \sqrt{v_t^+ \Delta}\, Z_1
$$

$$
v_{t+\Delta} = v_t + \kappa(\theta - v_t^+)\Delta + \sigma\sqrt{v_t^+\Delta}\left(\rho Z_1 + \sqrt{1-\rho^2}\, Z_2\right)
$$

**Simulation grid.** Each interval between two observation dates is cut into $\lceil \Delta t \cdot n_{\text{year}} \rceil$ equal steps (same rule for local volatility, section 15.4). The number of steps, hence of draws, does not move when the dates shrink by a day: the theta keeps common random numbers. The former union with a uniform grid added near-duplicate dates and shifted every later draw (theta unstable from one seed to the next).

---

## 15. SVI volatility surface and Dupire local volatility

*File: `qplat/models/svi.py`*

### 15.1 SVI per expiry

Write $k = \ln(K/F_T)$ for the log-moneyness against the forward and $w(k) = \sigma_{imp}^2(k)\,T$ for the total implied variance. Gatheral's "raw" SVI parametrisation:

$$
w(k) = a + b\left(\rho\,(k - m) + \sqrt{(k-m)^2 + s^2}\right)
$$

Each expiry (at least 7 days, at least 6 points, $|k| \le 0.5$) is fitted by least squares on $w$. Penalties, not exact constraints, push towards the absence of arbitrage. They apply on a grid that covers the quoted strikes and the wings that a variance-swap replication integrates, i.e. $|k| \le \max(0.5,\ 10\,\sigma_{ATM}\sqrt T)$: a fit constrained only near the money can put its minimum outside the data and produce an absurd wing (a 67% variance strike for a 24% ATM vol).

- **Positivity**: $a + b\,s\sqrt{1 - \rho^2} \ge 0$.
- **Butterfly** (positive risk-neutral density), with Durrleman's function:

$$
g(k) = \left(1 - \frac{k\, w'}{2w}\right)^2 - \frac{w'^2}{4}\left(\frac{1}{w} + \frac{1}{4}\right) + \frac{w''}{2} \ \ge 0
$$

- **Wings**: $b\,(1 + |\rho|) \le 2$. This is Lee's (2004) bound: total variance cannot grow faster than $2|k|$ in the wings; beyond it, the smile is compatible with no distribution of $S_T$ (Lee's moment formula).
- **Calendar**: $w_{T_{i+1}}(k) \ge w_{T_i}(k)$ on $|k| \le 0.5$. Expiries are fitted by increasing maturity, each constrained to stay above the previous one. The constraint does not apply to the extrapolated wings, where a poorly quoted short expiry would drag every later one.

The remaining violations are measured and shown on $|k| \le 0.5$ (SVI tab of the Models page).

### 15.2 Interpolation between expiries

The total variance is interpolated linearly in $T$ at fixed $k$, which preserves the absence of calendar arbitrage. Before the first expiry and after the last, the implied volatility is extended flat.

### 15.3 Dupire local volatility

Local volatility is the unique function $\sigma_{loc}(S, t)$ such that $dS/S = (r - q)\,dt + \sigma_{loc}\,dW$ reproduces every European price. In total variance (Gatheral, *The Volatility Surface*, eq. 1.10):

$$
\sigma_{loc}^2(k, T) = \frac{\partial w / \partial T}{g(k, T)}
$$

$w'$ and $w''$ are analytic in SVI, and $\partial w/\partial T$ comes from the interpolation between expiries. Where $g \le 0$ or $\partial w / \partial T \le 0$ (arbitrage), local volatility is undefined and is NaN.

### 15.4 Simulation under local volatility

$\sigma_{loc}$ is precomputed on a grid of 60 maturities × 81 moneyness points ($k \in [-1, 1]$), interpolated bilinearly. Arbitrage holes are filled with the implied volatility, and values are bounded between 1% and 300%. Euler scheme on $\ln S$ with 252 steps a year:

$$
\ln S_{t+\Delta} = \ln S_t + \ln\frac{P(0,t)}{P(0,t+\Delta)} - q\Delta - \tfrac{1}{2}\sigma_{loc}^2\Delta + \sigma_{loc}\sqrt{\Delta}\, Z, \qquad \sigma_{loc} = \sigma_{loc}\!\left(\ln\frac{S_t}{F_t},\, t\right)
$$

**Check**: a flat surface gives back a flat local volatility, and Monte Carlo under local volatility reprices the surface's vanillas to within 1.5% in implied vol (relative gap measured on a SPY surface from 15 to 85 days, strikes from 0.95 to 1.05 times the forward, 200,000 paths). Local volatility is read on a $k$ grid refined near the money (step 0.0025 on $|k| \le 0.3$): with a 0.025 step, linear interpolation of a convex smile overpriced short vanillas by 2 to 5%.

### 15.5 Exotics: model comparison

The same product (barrier with daily monitoring, autocall) is priced under three assumptions:
- **Black-Scholes**, with the surface's ATM implied vol at the product's maturity;
- calibrated **Heston**;
- **local volatility**.

The three models agree on ATM vanillas. The price gap between them therefore measures the **model risk** due to the smile and to the volatility dynamics. An autocall with a low protection is usually overpriced by a flat vol, which ignores the downside skew.

The same comparison exists for the digital (with, in addition, the "BS + smile slope" price and the Lewis formula under Heston), the Asian and the cliquet (section 11).

### 15.6 Surface history

Each day, the last usable snapshot of the option chains (section 22) is fitted with SVI, using that day's rate curve. What is kept:
- the **constant-maturity ATM vol** (1, 3, 6 and 12 months), read at the forward ($k = 0$) on the interpolated surface;
- the **3-month skew**: $\sigma(K/F = 0.9) - \sigma(K/F = 1.1)$ at 91 days. It is positive when puts are dearer than calls, the usual case for equities;
- the **slope** of the term structure: 1-year ATM vol minus 1-month ATM vol. It turns negative in periods of stress, when short-dated vol shoots up;
- a **grid** of the surface: 17 points of $K/F$ (0.80 to 1.20) × 9 maturities (14 days to 18 months). A cell beyond the last expiry quoted that day stays empty: there is no extrapolation. A day whose expiries do not go beyond 3 months (a partial download) is skipped.

The page shows these series, and the surface in 3D on a past date or its change since that date. The computation runs at each option refresh (table `vol_surface_history`). The history goes back as far as the stored option snapshots, since the refresh keeps one a day beyond a week.

**Check**: on synthetic chains priced with a known smile, the ATM vol and the skew are recovered to within 0.3 point.

A day whose only snapshot has no two-sided quote (pre-market download: last trades only) is not a market observation: it is skipped.

---

## 16. Portfolio and risk management

*Files: `qplat/risk/portfolio.py`, `api/routers/portfolio.py`*

### 16.1 Positions and valuation

Position types: equities, European or American options, barriers, digitals, Asians, cliquets, autocalls, bonds, index futures, CDS, caps and floors, EUR/USD FX options, variance swaps. Maturities are entered as dates and converted to ACT/365F at the valuation date.

Each position is valued with the appropriate pricer:

| Type | Pricer |
|---|---|
| European option | Black-Scholes |
| American option | 200-step CRR tree |
| Barrier | closed form (BGK if monitoring is discrete) |
| Digital | Black-Scholes closed form |
| Asian | Monte Carlo with control variate (arithmetic), closed form (geometric), 20,000 paths |
| Cliquet | Monte Carlo, 20,000 paths |
| Autocall | Monte Carlo, 20,000 paths |
| Bond | discounting on the curve |
| Future | cost of carry, with a value equal to $(F - F_{entry})$ × notional |
| Cap / floor | caplets in Black-76 or Bachelier on the currency's curve (section 21.1); ATM strike frozen when added; quantity = notional |
| Variance swap | realised variance since inception (history) + fair strike of the remaining life replicated on the SVI surface (section 12.5); quantity = vega notional |
| FX option | Garman-Kohlhagen at the position's smile vol (ATM, RR and BF entered) at the strike; underlying EUR/USD; quantity = EUR notional |
| CDS | bootstrap of the position's spread curve, then ISDA legs (section 20); quantity = notional, positive for a protection buyer |

**Market data**: last price, dividend, the currency's curve. The volatility is the SVI surface's ATM vol at the position's maturity when the underlying has listed options, otherwise the one-year realised vol.

**Seasoned products.** An Asian or a cliquet started before the valuation date already has observed fixings. They are read from the price history in the database: last close on or before the fixing date. If the history is missing, the current spot is used.
- **Asian**: past fixings enter the average. The geometric formula, the Lévy approximation and Monte Carlo average over the contract's $n$ fixings, of which $n_{past}$ are already known.
- **Cliquet**: completed periods are accrued (sum of locally bounded returns). The running period has a frozen reference level, the price at the last reset; at inception it is the initial level set when the position was added. Once started, the cliquet therefore has a non-zero delta, whereas it has a zero delta before it starts.
- Once every fixing is known, the value is the payoff, with no sensitivity left.

For theta, a fixing that falls during the one-day shift is fixed at today's spot.

**Expiry and cash flows of the day.** An option, digital, barrier or FX option that expires on the valuation date is worth its payoff at today's spot (intrinsic value, delta of 0 or ±1); for a barrier, the knocked-in or knocked-out state is read on today's spot, as the closed-form formula does before expiry. An option that expired the day before or earlier is worth nothing in the book (it is settled). A bond no longer counts in its price a flow paid on the valuation date: that flow is received, and the P&L explain counts it as such (section 16.5).

**Seasoned caps.** The schedule is built on the contract dates. Caplets whose payment is past are ignored. The running period's caplet has already been fixed, but SOFR / Euribor fixings are not stored: it is valued at its intrinsic value, with the fixing approximated by the curve rate up to its payment date.

**FX options.** FX risk is kept apart from equity risk. The EUR/USD delta of FX options is shown separately from the delta cash (which stays the equivalent equity exposure), EUR/USD does not enter the historical VaR and does not take the equity spot shocks. It has its own shocks of ±2, 5 and 10%, which revalue the FX options and, consistently, the conversion into euros of every dollar position: a shock $x$ multiplies EUR/USD by $1 + x$ and the USD → EUR conversion rate by $1/(1 + x)$. The vol shock of the stress tests shifts the ATM vol of the position's quoted smile. Rho adds up the sensitivities to the USD and EUR rates, since rate shocks shift both curves. The vega of caps is expressed per 1% of lognormal vol or 1 bp of normal vol, depending on the model.

**Variance swaps.**
- **Strike**: by default, today's fair strike for the whole period, frozen when added.
- **Delta**: zero.
- **Gamma**: each daily return $r$ adds $10^4 r^2 / T$ variance points. The P&L of a 1% move is therefore $N_{var}/T$ (discounted), an exactly quadratic term that enters the historical VaR as a gamma.
- **Vega**: per point of implied vol over the remaining life. The vol shock of the stress tests shifts the remaining implied vol; the spot shock does not revalue the swap (frozen surface), its realised variance effect goes through gamma.
- **Theta**: the change in value over a day without any move, with the surface unchanged in time to maturity. That day's implied variance is not realised: the variance buyer pays this carry.
- **Before the start date**: the implied variance is the forward variance between the start $t_1$ and maturity $t_2$, $\sigma^2_{fwd} = \big(\sigma^2(t_2)\,t_2 - \sigma^2(t_1)\,t_1\big)/(t_2 - t_1)$. No return is counted yet: gamma is zero, and theta only brings the start date closer.

Amounts are converted to **euros**, with the latest EUR/USD rate stored in the database. Positions are saved in the SQLite table `positions` (contract terms in JSON, entry price per unit).

### 16.2 Aggregated sensitivities

For a position of quantity $Q$ and multiplier $M$, with $fx$ the exchange rate to the euro:

$$
\Delta_{cash} = \Delta\, S\, Q M \cdot fx, \qquad \Gamma_{1\%} = \tfrac{1}{2}\, \Gamma\, (0.01\, S)^2\, Q M \cdot fx
$$

$\Gamma_{1\%}$ is the P&L of the gamma term for a 1% move of the underlying. Vega is given per vol point, theta per day, rho per 1% of rate, and DV01 for bonds and CDS. Aggregates are shown by underlying, by book and by instrument type.

**CDS positions.**
- **CS01**: change for +1 bp on the whole spread curve.
- **Jump-to-default**: P&L if the issuer defaults immediately, $\pm N(1-R) - V$.
- **Theta**: value one day later with unchanged spread and rate curves (roll-down), plus the premium paid over the day, $\mp N\,c/360$. The value shown does not contain the accrued premium: it is a cash flow, counted in the actual P&L (section 16.5).
- **Rho**: IR01 × 100.

These measures are aggregated, together with the worst single default and the net protection notional. A CDS position keeps its spread curve in its parameters. It is updated from the position list. The entry price is kept, so the effect of spreads widening or tightening shows up in the P&L.

### 16.3 Stress tests

Each scenario is a **full revaluation** of the book:

- **Equity × volatility grid**: relative shocks on every equity underlying (EUR/USD excluded) from −20% to +20%, crossed with absolute vol shocks from −5 to +10 points.
- **Rate shocks**: parallel shifts of ±50 and ±100 basis points, applied to every curve. For CDS, quoted spreads are kept and the default curve is re-bootstrapped.
- **Credit spread shocks**: shifts of −25, +25, +50, +100 and +200 bp of every CDS curve, with full revaluation.
- **FX shocks**: EUR/USD from −10% to +10%, which revalue the FX options and the conversion into euros of dollar positions.

Under a vol shock, the ATM vol of an FX option's smile has the same 1% floor as the equity vols. A position valued in the base case that cannot be revalued under a shock is left out of that scenario's P&L and listed under the grid, with the shock and the error. It is never counted at zero, which would show the loss of its whole value.

The historical VaR covers only the equity underlyings; FX goes through its own shocks. There is no public history of CDS spreads: credit risk is therefore measured by the spread shocks and the jump-to-default.

### 16.4 Value at Risk and Expected Shortfall (1 day)

**Historical VaR.** The actual daily returns are replayed, on the dates common to every underlying of the book (about 2 years). The P&L of each scenario $s$ is approximated to second order (delta-gamma):

$$
\text{P\&L}_s = \sum_{i} \left[\Delta_{cash,i}\, r_{i,s} + \tfrac{1}{2}\,\Gamma_i S_i^2\, r_{i,s}^2\right]
$$

$$
\text{VaR}_\alpha = -\,\text{quantile}_{1-\alpha}(\text{P\&L}), \qquad \text{ES}_\alpha = -\,\mathbb{E}\big[\text{P\&L} \mid \text{P\&L} \le -\text{VaR}_\alpha\big]
$$

**Parametric VaR (delta-normal).** With $\Sigma$ the covariance matrix of returns on the same history:

$$
\text{VaR}_\alpha = z_\alpha \sqrt{\Delta_{cash}^\top\, \Sigma\, \Delta_{cash}}, \qquad z_{95\%} = 1.645, \quad z_{99\%} = 2.326
$$

The VaR covers equity risk. Rate and volatility risks are measured by the stress tests.

### 16.5 P&L explain

The full revaluation at the previous close is compared with the latest price, decomposed for each position:

$$
\text{P\&L} = \underbrace{\Delta_{cash}\, r}_{\text{delta}} + \underbrace{\Gamma_{1\%}\left(\frac{r}{1\%}\right)^2}_{\text{gamma}} + \underbrace{\Theta \cdot \text{days}}_{\text{theta}} + \text{residual}
$$

The actual P&L is the change in value **plus the cash received** between the two dates: bond coupons and redemptions, CDS premium ($\mp N\,c \cdot \text{days}/360$). Without them, a coupon date would read as a loss of the coupon. Theta counts the same flows over one day.

A small residual validates the sensitivities. A large residual signals higher-order effects or a market jump.

**Simplifications**: the "missed coupons" state of autocalls already alive is not tracked; volatility and rates are assumed unchanged in the P&L explain.

---

## 17. Portfolio allocation

*Files: `qplat/allocation/estimation.py`, `qplat/allocation/optimize.py`, `qplat/allocation/backtest.py`, `api/routers/allocation.py`*

### 17.1 Data

The universe is the platform's: stocks, ETFs and indices, with about 2 years of daily closes. Returns are computed in **euros**. A dollar asset seen by a European investor is worth $P_{EUR} = P_{USD} / \text{EURUSD}$: its return includes the currency risk. Only dates where every asset trades are kept. Everything is annualised with 252 days.

### 17.2 Estimation and estimation error

**Ledoit and Wolf (2004) covariance.** The sample covariance $S$ is shrunk towards a target $F = m I$, where $m$ is the average variance. The intensity is estimated from the data:

$$
\hat\Sigma = \delta^* F + (1 - \delta^*) S, \qquad \delta^* = \min\left(1, \frac{\hat b^2}{\hat d^2}\right), \quad \hat d^2 = \frac{\|S - F\|^2}{p}, \quad \hat b^2 = \frac{1}{n^2 p}\sum_t \|x_t x_t' - S\|^2
$$

The resulting matrix is always positive definite, and $\delta^*$ decreases as the number of observations grows.

**James-Stein expected returns (Jorion, 1986).** The means are shrunk towards the common mean $\bar\mu$:

$$
\hat\mu_{JS} = w\, \bar\mu \mathbf{1} + (1 - w)\, \hat\mu, \qquad w = \min\left(1, \frac{p - 2}{n\,(\hat\mu - \bar\mu\mathbf 1)' \hat\Sigma^{-1} (\hat\mu - \bar\mu \mathbf 1)}\right)
$$

On 2 years of data, $w = 1$: the gaps between mean returns cannot be told apart statistically. This is the main reason for the poor performance of "naive" mean-variance (Michaud, 1989).

### 17.3 Optimisation problem

$$
\max_w \; \mu' w - \frac{\gamma}{2} w' \Sigma w - \lambda_1 \|w\|_1 - \lambda_2 \|w\|_2^2 - \frac{c}{h}\, \|w - w_0\|_1
$$

$$
\text{s.t.} \quad \mathbf 1' w = 1, \qquad -s_{max} \le w_i \le w_{max}
$$

- **γ**: risk aversion.
- **$\lambda_1$, $\lambda_2$**: elastic-net penalties (LASSO and ridge).
- **$c$**: proportional cost. It is amortised over the holding period $h$ (in years) to be comparable with an annual return.
- **$w_0$**: the current portfolio (1/N by default).

The non-differentiable terms are smoothed by splitting the variables: $w = u - v$ and $w - w_0 = b - s$, with $u, v, b, s \ge 0$. This gives a quadratic programme solved by SLSQP, with exact gradients. Unneeded variables are dropped: $v$ in long-only, $(b, s)$ without costs.

**Closed-form results used as tests**, with no constraint other than the budget:

$$
w_{GMV} = \frac{\Sigma^{-1}\mathbf 1}{\mathbf 1'\Sigma^{-1}\mathbf 1}, \qquad w^* = w_{GMV} + \frac{1}{\gamma}\left( \Sigma^{-1}\mu - \frac{\mathbf 1'\Sigma^{-1}\mu}{\mathbf 1'\Sigma^{-1}\mathbf 1}\Sigma^{-1}\mathbf 1 \right), \qquad \sigma^2(\bar\mu) = \frac{a\bar\mu^2 - 2b\bar\mu + c}{ac - b^2}
$$

with $a = \mathbf 1'\Sigma^{-1}\mathbf 1$, $b = \mathbf 1'\Sigma^{-1}\mu$, $c = \mu'\Sigma^{-1}\mu$.

**Efficient frontier.** The minimum variance is found for a grid of target returns, from the minimum-variance portfolio to the highest attainable return. The page overlays three frontiers:
- the unconstrained frontier (closed form);
- the frontier with bounded short sales;
- the long-only frontier.

**Tangency portfolio** (maximum Sharpe): the best point of the grid, refined by a golden-section search on the target return.

**Risk contributions**: $RC_i = w_i (\Sigma w)_i / w'\Sigma w$, which sum to 1. **Effective number of assets**: $1/\sum w_i^2$.

### 17.4 LASSO and elastic-net

In long-only, $\|w\|_1 = \mathbf 1' w = 1$ is constant: the L1 penalty changes nothing. The no-short-selling constraint then acts as a regularisation by itself (Jagannathan and Ma, 2003). With short sales, the L1 penalty reduces the gross exposure and sets weights exactly to zero (Brodie et al., 2009).

The LASSO tab plots the regularisation path of the minimum-variance portfolio:
- the covariance is estimated on the first 60% of the days;
- the volatility is measured on the following 40%;
- as a function of $\lambda_1$, it tracks the number of assets, the gross exposure and the in-sample and out-of-sample volatilities.

This is the bias-variance trade-off: the in-sample vol rises with $\lambda_1$, while the out-of-sample vol first falls, then rises again.

### 17.5 Out-of-sample backtest

The backtest is *walk-forward*. At each rebalancing $t$ (every 21 days by default), the rule sees only the returns of the $W$ days strictly before $t$; a test checks there is no look-ahead. The weights then drift with prices. The costs $c \sum_i |w_i^{new} - w_i^{drift}|$ are charged at each rebalancing.

The strategies compared are:
- **1/N**;
- **long-only minimum variance** (Ledoit-Wolf, capped weights);
- **mean-variance** with sample means and short sales;
- **long-only mean-variance** with shrinkage;
- **elastic-net minimum variance** with shorts;
- **cost-penalised mean-variance**.

The measures are the annualised return, volatility, Sharpe ratio (3-month EUR rate), maximum drawdown, turnover and cumulative costs.

The result reproduces DeMiguel, Garlappi and Uppal (2009):
- 1/N is hard to beat;
- mean-variance at sample means with shorts accumulates huge turnover and high volatility;
- minimum variance gives the lowest volatility;
- constraints, shrinkage and cost penalties reduce estimation error and turnover.

With 2 years of history the sample is still short: the gaps are indicative.

---

## 18. Research: volatility-managed portfolios

*Files: `qplat/research/vol_managed.py`, `api/routers/research.py`*

### 18.1 Data

The daily factors of the Kenneth French data library are downloaded once a week into the `factor_returns` table:
- market (Mkt-RF), size (SMB) and value (HML), since July 1926;
- momentum, since November 1926;
- profitability (RMW) and investment (CMA), since July 1963;
- risk-free rate.

Monthly returns are obtained by compounding daily returns. A month's realised variance is the sum of squared deviations of daily returns from their monthly mean:

$$
RV_t = \sum_{d \in t} \left( f_d - \bar f_t \right)^2
$$

### 18.2 The strategy (Moreira and Muir, 2017)

$$
f^\sigma_{t+1} = \frac{c}{RV_t}\, f_{t+1}
$$

The exposure in month $t+1$ is inversely proportional to the realised variance of month $t$. Two versions are offered:
- **As in the paper**, $c$ is chosen on the whole sample so that $f^\sigma$ has the same volatility as $f$.
- **In real time**, $c_t$ uses only the past: ratio of the standard deviations of $f$ and $f/RV$ over an expanding window, after 10 years of history. On a sub-period (a decade, for instance), $c_t$ keeps all the history before month $t$, not only the months of the window.

Two robustness options are added:
- a leverage cap;
- costs proportional to the change in exposure, $|w_t - w_{t-1}|$.

### 18.3 The test

$$
f^\sigma_{t+1} = \alpha + \beta f_{t+1} + \varepsilon_{t+1}
$$

Standard errors are Newey-West (6 lags, Bartlett kernel). The **appraisal ratio** $\alpha / \sigma_\varepsilon$ (annualised) measures the Sharpe gain from combining $f$ and $f^\sigma$:

$$
SR_{new}^2 = SR_{f}^2 + \left(\frac{\alpha}{\sigma_\varepsilon}\right)^2
$$

A positive alpha means the strategy expands the mean-variance frontier. As a robustness check, the alpha against the three Fama-French factors is computed too.

**Replication.** On 1926-2015 (the paper's sample), the market factor gives α = 4.9% a year, β = 0.60 and an appraisal ratio of 0.33, as in Table I of Moreira and Muir. These three figures are recomputed by the test suite on the monthly panel of the market factor frozen in `tests/data/ff_mkt_rf_monthly_1926_2015.csv` (1,074 months, July 1926 to December 2015). The effect is strong on the market, momentum and profitability, weak or absent on size and investment.

### 18.4 Why it works

Months are sorted into quintiles of the previous month's realised variance. From the calmest quintile to the most turbulent:
- next month's volatility rises sharply, because volatility is persistent;
- the mean return does not rise in proportion.

The mean / variance ratio, which sets the optimal exposure $w^* = \mu / (\gamma \sigma^2)$ of a mean-variance investor, therefore falls with past volatility. Cutting exposure after a turbulent month follows this rule. The strategy also avoids part of the crashes, which come in periods that are already volatile: 1929-1932, 2008, and the 2009 momentum crash.

### 18.5 Limits

- **Real-time constant.** The alpha falls sharply when $c$ is estimated without looking ahead (Cederburg, O'Doherty, Wang and Yan, 2020).
- **Leverage.** The exposure exceeds 10 times the factor after very calm months. Capping it reduces the alpha.
- **Implementation.** The market is tradable (futures), but the long-short factors are theoretical portfolios, with no transaction costs or short-selling constraints.
- **Stability over time.** The alpha varies a lot from one decade to the next (chart by decade).

---

## 19. Applied theory: replication, hedging, stochastic calculus, P and Q, short rate, predictive regression

*Files: `qplat/theory/replication.py`, `qplat/theory/hedging.py`, `qplat/theory/stochastic.py`, `qplat/theory/measures.py`, `qplat/theory/vasicek.py`, `qplat/theory/predictive.py`, `api/routers/theory.py`*

### 19.1 Replication on the binomial tree

At each period, the stock moves from $S$ to $uS$ or $dS$, and the bank account is multiplied by the gross rate $R$. At each node, the option is replicated by $\Delta$ shares and $B$ in the bank:

$$
\Delta = \frac{V_u - V_d}{S_u - S_d}, \qquad B = \frac{V_u - \Delta S_u}{R}, \qquad V = \Delta S + B = \frac{\pi V_u + (1-\pi) V_d}{R}, \qquad \pi = \frac{R - d}{u - d}
$$

The risk-neutral probability $\pi$ exists and lies between 0 and 1 if and only if $d < R < u$. Otherwise the tree is rejected, because there is an arbitrage. Under $\pi$, $\mathbb E_Q[S_1/S_0] = R$: the stock earns the risk-free rate.

**Checks** on the textbook example ($S_0 = 100$, $u = 1.2$, $d = 0.8$, $R = 1.05$, put $K = 110$, all tested):
- **One period**: $P_0 = 10.714$, $\Delta = -0.75$, $B = 85.714$.
- **Two periods**: $P_0 = 11.820$; at the intermediate nodes, $(\Delta, B) = (-0.2917, 40)$ and $(-1, 104.762)$.
- **Path probabilities**: $Q(S_2 = 96) = 2 \times 0.625 \times 0.375 = 0.46875$, and the direct valuation $\sum Q \times \text{payoff} / R^N$ gives back the induction price.
- **Self-financing**: the portfolio set at the parent node is worth exactly the option at each child node. The page shows it for every node.
- **Convergence**: with $u = e^{\sigma\sqrt{\Delta t}}$ and $d = 1/u$, the tree converges to Black-Scholes.

**Market maker.** The market maker sells at the ask, keeps the margin (ask − price) and rebalances along a chosen path. Each purchase or sale of shares is funded by the bank account, and the hedge pays the client exactly at expiry, whatever the path.

### 19.2 Dynamic delta hedging

An option is sold at the Black-Scholes price with the implied vol $\sigma_i$, then hedged $N$ times. The underlying follows a geometric Brownian motion under the real-world probability: drift $\mu$ and realised vol $\sigma_r$, with exact simulation. Cash earns $r$ and the shares held receive the dividend.

- **Drift independence.** With $\sigma_r = \sigma_i$, the mean P&L is zero whatever $\mu$, up to the discretisation error. The price is the cost of replication; Girsanov changes the drift, not the volatility.
- **Hedging error.** It decays in $1/\sqrt N$, because the quadratic variation $(dS)^2 = \sigma^2 S^2 dt$ becomes deterministic. Derman and Kamal's approximation:

$$
\text{sd}(\text{P\&L}) \approx \sqrt{\pi/4}\; \mathcal V\, \sigma / \sqrt N
$$

where $\mathcal V$ is the vega. The gap with the simulation is below 10% (automated test).

- **Gamma against theta.** Over one step, the short hedged position earns

$$
\tfrac12\, \Gamma S^2 \left( \sigma_i^2\, dt - \left(\tfrac{dS}{S}\right)^2 \right)
$$

If $\sigma_r \ne \sigma_i$:
- hedged with the delta at the implied vol, the position has a path-dependent P&L, with mean $\approx \tfrac12 \int \Gamma S^2 (\sigma_i^2 - \sigma_r^2)\, dt$;
- hedged with the delta at the realised vol, it locks in $BS(\sigma_i) - BS(\sigma_r)$, with less dispersion (Carr, 2005; Ahmad and Wilmott, 2005).

### 19.3 On real data

Every month, an at-the-money 21-day SPY call is sold. Its price is set at the day's VIX (30-day implied vol of the S&P 500). It is then hedged every day with the actual closes, at the USD rate and with SPY's dividend. The monthly P&L:
- has a 0.99 correlation with the gamma-theta forecast;
- wins most months, because the realised vol is usually below the VIX;
- loses in turbulent months.

This is the variance risk premium of section 12.6, weighted by gamma.

### 19.4 Stochastic calculus, checked numerically

Classic stochastic-calculus results are recomputed on thousands of exactly simulated Brownian paths: $\Delta B = \sqrt{\Delta t}\, Z$.

- **Scaling.** $B_t \sim N(0, t)$: the paths stay in the band $\pm 1.96\sqrt t$ with probability 95%.
- **Total variation.** $\mathbb E\left[\sum |\Delta B_i|\right] = N \sqrt{T/N}\, \mathbb E|Z| = \sqrt{2NT/\pi} \to \infty$. The paths have no finite length, so the Riemann-Stieltjes integral does not apply.
- **Quadratic variation.** $\sum (\Delta B_i)^2 \to T$, with variance $2T^2/N \to 0$: the rule $(dB)^2 = dt$.
- **Evaluation point.** The left-point sum $L_N = \sum B_{t_i} \Delta B_i$ tends to $\tfrac12 B_T^2 - \tfrac12 T$ (zero expectation: the Itô integral is a martingale). The right-point sum $R_N$ tends to $\tfrac12 B_T^2 + \tfrac12 T$ (expectation $T$), since $R_N - L_N = \sum (\Delta B_i)^2$. Itô's lemma recovers it: $d(B^2) = 2B\,dB + dt$.
- **Martingales.** $B_t$, $B_t^2 - t$ and $e^{\lambda B_t - \lambda^2 t/2}$ have a constant expectation. $B_t^2$ and $e^{\lambda B_t}$ drift, with $\mathbb E[e^{\lambda B_t}] = e^{\lambda^2 t/2}$ (the Laplace transform of the normal law).

### 19.5 Girsanov and importance sampling

With $Y = dQ/dP = \exp(\theta B_T - \tfrac12\theta^2 T)$, we have $\mathbb E_P[Y] = 1$ and, under $Q$, $B_T \sim N(\theta T, T)$: the density is the density under $P$ multiplied by $Y$. The possible paths do not change, only their weights; the drift moves, not the volatility. The page checks $\mathbb E_P[Y] \approx 1$ and $\mathbb E_P[Y B_T] = \theta T$.

**Application.** The theorem is read the other way round: we simulate under a measure where the rare event becomes typical, then correct by $dP/dQ$ (section 7.3). The page compares plain Monte Carlo and importance sampling on a far out-of-the-money call, put or digital:
- the exact price, the variance reduction and the convergence;
- the standard error as a function of $\theta$. It is smallest near $\theta^*$ and rises beyond, when a few weights become huge.

### 19.6 Real-world P and risk-neutral Q on a real stock

**Two lognormals, one vol.** Under $P$, $\ln S_T \sim N\big(\ln S_0 + (\mu - q - \tfrac12\sigma^2)T,\ \sigma^2 T\big)$; under $Q$, $\mu$ is replaced by $r$. Girsanov shifts the drift by $\lambda = (\mu - r)/\sigma$, the market price of risk, and leaves $\sigma$ unchanged: both laws use the at-the-money implied vol of the maturity. For a lognormal, $\text{mode} = e^{m - s^2} < \text{median} = e^{m} < \text{mean} = e^{m + s^2/2}$, with $m$ and $s^2$ the mean and variance of $\ln S_T$. Under $Q$, the mean is the forward $S_0 e^{(r-q)T}$.

**The market's $Q$ (Breeden-Litzenberger, 1978).** With $C(K) = D\,\mathbb E_Q[(S_T - K)^+]$:
$$Q(S_T \le K) = 1 + \frac{1}{D}\frac{\partial C}{\partial K}, \qquad q(K) = \frac{1}{D}\frac{\partial^2 C}{\partial K^2}.$$
Call prices come from the SVI surface (section 15) on a uniform grid of 2,001 strikes, from $F e^{-12\sigma\sqrt T}$ to $F e^{6\sigma\sqrt T}$, and the derivatives are taken by central finite differences. Checks shown: mass of the density, $\mathbb E_Q[S_T]$ against the forward (gap of the order of 0.01% on SPY), negative mass (butterfly arbitrage), mass outside the grid. The skew fattens the left tail: at the same ATM vol, $Q(S_T < 0.8\,S_0)$ at 3 months is about 6% for SPY, against 1.5% for the lognormal. To keep the mean at the forward, the median and the mode move up above the spot.

**The expected return $\mu$.** Three possible sources:
- CAPM: $\mu = r + \beta \cdot \text{premium}$, with $\beta$ estimated against SPY on the history and the market premium equal to the arithmetic mean of the Fama-French market factor since 1926 (about 7.8% a year);
- the stock's history: $\hat\mu = 252\,\overline{\Delta \ln S} + \tfrac12\hat\sigma^2 + q$, with standard error $\hat\sigma/\sqrt{\text{years}}$, about 12 points for SPY over two years. This is why CAPM is the default;
- a free value.

The page also overlays the empirical law: the historical returns over the horizon, in overlapping windows that are therefore highly correlated.

**Fan and pricing kernel.** The 5%, 50% and 95% quantiles are plotted by horizon under $P$, under lognormal $Q$ and under the market's $Q$. The ratio $q/p$ is the state-price density up to the discount factor. For two lognormals it equals $\exp(-\lambda W_T - \tfrac12\lambda^2 T)$, decreasing in $S_T$ when $\mu > r$. With the smile it is much steeper on the left, and its non-monotonic shape around the spot is the *pricing kernel puzzle* (Jackwerth, 2000).

**Tests.** On a flat smile, Breeden-Litzenberger gives back the lognormal (density within $10^{-5}$, distribution function within $10^{-5}$, mean equal to the forward). Also tested: the mode < median < mean order and the closed forms, a shift of every quantile by $e^{(\mu - r)T}$ between $P$ and $Q$, the fatter left tail under a skew with the mean unchanged, the decreasing kernel when $\mu > r$, and the standard error of $\hat\mu$ on 40 simulated years.


### 19.7 Short rate: Ornstein-Uhlenbeck and Vasicek

*File: `qplat/theory/vasicek.py`*

**The process.** The short rate follows $dr = \kappa(\theta - r)\,dt + \sigma\, dW$: it is pulled back towards $\theta$ at speed $\kappa$. Its law is Gaussian:

$$
\mathbb E[r_t] = \theta + (r_0 - \theta)e^{-\kappa t}, \qquad \text{Var}(r_t) = \frac{\sigma^2}{2\kappa}\left(1 - e^{-2\kappa t}\right)
$$

The stationary law is $N(\theta, \sigma^2/2\kappa)$ and the half-life of a deviation from the mean is $\ln 2 / \kappa$.

**Data.** 3-month rates over decades, downloaded once a week into the `short_rates` table:
- USD: 3-month Treasury bills since 1990, published by the US Treasury (simple yield, converted to a continuous rate $\ln(1 + 0.25\,y)/0.25$);
- EUR: 3-month zero rate of the ECB AAA curve since 2004 (already continuous).

The sample is the last observation of each month (default), of each week, or every day.

**Estimation by regression.** Sampled at step $\Delta t$, the process is exactly an AR(1):

$$
r_{t+\Delta t} = a + b\, r_t + \varepsilon, \qquad b = e^{-\kappa \Delta t}, \quad a = \theta(1 - b), \quad \text{Var}(\varepsilon) = \frac{\sigma^2 (1 - b^2)}{2\kappa}
$$

Ordinary least squares give $\hat a$, $\hat b$ and the residual standard deviation, hence $\hat\kappa = -\ln \hat b / \Delta t$, $\hat\theta = \hat a / (1 - \hat b)$ and $\hat\sigma$. The standard errors of $\hat\kappa$ and $\hat\theta$ come from the delta method; the half-life interval is the image of the 95% interval on $b$. If $\hat b \ge 1$, no pull-back is detected and the process is not estimated.

**Small-sample bias.** The slope $\hat b$ is biased downwards, by about $-(1 + 3b)/n$ (Kendall, 1954), so $\hat\kappa$ overstates the pull-back. The page shows it by Monte Carlo: 400 paths of the same length are simulated exactly with the estimated parameters taken as the truth, and $\kappa$ is re-estimated on each one. On monthly US rates since 1990, $\hat\kappa \approx 0.12$ (a 6-year half-life), but the 95% interval of the half-life runs from 3 to 52 years and the simulated mean of $\hat\kappa$ exceeds the true value by almost half. Corrected for the Kendall bias, the slope is almost exactly 1: the mean reversion of rates is barely identifiable. This is the same bias as Stambaugh's (1999) for predictive regressions on a persistent variable.

**Instability.** The parameters are re-estimated from several start dates. Since 2009, rates start at zero and end around 4 to 5%: the slope exceeds 1 and no pull-back appears. $\theta$ and the half-life change completely from one monetary-policy regime to the next.

**Vasicek curve (1977).** Under the risk-neutral measure, the price of a zero-coupon bond is affine in $r$:

$$
P(t, t+\tau) = A(\tau)\, e^{-B(\tau)\, r_t}, \qquad B(\tau) = \frac{1 - e^{-\kappa\tau}}{\kappa}, \qquad \ln A(\tau) = \left(\theta - \frac{\sigma^2}{2\kappa^2}\right)(B - \tau) - \frac{\sigma^2 B^2}{4\kappa}
$$

The zero rate $-\ln P/\tau$ starts at $r$ and tends to $\theta - \sigma^2/(2\kappa^2)$; the instantaneous forward is $f(0,t) = \mathbb E_Q[r_t] - \tfrac12 \sigma^2 B(t)^2$ (convexity).

**P against Q.** Girsanov changes the drift, not the volatility: $\sigma$ is the one from the time series. Two curves are compared with today's market zero curve (section 3), with $r_0$ equal to the 3-month zero rate:
- **under P**, with the historical $\kappa$ and $\theta$: the curve that rate expectations alone would give, with no risk premium;
- **under Q**, with $(\kappa_Q, \theta_Q)$ calibrated by least squares on 11 pillars from 3 months to 30 years (several starting points, because a small $\kappa$ and a large $\theta$ offset each other).

In November 2026 on the dollar, the calibration gives $\kappa_Q \approx 0.11$, close to the historical $\kappa$, but $\theta_Q \approx 6\%$ against $\theta \approx 2\%$; the fit error is 9 bp. The difference between the 10-year yields under Q and under P, about 160 bp, is the model's term premium. The page also plots the market's one-month forwards, Vasicek's, and the law of the short rate under P (expectation and 5% and 95% quantiles), as well as the probability of a negative rate.

**Limits.** Two constant parameters do not reproduce the curve exactly (Hull-White makes $\theta$ time-dependent for that). The Gaussian model allows negative rates (Cox-Ingersoll-Ross replaces $\sigma$ with $\sigma\sqrt r$). A single factor moves all rates together: slope and curvature never move independently.

**Tests.** Moments of the exact simulation, parameters recovered by the regression on a long simulated series, no pull-back on a rising series, slope bias in line with Kendall, limits of the zero rate ($r_0$ at 0, $\theta - \sigma^2/2\kappa^2$ at infinity, average of the expected path when $\sigma \to 0$), forward equal to $-\partial_t \ln P$, zero-coupon price equal to the Monte Carlo of $\mathbb E[e^{-\int r}]$, exact calibration round trip, probability of a negative rate.

### 19.8 Predictive regression and the Stambaugh bias

*File: `qplat/theory/predictive.py`*

**The system.** A predictive regression explains the next period's return with a variable known today, which is itself persistent:

$$
r_{t+1} = \alpha + \beta\, x_t + u_{t+1}, \qquad x_{t+1} = \mu + \rho\, x_t + v_{t+1}, \qquad \gamma = \frac{\text{Cov}(u, v)}{\text{Var}(v)}
$$

In continuous time, this is a stock whose drift depends on an Ornstein-Uhlenbeck factor: $d\ln X = (a + bY - \tfrac12\sigma_X^2)\,dt + \sigma_X\, dB^X$ and $dY = \theta(\bar Y - Y)\,dt + \sigma_Y\, dB^Y$, with $d\langle B^X, B^Y\rangle = \varrho\, dt$. Sampled every $\Delta t$, this model gives exactly the system above, with $\rho = e^{-\theta\Delta t}$ and $\beta = b\,(1 - e^{-\theta\Delta t})/\theta$. Both shocks share the increments of $B^Y$, hence a non-zero covariance even when $\varrho = 0$ (`continuous_to_discrete`, integrals in closed form, checked against a fine simulation).

**The bias.** In small samples, $\hat\rho$ is biased downwards by about $-(1 + 3\rho)/n$ (Kendall, 1954). Since $u = \gamma v + \eta$ with $\eta$ independent of $v$, the error on $\rho$ carries over to $\beta$ (Stambaugh, 1999):

$$
\mathbb E[\hat\beta - \beta] = \gamma\, \mathbb E[\hat\rho - \rho] \approx -\gamma\, \frac{1 + 3\rho}{n}
$$

With a valuation ratio, $\rho$ is close to 1 and the shock correlation close to −1 (a price rise lowers $D/P$ in the same month): $\gamma < 0$, so $\hat\beta$ is biased upwards, towards "predictability". The t-statistic is no longer normal and rejects $\beta = 0$ too often.

**Corrections.**
- Stambaugh: $\hat\beta - \hat\gamma\,(-(1 + 3\hat\rho)/n)$.
- Amihud and Hurvich (2004): $\hat\rho^c = \hat\rho + (1 + 3\hat\rho)/n + 3(1 + 3\hat\rho)/n^2$ (capped at 0.9999), corrected residuals $v^c_{t+1} = x_{t+1} - \hat\mu^c - \hat\rho^c x_t$, then a regression of $r_{t+1}$ on $x_t$ and $v^c_{t+1}$. The coefficient on $x_t$ is $\hat\beta^c$, with standard error $\sqrt{\widehat{\text{Var}}(\hat\beta^c) + \hat\phi^2 (1 + 3/n + 9/n^2)^2\, \widehat{\text{Var}}(\hat\rho)}$, where $\hat\phi$ is the coefficient on $v^c$.
- Bootstrap under the null: 2,000 histories where $x$ follows its corrected AR(1) and the return is its mean plus a residual; the $(u, v)$ pairs are drawn together to keep their correlation. The p-value is the share of histories whose $\hat\beta$ exceeds the observed one.

**Simulator.** The page simulates 4,000 samples (2,000 beyond 600 observations) with $\beta = 0$, unit-variance shocks, and a chosen persistence $\rho$, correlation and size $n$. It shows the $(\hat\rho - \rho, \hat\beta)$ scatter around the line of slope $\gamma$, the distribution of the OLS and Amihud-Hurvich t-statistics, and the actual false-positive rate at the 5% level. With $\rho = 0.98$, a correlation of −0.95 and 240 months, the OLS t exceeds 1.645 in 19% of cases; after correction, 6%.

**Dividend yield (Shiller's data).** Monthly S&P composite index since 1871 (price, 12-month dividends), downloaded once a week from shillerdata.com into the `shiller_monthly` table. Return $r_{t+1} = \ln\big((P_{t+1} + D_{t+1}/12)/P_t\big)$, predictor $x_t = \ln(D_t/P_t)$. Shiller's prices are monthly averages of closes, which adds a little autocorrelation to returns. Results in November 2026:

| Since | n | $\hat\rho$ | corr(u, v) | $\hat\beta$ | t | Estimated bias | $\hat\beta^c$ | Corrected t |
|---|---|---|---|---|---|---|---|---|
| 1871 | 1,868 | 0.9978 | −0.97 | −0.0002 | −0.08 | +0.0020 | −0.0021 | −1.07 |
| 1927 | 1,196 | 0.9974 | −0.97 | +0.0017 | 0.66 | +0.0031 | −0.0006 | −0.24 |
| 1950 | 920 | 0.9971 | −0.98 | +0.0053 | 2.07 | +0.0042 | +0.0026 | 1.02 |
| 1990 | 440 | 0.9918 | −0.99 | +0.0074 | 1.22 | +0.0087 | −0.0004 | −0.07 |

Since 1950 the classic regression looks significant (t = 2.07), but the estimated bias is 80% of the coefficient; the bootstrap gives a p-value of 0.18 and an actual 5% t threshold of 2.53. Since 1990 the bias exceeds the coefficient itself.

**Sentiment score.** The same regression with, as $x_t$, the average Claude score (section 23) of the headlines usable before the 4 pm New York close (a headline published later counts for the next session), and as $r_{t+1}$ the next session's log return: SPY for the pooled news on SPY, QQQ, AAPL, MSFT and NVDA, or a single name's own return. The score can be smoothed by an exponential average (3- or 10-session half-life), restarted after every coverage gap; smoothing makes it persistent and therefore exposed to the bias. Only pairs of consecutive sessions that are both covered are used, and the estimation needs at least 10 pairs. Scoring, interrupted from 21 October to 23 November 2026 (credit exhausted, section 22.3), was caught up in one go; at the end of November 2026 the sample holds 26 to 29 pairs of sessions depending on the series. With so little data, and after trying six series and three smoothings, a significant coefficient (AAPL, negative β: overreaction then reversal the next day) remains to be confirmed out of sample; the page says so.

**Tests.** Simulated bias in line with Stambaugh's formula, slope $\gamma$ of the $(\hat\rho - \rho, \hat\beta)$ scatter, no bias when the shocks are independent (and a 5% test size), over-rejection of the OLS t and correct size for Amihud-Hurvich, corrections on a single sample, bootstrap p-values under the null and under true predictability, exact mapping from continuous time to the discrete system against a fine Euler scheme.

---

## 20. Credit: CDS and the Merton model

*Files: `qplat/credit/cds.py`, `qplat/credit/merton.py`, `api/routers/credit.py`*

### 20.1 Default curve

Default is the first jump of a Poisson process with intensity $\lambda(t)$, piecewise constant between pillars $T_1 < \dots < T_n$ (and constant beyond the last one):

$$
Q(t) = \mathbb{P}(\tau > t) = \exp\left( -\int_0^t \lambda(s)\, ds \right)
$$

**Credit triangle**: with a constant intensity, $s \approx \lambda (1 - R)$.

### 20.2 The two legs of a CDS

Premium $c$ paid quarterly (ACT/360 basis, schedule built backwards from maturity), recovery $R$, discount curve $P(0,t)$:

$$
\text{Protection} = (1 - R) \int_0^T P(0,t)\, dF(t), \qquad F = 1 - Q
$$

$$
\text{RPV01} = \sum_k \alpha_k\, P(0,t_k)\, Q(t_k) \;+\; \underbrace{\int_0^T \alpha(t)\, P(0,t)\, dF(t)}_{\text{accrued premium paid on default}}
$$

The integrals are computed on a weekly grid that includes every payment date and pillar. On each sub-interval, $\lambda$ and the forward rate $f$ are constant, and the ISDA Standard Model formula is exact:

$$
\int_a^b \lambda\, P(t) Q(t)\, dt = \frac{\lambda}{\lambda + f} \left[ P(a)Q(a) - P(b)Q(b) \right]
$$

**Par spread**: $s = \text{Protection} / \text{RPV01}$.

**Upfront.** Since the 2009 Big Bang, a CDS trades with a standard coupon (100 bp for investment grade, 500 bp for high yield). The difference is settled at inception: $U = \text{Protection} - c \cdot \text{RPV01}$, positive if the protection buyer pays.

### 20.3 Bootstrap

We start from the quoted par spreads for $T_1 < \dots < T_n$. $\lambda_j$ is solved sequentially (Brent) on the segment $(T_{j-1}, T_j]$ so that the CDS of maturity $T_j$ reprices its spread, the previous segments being already fixed. Each quoted spread is repriced within $10^{-12}$. A curve that is too inverted would require a negative intensity: it is rejected.

There is no free source of CDS spreads. The platform therefore offers typical curves (A, BBB, BB, B, distressed), free input, and the curve implied by the Merton model (section 20.6).

**Failure diagnosis.** When a spread finds no intensity, the message says why: survival already zero before that tenor, inverted curve (even a zero intensity gives too high a spread), or spread too high for the recovery rate (even an intensity of 20 a year falls short: too few survivors on the segment, or $1 - R$ too small).

### 20.4 Risks of a position

Value for the protection buyer: $N(\text{Protection} - c \cdot \text{RPV01})$; for the seller, the opposite.

| Measure | Definition |
|---|---|
| CS01 | change in value for +1 bp on every quoted spread, curve re-bootstrapped ($\approx N \cdot \text{RPV01} \cdot 10^{-4}$) |
| IR01 | +1 bp on the rate curve, quoted spreads unchanged (re-bootstrap) |
| Recovery +1% | quoted spreads unchanged: a higher recovery implies a higher intensity |
| Jump-to-default | $\pm N(1 - R) - V$: P&L if the issuer defaults immediately |
| 1-day carry | $\mp N c / 360$ |

The rec01 switches to a backward difference when $R + 1\,\%$ makes the bootstrap impossible (recovery close to 1 or high spreads). The page's "CS01 ≈ RPV01 × notional × 1 bp" check is made on the par contract: off par, the sensitivity of the fixed coupon adds to it and the gap is not an error.

### 20.5 Merton model (1974)

The asset value $V$ follows a geometric Brownian motion with volatility $\sigma_V$. The debt is a zero-coupon with face value $D$ at horizon $T$, and default occurs if $V_T < D$. The equity is therefore a call on the assets:

$$
E = V N(d_1) - D e^{-rT} N(d_2), \qquad d_{1,2} = \frac{\ln(V/D) + (r \pm \sigma_V^2/2) T}{\sigma_V \sqrt T}
$$

$$
\sigma_E E = N(d_1)\, \sigma_V V \qquad \text{(Itô's lemma)}
$$

**Calibration.** $E$ (price × number of shares) and $\sigma_E$ (1-year ATM implied vol from the SVI surface when it exists, otherwise 1-year realised vol) are observed. The two equations are solved for $(V, \sigma_V)$ by least squares, in log variables normalised by $E$, with a tolerance of $10^{-14}$.

**Default point.** The annual balance sheet is downloaded every week (Yahoo Finance) and converted into the quote currency if needed. By default, the KMV convention is used: $D$ = short-term debt + ½ long-term debt. Total debt or a free value are also possible. A line missing from the balance sheet (empty on Yahoo) counts as 0; if total debt is missing, it is the sum of the other two.

**Outputs:**

$$
\text{DD} = d_2, \qquad \text{PD}^{\mathbb Q} = N(-d_2), \qquad B = V - E = D e^{-rT} - \text{Put}(V, D)
$$

$$
s = -\frac1T \ln\frac{B}{D e^{-rT}}, \qquad R_{impl} = \frac{\mathbb{E}^{\mathbb Q}[V_T \mid V_T < D]}{D} = \frac{V e^{rT} N(-d_1)}{D\, N(-d_2)}
$$

**Term structure.** With $V$ and $\sigma_V$ fixed, the default probability and the spread are recomputed for debt of varying maturity $T$.

**Sensitivities.**
- Spread as a function of equity vol.
- Spread as a function of the share price, with debt unchanged: this is the equity / credit link, the basis of capital-structure arbitrage.
- Change in spread for a 1% fall in the share price.

In the last two, the share price moves because $V$ moves, at fixed $\sigma_V$ and $D$: $E(V') = E'$ is solved by Brent on $[E',\, E' + D e^{-rT}]$, since $V - De^{-rT} \le E(V) \le V$. Equity vol is no longer an input: $\sigma_E = N(d_1)\sigma_V V/E$ rises when the share price falls (leverage effect). Recalibrating at constant $\sigma_E$ would lower $\sigma_V$ with the share price. The sensitivity would then be too small (+0.19 bp instead of +0.98 bp for $E = D$, $\sigma_E = 40\%$, 5 years), or even of the wrong sign once $D/E \ge 3$.

### 20.6 From structural to CDS

The Merton survival $Q(T) = N(d_2(T))$ is sampled every quarter. A piecewise-constant intensity is derived from it, then par CDS spreads with a market recovery (usually 40%, distinct from the model's implied recovery). This curve can be sent to the CDS pricer.

**Non-decreasing survival.** When $V < D$, $N(d_2(T))$ can rise with $T$: in the long run, the asset drift lifts $V$ back above $D$. For example, with $E = 100$, $D = 300$ and $\sigma_E = 40\%$, the model PD is 53% at 3 months and 39% at 10 years. This is not a survival function, and no positive intensity reproduces it. The curve then keeps the running minimum of the survival, with zero intensity where it rises. The engine emits a `MertonSurvivalWarning`. The page shows the largest gap in default probability between the CDS curve and the model, and the maturity where it occurs.

**Credit implied vol.** If an observed 5-year CDS is entered, Brent finds the equity vol $\sigma_E$ for which Merton gives back that spread.

**Known limit.** For a large, lightly indebted company, Merton gives near-zero spreads, especially at short maturities. The asset process is continuous: a firm 9 standard deviations from its default point cannot reach it within a year. Observed spreads are much higher: this is the *credit spread puzzle*. The classic extensions add:
- a barrier that can be crossed at any time (Black-Cox);
- an uncertain default point (CreditGrades);
- jumps in asset value.

### 20.7 Unwinding an existing CDS

*File: `qplat/credit/unwind.py`*

After the trade, the par spread $S(t)$ of the remaining maturity drifts away from the coupon $c$. For the protection buyer:

$$
\text{MTM}_{clean} = (S(t) - c)\,\text{RPV01}(t), \qquad \text{MTM}_{dirty} = \text{MTM}_{clean} - \text{accrued premium}
$$

For a CDS traded at par, $c = S(0)$: this is the formula $(S(t) - S(0)) \times \text{RPV01}$. The clean value restarts accruing today, and the accrued premium is settled apart, undiscounted.

**P&L attribution.** With $V(T, S)$ the clean value at maturity $T$ under the spread curve $S$, $\tau$ the elapsed time and $\text{RPV01}_0$ the RPV01 at the remaining maturity under the entry curve, total P&L is $V(T-\tau, S_t) - V(T, S_0)$ plus carry. It splits exactly:

| Effect | Formula (buyer) |
|---|---|
| Carry | $-c\,\tau \times 365/360$ (premiums paid and accrued, not capitalised) |
| Roll-down | $V(T-\tau, S_0) - V(T, S_0)$ |
| Spread, first order | $(S(t) - S_{roll}) \times \text{RPV01}_0$ |
| Spread, convexity | $V(T-\tau, S_t) - V(T-\tau, S_0)$ minus the first order |

Today's rate curve is used at both dates: the rate effect is not measured.

**Unwind or offsetting trade.** Taking the opposite position at $S(t)$ cancels the protection legs and leaves a stream $S(t) - c$ until default or maturity. Its expectation is the unwind value, but the amount received depends on the default time.

**Portfolio positions.** Each CDS held is unwound on its own spread curve. Price P&L starts from the entry price, carry from the date added. The entry curve is not kept, so there is no roll-down / spread split.

### 20.8 CDS-bond basis

*File: `qplat/credit/basis.py`*

$$
\text{basis} = S_{CDS}(T) - \text{bond spread}
$$

Three measures of the spread, for a bond with dirty price $B$ and cash flows $CF_i$:
- **z-spread** $z$ (continuous): $\sum_i CF_i\, P(0,t_i)\, e^{-z t_i} = B$;
- **par asset swap**: $(B_{risk\text{-}free} - B) / (100 \times A)$, with $A$ the risk-free annuity, quarterly ACT/360;
- **PECS** (par-equivalent CDS spread): the CDS intensity curve is multiplied by the factor $k$ that reprices $B$, and the par CDS spread of that curve is computed. There is no solution if $B$ exceeds the risk-free price or falls below the recovery value.

Price implied by the CDS curve (recovery of a fraction $R$ of face, accrued coupon lost):

$$
B_{CDS} = \sum_i CF_i\, P(0,t_i)\, Q(t_i) + 100\,R \int_0^T P(0,t)\, dF(t)
$$

The PECS is the most like-for-like comparison: its basis is zero when $B = B_{CDS}$. The z-spread and the asset swap then still show a gap, since they ignore recovery and use different conventions.

**Package.** Buy the bond and protection of notional $N$ at the par spread. On default at $\tau$, $100R + (1-R)N$ is received; flows are discounted at the curve plus a funding cost. Two hedges:
- $N = 100$: default pays back 100, whatever the recovery;
- $N = (B - 100R)/(1-R)$: zero gain on immediate default, for the assumed recovery.

A par CDS is worth zero. Without funding cost, the expected package gain is therefore exactly the cheapness $B_{CDS} - B$, whatever $N$.

**Limits.** No cheapest-to-deliver option, repo, counterparty risk or holidays. Spreads and prices are user inputs. The discount curve is the government curve.

---

## 21. Rate and FX options

*Files: `qplat/pricers/capfloor.py`, `qplat/fx/options.py`, `qplat/fx/smile.py`, `api/routers/caps_fx.py`*

### 21.1 Caps and floors

A cap of maturity $T$ and frequency $f$ is a series of caplets on the periods $(t_{i-1}, t_i]$, with $t_i = i/f$. The first period, already fixed today, is excluded. The simple forward rate is read from the curve:

$$
F_i = \frac{1}{\tau_i} \left( \frac{P(0, t_{i-1})}{P(0, t_i)} - 1 \right), \qquad \tau_i = t_i - t_{i-1}
$$

Caplet $i$ is an option on $L_i$, fixed at $t_{i-1}$ and paid at $t_i$.

**Black-76** (lognormal rate):

$$
\text{Caplet}_i = N \tau_i P(0,t_i) \left[ F_i N(d_1) - K N(d_2) \right], \qquad d_{1,2} = \frac{\ln(F_i/K) \pm \sigma^2 t_{i-1}/2}{\sigma \sqrt{t_{i-1}}}
$$

**Bachelier** (normal rate, usable with zero or negative rates; vol in basis points):

$$
\text{Caplet}_i = N \tau_i P(0,t_i) \left[ (F_i - K) N(d) + \sigma_n \sqrt{t_{i-1}}\, n(d) \right], \qquad d = \frac{F_i - K}{\sigma_n \sqrt{t_{i-1}}}
$$

Floorlets are the corresponding puts.

**Parity**: cap − floor = payer swap $= \sum_i N \tau_i P(0,t_i)(F_i - K)$. The **ATM** strike is the forward swap rate of the same periods, $S = \dfrac{P(0,t_1) - P(0,t_n)}{\sum_i \tau_i P(0,t_i)}$; at that strike, cap and floor are worth the same.

**Running premium**: premium divided by the annuity $\sum_i N \tau_i P(0,t_i)$.

**Implied flat vol**: the single vol that reprices the whole cap, found by Brent. This is the usual market quote.

**Greeks**:
- **DV01**: change for a +1 bp parallel shift of the curve, vol unchanged; **gamma** is the second difference over ±1 bp.
- **Vega**: per 1% of lognormal vol or 1 bp of normal vol.
- **Theta**: every date brought one day closer.

The caplet table gives, for each one, the contribution, the delta per 1 bp of forward and the vega.

**Limits.**
- Cap vols are not published for free: they are entered by hand.
- Forwards come from government curves (Treasury, ECB), not from SOFR / €STR swap curves.

**Periods.** Caplets are on periods of $1/f$ counted back from the maturity, $t_i = T - (n - i)/f$; a maturity that is not a multiple of the period leaves a short first period $[0, t_1]$, the one already fixed (2.5 years annual: caplets on 1.5-2.5, not a single 15-month rate). The cap, swaption, CMS and Hull-White pricers accept a rate (float) as well as a curve.

### 21.2 FX options: Garman-Kohlhagen

The underlying is the price of one unit of **foreign** currency in **domestic** currency (EUR/USD: foreign EUR, domestic USD). The foreign rate plays the role of a dividend:

$$
V = \varphi \left[ S e^{-r_f T} N(\varphi d_1) - K e^{-r_d T} N(\varphi d_2) \right], \qquad F = S e^{(r_d - r_f) T}
$$

$r_d$ and $r_f$ are the USD and EUR zero-coupon rates at expiry. Forward points $(F - S) \times 10^4$ follow from covered interest parity, with no cross-currency basis.

**Greeks** (closed forms, checked by finite differences):
- **Delta**: spot delta $\varphi e^{-r_f T} N(\varphi d_1)$, forward delta $\varphi N(\varphi d_1)$, and premium-adjusted delta, equal to the spot delta minus $V/S$.
- **Gamma, vega, vanna and volga**, the last two being the cross sensitivities that drive the smile.
- **Theta**.
- **Two rhos**: domestic $\varphi K T e^{-r_d T} N(\varphi d_2)$ and foreign $-\varphi S T e^{-r_f T} N(\varphi d_1)$.

### 21.3 The delta-quoted FX smile

For each expiry, the FX market quotes three numbers.
- **ATM**: the vol of the delta-neutral straddle, with strike $K_{ATM} = F e^{\sigma_{ATM}^2 T / 2}$ (the call and put deltas cancel).
- **25Δ risk reversal**: $RR = \sigma_{25C} - \sigma_{25P}$, the skew of the smile.
- **25Δ market butterfly** (*broker fly*): a single vol $\sigma_{ATM} + BF_{mkt}$ prices the strangle whose strikes are the 25 deltas at that vol.

**Strike of a delta** (spot delta, not premium-adjusted):

$$
K = F \exp\left( -\varphi N^{-1}\!\left(\varphi\, \Delta\, e^{r_f T}\right) \sigma \sqrt T + \tfrac12 \sigma^2 T \right)
$$

Beyond one year, the forward delta is used, without the $e^{r_f T}$ factor.

**Smile butterfly** (Clark, 2011). The market butterfly is not the smile average $(\sigma_{25C} + \sigma_{25P})/2 - \sigma_{ATM}$. Brent finds the smile butterfly $BF_s$ such that:
- the pillars are $\sigma_{25C/P} = \sigma_{ATM} + BF_s \pm RR/2$, at their own 25-delta strikes;
- the smile they define exactly reprices the market strangle.

### 21.4 Vanna-Volga interpolation

With the three pillars $K_1 < K_2 = K_{ATM} < K_3$ (Castagna and Mercurio, 2007), the price of a call of strike $K$ is the Black-Scholes price at the ATM vol, corrected by the market overprice of the three pillar options:

$$
C(K) = C_{BS}(K, \sigma_{ATM}) + \sum_{i=1}^{3} x_i(K) \left[ C_{BS}(K_i, \sigma_i) - C_{BS}(K_i, \sigma_{ATM}) \right]
$$

The weights $x_i(K)$ solve the $3 \times 3$ system that matches the vega, vanna and volga of the pillar portfolio with those of the option at $K$. The vol shown is the implied vol of that price. The first-order approximation is a Lagrange interpolation of the three vols in $\ln K$; it is plotted for comparison and departs from it in the wings.

**Risk-neutral density**: $q(K) = e^{r_d T} \partial^2 C / \partial K^2$, by finite differences on the Vanna-Volga prices. A negative density would signal a butterfly arbitrage.

**Option priced on the smile.** For a strike given by a delta, the strike and the vol depend on each other: we iterate to the fixed point. The **smile effect** is the difference between the premium at the smile vol and the premium at the ATM vol.

**Limit.** ATM, RR and BF quotes are not published for free. The ATM vol starts from EUR/USD's 1-year realised vol; the risk reversal and the butterfly are entered by hand.

### 21.5 Swaptions

*Files: `qplat/pricers/swaption.py`, `api/routers/swaptions.py`*

A European swaption expiring at $T$ gives the right to enter a swap $[T_0, T_n]$ at the fixed rate $K$. Dates follow the currency's calendar (section 2.4): start 2 business days after exercise, *modified following* payments, fixed leg in 30/360 (EUR) or ACT/360 (USD).

$$
A(t) = \sum_i \delta_i P(t, T_i), \qquad S(t) = \frac{P(t,T_0) - P(t,T_n)}{A(t)}
$$

On a single curve, $S$ is a martingale when $A$ is the numeraire. The payer is therefore worth $N A(0)\, \mathbb{E}^A[(S_T - K)^+]$, computed with Black-76 or Bachelier. Parity: payer − receiver $= N A(0)(S_0 - K)$.

**Cash settlement.** The payoff uses an annuity that only depends on the swap rate, paid at $T_0$:

$$
c(S) = \sum_{i=1}^{n} \frac{1/m}{(1 + S/m)^i}
$$

- **Market formula**: $N P(0,T_0)\, c(S_0)\, \mathbb{E}[(S_T-K)^+]$. It treats $c$ as a numeraire, which it is not.
- **Consistent value**: $N A(0)\, \mathbb{E}^A\!\left[(a S_T + b)\, c(S_T)\, (S_T - K)^+\right]$, where $P(T,T_0)/A(T) = a S_T + b$ is the linear swap-rate model. $b = 1/\sum_i \delta_i$, and $a$ is such that $a S_0 + b = P(0,T_0)/A(0)$. The integral is computed by Gauss-Legendre, split at the strike.

The gap is small for short options and grows with the expiry and the swap tenor.

**Black or normal vol.** The rule $\sigma_N \approx \sigma_B F$ only holds at the money and for small $\sigma_B\sqrt T$. The page solves the exact vol at each strike.

**Greeks.** DV01 and gamma by shifting the curve, vol held; vega per 1% of Black vol or 1 bp of normal vol; delta $\phi N(\phi d)$, the forward swap notional that hedges the rate move.

**Caps and swaptions in one model.** Black assumes lognormal forwards for caps and a lognormal swap rate for swaptions. But $S_0 = \sum_i w_i F_i$: the two assumptions are incompatible. The forwards are simulated together (Libor market model) under the $T_0$-forward measure:

$$
\frac{dF_i}{F_i} = \sigma_i \left[ \sum_{j \le i} \frac{\rho_{ij}\, \sigma_j \tau_j F_j}{1 + \tau_j F_j}\, dt + dW_i \right], \qquad \rho_{ij} = e^{-\beta |i-j|}
$$

Log-Euler scheme with a predictor-corrector drift and antithetic draws. The implied vol of each swaption follows, compared with Rebonato's approximation (frozen weights):

$$
\sigma_S \approx \frac{\sqrt{\sum_{i,j} w_i w_j F_i F_j\, \rho_{ij}\, \sigma_i \sigma_j}}{\sum_i w_i F_i}
$$

**In the portfolio**, the swaption is worth zero after its expiry: the swap resulting from exercise is not booked.

**Limits.** Vols are user inputs, one vol per option (no smile), government curve instead of OIS and swap curves.

### 21.6 SABR smile

*Files: `qplat/models/sabr.py`, `api/routers/sabr.py`*

The forward follows a power-of-$F$ local volatility, multiplied by a stochastic volatility:

$$
dF_t = \alpha_t F_t^{\beta}\, dW_t, \qquad d\alpha_t = \nu\, \alpha_t\, dZ_t, \qquad d\langle W, Z\rangle_t = \rho\, dt
$$

**Hagan's formula** (Hagan, Kumar, Lesniewski and Woodward, 2002) for the Black vol of an option of strike $K$ and expiry $T$:

$$
\sigma_B(K) = \frac{\alpha}{(FK)^{\frac{1-\beta}{2}}\Big[1 + \frac{(1-\beta)^2}{24}\ln^2\frac{F}{K} + \frac{(1-\beta)^4}{1920}\ln^4\frac{F}{K}\Big]}\cdot\frac{z}{x(z)}\cdot\Big[1 + \Big(\frac{(1-\beta)^2\alpha^2}{24(FK)^{1-\beta}} + \frac{\rho\beta\nu\alpha}{4(FK)^{\frac{1-\beta}{2}}} + \frac{2-3\rho^2}{24}\nu^2\Big)T\Big]
$$

$$
z = \frac{\nu}{\alpha}(FK)^{\frac{1-\beta}{2}}\ln\frac{F}{K}, \qquad x(z) = \ln\frac{\sqrt{1 - 2\rho z + z^2} + z - \rho}{1 - \rho}
$$

Near the money, $z/x(z) \to 1 - \rho z/2$. Shifted SABR (negative rates) replaces $F$ and $K$ by $F + s$ and $K + s$.

**Market practice.**
- $\beta$ is fixed: $\beta$ and $\rho$ both create skew, calibrating them together is ill-posed.
- $\alpha$ is backed out from the ATM vol: it is the smallest positive root of the cubic obtained with $K = F$ (West, 2005). It is kept only if it is also the root of smallest modulus. When $\rho\nu T$ is large, the two small roots become complex. The only real root left is then spurious (EUR 10 × 10, $\nu = 1$, $\rho = -0.85$: $\alpha = 1.87$ instead of 0.06, negative Hagan vols). The engine therefore refuses: no $\alpha$ reproduces this ATM vol within Hagan's expansion.
- $\rho$ and $\nu$ are fitted on the wings.

The role of $\beta$ is mostly dynamic (backbone): with $\beta = 0$, the normal vol barely moves when the forward rises; with $\beta = 1$, it is the Black vol that stays fixed.

**Calibration.** Least squares on Black vols, $\beta$ fixed, three starting points. On equities, the page calibrates SABR on one expiry of the stored option chain (out-of-the-money options, $|\ln K/F| \le \max(0.1, 0.5\sqrt T)$) and compares it with the SVI slice of the same expiry.

**Laboratory (rates).** From typed parameters (no free source publishes swaption vols), the page shows:
- the smile in normal and Black vol, and the effect of each parameter at equal ATM vol;
- the backbone for $\beta = 0$, $0.5$ and $1$;
- a comparison variant without an $\alpha$ (for example $\beta = 1$ at 25 years) is left empty and marked "no α"; the rest of the page is shown;
- the density $\partial^2 C/\partial K^2$ (Breeden-Litzenberger);
- a Monte Carlo of the true dynamics (exact lognormal $\alpha$, $F$ by Euler, absorbed at 0 if $\beta < 1$), which measures the formula's error.

**Limits.** The approximation degrades far from the money and at long expiries, up to producing a negative density in the low wing: a butterfly arbitrage. The page flags it. The arbitrage-free PDE variant (Andreasen and Huge's ZABR) is the subject of section 21.8.

**Swaptions.** In the swaption pricer (section 21.5), the "SABR" model takes the ATM normal vol and $(\beta, \rho, \nu)$. Each strike is priced with Black at $\sigma_B(K)$; the Greeks are computed with the vol frozen at the strike.

### 21.7 CMS and convexity adjustments

*Files: `qplat/pricers/cms.py`, `api/routers/cms.py`*

A rate paid on a date that is not its natural numeraire's is not a martingale under the payment measure: its expectation departs from the forward by a **convexity adjustment**. It is computed by **static replication** on the smile (Breeden-Litzenberger): for any twice-differentiable $g$,

$$
\mathbb{E}[g(S)] = g(S_0) + \int_{K<S_0} g''(K)\,\mathrm{Put}(K)\,dK + \int_{K>S_0} g''(K)\,\mathrm{Call}(K)\,dK
$$

with undiscounted options under the forward's own measure. In particular $\mathrm{Var}(S) = 2\int_{K<S_0}\mathrm{Put}\,dK + 2\int_{K>S_0}\mathrm{Call}\,dK$. The integrals use Simpson's rule (2,001 points), cut at $S_0 + 10\,\sigma_N\sqrt T$ (normal or SABR smile) or at 8 log standard deviations (Black).

**Libor in arrears.** The rate $L$ of the period $[T, T+\tau]$ paid at $T$ instead of $T+\tau$ is worth $V = P(0,T+\tau)\,\tau\,\mathbb{E}^{T+\tau}[L(1+\tau L)]$. Under Black:

$$
V = P(0,T)\,\tau\,F\,\frac{1 + \tau F e^{\sigma^2 T}}{1 + \tau F}
$$

On another smile, $\mathbb{E}[L^2]$ is replicated; the rate paid at the start of the period is $F + \tau\,\mathrm{Var}(L)/(1 + \tau F)$.

**CMS coupon.** The swap rate $S$ fixed at $T$ and paid at $T_p$. Under the annuity measure, with the **linear terminal swap-rate model** (Hagan, 2003) $P(T,T_p)/A(T) \approx aS + b$, where $b = 1/\sum\delta_i$ and $aS_0 + b = P(0,T_p)/A(0)$:

$$
\mathbb{E}^{T_p}[S] = \frac{A(0)}{P(0,T_p)}\,\mathbb{E}^A\big[S(aS+b)\big] = S_0 + \frac{A(0)\,a}{P(0,T_p)}\,\mathrm{Var}^A(S)
$$

Under Bachelier, $\mathrm{Var}^A(S) = \sigma_N^2 T$ and the adjustment is in closed form. CMS caplet and floorlet of strike $K$, per unit of notional and accrual:

$$
V_{\mathrm{cap}} = A(0)\Big[(aK+b)\,C(K) + 2a\int_K^{\infty} C(x)\,dx\Big], \qquad V_{\mathrm{floor}} = A(0)\Big[(aK+b)\,P(K) - 2a\int_{-\infty}^{K} P(x)\,dx\Big]
$$

and $V_{\mathrm{cap}} - V_{\mathrm{floor}} = P(0,T_p)\,(\mathbb{E}^{T_p}[S] - K)$ whatever the smile. The smile is flat normal, flat Black or SABR anchored on the ATM normal vol (section 21.6); the page compares the three at the same ATM price. SABR fattens the right wing, hence the adjustment: this is Hagan's "conundrum", a price that depends on options far out of the money. At long maturities and with vol of vol, the integral no longer really converges and depends on the cut-off.

**CMS spread options.** Option on $S_1 - S_2$ (for instance CMS 10y − CMS 2y). Each CMS-adjusted rate is computed first, then Bachelier on the spread:

$$
\sigma_S^2 = \sigma_1^2 - 2\rho\,\sigma_1\sigma_2 + \sigma_2^2, \qquad V = P(0,T_p)\big[\phi(F-K)\,N(\phi d) + \sigma_S\sqrt{T}\,n(d)\big], \quad d = \frac{F-K}{\sigma_S\sqrt T}
$$

with $F = \mathbb{E}[S_1] - \mathbb{E}[S_2]$. The correlation $\rho$ cannot be read on any vanilla option: it is the main risk parameter (the 2008 curve-steepener products). A Monte Carlo of two correlated Gaussian rates checks the formula.

**Assumptions.** Vols, SABR parameters and correlation are typed: no free source publishes swaption vols. The spread-option adjustments use a flat normal smile.

### 21.8 ZABR and arbitrage-free smile

*Files: `qplat/models/zabr.py`, `api/routers/sabr.py`*

ZABR (Andreasen and Huge, 2011) generalises SABR through the exponent $\gamma$ of the vol of vol:

$$
dF_t = z_t\,\sigma(F_t)\,dW_t, \qquad dz_t = \varepsilon(z_t)\,dZ_t = \nu\,\alpha^{1-\gamma} z_t^{\gamma}\,dZ_t, \qquad z_0 = \alpha, \quad \sigma(F) = (F+s)^{\beta}
$$

$\gamma = 1$ gives back SABR; the scaling $\alpha^{1-\gamma}$ keeps the meaning of $\nu$ ($\varepsilon(\alpha)/\alpha = \nu$).

**Short-expiry expansion.** With $x = (F-K)/\sigma_N$, where $\sigma_N$ is the Bachelier vol, a delta-hedged option is a martingale only if $d[x]_t = dt$ as the expiry goes to 0. With $y = \int_K^F du/\sigma(u)$, $x(y,z)$ therefore solves the eikonal equation

$$
z^2 x_y^2 + \varepsilon(z)^2 x_z^2 + 2\rho\, z\,\varepsilon(z)\, x_y x_z = 1, \qquad x(0, z) = 0
$$

For $\gamma = 1$ it has a closed-form solution: $x = \frac{1}{\nu}\ln\frac{J - \rho + \nu y/\alpha}{1-\rho}$ with $J = \sqrt{1 - 2\rho\nu y/\alpha + \nu^2y^2/\alpha^2}$. This is Hagan's formula at order 0, without the correction term in $T$.

For any $\gamma$, it is solved by characteristics. The Hamiltonian does not depend on $y$, so $p = x_y$ is constant along a ray. The ray leaves $y = 0$ at vol $z_s$, with $p = 1/z_s$ and $x_z = 0$. The condition $H = 1$ then gives a parametrisation by an angle:

$$
z(\theta) = \frac{z_s \sin\theta}{\sqrt{1-\rho^2}}, \qquad \frac{dx}{d\theta} = \frac{z_s}{\varepsilon(z)\sqrt{1-\rho^2}}, \qquad \frac{dy}{d\theta} = \frac{z_s\, z\,\sin(\theta + \arcsin\rho)}{\varepsilon(z)\sqrt{1-\rho^2}}, \qquad \theta \ge \arccos\rho
$$

The rays are indexed by the angle $\theta_e$ where they reach $z = \alpha$. Each ray gives $(y, x, z_s)$ by Gauss-Legendre quadrature; the strike is then interpolated in $y$. The side $K > F$ is obtained by changing $\rho$ into $-\rho$.

**Effective local vol and PDE.** Along the ray, $x_y = 1/z_s$, so $x(K) = \int_K^F du/\sigma_{loc}(u)$ with $\sigma_{loc}(K) = \sigma(K)\,z_s(K)$. This is the short-expiry link between implied and local vol (Berestycki, Busca and Florent, 2002). Dupire's equation is then solved in normal terms,

$$
\frac{\partial C}{\partial T} = \tfrac12\,\sigma_{loc}(K)^2\,\frac{\partial^2 C}{\partial K^2}, \qquad C(0, K) = (F-K)^+
$$

The scheme is fully implicit: 100 time steps, 1,201 strikes from $F - 12$ to $F + 36$ standard deviations (or from $-s$), and $\partial^2C/\partial K^2 = 0$ at the edges. Each step is an M-matrix. Prices therefore stay convex and decreasing in $K$, the density is positive, and both the mass and the mean ($=F$) are conserved. The mass that piles up at $-s$ is the rate's absorption at the floor when $\beta > 0$. Andreasen and Huge show that a single implicit step is already enough to avoid arbitrage; several steps follow the local vol more closely. In each method, $\alpha$ is set by the ATM vol: in closed form for the expansion ($\sigma_N^{ATM} = \alpha (F+s)^\beta$), by Brent on the ATM price for the PDE.

**What the page shows.**
- The smiles of Hagan, of the ZABR expansion and of the PDE, at the same ATM vol.
- The densities: at 10 years and 3%, Hagan's turns negative in the low wing, which is a butterfly arbitrage; the PDE's stays positive.
- The effect of $\gamma$, and the effective local vol.

**Limits.** The expansion is order 0 in $T$. The effective local vol does not exactly reproduce the stochastic dynamics at long expiries. The right tail is cut at the edge of the grid; the mass left at that edge is displayed.

The "positive PDE density" check compares the minimum with $-10^{-9}$ times the density peak: the implicit scheme is arbitrage-free by construction (M-matrix), and a minimum of $-8.5 \cdot 10^{-10}$ against a peak of 141 is only rounding (the former absolute threshold of $-10^{-10}$ showed red at 0.1 year).

### 21.9 Hull-White model and Bermudan swaptions

*Files: `qplat/models/hull_white.py`, `api/routers/hull_white.py`*

The one-factor Hull-White model (Hull and White, 1990) is a Vasicek model (section 19.7) with a time-dependent drift:

$$
dr_t = [\theta(t) - a\,r_t]\,dt + \sigma\,dW_t
$$

It is written in Brigo and Mercurio's G1++ form: $r_t = x_t + \varphi(t)$ with $dx_t = -a\,x_t\,dt + \sigma\,dW_t$, $x_0 = 0$, and

$$
\varphi(t) = f(0,t) + \frac{\sigma^2}{2a^2}\left(1 - e^{-at}\right)^2
$$

This choice of $\varphi$ makes the model reprice today's curve exactly, whatever $a$ and $\sigma$.

**Zero-coupon bonds.** A zero-coupon bond price is exponential-affine in $x$:

$$
P(t,T \mid x) = \frac{P(0,T)}{P(0,t)}\exp\Big\{\tfrac12\big[V(t,T) - V(0,T) + V(0,t)\big] - B(t,T)\,x\Big\}, \qquad B(t,T) = \frac{1 - e^{-a(T-t)}}{a}
$$

$$
V(t,T) = \frac{\sigma^2}{a^2}\left[T - t + \frac{2}{a}e^{-a(T-t)} - \frac{1}{2a}e^{-2a(T-t)} - \frac{3}{2a}\right]
$$

**European options.** Under the $T_0$-forward measure, the ratio $R_i = P(T,T_i)/P(T,T_0)$ is lognormal at $T$, with vol

$$
\sigma_i = \big[B(T,T_i) - B(T,T_0)\big]\sqrt{\frac{\sigma^2(1 - e^{-2aT})}{2a}}
$$

Zero-coupon bond options and caplets therefore have a Black-type formula. A swaption is an option on a bond with coupons $c_i$ (the fixed rate, plus the notional at the end). Each $R_i$ decreases in $x$, so Jamshidian's trick (1989) applies: find the level $x^*$ where the swap is worth zero, and the payer swaption is the sum $\sum_i c_i \cdot \text{Put}(R_i, X_i)$ with $X_i = R_i(x^*)$. The receiver is the sum of the calls.

**Trinomial tree.** The Hull and White (1994) tree is built in two stages. First, a symmetric tree on $x$:

$$
M = e^{-a\Delta t} - 1, \qquad V = \frac{\sigma^2(1 - e^{-2a\Delta t})}{2a}, \qquad \Delta x = \sqrt{3V}, \qquad j_{max} = \left\lceil \frac{0.184}{a\Delta t}\right\rceil
$$

At node $j$, the normal branching probabilities (to $j+1$, $j$, $j-1$) are $p_u = \tfrac16 + \tfrac12(j^2M^2 + jM)$, $p_m = \tfrac23 - j^2M^2$ and $p_d = \tfrac16 + \tfrac12(j^2M^2 - jM)$. At the edges $\pm j_{max}$, the branching folds inward (to $j$, $j \mp 1$, $j \mp 2$), which keeps every probability positive. Then each step is shifted by $\alpha_m$, chosen by forward induction on the Arrow-Debreu prices $Q_{m,j}$:

$$
\alpha_m = \frac{1}{\Delta t}\ln\frac{\sum_j Q_{m,j}\, e^{-j\Delta x\,\Delta t}}{P(0, t_{m+1})}
$$

The tree thus reprices today's curve to machine precision.

**Bermudan.** A Bermudan swaption gives the right to enter, at one of the dates $T_k$, the swap running to the same final date at the same strike. The tree is rolled back; at each exercise date, the node value is

$$
V_m = \max\big(\text{swap}_k(x_m),\ \mathbb{E}[e^{-r\Delta t}V_{m+1}]\big)
$$

The swap is valued at the node with the closed-form bonds above. The exercise boundary is the level of $x$ (converted to a swap rate) beyond which exercising beats waiting.

**Calibration.** $\sigma$ (or $a$ and $\sigma$) is fitted to the co-terminal European swaptions, by least squares on the relative prices $V_k^{HW}/V_k^{market} - 1$ (Jamshidian prices). Market prices come from a normal vol typed by the user.

**Role of $a$.** With a single factor, all maturities are driven by the same Brownian motion, and $a$ damps shocks on long rates. So $a$ sets the effective correlation between the swaps of the different exercise dates. At an identical European vol strip, a larger $a$ makes the Bermudan dearer. $a$ cannot be read on the Europeans alone: it is a model-risk parameter. The page shows this by refitting $\sigma$ for several values of $a$.

**What the page shows.**
- The co-terminal strip: market prices, model prices and the Bermudan price.
- The exercise boundary, as a swap rate.
- The effect of mean reversion $a$.
- The model-implied ATM caplet vols.
- The checks: the tree reprices the curve, the tree equals Jamshidian on each European, and the Bermudan is worth at least the dearest European.

**Limits.**
- A single factor: slope and curvature do not move independently.
- The model is Gaussian: rates can go negative, and the smile is not reproduced.
- Exercise dates are moved to the nearest tree step (at most half a step).
- Swaption vols are typed assumptions, since they are not published for free.

**Vanishing mean reversion.** $V(t,T) = \sigma^2 g(a\tau)/a^3$ with $g(x) = x - 2(1 - e^{-x}) + (1 - e^{-2x})/2 \sim x^3/3$: the closed form cancels to rounding for small $a\tau$ (at $a = 10^{-7}$ a swaption was worth 12 times its Ho-Lee limit). Below $x = 10^{-2}$, $g$ comes from its series $x^3/3 - x^4/4 + 7x^5/60 - x^6/24$ (relative error < $10^{-9}$); $B$ and the variance of $x$ go through `expm1`. The limit $a \to 0$ is Ho-Lee, $V = \sigma^2\tau^3/3$. **Option to choose the date.** Bermudan minus the dearest European, both on the same tree: the discretisation error cancels (zero premium with a single date). Against the Jamshidian formula, the tree's own bias (−0.4 % at 48 steps a year) came out as a negative premium.

### 21.10 Overnight rates after LIBOR: €STR, SOFR, OIS, futures and fallbacks

*Files: `qplat/core/indices.py`, `qplat/pricers/rfr.py`, `qplat/data/market.py`, `api/routers/rfr.py`; references: Henrard (2024), chapters 6, 8, 10 and 21; ECB and New York Fed methodologies; Hull and White (1990) and Brigo and Mercurio (2006) for the convexity*

LIBOR was a term rate submitted by banks and known at the start of the period. Its replacements, €STR (ECB) and SOFR (New York Fed), are overnight rates computed from actual transactions. A floating rate is therefore only known at the **end** of its period.

**Data.** Daily fixings come from the ECB Data Portal (EST series, since October 2019) and from the New York Fed API (since April 2018), together with the official values used as checks: compounded averages from 1 week to 12 months and the index (ECB), 30-, 90- and 180-day averages and the SOFR Index (Fed). The refresh downloads the last fifteen days again. One source failing does not block the other.

**Compounding in arrears.** The fixing $r_d$ published for business day $d$ runs to the next business day: Friday's counts for three days. Over $[S, E)$, with $\delta_d = n_d/360$:

$$
1 + \delta\,r = \prod_d (1 + \delta_d\,r_d), \qquad r^{\text{arith}} = \frac{1}{\delta}\sum_d \delta_d\,r_d
$$

A start that falls on a non-business day takes the preceding fixing. The two central banks do not date the start the same way:
- the **New York Fed** goes back 30, 90 or 180 calendar days from the publication date;
- the **ECB** goes back the same number of months, then applies *modified preceding* on TARGET: move back to the previous business day, unless that changes the month, in which case move forward (Sunday 23 August 2026 → Friday 21 August, but Sunday 1 November → Monday 2 November). This rule was found by testing the three conventions against every published value.

The cumulative index satisfies $I(t_2)/I(t_1) = \prod (1 + \delta_d\,r_d)$ over $[t_1, t_2)$.

**Projection.** On a deterministic curve, compounding the daily forwards gives exactly $P(S)/P(E)$, whatever the day count. A period already accruing mixes three factors:

$$
1 + \delta\,r = \underbrace{\prod_{d < k}(1 + \delta_d\,r_d)}_{\text{published fixings}} \cdot \underbrace{(1 + r_{\text{last}}\,\delta_{k,t})}_{\text{bridge to today}} \cdot \underbrace{\frac{P(t, \max(S,t))}{P(t, E)}}_{\text{curve}}
$$

The bridge exists because today's rate is only published tomorrow (€STR, SOFR): the last fixing is carried to the valuation date.

**OIS (table 21.1).** For €STR and SOFR: spot lag of 2 business days, annual periods counted back from the maturity (a single one under a year), ACT/360 and payment two business days after the period end. Value for the fixed payer:

$$
V = N\left[\sum_i \delta_i\,r_i\,P(t,p_i) - K \sum_i \delta_i^{\text{fixed}}\,P(t,p_i)\right], \qquad K_{\text{par}} = \frac{\sum_i \delta_i\,r_i\,P(t,p_i)}{A}
$$

Without the payment lag, the floating leg would telescope to $P(t,S) - P(t,E)$. The DV01 is the value change for a parallel 1 bp fall of the curve.

**Futures (chapter 10).** The 3M contract compounds the rate from an IMM date (third Wednesday of March, June, September, December) to the next. The 1M contract averages the calendar month arithmetically, each calendar day taking the rate of the last business day. The quoted price is $100(1 - r)$. Margined daily, the future is worth the expected rate under the risk-neutral measure, not under the forward measure. Under Hull-White (section 21.9), with $V(s,t)$ the variance of $\int_s^t x_u\,du$:

$$
\mathbb{E}^{\mathbb{Q}}\!\left[e^{\int_a^b r_u\,du}\right] = \frac{P(0,a)}{P(0,b)}\exp\!\left\{\tfrac12\left[V(0,b) - V(0,a) + B(a,b)^2\,\mathrm{Var}\,x_a + V(a,b)\right]\right\}
$$

The futures rate is therefore above the forward. The gap grows roughly like $\tfrac12\sigma^2 T_s T_e$ (Ho-Lee limit, $a \to 0$) and vanishes on the part of a contract already fixed.

**ISDA fallbacks (tables 8.3 and 8.4).** A contract that referenced LIBOR now pays the overnight rate compounded over the period, plus a fixed spread equal to the five-year median of the historical gap between the two rates. The spread was fixed on 5 March 2021 for LIBOR, for example 26.161 bp for USD 3M and 27.66 bp for GBP 6M. The fallback applies from 1 January 2022 for GBP, EUR, CHF and JPY LIBOR and the USD 1W and 2M tenors, last published on 31 December 2021, and from 1 July 2023 for the other USD tenors (FCA announcement of 5 March 2021). The page applies these spreads to today's fixings.

**What the page shows.**
- The fixings, with the published and recomputed averages over two years, and the last ten publications.
- The OIS at par or already seasoned, period by period, and the par OIS curve.
- The 3M and 1M futures with their convexity, compared with the Ho-Lee order of magnitude.
- The conventions and fallback spread tables, and today's fallback rates.

**Limits.**
- A single curve, built from government yields (Treasuries, ECB AAA curve), is used to project and to discount: as OIS quotes are not free, the par rate is theoretical.
- The USGS calendar of SOFR is approximated by the Fed calendar.
- The two-business-day observation shift of the ISDA definition is not applied to the fallbacks.
- The Hull-White vol of the futures is typed.

**Edge cases.** The rate of a calendar day is that of the last business day on or before it, known or projected: valued on a Saturday, the weekend runs on Friday's fixing, already published, and a 1M future is worth the same on Friday and on Saturday. The futures' Ho-Lee check is an upper bound ($\leq \tfrac12 \sigma^2 T_s T_e$; mean reversion only lowers the convexity); the order of magnitude from below is checked only while $a T_e \leq 0.5$. An ECB publication that only has the index so far (the averages come later) no longer gives an empty row, and the fixings cache key also counts the published averages: a refresh between the index and the averages no longer freezes the view without them.

### 21.11 Callable and puttable bonds in Hull-White

*Files: `qplat/instruments/fixed_income.py` (`CallableBond`), `qplat/pricers/callable_bond.py`, `api/routers/hull_white.py`; references: Hull, *Options, Futures, and Other Derivatives* (Hull-White tree); Jamshidian (1989); Kalotay, Williams and Fabozzi (1993) for the OAS and the effective duration*

A **callable** bond gives the issuer the right to redeem it at a set price $K$ (clean, per 100) on some coupon dates. It is worth the plain bond minus this Bermudan option, very close to a Bermudan receiver swaption. A **puttable** gives the holder the right to sell it back at $K$: it is worth the bond plus the option.

**Tree.** The Hull-White trinomial tree of section 21.9, fitted to today's curve, is reused. The step divides the coupon period ($\Delta t = $ period$/k$): every coupon date falls at the same offset $\delta \in [0, \Delta t)$ after a step $t_m$. $V_m(x)$ is the value at $t_m$ of the flows paid from $t_m$ onwards:

$$
V_m = \mathbb{E}\!\left[e^{-(r+s)\Delta t}\,V_{m+1}\right] + \sum_{t_c \in [t_m, t_{m+1})} c\,P(t_m, t_c \mid x)\,e^{-s(t_c - t_m)}
$$

with $P(t,T\mid x)$ the Hull-White zero-coupon bond in closed form and $s$ the OAS (zero for the model price). On an exercise date $t_e$, the issuer pays $K$ and the coupon of the day, then cancels the later flows:

$$
V_m \leftarrow \min\!\left(V_m,\ (K + c_e)\,P(t_m, t_e \mid x)\,e^{-s(t_e - t_m)}\right) \qquad \text{(puttable: max, the holder's choice)}
$$

The decision is taken at $t_m$, at most one step before $t_e$, and exactly at $t_e$ when $\delta = 0$ (a whole-year maturity, as on the page).

**Volatility.** $\sigma$ is fitted to the ATM co-terminal swaptions of the exercise dates: exercise at $k$, end at the bond's maturity. Their normal vol is typed, and so is $a$. The market does the same: the model is fitted to the options that most resemble the bond's.

**European check.** With a single exercise date $T$, the option is European on the remaining flows $a_i$, with strike $K$. Each $P(T,t_i\mid x)$ decreases in $x$, so Jamshidian's decomposition applies: find $x^*$ such that $\sum a_i P(T,t_i\mid x^*) = K$, and

$$
\text{Call} = \sum_i a_i\,\text{ZBC}\!\left(T, t_i, P(T,t_i\mid x^*)\right)
$$

The callable is then worth the bond minus this call; the puttable is worth the bond plus the matching put. The page compares the tree with this formula on the first date.

**OAS, effective duration and convexity.** The OAS is the constant spread $s$ added to the short rate that matches a market price once the option is valued. For a bond without option and without volatility, it is the z-spread. The effective duration and convexity come from parallel shifts of the curve by $\pm\Delta y$ ($\Delta y = 25$ bp: the convexity is a second difference divided by $\Delta y^2$, and a 10 bp shift amplifies the noise of the tree, as the exercise boundary jumps from one node to the next; at 25 bp the gap with a 50 bp shift or a tree four times finer is a few percent), at a fixed OAS, revaluing the option each time:

$$
D = \frac{P_- - P_+}{2P\,\Delta y}, \qquad C = \frac{P_+ + P_- - 2P}{P\,\Delta y^2}
$$

When rates fall, a callable's price is capped by the call price: its convexity turns negative and its duration shortens.

**Yields.** The page gives the yield to each call date (flows up to $t_e$, redemption at $K$) and the yield to maturity, on the model price. The yield to worst is the smallest of them.

**What the page shows.**
- The prices with and without the option, the option value, the effective duration and convexity, and the OAS when a market price is typed.
- The price against a parallel curve shift, which shows the negative convexity.
- The exercise boundary, as a critical short rate.
- The effect of $\sigma$ on the price.
- The yields to each date and the yield to worst.

**Limits.**
- One factor, as in section 21.9.
- Swaption vols and the market price are typed: callable bonds are not quoted for free.
- No notice period between the decision and the redemption, and no issuer credit risk beyond the OAS.
- The exercise price is the same on every date.

---

## 22. Data and orchestration

*Files: `qplat/data/*.py`, `scripts/refresh.py`*

### 22.1 Sources

| Data | Source | Frequency |
|---|---|---|
| Closing prices (2 years) and last price | yfinance | every run |
| Name, sector, currency, dividend ($q$ = trailing 12-month yield) | yfinance | every run |
| Option chains (US) | yfinance | every run |
| Balance sheet: share count, short- and long-term debt, reporting currency (Merton model) | yfinance | once a week |
| USD rates | US Treasury (daily CSV), FRED then yfinance fallback | every run |
| 3-month rates since 1990 (USD) and 2004 (EUR), Vasicek model | US Treasury, ECB | once a week |
| EUR rates | ECB data API | every run |
| €STR and SOFR fixings, published compounded averages and indices (section 21.10) | ECB Data Portal (EST), New York Fed API | every run (last fifteen days) |
| EUR/USD exchange rate (conversion of the portfolio into euros) | yfinance (EURUSD=X) | every run |
| VIX (30-day implied vol of the S&P 500, variance swaps) | yfinance (^VIX) | every run |
| Monthly S&P composite index since 1871: price, dividends, earnings (predictive regression) | Robert Shiller's data (shillerdata.com, falling back on the Yale copy) | once a week |
| Daily Fama-French factors since 1926 (market, SMB, HML, RMW, CMA, momentum, risk-free rate) | Kenneth French data library | once a week |
| News | Yahoo Finance RSS feeds (French edition for Europe), Alpha Vantage optional | every run |

While the US market is closed, Yahoo Finance returns option chains without bid or ask (0 on both sides). A chain snapshot is therefore usable only if at least half of its quotes are two-sided. It must also be complete: an interrupted download can hold a single expiry, all of it two-sided. A snapshot must therefore have at least half the expiries and a quarter of the quotes of the largest snapshot of the same underlying. Stored chains have 8 or 9 expiries; the smallest snapshot holds 42% of the quotes of the largest.

The pages, the one-snapshot-a-day retention, the surface history, the VIX check and the site export apply the same rule (`USABLE_SNAPSHOT`, `qplat/data/db.py`). They take the latest usable and complete snapshot, failing that the latest complete one, failing that the latest one.

### 22.2 Realised volatility

Default volatility of the pricers and 1-month vol of the overview:

$$
\sigma_{realised} = \sqrt{252} \times \text{std}\big(\ln(S_t / S_{t-1})\big)
$$

over the last 252 daily returns (1 year) or the last 21 (1 month).

### 22.3 Refresh

A cron job runs every 15 minutes on weekdays. The script only refreshes the underlyings whose market is open:

| Market | Time zone | Hours |
|---|---|---|
| US | New York | 9:30 – 16:00 |
| EU | Paris | 9:00 – 17:30 |

Each job is logged in the `refresh_log` table. An error on one underlying does not stop the others.

For the online version, GitHub Actions runs the same job every hour on weekdays (7:00 to 21:00 UTC), then republishes the site. The workflow follows four rules:
- **Tests first.** The test suite runs first: a failure stops everything before publication.
- **Published database.** The workflow starts from the database already online, downloaded with four retries. A 404 (nothing published yet) starts from an empty database. Any other failure stops publication, and the site online stays as it is instead of being replaced by a site without history.
- **Database check.** `scripts/check_database.py` checks the downloaded database: SQLite file, `PRAGMA quick_check`, tables present, non-empty price history.
- **Data.** A source that fails during the refresh never blocks publication. The export reports what the site will lack, without stopping: no option chain at all, or a kept snapshot quoted on one side only or incomplete. These alerts are GitHub annotations, also written to `manifest.json` (`warnings`).

Sentiment scoring only covers news less than 7 days old, at most 100 per run. An interruption, such as exhausted credit, therefore never turns into a large catch-up bill.

A backfill run locally over a longer period reaches the site through the versioned file `seed/news_sentiment.json.gz`: `scripts/seed_history.py export` writes it from the local database, and the workflow merges it before each refresh. The merge never replaces an existing row; it only fills gaps.

**Caches.** The FX option cache key contains the spot value (not only its date); the smile key contains the curve version; model fits (market, Heston, surface, exotics, path-dependent) are dropped when a currency's curve changes.

---

## 23. AI news sentiment

*File: `qplat/data/sentiment.py` — model `claude-opus-5-5`, effort `low`*

### 23.1 Scoring

Headlines not yet scored are sent to Claude in batches of 25, grouped by underlying. The prompt asks, for each headline, for the likely impact on the underlying's price over the next sessions, from a shareholder's point of view. Headlines are treated as data, never as instructions. The answer is constrained by a JSON schema:

| Field | Content |
|---|---|
| `score` | number in $[-1, 1]$, clipped server-side |
| `label` | very_negative, negative, neutral, positive or very_positive |
| `rationale` | a one-sentence justification |

### 23.2 Aggregation

An underlying's sentiment is a recency-weighted average with a 3-day half-life. For an article $a$ days old with score $s$:

$$
w = 0.5^{\,a/3}, \qquad \text{Sentiment} = \frac{\sum w_i\, s_i}{\sum w_i}
$$

A sector's sentiment is the average of its underlyings' sentiments, weighted by their number of articles.

---

## 24. Validation

*Folder: `tests/` — 516 tests*

| Reference | Check |
|---|---|
| Hull, example 15.6 | call 4.7594 and put 0.8086 (S = 42, K = 40, r = 10%, σ = 20%, T = 0.5) |
| Course page | Hull example 15.6 broken down (d₁ = 0.7693, d₂ = 0.6278, N(d₁) = 0.7791, N(d₂) = 0.7349), share and cash legs, put-call parity; bisection = Brent to 10⁻⁴ in 14 iterations; expectation under p equal to the price only at p = π (course call: Δ = 0.5, B = −38.095, price 11.905); at-the-money contract about 3 months out, implied vol round trip; hedged day = ½ΓS²(σ²dt − m²) within 2·10⁻³, gain ½ΓS²σ²dt at m = 0 = theta minus the carry of the hedge, loss beyond σ√dt; final bisection bracket below 10⁻⁴; each Greek forecasts the full revaluation within 5%; gamma higher at 7 days than at 3 months; 1-year bootstrap rung by hand = curve to 10⁻¹², par bond = 100, zero-coupon D_mod = T/(1 + y/2), approximation errors in Δy² (duration) and Δy³ (convexity) |
| Arbitrage relations | put-call parity; in/out parity of barriers; par bond equal to 100 |
| Greeks | closed forms compared with finite differences |
| Convergence | tree and Monte Carlo towards Black-Scholes, including with a non-flat curve |
| Longstaff-Schwartz (2001) | American put S = 36, K = 40, r = 6%, σ = 20%, T = 1: 4.487 by the tree (exercise at any time, 2,000 steps) and 4.478 ± 0.01 by LSM (50 exercise dates a year), against 4.478 in table 1 of the paper; call without dividend never exercised (equal to the European); Greeks with a frozen policy: rho and gamma stable from one seed to the next, five Greeks close to the tree |
| Haug, table 4-13 | the 24 barrier values recovered within $10^{-4}$; Monte Carlo: theta with common random numbers (same number of steps), barrier already crossed knocked out, delta of the right sign and of the live option near the barrier; closed form finite at 0.2% vol, in/out parity with negative rate and dividend |
| Digitals | Haug's values (cash and asset-or-nothing), parities, call-spread limit, closed-form delta and vega, Monte Carlo |
| Asians | one fixing = European; Kemna-Vorst limit; closed-form geometric vs Monte Carlo; control variate (reduction > 50); Lévy within 1% of Monte Carlo; Monte Carlo theta when a fixing passes during the one-day shift; antithetic standard error with an odd number of paths |
| Cliquets | closed form vs Monte Carlo; sum of forward returns; zero delta; global floor; payoff recomputed by hand |
| Bootstrap | each quote repriced within $10^{-10}$ |
| Autocall | degenerate cases (zero-coupon, prepaid forward, certain call) |
| Tree | a node recomputed by hand gives back the engine's value, gamma read on the nodes within 10% of Black-Scholes at the page settings (100 to 2,000 steps, vol up to 50%, strike 1% from the spot), smooth gamma profile of an American |
| Heston | Black-Scholes limit, parity, Monte Carlo, parameters recovered by calibration, parameter at a bound flagged |
| SVI / Dupire | fit recovered, local vol of a flat surface, calendar-arbitrage detection, Monte Carlo under local vol (28-day ATM vanilla within 2% on a SPY surface), wings of a real QQQ smile under Lee's bound and variance strike below 40% |
| Risks | variance swap in the book (zero value at the fair strike, vega and gamma at inception, realised variance of a seasoned swap, vol shock); cap and FX option in the book (consistency with the pricers, current caplet at intrinsic value, vol shock on the FX smile); CDS in the book (consistency with the credit engine, buyer/seller symmetry, spread shock ≈ CS01, spread update); digital, Asian and cliquet in the book, past fixings read from history; valuation in euros, Black-Scholes consistency, exact linear stress, historical and parametric VaR, P&L explain; FX kept apart (EUR/USD delta outside the delta cash, equity shock with no effect on EUR/USD, VaR on equity underlyings only, EUR/USD shock on the option and on the conversion of dollar positions); option expiring today at its intrinsic value, coupon date without a loss (cash received), variance swap starting today without phantom theta or gamma, zero residual for a CDS with no move, position failing under a shock reported and not counted at zero, vol floor of FX options; API: missing parameter and zero quantity refused with 422, underlying without history without error |
| Stochastic calculus and Girsanov | total variation ≈ √(2N/π), quadratic variation → T with standard deviation √(2/N), Itô and right-point sums (expectations 0 and T), martingales and non-martingales, Girsanov (E_P[Y] = 1, mean θT), unbiased importance sampling with variance divided by more than 100 out of the money, Monte Carlo Greeks with importance sampling |
| Applied theory | textbook example (put 10.714 then 11.820, Δ and B at each node, Q(S₂ = 96) = 0.46875), self-financing at each node, no arbitrage d < R < u, market maker hedged on every path, tree convergence to Black-Scholes, hedging error in 1/√N (Derman-Kamal), drift independence, P&L with realised ≠ implied vol, synthetic backtest |
| Real-world P and risk-neutral Q | Breeden-Litzenberger on a flat smile = lognormal (density and distribution function within 1e-5, mean = forward), mode < median < mean, quantiles shifted by e^{(μ−r)T}, skew: fatter left tail with the forward unchanged, decreasing pricing kernel if μ > r, standard error of μ̂ in σ/√years |
| Predictive regression | simulated bias in line with Stambaugh, slope γ of the scatter, no bias without shock correlation, over-rejection of the OLS t and correct Amihud-Hurvich size, bootstrap p-values, exact mapping from continuous to discrete time |
| Ornstein-Uhlenbeck and Vasicek | moments of the exact simulation, parameters recovered by AR(1) regression, no pull-back on a rising series, slope bias in line with Kendall, limits of the zero rate, forward = −∂ ln P, zero-coupon = Monte Carlo, calibration round trip, probability of a negative rate |
| Research (Moreira-Muir) | compounded monthly return and realised variance, Newey-West OLS, same volatility by construction, constant variance → strategy = factor, positive alpha under volatility regimes and zero without, real-time version without look-ahead, leverage cap and costs, Table I on the market factor 1926-2015 (α 4.9%, β 0.60, appraisal 0.33) |
| Allocation | unconstrained minimum variance and mean-variance equal to the closed forms, constrained frontier above the Markowitz frontier, maximum-Sharpe tangency (including the formula Σ⁻¹(μ − r)), long-only and caps respected, LASSO inactive in long-only and active with shorts, costs that reduce then freeze turnover, Ledoit-Wolf positive definite and less shrunk with more data, conversion into euros, backtest without look-ahead |
| Variance swaps | realised variance (no-mean convention), flat smile → σ², replication of the Heston smile = Heston expected variance, vol swap convexity (Jensen and approximation), VIX formula on a Black-Scholes chain, band truncation, 30-day interpolation, value of a seasoned swap and vega, VIX recomputed on 35 stored SPY chains against ^VIX (median gap 0.48 point) |
| Caps / floors | caplet = Black-76, parity cap − floor = swap, cap = floor at the ATM strike, Black ≈ Bachelier near the money, Black rejected with negative rates, implied flat vol |
| FX options | Garman-Kohlhagen = Black-Scholes with a foreign dividend, parity, Greeks by finite differences, delta ↔ strike round trip, delta-neutral straddle, Vanna-Volga reprices the pillars, flat smile, market strangle repriced, positive density |
| CDS | survival of a piecewise curve, closed-form protection leg, credit triangle, exact bootstrap, inverted curve rejected, par CDS with zero value, CS01 ≈ RPV01 × notional × 1 bp, jump-to-default |
| Merton | calibration round trip, debt = risk-free − put (Black-Scholes), monotonicity in leverage and vol, survival curve, rising survival signalled (V < D), implied vol of a spread, equity shock at fixed σ_V and D (+0.98 bp for −1%, spread decreasing in E even when highly levered), debt line missing from the balance sheet |
| Calendars and FRA | published Easter dates, 2026 NYSE and Fed and 2025 TARGET holidays, 252 NYSE sessions in 2024, rolling and month end, dates of a 5-year EUR swap, bond payments, FRA forward and replication, chained consecutive FRAs |
| Market conventions (Henrard) | three ACT/ACT ISDA examples, adjustments of the four 30/360 methods, ACT/365A, NL/365, ACT/365L, the four ACT/ACT ICMA stubs, BUS/252 on TARGET, six rolling examples (including bimonthly and end of month), 15-month leg paying at 3, 9 and 15 months, unadjusted intermediate dates, the five FRAs of table 22.1 (fixing, start, end, deposit end), IMM dates |
| Swaptions | Hull example (2.07), parity, cash settlement against Monte Carlo, implied vol round trips, Greeks; Libor market model: bonds and options on forwards repriced, martingale swap rate, agreement with Rebonato |
| SABR | Black-Scholes (β = 1, ν = 0) and normal model (β = 0, ν = 0) recovered, ATM cubic, parameter effects and backbone, shifted SABR, calibration round trip, density integrating to 1 and negative density detected, Hagan's formula against Monte Carlo within 0.4 vol point, SABR swaption = Bachelier when ν → 0, spurious root of the ATM cubic refused, lab without the β = 1 variant at 25 years |
| CMS and convexity | Replicated E[S²] = closed forms (Bachelier, Black), replicated Libor in arrears = Black formula, a·S₀ + b = P(0,T_p)/A, closed-form normal adjustment, caplet − floorlet parity on three smiles, zero-vol limit, SABR (β = 0, ν → 0) = normal, adjustment increasing in ν, spread option: parity, ρ = 1, Monte Carlo, price decreasing in ρ |
| ZABR | γ = 1: order-0 SABR closed form recovered (9 cases β × ρ), ν = 0: exact local vol, ATM α(F+s)^β, effective local vol consistent with x(K), monotone effect of γ on the wings, PDE: positive density, mass 1 and mean F, calibrated ATM price, convergence to Bachelier, negative Hagan density where the PDE stays positive |
| Unwind and CDS-bond basis | 400 → 300 bp example, RPV01 recomputed by hand, additive attribution, expected offsetting trade = unwind value, z-spread and asset-swap round trips, zero PECS basis at the CDS price, expected package = cheapness |
| Hull-White | model bonds = today's curve (closed form and tree, to 1e-12 through Arrow-Debreu prices), tree probabilities in [0, 1], zero-coupon bond options and Jamshidian swaption = short-rate Monte Carlo, parities, Ho-Lee limit (a → 0), tree European swaption = Jamshidian, Bermudan ≥ max of the Europeans and stable in the number of steps, calibration round trip, Bermudan premium increasing in a |
| Callable bonds | tree without option = discounting on the curve, a single call date = bond − Jamshidian call (and puttable = bond + put) on three dates and strikes, call − put parity of bond options, callable < European < straight, unreachable call price → plain bond, price decreasing in σ, no-volatility limit = deterministic optimal redemption, convergence, OAS round trip and equal to the z-spread without option, effective duration = curve duration, callable shorter and negatively convex, default effective convexity (25 bp shift) within 5% of a 50 bp shift, yield to worst |
| €STR, SOFR and OIS | ECB 1M and 3M and New York Fed 30- and 90-day compounded averages recomputed from the real fixings (up to the publication rounding), €STR and SOFR index ratios, compounding over a weekend and a start off a business day, tables 6.1, 21.1, 8.3 and 8.4, OIS: floating leg = Σ (P(s)/P(e) − 1) P(p), zero value at par, closed-form par rate of a single period, seasoned swap on fixings, futures: IMM dates and calendar month, expired contracts = fixings, no convexity without vol, positive, increasing and of the Ho-Lee order, Hull-White expectation against Monte Carlo, fallback rate and effective dates |
| API | routes tested on a synthetic test database, including an option chain generated by Heston; English responses |
| Publication | partial option snapshot (one expiry, all two-sided) set aside for the complete one, in the database and in the export; later complete snapshot kept; partial snapshot kept when it is the only one; export alerts (no chain, one-sided snapshot); restored database rejected when empty, an HTML page saved instead, or without price history |
| English version | no French left in the provenance formulas (rfr, sabr, hull-white), decimal point in English, chart series names and FX tenors translated, arithmetic error = 422 with a translated message |
| Edge cases (review of 4 December 2026) | credit: bootstrap that says why it fails (inverted curve, recovery, vanished survival), rec01 by backward difference, CS01 checked at par; FX, smile and model caches invalidated by the spot and the curve; autocall with a whole number of periods; rates: FRA trade date on a weekend, single-period stub, 30/360 US at the end of February, period count of a par quote, bond on a flat rate, bond future continuous across a coupon date, TARGET on 31/12/2001, 1M future equal on Friday and Saturday, DV01 and Ho-Lee checks without false alarms, fixings without an empty row and an up-to-date cache; rate vol: Hull-White continuous as a → 0, zero switch premium with one date, cap periods of the requested frequency, pricers on a flat rate, ZABR density without false alarm; vanillas: closed-form theta = derivative with a curve, Monte Carlo and tree at the page's bounds (500 %, 30 years), call delta ≤ 1, no −0, implied vol with `OptionType` and at intrinsic value, importance sampling in the money; volatility: CBOE two-zero-bid rule, Heston at T → 0 and σ → 0, day without quotes left out of the history, Heston theta stable across seeds |

---

## 25. Limits and possible extensions

- **Volatility**: Heston and local volatility are calibrated separately. A local-stochastic volatility (LSV) model would combine the two.
- **Calendar**: rule-based calendars, no half-days; dated schedules only for FRAs, portfolio caps and bonds (section 2.4).
- **Bond future**: no *cheapest-to-deliver* option or convexity adjustment.
- **European options**: Yahoo does not publish option chains for Europe, so there is no EUR smile.
- **OIS curve**: a single curve (government yields) projects and discounts; a multi-curve build from OIS quotes would separate the two (section 21.10).
- **Rates**: deterministic for most pricers. The Hull-White model (sections 21.9 and 21.11) values European and Bermudan swaptions and callable bonds; it could also value rate structured products, and a two-factor model (G2++) would decorrelate maturities.

---

## 26. References

- Hagan, P., Kumar, D., Lesniewski, A. and Woodward, D. (2002). Managing Smile Risk. *Wilmott Magazine*.
- West, G. (2005). Calibration of the SABR model in illiquid markets. *Applied Mathematical Finance*.
- Hagan, P. (2003). Convexity Conundrums: Pricing CMS Swaps, Caps, and Floors. *Wilmott Magazine*.
- Andreasen, J. and Huge, B. (2011). ZABR – Expansions for the Masses. *SSRN*.
- Andreasen, J. and Huge, B. (2011). Volatility Interpolation. *Risk Magazine*.
- Berestycki, H., Busca, J. and Florent, I. (2002). Asymptotics and calibration of local volatility models. *Quantitative Finance*.
- Brace, A., Gatarek, D. and Musiela, M. (1997). The market model of interest rate dynamics. *Mathematical Finance*.
- Rebonato, R. (2002). *Modern Pricing of Interest-Rate Derivatives*. Princeton.
- O'Kane, D. and Turnbull, S. (2003). *Valuation of Credit Default Swaps*. Lehman Brothers.
- Hull, J., Predescu, M. and White, A. (2004). The relationship between credit default swap spreads, bond yields, and credit rating announcements. *Journal of Banking & Finance*.
- Black, F. & Scholes, M. (1973). *The Pricing of Options and Corporate Liabilities*. Journal of Political Economy.
- Merton, R. (1973). *Theory of Rational Option Pricing*. Bell Journal of Economics.
- Merton, R. (1974). *On the Pricing of Corporate Debt: The Risk Structure of Interest Rates*. Journal of Finance.
- ISDA (2009). *ISDA CDS Standard Model* (CDS "Big Bang" conventions).
- Glasserman, P. (2003). *Monte Carlo Methods in Financial Engineering*. Springer (chapter 4.6, importance sampling).
- Derman, E. & Kamal, M. (1999). *When You Cannot Hedge Continuously: The Corrections of Black-Scholes*. Risk.
- Carr, P. (2005). *FAQ's in Option Pricing Theory*. Journal of Derivatives.
- Ahmad, R. & Wilmott, P. (2005). *Which Free Lunch Would You Like Today, Sir? Delta Hedging, Volatility Arbitrage and Optimal Portfolios*. Wilmott Magazine.
- Moreira, A. & Muir, T. (2017). *Volatility-Managed Portfolios*. Journal of Finance.
- Cederburg, S., O'Doherty, M., Wang, F. & Yan, X. (2020). *On the Performance of Volatility-Managed Portfolios*. Journal of Financial Economics.
- Fama, E. & French, K. (1993, 2015). *Common Risk Factors in the Returns on Stocks and Bonds*; *A Five-Factor Asset Pricing Model*. Journal of Financial Economics.
- Newey, W. & West, K. (1987). *A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix*. Econometrica.
- Markowitz, H. (1952). *Portfolio Selection*. Journal of Finance.
- Michaud, R. (1989). *The Markowitz Optimization Enigma: Is Optimized Optimal?* Financial Analysts Journal.
- Jorion, P. (1986). *Bayes-Stein Estimation for Portfolio Analysis*. Journal of Financial and Quantitative Analysis.
- Jagannathan, R. & Ma, T. (2003). *Risk Reduction in Large Portfolios: Why Imposing the Wrong Constraints Helps*. Journal of Finance.
- Ledoit, O. & Wolf, M. (2004). *A Well-Conditioned Estimator for Large-Dimensional Covariance Matrices*. Journal of Multivariate Analysis.
- DeMiguel, V., Garlappi, L. & Uppal, R. (2009). *Optimal Versus Naive Diversification: How Inefficient Is the 1/N Portfolio Strategy?* Review of Financial Studies.
- Brodie, J., Daubechies, I., De Mol, C., Giannone, D. & Loris, I. (2009). *Sparse and Stable Markowitz Portfolios*. PNAS.
- Demeterfi, K., Derman, E., Kamal, M. & Zou, J. (1999). *More Than You Ever Wanted to Know About Volatility Swaps*. Goldman Sachs Quantitative Strategies.
- Carr, P. & Madan, D. (1998). *Towards a Theory of Volatility Trading*. Volatility, Risk Publications.
- Carr, P. & Wu, L. (2009). *Variance Risk Premiums*. Review of Financial Studies.
- CBOE (2019). *VIX White Paper: Cboe Volatility Index*.
- Black, F. (1976). *The Pricing of Commodity Contracts*. Journal of Financial Economics.
- Bachelier, L. (1900). *Théorie de la spéculation*. Annales scientifiques de l'École normale supérieure.
- Garman, M. & Kohlhagen, S. (1983). *Foreign Currency Option Values*. Journal of International Money and Finance.
- Castagna, A. & Mercurio, F. (2007). *The Vanna-Volga Method for Implied Volatilities*. Risk.
- Clark, I. (2011). *Foreign Exchange Option Pricing: A Practitioner's Guide*. Wiley.
- O'Kane, D. (2008). *Modelling Single-name and Multi-name Credit Derivatives*. Wiley.
- Cox, J., Ross, S. & Rubinstein, M. (1979). *Option Pricing: A Simplified Approach*. Journal of Financial Economics.
- Reiner, E. & Rubinstein, M. (1991). *Breaking Down the Barriers*. Risk.
- Broadie, M., Glasserman, P. & Kou, S. (1997). *A Continuity Correction for Discrete Barrier Options*. Mathematical Finance.
- Longstaff, F. & Schwartz, E. (2001). *Valuing American Options by Simulation: A Simple Least-Squares Approach*. Review of Financial Studies.
- Svensson, L. (1994). *Estimating and Interpreting Forward Interest Rates*. NBER Working Paper.
- Lewis, A. (2001). *A Simple Option Formula for General Jump-Diffusion and Other Exponential Lévy Processes*.
- Heston, S. (1993). *A Closed-Form Solution for Options with Stochastic Volatility*. Review of Financial Studies.
- Albrecher, H., Mayer, P., Schoutens, W. & Tistaert, J. (2007). *The Little Heston Trap*. Wilmott Magazine.
- Dupire, B. (1994). *Pricing with a Smile*. Risk.
- Gatheral, J. (2006). *The Volatility Surface*. Wiley.
- Gatheral, J. & Jacquier, A. (2014). *Arbitrage-free SVI Volatility Surfaces*. Quantitative Finance.
- Lee, R. (2004). *The Moment Formula for Implied Volatility at Extreme Strikes*. Mathematical Finance.
- Glasserman, P. (2003). *Monte Carlo Methods in Financial Engineering*. Springer.
- Haug, E. G. (2007). *The Complete Guide to Option Pricing Formulas*. McGraw-Hill.
- Hull, J. (2022). *Options, Futures, and Other Derivatives*. Pearson.
- Vasicek, O. (1977). *An Equilibrium Characterization of the Term Structure*. Journal of Financial Economics.
- Kendall, M. (1954). *Note on Bias in the Estimation of Autocorrelation*. Biometrika.
- Stambaugh, R. (1999). *Predictive Regressions*. Journal of Financial Economics.
- Amihud, Y. and Hurvich, C. (2004). *Predictive Regressions: A Reduced-Bias Estimation Method*. Journal of Financial and Quantitative Analysis.
- Goyal, A. and Welch, I. (2008). *A Comprehensive Look at the Empirical Performance of Equity Premium Prediction*. Review of Financial Studies.
- Shiller, R. (2000). *Irrational Exuberance*. Princeton University Press (monthly S&P data since 1871).
- Cox, J., Ingersoll, J. & Ross, S. (1985). *A Theory of the Term Structure of Interest Rates*. Econometrica.
- Hull, J. & White, A. (1990). *Pricing Interest-Rate-Derivative Securities*. Review of Financial Studies.
- Henrard, M. (2024). *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition. muRisQ and OpenGamma.
- European Central Bank. *Compounded €STR average rates and index* (calculation methodology published with the EST series).
- Federal Reserve Bank of New York. *SOFR Averages and Index* (calculation methodology).
- ISDA (2020). *IBOR Fallbacks Supplement* (Supplement 70 to the 2006 ISDA Definitions).
- Hull, J. & White, A. (1994). *Numerical Procedures for Implementing Term Structure Models I: Single-Factor Models*. Journal of Derivatives.
- Jamshidian, F. (1989). *An Exact Bond Option Formula*. Journal of Finance.
- Brigo, D. & Mercurio, F. (2006). *Interest Rate Models – Theory and Practice*. Springer.
- Kalotay, A., Williams, G. and Fabozzi, F. (1993). *A Model for Valuing Bonds and Embedded Options*. Financial Analysts Journal.
