"""Provenance panels of the rate and FX products: bonds, futures, FRA, caps / floors, swaptions, EUR/USD options."""

from __future__ import annotations

import math

import numpy as np
from scipy.stats import norm

from api.provenance import (
    check, curve_input, inp, market_inputs, method, money, num, panel, pct, raw, step, txt, bp, date,
)

BUMP_CURVE = txt("Translation de toute la courbe de ±1 bp, le reste inchangé.", "Shift of the whole curve by ±1 bp, everything else unchanged.")


def _years(T: float) -> dict:
    return txt("{0} an", "{0} y", num(T, 3))


# ----------------------------------------------------------------------------- bonds and futures

def bond(req, a, times, amounts, dfs) -> dict:
    ccy = req.currency
    n = len(times)
    pv = amounts * dfs
    y, f = a.ytm, req.frequency
    at_ytm = float(np.sum(amounts * (1 + y / f) ** (-f * times)))
    steps = [step(txt("Flux restants", "Remaining cash flows"), "CF_i = c/m (+ 100 en t_n)", txt("{0} flux, coupon {1} par période", "{0} flows, coupon {1} per period", num(n, 0), num(100 * req.coupon_rate / f, 3))),
             step(txt("Premier flux actualisé", "First discounted flow"), "CF₁·P(0,t₁)", num(float(pv[0]), 4)),
             step(txt("Dernier flux actualisé", "Last discounted flow"), "CF_n·P(0,t_n)", num(float(pv[-1]), 4)),
             step(txt("Prix plein (dirty)", "Dirty price"), "Σ CF_i·P(0,t_i)", num(a.dirty_price, 4)),
             step(txt("Coupon couru", "Accrued coupon"), "AI = c/m × (1 − m·t_{next})", num(a.accrued, 4)),
             step(txt("Prix pied de coupon (clean)", "Clean price"), "P_{dirty} − AI", num(a.clean_price, 4)),
             step(txt("Rendement actuariel", "Yield to maturity"), "Σ CF_i (1 + y/m)^{−m·t_i} = P_{dirty}", pct(y, 3)),
             step(txt("Duration modifiée", "Modified duration"), "D_{Mac} / (1 + y/m)", num(a.modified_duration, 3)),
             step(raw("DV01"), "[P(r − 1 bp) − P(r + 1 bp)] / 2", num(a.dv01, 4))]
    # the DV01 shifts the continuously compounded zero rates: its first-order match is the Macaulay duration
    # (dP/dy_c = D_Mac·P with y_c = m ln(1 + y/m)), not the modified one, which is (1 + y/m) smaller
    approx = a.macaulay_duration * a.dirty_price * 1e-4
    return panel(
        inputs=[curve_input(ccy, float(times[-1])), inp(raw("Coupon"), pct(req.coupon_rate, 3), "contract", txt("Payé {0} fois par an.", "Paid {0} times a year.", num(f, 0))),
                inp(txt("Maturité", "Maturity"), num(req.maturity, 3), "contract", txt("Échéancier régulier calculé à rebours depuis la maturité.", "Regular schedule computed backwards from maturity.")),
                inp(txt("Nominal", "Face"), num(100, 0), "assumption")],
        intro=txt("Chaque flux est actualisé sur la courbe zéro du jour : il n'y a pas de spread de crédit, c'est le prix d'un emprunt d'État sur cette courbe.",
                  "Each cash flow is discounted on today's zero curve: there is no credit spread, this is the price of a government bond on that curve."),
        steps=steps,
        methods=[method(txt("Actualisation des flux", "Discounting the cash flows"), txt("Prix = somme des flux × facteur d'actualisation lu sur la courbe à chaque date.", "Price = sum of cash flows × discount factor read on the curve at each date."),
                        txt("Interpolation log-linéaire des facteurs d'actualisation entre piliers.", "Log-linear interpolation of discount factors between pillars."),
                        txt("Sans arbitrage par construction ; le rendement actuariel n'est qu'une autre façon d'écrire ce prix.", "Arbitrage-free by construction; the yield to maturity is just another way of writing this price."),
                        value=num(a.dirty_price, 4), greeks=BUMP_CURVE, doc="4.1")],
        checks=[check(txt("Le rendement redonne le prix", "The yield gives back the price"), "Σ CF_i (1 + y/m)^{−m·t_i}", txt("{0} = {1}", "{0} = {1}", num(at_ytm, 6), num(a.dirty_price, 6)),
                      abs(at_ytm - a.dirty_price) < 1e-6, txt("Le rendement est le taux unique qui reproduit le prix de la courbe.", "The yield is the single rate that reproduces the curve price.")),
                check(txt("DV01 ≈ duration × prix × 1 bp", "DV01 ≈ duration × price × 1 bp"), "D_{Mac}·P·10^{−4}", txt("{0} contre {1}", "{0} against {1}", num(a.dv01, 4), num(approx, 4)),
                      abs(a.dv01 - approx) < 0.05 * abs(approx) + 1e-6, txt("Le DV01 déplace les taux zéro continus : au premier ordre il vaut la duration de Macaulay (et non la modifiée, plus petite d'un facteur 1 + y/m) × prix × 1 bp ; l'écart restant vient de la forme de la courbe.", "The DV01 shifts the continuous zero rates: to first order it equals the Macaulay duration (not the modified one, smaller by a factor 1 + y/m) × price × 1 bp; the remaining gap comes from the curve shape."))],
        doc="4.1")


