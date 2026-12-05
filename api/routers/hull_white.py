"""Hull-White one-factor model on the market curve: calibration to co-terminal swaptions, Bermudan swaption by tree,
European swaptions (Jamshidian) and the caplet vol term structure the model implies."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import date
from functools import lru_cache
from typing import Literal, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from scipy.optimize import brentq
from scipy.stats import norm

from api.provenance import check, curve_input, inp, method, money, num, panel, pct, bp, raw, step, txt
from api.routers.caps_fx import _curve, _curves_version
from api.routers.swaptions import _build
from qplat.instruments.fixed_income import CallableBond, FixedRateBond
from qplat.models.hull_white import HullWhite, bermudan, calibrate, rollback
from qplat.pricers.callable_bond import effective, oas, straight_price, tree_price, yield_to_date
from qplat.pricers.swaption import implied_vol, price_swaption, swap_rate

router = APIRouter(prefix="/api/hull-white", tags=["hull-white"])


class HWRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    final_years: int = Field(10, ge=2, le=30, description="end of every underlying swap")
    first_exercise_years: int = Field(1, ge=1, le=29)
    kind: Literal["payer", "receiver"] = "payer"
    strike: Optional[float] = Field(None, ge=-0.05, le=0.5, description="None: forward rate of the longest underlying")
    notional: float = Field(10_000_000, gt=0)
    calibrate: Literal["sigma", "both", "none"] = "sigma"
    a: float = Field(0.03, gt=0, le=1, description="mean reversion (fixed unless calibrate = both)")
    sigma: float = Field(0.009, gt=0, le=0.1, description="used when calibrate = none")
    vol: float = Field(0.009, gt=0, le=0.05, description="normal vol of every co-terminal swaption (flat strip)")
    steps_per_year: int = Field(48, ge=12, le=200)


def _bachelier_caplet(F: float, K: float, T: float, vol: float) -> float:
    sd = vol * math.sqrt(T)
    d = (F - K) / sd
    return (F - K) * norm.cdf(d) + sd * norm.pdf(d)


def _price(req: HWRequest) -> dict:
    if req.first_exercise_years >= req.final_years:
        raise HTTPException(422, "le premier exercice doit précéder la fin du swap")
    curve = _curve(req.currency)
    ks = list(range(req.first_exercise_years, req.final_years))
    und = [_build(req.currency, 12 * k, req.final_years - k, 1, strike=0.0, kind=req.kind, notional=req.notional)[0] for k in ks]
    K = swap_rate(und[0], curve) if req.strike is None else req.strike
    und = [replace(sw, strike=K) for sw in und]
    fwd = [swap_rate(sw, curve) for sw in und]
    # market prices of the co-terminal strip: Bachelier at the typed normal vol, struck at K
    market = np.array([price_swaption(sw, curve, req.vol, "bachelier") for sw in und])
    try:
        if req.calibrate == "none":
            a, sigma, rmse = req.a, req.sigma, None
        else:
            cal = calibrate(curve, und, market, a=None if req.calibrate == "both" else req.a, a0=req.a, sigma0=req.vol)
            a, sigma, rmse = cal.a, cal.sigma, cal.rmse_bp
        hw = HullWhite(curve, a, sigma)
        jam = np.array([hw.swaption(sw) for sw in und])
        berm = bermudan(hw, und, req.steps_per_year)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    def iv(sw, price):
        try:
            return implied_vol(sw, curve, price, "bachelier")
        except ValueError:
            return None

    strip = [{"expiry": k, "tenor": req.final_years - k, "forward": f, "market_vol": req.vol, "market": float(m), "model": float(j),
              "model_vol": iv(sw, j), "tree": float(e)}
             for k, sw, f, m, j, e in zip(ks, und, fwd, market, jam, berm.europeans_tree)]
    # exercise boundary: critical x -> the swap rate of the remaining swap at that node
    boundary = []
    for sw, m, xb in zip(und, berm.exercise_steps, berm.boundary):
        if xb is None:
            boundary.append(None)
            continue
        t = float(berm.tree.times[m])
        bonds = hw.discount(t, sw.pay, xb)
        boundary.append(float((hw.discount(t, max(sw.start, t), xb) - bonds[-1]) / np.dot(sw.accruals, bonds)))
    # tree fit of today's curve
    grid = berm.tree
    Q_check = []
    for t_chk in np.linspace(grid.times[-1] / 5, grid.times[-1], 5):
        m = int(round(t_chk / grid.dt))
        v = np.ones(2 * min(m, grid.jmax) + 1)
        for k in range(m - 1, -1, -1):
            v = rollback(grid, v, k)
        Q_check.append(abs(float(v[0]) / float(curve.discount(grid.times[m])) - 1))
    # caplet vol term structure implied by the model (annual caplets, at the money)
    caps = {"expiry": [], "normal_vol": []}
    for T in range(1, req.final_years):
        p0, p1 = float(curve.discount(T)), float(curve.discount(T + 1))
        F = p0 / p1 - 1
        price = hw.caplet(T, T + 1, 1.0, F) / p1
        try:
            caps["normal_vol"].append(brentq(lambda v: _bachelier_caplet(F, F, T, v) - price, 1e-6, 0.2, xtol=1e-12))
            caps["expiry"].append(T)
        except ValueError:
            continue
    # what mean reversion does: Bermudan premium over the best European, sigma recalibrated for each a
    by_a = {"a": [], "bermudan": [], "max_european": []}
    if req.calibrate != "none":
        for aa in (0.005, 0.02, 0.05, 0.1, 0.2):
            try:
                c2 = calibrate(curve, und, market, a=aa, sigma0=sigma)
                h2 = HullWhite(curve, aa, c2.sigma)
                b2 = bermudan(h2, und, 12)
                by_a["a"].append(aa)
                by_a["bermudan"].append(b2.price)
                by_a["max_european"].append(float(max(b2.europeans_tree)))   # same tree as the Bermudan
            except ValueError:
                continue

    best = int(np.argmax(jam))
    ccy = req.currency
    out = {
        "a": a, "sigma": sigma, "rmse_bp": rmse, "strike": K, "strip": strip, "bermudan": berm.price,
        "max_european": float(jam[best]), "best_expiry": ks[best], "switch_premium": berm.switch_premium,
        "boundary": {"expiry": [float(sw.expiry) for sw in und], "rate": boundary}, "caps": caps, "by_a": by_a,
        "tree": {"steps": len(grid.times) - 1, "dt": grid.dt, "jmax": grid.jmax, "dx": grid.dx, "curve_error": max(Q_check)},
    }
    tree_gap = max(abs(e / j - 1) for e, j in zip(berm.europeans_tree, jam) if j > 1e-8 * req.notional)
    calib_txt = {"sigma": txt("σ calé sur la rangée co-terminale, a fixé", "σ fitted to the co-terminal strip, a fixed"),
                 "both": txt("a et σ calés sur la rangée co-terminale", "a and σ fitted to the co-terminal strip"),
                 "none": txt("a et σ saisis", "a and σ typed")}[req.calibrate]
    out["provenance"] = panel(
        inputs=[curve_input(ccy, req.final_years),
                inp(txt("Bermudéenne", "Bermudan"), raw(f"{req.first_exercise_years}y → {req.final_years}y, {req.kind}"), "contract",
                    txt("Exercice chaque année de {0} à {1} an ; le swap se termine toujours à {2} an.", "Exercise every year from {0} to {1} y; the swap always ends at {2} y.",
                        num(ks[0], 0), num(ks[-1], 0), num(req.final_years, 0))),
                inp(raw("Strike"), pct(K, 3), "model" if req.strike is None else "contract",
                    txt("À la monnaie de la plus longue swaption sous-jacente.", "At the money of the longest underlying swaption.") if req.strike is None else None),
                inp(txt("Vols des swaptions co-terminales", "Co-terminal swaption vols"), bp(req.vol), "typed",
                    txt("Saisie, la même pour toutes : les vols de swaptions ne sont pas diffusées gratuitement.", "Typed, the same for all: swaption vols are not published for free.")),
                inp(txt("Retour à la moyenne a", "Mean reversion a"), num(a, 4), "model" if req.calibrate == "both" else "typed", calib_txt)],
        intro=txt("Le modèle de Hull-White fait suivre au taux court un Ornstein-Uhlenbeck dont la dérive θ(t) recolle la courbe du jour. "
                  "Calé sur les swaptions européennes, il valorise la bermudéenne, qui laisse choisir la date d'entrée dans le swap.",
                  "The Hull-White model makes the short rate an Ornstein-Uhlenbeck process whose drift θ(t) fits today's curve. "
                  "Fitted to European swaptions, it values the Bermudan, which lets the holder choose when to enter the swap."),
        steps=[step(txt("Prix de marché de la rangée", "Market prices of the strip"), "N·A(0)·Bachelier(S_k, K, T_k, σ_N)", money(float(market.sum()), ccy, 0)),
               step(txt("Calibration", "Calibration"), "min Σ (V_k^{HW}/V_k^{marché} − 1)²", txt("a = {0}, σ = {1}", "a = {0}, σ = {1}", num(a, 4), bp(sigma))),
               step(txt("Swaptions européennes (Jamshidian)", "European swaptions (Jamshidian)"), "Σ c_i · Put(P(T,T_i)/P(T,T_0), X_i),  X_i = R_i(x*)",
                    txt("la plus chère : {0} ({1} an)", "the dearest: {0} ({1} y)", money(float(jam[best]), ccy, 0), num(ks[best], 0))),
               step(txt("Arbre trinomial", "Trinomial tree"), "V = σ²(1 − e^{−2aΔt})/(2a),  Δx = √(3V),  j_max = ⌈0,184 / (aΔt)⌉",
                    txt("{0} pas, j_max = {1}", "{0} steps, j_max = {1}", num(len(grid.times) - 1, 0), num(grid.jmax, 0))),
               step(txt("Bermudéenne", "Bermudan"), "V_m = max(swap_m, E[e^{−rΔt} V_{m+1}])", money(berm.price, ccy, 0))],
        methods=[method(txt("Formule fermée (Jamshidian)", "Closed form (Jamshidian)"), txt("Swaption = somme d'options sur zéro-coupons, chacune log-normale sous la mesure forward.",
                                                                                         "Swaption = sum of zero-coupon bond options, each lognormal under the forward measure."),
                        raw("—"), txt("Exacte dans le modèle ; sert à la calibration.", "Exact in the model; used for the calibration."), value=money(float(jam[best]), ccy, 0), doc="21.9"),
                 method(txt("Arbre de Hull-White", "Hull-White tree"), txt("Arbre trinomial sur x, décalé à chaque pas pour reprendre P(0,t).", "Trinomial tree on x, shifted at each step to reprice P(0,t)."),
                        txt("{0} pas par an ; dates d'exercice ramenées au pas le plus proche.", "{0} steps a year; exercise dates moved to the nearest step.", num(req.steps_per_year, 0)),
                        txt("Seule des deux méthodes à gérer l'exercice anticipé.", "The only one of the two that handles early exercise."), value=money(berm.price, ccy, 0), doc="21.9")],
        checks=[check(txt("L'arbre reprend la courbe du jour", "The tree reprices today's curve"), "max |Σ_j Q_{m,j} / P(0,t_m) − 1|",
                      txt("{0}", "{0}", num(max(Q_check), 10)), max(Q_check) < 1e-9),
                check(txt("Arbre = Jamshidian sur chaque européenne", "Tree = Jamshidian on each European"), "max |V^{arbre}_k / V^{Jamshidian}_k − 1|",
                      txt("{0}", "{0}", pct(tree_gap, 2)), tree_gap < 0.01),
                check(txt("Bermudéenne ≥ plus chère des européennes", "Bermudan ≥ dearest European"), "V^{berm} ≥ max_k V_k",
                      txt("{0} ≥ {1}", "{0} ≥ {1}", money(berm.price, ccy, 0), money(float(max(berm.europeans_tree)), ccy, 0)), berm.price >= max(berm.europeans_tree) - 1e-9 * req.notional)],
        notes=txt("Avec une rangée de vols plate et un seul facteur, les taux de toutes maturités sont parfaitement corrélés : a règle la décorrélation effective, donc la valeur de l'option de choisir la date.",
                  "With a flat vol strip and a single factor, rates of all maturities are perfectly correlated: a sets the effective decorrelation, hence the value of the option to choose the date."),
        doc="21.9")
    return out


@lru_cache(maxsize=64)
def _price_cached(payload: str, _version: str, _day: str) -> dict:
    return _price(HWRequest.model_validate_json(payload))


@router.post("/price")
def price(req: HWRequest):
    """Hull-White fitted to the curve and to a co-terminal swaption strip; Bermudan swaption by trinomial tree."""
    return _price_cached(req.model_dump_json(), _curves_version(), date.today().isoformat())


# ----------------------------------------------------------------------------- callable and puttable bonds

class CallableRequest(BaseModel):
    currency: Literal["USD", "EUR"] = "EUR"
    maturity_years: int = Field(10, ge=2, le=30)
    coupon: float = Field(0.035, ge=0, le=0.2)
    frequency: Literal[1, 2] = 1
    kind: Literal["callable", "puttable"] = "callable"
    first_exercise_years: int = Field(3, ge=1, le=29)
    schedule: Literal["coupon", "annual", "once"] = "annual"
    strike: float = Field(100.0, ge=50, le=150, description="clean exercise price per 100")
    calibrate: Literal["sigma", "none"] = "sigma"
    vol: float = Field(0.009, gt=0, le=0.05, description="normal vol of the co-terminal swaptions (calibrate = sigma)")
    a: float = Field(0.03, gt=0, le=1)
    sigma: float = Field(0.009, gt=0, le=0.1, description="used when calibrate = none")
    market_price: Optional[float] = Field(None, gt=20, le=200, description="clean price per 100: gives the OAS")
    steps_per_year: int = Field(48, ge=12, le=200)


def _callable(req: CallableRequest) -> dict:
    if req.first_exercise_years >= req.maturity_years:
        raise HTTPException(422, "le premier exercice doit précéder l'échéance")
    curve = _curve(req.currency)
    bond = FixedRateBond(maturity=float(req.maturity_years), coupon_rate=req.coupon, face=100.0, frequency=req.frequency)
    dates = [float(t) for t in bond.coupon_times() if req.first_exercise_years - 1e-9 <= t < req.maturity_years - 1e-9]
    if req.schedule == "annual":
        dates = [t for t in dates if abs(t - round(t)) < 1e-9]
    elif req.schedule == "once":
        dates = dates[:1]
    strikes = (req.strike,) * len(dates)
    cb = CallableBond(bond=bond, call_times=tuple(dates), call_prices=strikes) if req.kind == "callable" \
        else CallableBond(bond=bond, put_times=tuple(dates), put_prices=strikes)
    sign = -1 if req.kind == "callable" else 1
    steps = req.steps_per_year

    # sigma fitted to the ATM co-terminal swaptions of the exercise schedule (expiry k, end = maturity), a typed
    ks = list(range(req.first_exercise_years, req.maturity_years))
    rmse, strip = None, []
    try:
        if req.calibrate == "sigma":
            und = []
            for k in ks:
                sw = _build(req.currency, 12 * k, req.maturity_years - k, 1, strike=0.0, kind="payer", notional=1.0)[0]
                und.append(replace(sw, strike=swap_rate(sw, curve)))
            market = np.array([price_swaption(sw, curve, req.vol, "bachelier") for sw in und])
            cal = calibrate(curve, und, market, a=req.a, sigma0=req.vol)
            sigma, rmse = cal.sigma, cal.rmse_bp
            strip = [{"expiry": k, "tenor": req.maturity_years - k, "market": float(m), "model": float(p)}
                     for k, m, p in zip(ks, cal.market_prices, cal.model_prices)]
        else:
            sigma = req.sigma
        hw = HullWhite(curve, req.a, sigma)
        accrued = bond.accrued_interest()
        spread = oas(hw, cb, req.market_price + accrued, steps) if req.market_price is not None else 0.0
    except ValueError as exc:
        raise HTTPException(422, "prix de marché incompatible avec le modèle" if req.market_price is not None else str(exc)) from exc

    res = tree_price(hw, cb, steps, spread)
    straight_tree = tree_price(hw, cb, steps, spread, exercise=False).price
    straight = straight_price(curve, bond, spread)
    eff, eff_st = effective(hw, cb, spread, steps_per_year=steps), effective(hw, cb, spread, steps_per_year=steps, exercise=False)
    shifts = [s * 1e-4 for s in range(-200, 201, 50)]
    profile = {"shift_bp": [s * 1e4 for s in shifts], "bond": [], "straight": []}
    for s in shifts:
        m = replace(hw, curve=curve.shifted(s))
        profile["bond"].append(tree_price(m, cb, steps, spread).price - accrued)
        profile["straight"].append(straight_price(m.curve, bond, spread) - accrued)
    by_sigma = {"sigma": [], "price": []}
    for v in (0.002, 0.005, 0.0075, 0.01, 0.0125, 0.015, 0.02):
        by_sigma["sigma"].append(v)
        by_sigma["price"].append(tree_price(HullWhite(curve, req.a, v), cb, steps, spread).price - accrued)
    # European check on the first date (no spread): tree against Jamshidian
    times, amounts = bond.cashflows()
    later = times > dates[0] + 1e-9
    euro_tree = tree_price(hw, cb, steps, 0.0, only=(dates[0],)).price
    euro_closed = straight_price(curve, bond) + sign * hw.bond_option(dates[0], times[later], amounts[later], req.strike, 1 if req.kind == "callable" else -1)
    dirty = res.price
    yields = [{"date": t, "yield": yield_to_date(bond, dirty, t, req.strike)} for t in dates]
    ytm = yield_to_date(bond, dirty, bond.maturity, 100.0)
    worst = min([y["yield"] for y in yields] + [ytm]) if req.kind == "callable" else max([y["yield"] for y in yields] + [ytm])
    option = sign * (dirty - straight)
    ccy = req.currency
    out = {
        "a": req.a, "sigma": sigma, "rmse_bp": rmse, "strip": strip, "oas": spread if req.market_price is not None else None,
        "price": dirty - accrued, "straight": straight - accrued, "straight_tree": straight_tree - accrued, "option": option,
        "dates": dates, "boundary": [{"time": b.time, "rate": b.critical_rate} for b in res.boundary],
        "effective": {"duration": eff.duration, "convexity": eff.convexity},
        "effective_straight": {"duration": eff_st.duration, "convexity": eff_st.convexity},
        "profile": profile, "by_sigma": by_sigma, "ytm": ytm, "yields": yields, "worst": worst,
        "european": {"date": dates[0], "tree": euro_tree - accrued, "closed": euro_closed - accrued},
        "tree": {"steps": res.steps, "dt": res.dt},
    }
    holder = req.kind == "puttable"
    who = txt("le porteur peut revendre", "the holder may sell back") if holder else txt("l'émetteur peut rembourser", "the issuer may redeem")
    sched = {"coupon": txt("à chaque coupon", "at every coupon"), "annual": txt("chaque année", "every year"), "once": txt("une seule fois", "once")}[req.schedule]
    inputs = [curve_input(ccy, float(req.maturity_years)),
              inp(txt("Obligation", "Bond"), raw(f"{pct_s(req.coupon)} {req.maturity_years}y"), "contract",
                  txt("Coupon {0} payé {1} fois par an, nominal 100.", "Coupon {0} paid {1} times a year, face 100.", pct(req.coupon, 3), num(req.frequency, 0))),
              inp(txt("Option", "Option"), raw(f"{req.strike:g}"), "contract",
                  txt("{0} au prix {1} (pied de coupon), {2}, à partir de {3} an ; {4} dates.", "{0} at {1} (clean), {2}, from year {3}; {4} dates.",
                      who, num(req.strike, 2), sched, num(req.first_exercise_years, 0), num(len(dates), 0))),
              inp(txt("Vol du taux court σ", "Short-rate vol σ"), bp(sigma), "model" if req.calibrate == "sigma" else "typed",
                  txt("Calée sur les swaptions ATM co-terminales des dates d'exercice, vol normale saisie {0}.",
                      "Fitted to the ATM co-terminal swaptions of the exercise dates, typed normal vol {0}.", bp(req.vol)) if req.calibrate == "sigma"
                  else txt("Saisie.", "Typed.")),
              inp(txt("Retour à la moyenne a", "Mean reversion a"), num(req.a, 4), "typed", None)]
    if req.market_price is not None:
        inputs.append(inp(txt("Prix de marché", "Market price"), num(req.market_price, 3), "typed",
                          txt("Prix pied de coupon saisi : l'OAS est le spread qui le retrouve.", "Typed clean price: the OAS is the spread that matches it.")))
    euro_gap = abs(euro_tree - euro_closed)
    out["provenance"] = panel(
        inputs=inputs,
        intro=txt("Une obligation callable est une obligation classique moins une option bermudéenne de remboursement anticipé laissée à l'émetteur ; "
                  "une puttable lui ajoute une option de revente laissée au porteur. L'arbre de Hull-White, calé sur la courbe, décide à chaque date "
                  "s'il vaut mieux exercer.",
                  "A callable bond is a plain bond minus a Bermudan early-redemption option held by the issuer; a puttable adds a put held by the "
                  "holder. The Hull-White tree, fitted to the curve, decides at each date whether exercising is better."),
        steps=[step(txt("Obligation sans option", "Straight bond"), "Σ c_i P(0,t_i) e^{−s t_i}", num(straight - accrued, 4)),
               step(txt("Remontée de l'arbre", "Backward induction"), "V_m = E[e^{−(r+s)Δt} V_{m+1}] + Σ c P(t_m, t_c | x)",
                    txt("{0} pas de {1} an", "{0} steps of {1} y", num(res.steps, 0), num(res.dt, 5))),
               step(txt("Exercice", "Exercise"), "V = min(V, (K + c_e) P(t_m, t_e | x))" if not holder else "V = max(V, (K + c_e) P(t_m, t_e | x))",
                    num(dirty - accrued, 4)),
               step(txt("Valeur de l'option", "Option value"), "|V_{sans option} − V|", num(option, 4)),
               step(txt("Duration effective", "Effective duration"), "(P₋ − P₊) / (2 P Δy),  Δy = 25 bp, OAS fixe", num(eff.duration, 3))],
        methods=[method(txt("Arbre trinomial de Hull-White", "Hull-White trinomial tree"),
                        txt("Arbre sur x décalé pas à pas pour reprendre la courbe ; obligations aux nœuds en formule fermée.",
                            "Tree on x shifted step by step to reprice the curve; bonds at the nodes in closed form."),
                        txt("{0} pas par an, pas multiple de la période des coupons.", "{0} steps a year, a divisor of the coupon period.", num(steps, 0)),
                        txt("Gère l'exercice bermudéen ; σ calé sur les swaptions de mêmes dates.", "Handles Bermudan exercise; σ fitted to swaptions of the same dates."),
                        value=num(dirty - accrued, 4), doc="21.11"),
                 method(txt("Formule fermée (Jamshidian)", "Closed form (Jamshidian)"),
                        txt("Une seule date d'exercice : option européenne sur les flux restants, somme d'options sur zéro-coupons.",
                            "A single exercise date: European option on the remaining flows, a sum of zero-coupon options."),
                        raw("—"), txt("Sert de contrôle de l'arbre.", "Used to check the tree."), value=num(euro_closed - accrued, 4), doc="21.11")],
        checks=[check(txt("L'arbre reprend l'obligation sans option", "The tree reprices the straight bond"), "|V^{arbre} − Σ c_i P(0,t_i)|",
                      num(abs(straight_tree - straight), 8), abs(straight_tree - straight) < 1e-6 * straight),
                check(txt("Arbre = Jamshidian sur la première date seule", "Tree = Jamshidian on the first date alone"), "|V^{arbre}_{eur} − V^{fermée}_{eur}|",
                      txt("{0} contre {1}", "{0} vs {1}", num(euro_tree - accrued, 4), num(euro_closed - accrued, 4)), euro_gap < 0.02),
                check(txt("Callable ≤ sans option ≤ puttable", "Callable ≤ straight ≤ puttable"), "V^{call} ≤ V ≤ V^{put}",
                      txt("{0} et {1}", "{0} and {1}", num(dirty - accrued, 4), num(straight - accrued, 4)), option >= -1e-9)],
        notes=txt("Sans cotation d'obligation callable gratuite, le prix de marché est saisi ; sans lui, l'OAS vaut zéro et le prix est celui du modèle. "
                  "La vol des swaptions est une hypothèse saisie.",
                  "With no free callable bond quotes, the market price is typed; without it the OAS is zero and the price is the model's. "
                  "The swaption vol is a typed assumption."),
        doc="21.11")
    return out


def pct_s(x: float) -> str:
    return f"{x * 100:.3g}%"


@lru_cache(maxsize=64)
def _callable_cached(payload: str, _version: str, _day: str) -> dict:
    return _callable(CallableRequest.model_validate_json(payload))


@router.post("/callable")
def callable_bond(req: CallableRequest):
    """Callable or puttable bond in Hull-White: tree price, option value, OAS, effective duration and convexity."""
    return _callable_cached(req.model_dump_json(), _curves_version(), date.today().isoformat())
