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
from qplat.models.hull_white import HullWhite, bermudan, calibrate, rollback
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
                by_a["max_european"].append(float(max(c2.model_prices)))
            except ValueError:
                continue

    best = int(np.argmax(jam))
    ccy = req.currency
    out = {
        "a": a, "sigma": sigma, "rmse_bp": rmse, "strike": K, "strip": strip, "bermudan": berm.price,
        "max_european": float(jam[best]), "best_expiry": ks[best], "switch_premium": berm.price - float(jam[best]),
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