def equity_future(ticker: str, spot: float, spot_date: str, q: float, ccy: str, T: float, price: float) -> dict:
    from api.provenance import ticker_market

    m = ticker_market(ticker)
    df = math.exp(-q * T) * spot / price
    return panel(
        inputs=[inp(raw("Spot"), money(spot, ccy), "market", txt("Dernier cours en base (Yahoo Finance) du {0}.", "Last price stored (Yahoo Finance), {0}.", date(spot_date))),
                inp(txt("Dividende", "Dividend"), pct(q, 3), "market", txt("Rendement sur 12 mois glissants (Yahoo Finance), mis à jour le {0}.", "Trailing 12-month yield (Yahoo Finance), updated {0}.", date(m.get("dividend_updated")))),
                curve_input(ccy, T), inp(txt("Échéance", "Expiry"), num(T, 3), "contract")],
        intro=txt("Avec des taux déterministes, un future vaut un forward : acheter l'action aujourd'hui et la porter jusqu'à l'échéance coûte la même chose.",
                  "With deterministic rates a future equals a forward: buying the share today and carrying it to expiry costs the same."),
        steps=[step(txt("Facteur d'actualisation", "Discount factor"), "P(0,T)", num(df, 6)),
               step(txt("Dividendes perdus", "Dividends forgone"), "e^{−qT}", num(math.exp(-q * T), 6)),
               step(txt("Prix du future", "Future price"), "S·e^{−qT} / P(0,T)", money(price, ccy, 4)),
               step(txt("Base", "Basis"), "F − S", money(price - spot, ccy, 4))],
        methods=[method(txt("Portage (cost of carry)", "Cost of carry"), txt("Emprunter pour acheter l'action, encaisser ses dividendes, livrer à l'échéance.", "Borrow to buy the share, collect its dividends, deliver at expiry."),
                        txt("Dividende continu au rendement des 12 derniers mois.", "Continuous dividend at the trailing 12-month yield."),
                        txt("Exact sans frais ; en pratique, les dividendes futurs réellement annoncés comptent.", "Exact without costs; in practice the actually announced future dividends matter."),
                        value=money(price, ccy, 4), doc="4.2")],
        doc="4.2")


def bond_future(req, bond, curve, price: float) -> dict:
    times, amounts = bond.cashflows()
    dirty = float(np.sum(amounts * curve.discount(times)))
    before = times <= req.delivery
    pv_c = float(np.sum(amounts[before] * curve.discount(times[before])))
    p_td = float(curve.discount(req.delivery))
    fwd_dirty = (dirty - pv_c) / p_td
    ai = bond.accrued_interest(req.delivery)
    return panel(
        inputs=[curve_input(req.currency, float(times[-1])), inp(raw("Coupon"), pct(req.coupon_rate, 3), "contract"),
                inp(txt("Maturité de l'obligation", "Bond maturity"), num(req.maturity, 3), "contract"),
                inp(txt("Livraison", "Delivery"), num(req.delivery, 3), "contract"),
                inp(txt("Facteur de conversion", "Conversion factor"), num(req.conversion_factor, 4), "contract")],
        intro=txt("On porte l'obligation livrable jusqu'à la livraison : on l'achète au prix plein, on encaisse les coupons d'ici là, on la livre.",
                  "The deliverable bond is carried to delivery: bought at its dirty price, the coupons until then are collected, then it is delivered."),
        steps=[step(txt("Prix plein aujourd'hui", "Dirty price today"), "Σ CF_i·P(0,t_i)", num(dirty, 4)),
               step(txt("Coupons avant livraison (actualisés)", "Coupons before delivery (discounted)"), "Σ_{t_i ≤ T_d} CF_i·P(0,t_i)", num(pv_c, 4)),
               step(txt("Prix plein à terme", "Forward dirty price"), "(P_{dirty} − Σ_{t_i ≤ T_d} CF_i·P_i) / P(0,T_d)", num(fwd_dirty, 4)),
               step(txt("Couru à la livraison", "Accrued at delivery"), "AI(T_d)", num(ai, 4)),
               step(txt("Prix du future", "Future price"), "(F_{dirty} − AI) / CF", num(price, 4))],
        methods=[method(txt("Portage d'un seul livrable", "Carry of a single deliverable"), txt("Prix à terme de l'obligation, divisé par le facteur de conversion.", "Forward price of the bond, divided by the conversion factor."),
                        raw("—"), txt("Simplifié : un seul titre livrable, donc pas d'option « cheapest-to-deliver », ni de délai de livraison, ni d'ajustement de convexité.",
                                      "Simplified: a single deliverable, hence no cheapest-to-deliver option, no delivery timing option and no convexity adjustment."),
                        value=num(price, 4), doc="4.3")],
        doc="4.3")


# ----------------------------------------------------------------------------- FRA

def fra(req, fra_obj, curve, today, fwd: float, value: float, naive: float, cal: str) -> dict:
    t1, t2 = fra_obj.times(today)
    p1, p2 = float(curve.discount(t1)), float(curve.discount(t2))
    n = req.notional * (1 if req.side == "payer" else -1)
    rep = n * (p1 - (1 + fra_obj.strike * fra_obj.tau) * p2)
    return panel(
        inputs=[curve_input(req.currency, t2), inp(txt("Période", "Period"), raw(f"{req.start_months}x{req.end_months}"), "contract",
                                                   txt("Du {0} au {1}, dates reportées en modified following sur le calendrier {2}.", "From {0} to {1}, dates rolled modified following on the {2} calendar.",
                                                       date(fra_obj.start.isoformat()), date(fra_obj.end.isoformat()), raw(cal))),
                inp(raw("Strike"), pct(fra_obj.strike, 3), "contract" if req.strike is not None else "model",
                    None if req.strike is not None else txt("Taux forward du jour : le FRA vaut alors zéro à la signature.", "Today's forward rate: the FRA is then worth zero at inception.")),
                inp(txt("Nominal", "Notional"), money(req.notional, req.currency, 0), "contract")],
        intro=txt("Le taux forward se lit sur la courbe : c'est le taux simple qui relie les deux facteurs d'actualisation de la période.",
                  "The forward rate is read on the curve: the simple rate linking the period's two discount factors."),
        steps=[step(txt("Fraction de la période", "Period accrual"), "τ = (T₂ − T₁) / 360", num(fra_obj.tau, 5)),
               step(txt("Facteur au début", "Discount factor at start"), "P(0,T₁)", num(p1, 6)),
               step(txt("Facteur à la fin", "Discount factor at end"), "P(0,T₂)", num(p2, 6)),
               step(txt("Taux forward", "Forward rate"), "F = [P(0,T₁)/P(0,T₂) − 1] / τ", pct(fwd, 4)),
               step(txt("Valeur", "Value"), "N·τ·P(0,T₂)·(F − K)", money(value, req.currency, 2))],
        methods=[method(txt("Réplication en zéro-coupons", "Replication with zero-coupon bonds"), txt("Le FRA payeur vaut N·[P(0,T₁) − (1 + Kτ)·P(0,T₂)] : un achat et une vente de zéro-coupons.",
                                                                                                 "The payer FRA is worth N·[P(0,T₁) − (1 + Kτ)·P(0,T₂)]: a purchase and a sale of zero-coupon bonds."),
                        txt("Une seule courbe (emprunts d'État) pour actualiser et pour projeter.", "A single curve (government bonds) to discount and to project."),
                        txt("Aucun modèle de taux n'est nécessaire. Un FRA Euribor ou Term SOFR coté contient en plus une prime de crédit et de liquidité.",
                            "No rate model is needed. A quoted Euribor or Term SOFR FRA also carries a credit and liquidity premium."),
                        value=money(value, req.currency, 2), greeks=BUMP_CURVE, doc="4.4")],
        checks=[check(txt("Formule = réplication", "Formula = replication"), "N·τ·P₂·(F − K) = N·[P₁ − (1+Kτ)·P₂]", txt("{0} = {1}", "{0} = {1}", num(value, 4), num(rep, 4)),
                      abs(value - rep) < 1e-6 * max(abs(rep), 1), txt("Les deux écritures sont la même identité.", "Both forms are the same identity."))],
        notes=txt("Avec des mois de 1/12 d'année et sans calendrier, le forward serait {0} ({1} d'écart).", "With months of 1/12 of a year and no calendar, the forward would be {0} ({1} gap).",
                  pct(naive, 4), bp(fwd - naive, 2)),
        doc="4.4")


# ----------------------------------------------------------------------------- caps and floors

def capfloor(req, out: dict) -> dict:
    caplets = out["caplets"]
    first = caplets[0]
    normal = req.model == "bachelier"
    K, ccy = out["strike"], req.currency
    sd = req.vol * math.sqrt(first["start"])
    if normal:
        d = (first["forward"] - K) / sd
        d_step = step(raw("d"), "(F − K) / (σ_N·√t_{i−1})", num(d))
        f_step = "N·τ·P·[(F − K)·N(d) + σ_N√t·n(d)]"
    else:
        d = (math.log(first["forward"] / K) + 0.5 * sd * sd) / sd
        d_step = step(raw("d₁"), "[ln(F/K) + σ²t/2] / (σ√t)", num(d))
        f_step = "N·τ·P·[F·N(d₁) − K·N(d₂)]"
    p = out["parity"]
    sign = 1 if req.kind == "cap" else -1
    lhs = sign * (out["price"] - p["other_price"])
    return panel(
        inputs=[curve_input(ccy, req.maturity),
                inp(raw("Strike"), pct(K, 3), "model" if req.strike is None else "contract",
                    txt("ATM : taux swap des mêmes périodes, (P(t₁) − P(t_n)) / Σ τ_i P(t_i).", "ATM: swap rate of the same periods, (P(t₁) − P(t_n)) / Σ τ_i P(t_i).") if req.strike is None else None),
                inp(txt("Volatilité", "Volatility"), bp(req.vol) if normal else pct(req.vol, 1), "typed",
                    txt("Saisie : les vols de caps ne sont pas diffusées gratuitement. Une vol {0} pour tous les caplets (vol plate).",
                        "Typed: cap vols are not published for free. One {0} vol for all caplets (flat vol).", raw("normale" if normal else "log-normale"))),
                inp(txt("Maturité", "Maturity"), num(req.maturity, 2), "contract", txt("{0} caplets, la première période (déjà fixée) exclue.", "{0} caplets, the first (already fixed) period excluded.", num(len(caplets), 0)))],
        intro=txt("Un cap est une somme de caplets : chacun est une option sur un taux forward, valorisée par Bachelier ou Black. Le calcul montre le premier caplet.",
                  "A cap is a sum of caplets: each is an option on a forward rate, priced with Bachelier or Black. The calculation shows the first caplet."),
        steps=[step(txt("Période du 1er caplet", "First caplet period"), "[t_{i−1}, t_i]", txt("{0} → {1} an", "{0} → {1} y", num(first["start"], 3), num(first["end"], 3))),
               step(txt("Taux forward", "Forward rate"), "F = [P(t_{i−1})/P(t_i) − 1] / τ", pct(first["forward"], 4)),
               d_step,
               step(txt("Valeur du 1er caplet", "First caplet value"), f_step, money(first["price"], ccy, 2)),
               step(txt("Somme des caplets", "Sum of the caplets"), "Σ_i caplet_i", money(out["price"], ccy, 2))],
        methods=[method(raw("Bachelier" if normal else "Black-76"), txt("Chaque caplet est une option sur son taux forward, payée en fin de période et actualisée.", "Each caplet is an option on its forward rate, paid at the end of the period and discounted."),
                        txt("Vol unique pour tous les caplets ; périodes régulières de 1/fréquence an.", "One vol for all caplets; regular periods of 1/frequency year."),
                        txt("Le modèle normal accepte les taux négatifs, Black non. Le marché cote un smile par strike et une vol par maturité.",
                            "The normal model accepts negative rates, Black does not. The market quotes a smile by strike and a vol by maturity."),
                        value=money(out["price"], ccy, 2), greeks=txt("DV01 et gamma par translation de la courbe ; vega pour 1 point de vol.", "DV01 and gamma by shifting the curve; vega per vol point."), doc="21.1")],
        checks=[check(txt("Cap − floor = swap payeur", "Cap − floor = payer swap"), "Σ N τ_i P(t_i)(F_i − K)", txt("{0} = {1}", "{0} = {1}", money(lhs, ccy, 2), money(p["swap_value"], ccy, 2)),
                      abs(lhs - p["swap_value"]) < 1e-6 * req.notional, txt("Vraie quel que soit le modèle de vol.", "Holds whatever the vol model."))],
        doc="21.1")


# ----------------------------------------------------------------------------- swaptions

def swaption(req, sw, curve, S: float, A: float, g, other_vol, sabr=None, vol_k: float | None = None) -> dict:
    from dataclasses import replace

    from qplat.pricers.swaption import cash_annuity, price_swaption

    twin = price_swaption(replace(sw, kind="receiver" if sw.kind == "payer" else "payer"), curve, vol_k if sabr else req.vol, "black" if sabr else req.model)
    level = A if req.settlement == "swap" else float(curve.discount(sw.start)) * float(cash_annuity(S, len(sw.pay), sw.frequency))
    parity_lhs = sw.phi * (g.price - twin)
    parity_rhs = req.notional * level * (S - sw.strike)
    normal = req.model == "bachelier"
    T = sw.expiry
    vol = vol_k if sabr else req.vol
    sd = vol * math.sqrt(T)
    ccy = req.currency
    if normal:
        d = (S - sw.strike) / sd
        steps_d = [step(raw("d"), "(S − K) / (σ_N·√T)", num(d))]
        unit = sw.phi * (S - sw.strike) * norm.cdf(sw.phi * d) + sd * norm.pdf(d)
        f_opt = "φ(S − K)·N(φd) + σ_N√T·n(d)"
    else:
        d = (math.log(S / sw.strike) + 0.5 * sd * sd) / sd
        steps_d = [step(raw("d₁"), "[ln(S/K) + σ²T/2] / (σ√T)", num(d))]
        unit = sw.phi * (S * norm.cdf(sw.phi * d) - sw.strike * norm.cdf(sw.phi * (d - sd)))
        f_opt = "φ[S·N(φd₁) − K·N(φd₂)]"
    return panel(
        inputs=[curve_input(ccy, sw.pay[-1]),
                inp(raw("Strike"), pct(sw.strike, 3), "model" if req.strike is None else "contract",
                    txt("À la monnaie : le taux swap forward.", "At the money: the forward swap rate.") if req.strike is None else None),
                inp(txt("Volatilité", "Volatility"), bp(req.vol) if normal or sabr else pct(req.vol, 1), "typed",
                    txt("Saisie : les vols de swaptions ne sont pas diffusées gratuitement." + (" Avec SABR, c'est la vol ATM normale ; α en est déduit." if sabr else ""),
                        "Typed: swaption vols are not published for free." + (" With SABR, it is the ATM normal vol; α is backed out from it." if sabr else ""))),
                *([inp(raw("SABR β, ρ, ν"), raw(f"{req.sabr_beta:g} / {req.sabr_rho:g} / {req.sabr_nu:g}"), "typed",
                       txt("α = {0} ; vol de Black au strike {1}.", "α = {0}; Black vol at the strike {1}.", num(sabr.alpha, 5), pct(vol_k, 2)))] if sabr else []),
                inp(txt("Échéance et swap", "Expiry and swap"), raw(f"{req.expiry_months} m × {req.tenor_years} a"), "contract",
                    txt("Exercice en {0} an, swap de {1} paiements fixes.", "Exercise in {0} y, swap of {1} fixed payments.", num(T, 3), num(len(sw.pay), 0))),
                inp(txt("Règlement", "Settlement"), raw(req.settlement), "contract")],
        intro=txt("Avec l'annuité comme numéraire, la swaption est un call (payeuse) ou un put (receveuse) sur le taux swap forward.",
                  "With the annuity as numeraire, the swaption is a call (payer) or a put (receiver) on the forward swap rate."),
        steps=[step(txt("Annuité", "Annuity"), "A = Σ δ_i·P(0,T_i)", num(A, 5)),
               step(txt("Taux swap forward", "Forward swap rate"), "S = [P(0,T₀) − P(0,T_n)] / A", pct(S, 4)),
               *steps_d,
               step(txt("Option par unité d'annuité", "Option per unit of annuity"), f_opt, bp(unit, 2)),
               step(txt("Prime", "Premium"), "N·A·V_{opt}" if req.settlement == "swap" else "N·P(0,T₀)·c(S)·V_{opt}", money(g.price, ccy, 0))],
        methods=[method(raw("SABR + Black-76" if sabr else "Bachelier" if normal else "Black-76"), txt("Option sur le taux swap forward, multipliée par l'annuité.", "Option on the forward swap rate, multiplied by the annuity."),
                        txt("Une vol par option ; jambe fixe en 30/360 (EUR) ou ACT/360 (USD).", "One vol per option; fixed leg in 30/360 (EUR) or ACT/360 (USD)."),
                        txt("Exact sous la mesure de l'annuité pour le règlement en swap ; incompatible avec Black sur les caps (section 21.5).",
                            "Exact under the annuity measure for swap settlement; inconsistent with Black on caps (section 21.5)."),
                        value=money(g.price, ccy, 0), greeks=txt("DV01 et gamma par translation de la courbe ; vega pour 1 point de vol.", "DV01 and gamma by shifting the curve; vega per vol point."), doc="21.5")],
        checks=[check(txt("Payeuse − receveuse = swap forward", "Payer − receiver = forward swap"), "V_{pay} − V_{rec} = N·A·(S − K)",
                      txt("{0} = {1}", "{0} = {1}", money(parity_lhs, ccy, 0), money(parity_rhs, ccy, 0)), abs(parity_lhs - parity_rhs) < 1e-6 * req.notional,
                      txt("Vraie quel que soit le modèle de vol.", "Holds whatever the vol model."))],
        notes=txt("Le même prix correspond à une vol {0} de {1} dans l'autre modèle ; la règle σ_N ≈ σ_B·S ne vaut qu'à la monnaie.",
                  "The same price corresponds to a {0} vol of {1} in the other model; the rule σ_N ≈ σ_B·S only holds at the money.",
                  raw("Black" if normal else "normale"), (pct(other_vol, 2) if normal else bp(other_vol)) if other_vol else raw("—")),
        doc="21.5")


# ----------------------------------------------------------------------------- CMS and convexity

def cms(req, sw, curve, out: dict) -> dict:
    ccy, K = req.currency, out["strike"]
    model = {"normal": "Bachelier", "black": "Black", "sabr": "SABR"}[req.model]
    lia = out["lia"]
    n_acc = req.notional * req.accrual
    return panel(
        inputs=[curve_input(ccy, sw.pay[-1]),
                inp(txt("Coupon CMS", "CMS coupon"), raw(f"{req.tenor_years}y, {req.fixing_months} m"), "contract",
                    txt("Taux swap {0} ans fixé dans {1} an, payé {2} an après le départ du swap.",
                        "{0}-year swap rate fixed in {1} y, paid {2} y after the swap start.", num(req.tenor_years, 0), num(out["T"], 3), num(req.accrual, 2))),
                inp(txt("Smile du taux swap", "Swap-rate smile"), bp(req.vol) if req.model != "black" else pct(req.vol, 1), "typed",
                    txt("Saisi : les vols de swaptions ne sont pas diffusées gratuitement." + (" Vol ATM normale ; β, ρ, ν = {0}." if req.model == "sabr" else ""),
                        "Typed: swaption vols are not published for free." + (" ATM normal vol; β, ρ, ν = {0}." if req.model == "sabr" else ""),
                        raw(f"{req.sabr_beta:g} / {req.sabr_rho:g} / {req.sabr_nu:g}"))),
                inp(raw("Strike"), pct(K, 3), "model" if req.strike is None else "contract",
                    txt("À la monnaie : le taux swap forward.", "At the money: the forward swap rate.") if req.strike is None else None)],
        intro=txt("Un taux swap payé à une autre date que celle de son annuité n'est pas une martingale sous la mesure de paiement : "
                  "son espérance est décalée d'un ajustement de convexité, lu sur le smile des swaptions par réplication statique.",
                  "A swap rate paid on a date other than its annuity's is not a martingale under the payment measure: its expectation is "
                  "shifted by a convexity adjustment, read on the swaption smile by static replication."),
        steps=[step(txt("Annuité et taux swap forward", "Annuity and forward swap rate"), "A = Σ δ_i P(0,T_i),  S₀ = [P(0,T₀) − P(0,T_n)] / A",
                    txt("A = {0}, S₀ = {1}", "A = {0}, S₀ = {1}", num(out["annuity"], 5), pct(out["swap_rate"], 4))),
               step(txt("Modèle linéaire du taux swap terminal", "Linear terminal swap-rate model"), "P(T,T_p)/A(T) = a·S + b,  b = 1/Σδ_i,  a·S₀ + b = P(0,T_p)/A",
                    txt("a = {0}, b = {1}", "a = {0}, b = {1}", num(out["a"], 4), num(out["b"], 4))),
               step(txt("Variance répliquée sur le smile", "Variance replicated on the smile"), "Var(S) = 2∫_{K<S₀} Put(K) dK + 2∫_{K>S₀} Call(K) dK",
                    txt("√Var = {0}", "√Var = {0}", bp(math.sqrt(max(out["variance"], 0.0))))),
               step(txt("Ajustement de convexité", "Convexity adjustment"), "E^{T_p}[S] − S₀ = A·a·Var(S) / P(0,T_p)", bp(out["adjustment"], 2)),
               step(txt("Jambe CMS", "CMS leg"), "N·δ·P(0,T_p)·E^{T_p}[S]", money(out["leg_value"], ccy, 0)),
               step(txt("Caplet CMS", "CMS caplet"), "N·δ·A·[(aK + b)·C(K) + 2a∫_K^∞ C(x) dx]", money(out["caplet"], ccy, 0))],
        methods=[method(raw(f"TSR + {model}"), txt("Réplication statique (Breeden-Litzenberger) du payoff par des swaptions, intégrale par trapèzes.",
                                                  "Static replication (Breeden-Litzenberger) of the payoff with swaptions, trapezoidal integral."),
                        txt("Intégrale coupée à S₀ + 10 σ_N√T (normal, SABR) ou à 8 écarts types logarithmiques (Black) ; Simpson, 2 001 points.", "Integral cut at S₀ + 10 σ_N√T (normal, SABR) or 8 log standard deviations (Black); Simpson, 2,001 points."),
                        txt("Le CMS dépend de tout le smile, surtout de l'aile droite : c'est elle que SABR épaissit.",
                            "The CMS depends on the whole smile, mostly its right wing: SABR fattens it."), value=bp(out["adjustment"], 2), doc="21.7")],
        checks=[check(txt("Caplet − floorlet = CMS forward", "Caplet − floorlet = CMS forward"), "V_{cap} − V_{floor} = N·δ·P(0,T_p)·(E[S] − K)",
                      txt("{0} = {1}", "{0} = {1}", money(out["caplet"] - out["floorlet"], ccy, 0), money(out["parity_rhs"], ccy, 0)),
                      abs(out["caplet"] - out["floorlet"] - out["parity_rhs"]) < 1e-5 * n_acc),
                *([check(txt("Libor in arrears : réplication = formule de Black", "Libor in arrears: replication = Black formula"),
                         "F + τ·Var(L)/(1 + τF)  vs  F(1 + τF e^{σ²T})/(1 + τF)",
                         txt("{0} et {1}", "{0} and {1}", pct(lia["in_arrears"], 4), pct(lia["black_closed_form"], 4)),
                         abs(lia["in_arrears"] - lia["black_closed_form"]) < 2e-7,
                         txt("Égalité exacte en Black ; avec un autre smile, la formule de Black utilise la vol ATM équivalente.",
                             "Exact equality under Black; with another smile, the Black formula uses the equivalent ATM vol."))]
                  if lia and lia.get("black_closed_form") is not None and req.model == "black" else [])],
        notes=txt("Sans ajustement, la jambe vaudrait {0} : l'écart vient seulement de la convexité.",
                  "Without the adjustment, the leg would be worth {0}: the gap comes from convexity alone.", money(out["leg_value_naive"], ccy, 0)),
        doc="21.7")


def cms_spread(req, out: dict) -> dict:
    ccy = req.currency
    lg, sh = out["legs"]["long"], out["legs"]["short"]
    phi = 1 if req.option_type == "call" else -1
    n_acc = req.notional * req.accrual
    from api.provenance import mc_check
    return panel(
        inputs=[curve_input(ccy, out["T"] + req.tenor_long),
                inp(txt("Vols normales", "Normal vols"), raw(f"{lg['vol'] * 1e4:.0f} / {sh['vol'] * 1e4:.0f} bp"), "typed",
                    txt("Saisies : taux {0} ans et {1} ans.", "Typed: {0}-year and {1}-year rates.", num(req.tenor_long, 0), num(req.tenor_short, 0))),
                inp(txt("Corrélation", "Correlation"), num(req.correlation, 2), "typed",
                    txt("Le paramètre clé : non observable directement, il se lit sur les prix de spread options.",
                        "The key parameter: not directly observable, it is read from spread option prices.")),
                inp(raw("Strike"), bp(req.strike), "contract")],
        intro=txt("L'option porte sur l'écart entre deux taux CMS : on calcule d'abord chaque taux CMS ajusté, puis Bachelier sur l'écart.",
                  "The option is on the gap between two CMS rates: each CMS-adjusted rate first, then Bachelier on the spread."),
        steps=[step(txt("Taux CMS ajustés", "CMS-adjusted rates"), "E[S_i] = S_{i,0} + ajustement_i",
                    txt("{0} (+{1}) et {2} (+{3})", "{0} (+{1}) and {2} (+{3})", pct(lg["cms"], 4), bp(lg["adjustment"], 2), pct(sh["cms"], 4), bp(sh["adjustment"], 2))),
               step(txt("Spread forward", "Forward spread"), "F = E[S₁] − E[S₂]", bp(out["spread_forward"], 2)),
               step(txt("Vol du spread", "Spread vol"), "σ² = σ₁² − 2ρσ₁σ₂ + σ₂²", bp(out["spread_vol"], 2)),
               step(txt("Prix", "Price"), "N·δ·P(0,T_p)·[φ(F − K)N(φd) + σ√T n(d)]", money(out["price"], ccy, 0))],
        methods=[method(raw("Bachelier"), txt("Écart supposé gaussien sous la mesure de paiement.", "Spread assumed Gaussian under the payment measure."),
                        txt("Ajustements CMS par réplication sur un smile normal plat.", "CMS adjustments by replication on a flat normal smile."),
                        txt("Les taux peuvent se croiser : un modèle normal est naturel pour un écart.", "Rates can cross: a normal model is natural for a spread."),
                        value=money(out["price"], ccy, 0), doc="21.7"),
                 method(raw("Monte Carlo"), txt("Deux taux gaussiens corrélés simulés à l'échéance.", "Two correlated Gaussian rates simulated at expiry."),
                        txt("{0} trajectoires antithétiques, graine fixe.", "{0} antithetic paths, fixed seed.", num(out["mc"]["paths"], 0)),
                        txt("Contrôle indépendant de la formule fermée.", "Independent check of the closed form."), value=money(out["mc"]["price"], ccy, 0))],
        checks=[check(txt("Call − put = spread forward", "Call − put = forward spread"), "V_{call} − V_{put} = N·δ·P(0,T_p)·(F − K)",
                      txt("{0} = {1}", "{0} = {1}", money(phi * (out["price"] - out["twin"]), ccy, 0), money(phi * out["parity_rhs"], ccy, 0)),
                      abs(phi * (out["price"] - out["twin"]) - phi * out["parity_rhs"]) < 1e-6 * n_acc),
                mc_check(1e4 * out["mc"]["price"] / n_acc, 1e4 * out["mc"]["se"] / n_acc, 1e4 * out["price"] / n_acc,
                         txt("Monte Carlo cohérent avec la formule (en bp du nominal)", "Monte Carlo consistent with the formula (bp of notional)"))],
        notes=txt("Sans les ajustements CMS, l'option vaudrait {0}.", "Without the CMS adjustments, the option would be worth {0}.", money(out["naive"], ccy, 0)),
        doc="21.7")


# ----------------------------------------------------------------------------- EUR/USD options

def fx(req, out: dict, spot_date: str | None) -> dict:
    m, o = out["market"], out["option"]
    K, vol, T = o["strike"], o["vol"], m["T"]
    phi = 1 if req.option_type == "call" else -1
    sd = vol * math.sqrt(T)
    d1 = (math.log(m["spot"] / K) + (m["rd"] - m["rf"] + 0.5 * vol * vol) * T) / sd
    g = o["greeks"]
    price = g["price_usd"] / req.notional
    from qplat.fx.options import gk_greeks

    call = gk_greeks(m["spot"], K, T, m["rd"], m["rf"], vol, 1).price
    put = gk_greeks(m["spot"], K, T, m["rd"], m["rf"], vol, -1).price
    fwd_value = m["spot"] * math.exp(-m["rf"] * T) - K * math.exp(-m["rd"] * T)
    pil = out["smile"]["pillars"]
    rr = pil["25D call"]["vol"] - pil["25D put"]["vol"]
    typed = txt("Saisi : les cotations de vol de change ne sont pas diffusées gratuitement.", "Typed: FX vol quotes are not published for free.")
    return panel(
        inputs=[inp(txt("Spot EUR/USD", "EUR/USD spot"), num(m["spot"], 5), "typed" if req.spot else "market",
                    txt("Dernier cours en base (Yahoo Finance) du {0}.", "Last price stored (Yahoo Finance), {0}.", date(spot_date)) if not req.spot else None),
                curve_input("USD", T, txt("Taux domestique (USD)", "Domestic rate (USD)")), curve_input("EUR", T, txt("Taux étranger (EUR)", "Foreign rate (EUR)")),
                inp(txt("Vol ATM", "ATM vol"), pct(req.atm, 2), "typed", typed), inp(raw("Risk reversal 25Δ"), pct(req.rr25, 2), "typed", typed),
                inp(raw("Butterfly 25Δ"), pct(req.bf25, 2), "typed", typed), inp(txt("Échéance", "Expiry"), num(T, 3), "contract")],
        intro=txt("Le smile est reconstruit par Vanna-Volga à partir des trois cotations, puis l'option est valorisée par Garman-Kohlhagen à la vol du smile en son strike.",
                  "The smile is rebuilt with Vanna-Volga from the three quotes, then the option is priced with Garman-Kohlhagen at the smile vol at its strike."),
        steps=[step(txt("Forward", "Forward"), "F = S·e^{(r_d − r_f)T}", num(m["forward"], 5)),
               step(raw("Strike"), "Δ(K, σ(K)) = Δ_{cible}" if req.strike_mode == "delta" else "K", num(K, 5)),
               step(txt("Vol du smile au strike", "Smile vol at the strike"), "Vanna-Volga(K)", pct(vol, 3)),
               step(raw("d₁"), "[ln(S/K) + (r_d − r_f + σ²/2)T] / (σ√T)", num(d1)),
               step(txt("Prix (USD par EUR)", "Price (USD per EUR)"), "φ[S·e^{−r_f T}·N(φd₁) − K·e^{−r_d T}·N(φd₂)]", num(price, 6)),
               step(txt("Prix pour le nominal", "Price for the notional"), "× N (EUR)", money(g["price_usd"], "USD", 0))],
        methods=[method(txt("Garman-Kohlhagen + Vanna-Volga", "Garman-Kohlhagen + Vanna-Volga"),
                        txt("Black-Scholes avec deux taux (USD et EUR). La vol vient d'un smile qui reprend exactement les cotations ATM, 25Δ call et 25Δ put.",
                            "Black-Scholes with two rates (USD and EUR). The vol comes from a smile that matches exactly the ATM, 25Δ call and 25Δ put quotes."),
                        txt("Convention de delta {0}.", "{0} delta convention.", raw(m["convention"])),
                        txt("Standard du marché des changes pour interpoler entre trois cotations ; extrapoler loin des 10Δ est fragile.",
                            "FX market standard to interpolate between three quotes; extrapolating far beyond 10Δ is fragile."),
                        value=money(g["price_usd"], "USD", 0), greeks=txt("Formules fermées de Garman-Kohlhagen à la vol du smile.", "Garman-Kohlhagen closed forms at the smile vol."), doc="21.4")],
        checks=[check(txt("Parité call-put", "Put-call parity"), "C − P = S·e^{−r_f T} − K·e^{−r_d T}",
                      txt("{0} = {1}", "{0} = {1}", num(call - put, 6), num(fwd_value, 6)), abs(call - put - fwd_value) < 1e-10,
                      txt("Vraie pour toute vol : vérifie les deux taux et le spot.", "Holds for any vol: checks both rates and the spot.")),
                check(txt("Le smile redonne les cotations", "The smile gives back the quotes"), "σ(K_{ATM}) = ATM, σ(K_{25C}) − σ(K_{25P}) = RR",
                      txt("{0} et {1}", "{0} and {1}", pct(pil["ATM"]["vol"], 3), pct(rr, 3)),
                      abs(pil["ATM"]["vol"] - req.atm) < 1e-8 and abs(rr - req.rr25) < 1e-8,
                      txt("Vanna-Volga passe exactement par les trois points cotés ; ailleurs, c'est une interpolation. Effet du smile sur ce prix : {0}.",
                          "Vanna-Volga goes exactly through the three quoted points; elsewhere it interpolates. Smile effect on this price: {0}.",
                          money(o["smile_effect_usd"], "USD", 0)))],
        doc="21.2")
