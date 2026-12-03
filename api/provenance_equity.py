"""Provenance panels of the equity exotics: digital, Asian, cliquet, barrier, autocall (see api/provenance.py)."""

from __future__ import annotations

import math

import numpy as np
from scipy.stats import norm

from api.provenance import (
    BUMPS, BUMPS_MC, check, inp, market_inputs, maturity_input, mc_check, mc_settings, method, money, num, panel, pct, raw,
    step, strike_input, txt,
)
from qplat.pricers.barrier import BGK_BETA


def _ccy(req) -> str:
    return req.rate.currency if req.rate.mode == "curve" else ""


def _rq(opt) -> tuple[float, float]:
    return float(opt.curve.zero_rate(opt.expiry)), opt.dividend_yield


# ----------------------------------------------------------------------------- digital

def digital(req, opt, results, vanilla_price: float, spreads: list) -> dict:
    ccy, phi, call = _ccy(req), opt.option_type.phi, req.option_type == "call"
    r, q = _rq(opt)
    s, k, t, v = opt.spot, opt.strike, opt.expiry, opt.vol
    d1 = (math.log(s / k) + (r - q + 0.5 * v * v) * t) / (v * math.sqrt(t))
    d2 = d1 - v * math.sqrt(t)
    cash = req.kind == "cash-or-nothing"
    sgn = "" if call else "−"
    steps = [
        step(txt("Taux zéro à l'échéance", "Zero rate at expiry"), "r = −ln P(0,T) / T", pct(r, 3)),
        step(raw("d₁"), "[ln(S/K) + (r − q + σ²/2)·T] / (σ√T)", num(d1)),
        step(raw("d₂"), "d₁ − σ√T", num(d2)),
    ]
    if cash:
        steps += [step(txt(f"Probabilité risque-neutre de finir {'au-dessus' if call else 'en dessous'} du strike",
                           f"Risk-neutral probability of ending {'above' if call else 'below'} the strike"), f"N({sgn}d₂)", pct(norm.cdf(phi * d2))),
                  step(txt("Actualisation du montant", "Discounted payout"), "cash·e^{−rT}", money(req.cash * math.exp(-r * t), ccy, 4)),
                  step(txt("Prix", "Price"), f"cash·e^{{−rT}}·N({sgn}d₂)", money(results[0].greeks.price, ccy, 4))]
    else:
        steps += [step(raw(f"N({sgn}d₁)"), "N(·)", num(norm.cdf(phi * d1))),
                  step(txt("Prix", "Price"), f"S·e^{{−qT}}·N({sgn}d₁)", money(results[0].greeks.price, ccy, 4))]
    mc = results[1]
    checks = [mc_check(mc.greeks.price, mc.std_error, results[0].greeks.price, txt("Monte Carlo contre formule", "Monte Carlo against formula"))]
    if cash:
        other = req.cash * math.exp(-r * t) * norm.cdf(-phi * d2)
        checks.insert(0, check(txt("Digitale call + digitale put", "Digital call + digital put"), "= cash·e^{−rT}",
                               txt("{0} + {1} = {2}", "{0} + {1} = {2}", num(results[0].greeks.price, 4), num(other, 4), num(req.cash * math.exp(-r * t), 4)),
                               abs(results[0].greeks.price + other - req.cash * math.exp(-r * t)) < 1e-9,
                               txt("Exactement l'une des deux paie : leur somme est un zéro-coupon.", "Exactly one of the two pays: their sum is a zero-coupon bond.")))
        if spreads:
            tight = spreads[-1]
            checks.append(check(txt("Limite d'un call spread", "Limit of a call spread"), "cash·[C(K−w/2) − C(K+w/2)] / w",
                                txt("largeur {0} : {1}", "width {0}: {1}", pct(tight["width"], 1), num(tight["price"], 4)),
                                abs(tight["price"] - results[0].greeks.price) < 0.01 * max(req.cash, 1e-9),
                                txt("Une digitale se réplique par un écart de calls de plus en plus serré : c'est aussi ce qui rend sa couverture difficile près du strike.",
                                    "A digital is replicated by a tighter and tighter call spread: this is also why it is hard to hedge near the strike.")))
    return panel(
        inputs=market_inputs(req, t, ccy) + [strike_input(k, s, ccy), maturity_input(t),
                                             inp(txt("Montant payé", "Payout"), money(req.cash, ccy) if cash else raw("S_T"), "contract",
                                                 txt("Payé si l'option finit dans la monnaie.", "Paid if the option ends in the money."))],
        intro=txt("Le prix vient de la formule fermée de Black-Scholes pour une digitale, refaite ici avec les nombres du moment ; le Monte Carlo la recalcule par simulation.",
                  "The price comes from the Black-Scholes closed form for a digital, redone here with today's numbers; Monte Carlo recomputes it by simulation."),
        steps=steps,
        methods=[method(txt("Formule fermée", "Closed form"), txt("Probabilité risque-neutre de finir dans la monnaie, actualisée.", "Risk-neutral probability of ending in the money, discounted."),
                        raw("—"), txt("Exacte dans le modèle de Black-Scholes. Le marché a un smile : une digitale est très sensible à sa pente (skew), ignorée ici.",
                                       "Exact in the Black-Scholes model. The market has a smile: a digital is very sensitive to its slope (skew), ignored here."),
                        value=money(results[0].greeks.price, ccy, 4), greeks=BUMPS, doc="11.1"),
                 method(raw("Monte Carlo"), txt("On simule S_T exactement et on moyenne les montants payés, actualisés.", "S_T is simulated exactly and the discounted payouts are averaged."),
                        mc_settings(req.mc_paths, mc.std_error), txt("Contrôle indépendant de la formule.", "Independent check of the formula."),
                        value=money(mc.greeks.price, ccy, 4), greeks=BUMPS_MC, doc="7")],
        checks=checks, doc="11.1",
        notes=txt("Prix d'une option vanille de mêmes termes : {0}.", "Price of a vanilla option with the same terms: {0}.", money(vanilla_price, ccy, 4)),
    )


# ----------------------------------------------------------------------------- Asian

def asian(req, opt, results, vanilla_price: float, cv_beta, variance_reduction) -> dict:
    ccy, t, n = _ccy(req), opt.maturity, req.n_fixings
    times = np.asarray(opt.fixing_times)
    growth = -np.log(opt.curve.discount(times)) - opt.dividend_yield * times
    df = float(opt.curve.discount(times[-1]))
    geometric = req.averaging == "geometric"
    if geometric:
        m = float(np.sum(math.log(opt.spot) + growth - 0.5 * opt.vol**2 * times)) / n
        v = opt.vol**2 * float(np.minimum.outer(times, times).sum()) / n**2
        steps = [step(txt("Dates de fixing", "Fixing dates"), "t_i = i·T/n", txt("{0} dates, de {1} à {2} an", "{0} dates, from {1} to {2} y", num(n, 0), num(times[0], 3), num(times[-1], 3))),
                 step(txt("Moyenne de ln G", "Mean of ln G"), "m = Σ (ln S + g_i − σ²t_i/2) / n", num(m)),
                 step(txt("Variance de ln G", "Variance of ln G"), "v = σ²/n² · Σ_{ij} min(t_i, t_j)", num(v, 6)),
                 step(txt("Vol équivalente", "Equivalent vol"), "√(v / T)", pct(math.sqrt(v / t))),
                 step(txt("Forward de la moyenne", "Forward of the average"), "e^{m + v/2}", money(math.exp(m + 0.5 * v), ccy, 4)),
                 step(txt("Prix", "Price"), "P(0,t_n)·Black(forward, K, v)", money(results[0].greeks.price, ccy, 4))]
        intro = txt("Une moyenne géométrique de cours log-normaux est log-normale : la formule de Black s'applique avec une moyenne et une variance ajustées.",
                    "A geometric average of lognormal prices is lognormal: Black's formula applies with an adjusted mean and variance.")
        why = txt("Exacte pour la moyenne géométrique.", "Exact for the geometric average.")
    else:
        f = opt.spot * np.exp(growth)
        m1 = float(f.sum()) / n
        m2 = float((np.outer(f, f) * np.exp(opt.vol**2 * np.minimum.outer(times, times))).sum()) / n**2
        steps = [step(txt("Dates de fixing", "Fixing dates"), "t_i = i·T/n", txt("{0} dates, de {1} à {2} an", "{0} dates, from {1} to {2} y", num(n, 0), num(times[0], 3), num(times[-1], 3))),
                 step(txt("1er moment de la moyenne", "1st moment of the average"), "M₁ = Σ F(t_i) / n", money(m1, ccy, 4)),
                 step(txt("2e moment", "2nd moment"), "M₂ = Σ_{ij} F_i F_j e^{σ² min(t_i,t_j)} / n²", num(m2, 4)),
                 step(txt("Variance log-normale équivalente", "Equivalent lognormal variance"), "v = ln(M₂ / M₁²)", num(math.log(m2 / m1**2), 6)),
                 step(txt("Vol équivalente", "Equivalent vol"), "√(v / T)", pct(math.sqrt(math.log(m2 / m1**2) / t))),
                 step(txt("Prix", "Price"), "P(0,t_n)·Black(M₁, K, v)", money(results[0].greeks.price, ccy, 4))]
        intro = txt("La moyenne arithmétique n'a pas de loi connue : l'approximation de Lévy la remplace par une log-normale de mêmes deux premiers moments.",
                    "The arithmetic average has no known distribution: Lévy's approximation replaces it with a lognormal with the same first two moments.")
        why = txt("Rapide et précise pour des vols modérées ; l'écart avec le Monte Carlo grandit avec la vol et la maturité.",
                  "Fast and accurate for moderate vols; the gap with Monte Carlo grows with vol and maturity.")
    plain = results[1]
    methods = [method(txt("Formule fermée (géométrique)", "Closed form (geometric)") if geometric else txt("Approximation de Lévy", "Lévy approximation"),
                      intro, raw("—"), why, value=money(results[0].greeks.price, ccy, 4), greeks=BUMPS, doc="11.2"),
               method(raw("Monte Carlo"), txt("On simule les cours aux dates de fixing et on moyenne les payoffs actualisés.", "Prices are simulated on the fixing dates and the discounted payoffs averaged."),
                      mc_settings(req.mc_paths, plain.std_error), txt("Référence pour la moyenne arithmétique.", "Reference for the arithmetic average."),
                      value=money(plain.greeks.price, ccy, 4), greeks=BUMPS_MC, doc="7")]
    checks = [check(txt("Asiatique ≤ vanille" if req.option_type == "call" else "Asiatique contre vanille", "Asian ≤ vanilla" if req.option_type == "call" else "Asian against vanilla"),
                    "V_{A} ≤ V_{BS}", txt("{0} contre {1}", "{0} against {1}", num(results[0].greeks.price, 4), num(vanilla_price, 4)),
                    results[0].greeks.price <= vanilla_price + 1e-9 or req.option_type == "put",
                    txt("La moyenne lisse les cours : moins de variance, donc une option moins chère (pour un call à la monnaie).",
                        "The average smooths prices: less variance, hence a cheaper option (for an at-the-money call)."))]
    if not geometric and len(results) > 2:
        cvr = results[2]
        methods.append(method(txt("Monte Carlo + variable de contrôle", "Monte Carlo + control variate"),
                              txt("Mêmes trajectoires ; on corrige par l'écart entre l'asiatique géométrique simulée et sa formule exacte, très corrélée à l'arithmétique.",
                                  "Same paths; the estimate is corrected by the gap between the simulated geometric Asian and its exact formula, highly correlated with the arithmetic one."),
                              txt("β = {0} ; variance divisée par {1}.", "β = {0}; variance divided by {1}.", num(cv_beta or float("nan"), 3), num(variance_reduction or float("nan"), 0)),
                              txt("La meilleure estimation ici : même coût, erreur bien plus faible.", "The best estimate here: same cost, much lower error."),
                              value=money(cvr.greeks.price, ccy, 4), greeks=BUMPS_MC, doc="11.2"))
        checks.append(check(txt("Lévy contre Monte Carlo + contrôle", "Lévy against Monte Carlo + control"), "(Lévy − MC) / MC",
                            txt("{0} ({1})", "{0} ({1})", num(results[0].greeks.price - cvr.greeks.price, 4), pct((results[0].greeks.price - cvr.greeks.price) / cvr.greeks.price, 2)),
                            abs(results[0].greeks.price - cvr.greeks.price) < 0.02 * cvr.greeks.price + 3 * (cvr.std_error or 0),
                            txt("Lévy est une approximation : quelques dixièmes de pourcent d'écart sont normaux.", "Lévy is an approximation: a few tenths of a percent are normal.")))
    else:
        checks.append(mc_check(plain.greeks.price, plain.std_error, results[0].greeks.price, txt("Monte Carlo contre formule", "Monte Carlo against formula")))
    return panel(inputs=market_inputs(req, t, ccy) + [strike_input(opt.strike, opt.spot, ccy), maturity_input(t),
                                                      inp(txt("Fixings", "Fixings"), num(n, 0), "contract", txt("Dates régulières jusqu'à l'échéance.", "Regular dates up to expiry."))],
                 intro=intro, steps=steps, methods=methods, checks=checks, doc="11.2")


# ----------------------------------------------------------------------------- cliquet

def cliquet(req, opt, results, floor_probability: float) -> dict:
    ccy = _ccy(req)
    grid = np.concatenate([[0.0], opt.reset_times])
    dfs = opt.curve.discount(grid)
    dt = grid[1] - grid[0]
    fwd = float(dfs[0] / dfs[1]) * math.exp(-opt.dividend_yield * dt)
    lo = None if req.local_floor is None else max(req.local_floor, -1.0)
    has_global = req.global_floor is not None or req.global_cap is not None
    steps = [step(txt("Périodes", "Periods"), "n = T / Δt", txt("{0} périodes de {1} an", "{0} periods of {1} y", num(len(grid) - 1, 0), num(dt, 3))),
             step(txt("Forward d'une période (1re)", "Forward of a period (1st)"), "P(t_{i−1})/P(t_i)·e^{−q·Δt}", num(fwd, 5)),
             step(txt("Variance d'une période", "Variance of a period"), "σ²·Δt", num(opt.vol**2 * dt, 6)),
             step(txt("Rendement borné attendu (1re période)", "Expected bounded return (1st period)"),
                  "f + C(F, 1+f) − C(F, 1+c)", pct(_period_expect(fwd, opt.vol**2 * dt, lo, req.local_cap), 3)),
             step(txt("Actualisation à l'échéance", "Discounting to maturity"), "P(0,T)", num(float(dfs[-1]), 5))]
    main = results[0]
    methods = []
    if not has_global:
        methods.append(method(txt("Formule fermée", "Closed form"),
                              txt("Sans bornes globales, le cliquet est une somme d'écarts de calls à départ différé sur chaque rendement de période ; sous Black-Scholes, chaque rendement est log-normal et indépendant du niveau du cours.",
                                  "Without global bounds, the cliquet is a sum of forward-starting call spreads on each period return; under Black-Scholes each return is lognormal and independent of the price level."),
                              raw("—"), txt("Exacte dans le modèle. Le marché valorise surtout la vol à terme, que Black-Scholes fixe constante.", "Exact in the model. The market mostly prices forward vol, which Black-Scholes keeps constant."),
                              value=money(main.greeks.price, ccy, 4), greeks=BUMPS, doc="11.3"))
    mc = next(r for r in results if r.std_error is not None)
    methods.append(method(raw("Monte Carlo"), txt("On simule les cours aux dates de constatation, on borne chaque rendement, on somme, puis on applique les bornes globales.",
                                                  "Prices are simulated on the observation dates, each return is bounded, summed, then the global bounds apply."),
                          mc_settings(req.mc_paths, mc.std_error), txt("Seule méthode avec bornes globales.", "Only method with global bounds."),
                          value=money(mc.greeks.price, ccy, 4), greeks=BUMPS_MC, doc="11.3"))
    checks = []
    if has_global and req.global_floor is not None:
        floor_pv = opt.notional * req.global_floor * float(dfs[-1])
        checks.append(check(txt("Prix ≥ plancher global actualisé", "Price ≥ discounted global floor"), "N·f_{global}·P(0,T)",
                            txt("{0} ≥ {1}", "{0} ≥ {1}", num(mc.greeks.price, 4), num(floor_pv, 4)), mc.greeks.price >= floor_pv - 3 * (mc.std_error or 0),
                            txt("Le plancher est garanti : probabilité qu'il joue {0}.", "The floor is guaranteed: probability that it binds {0}.", pct(floor_probability, 1))))
    else:
        checks.append(mc_check(mc.greeks.price, mc.std_error, main.greeks.price, txt("Monte Carlo contre formule", "Monte Carlo against formula")))
    bounds = []
    for key, fr, en in (("local_floor", "Plancher local", "Local floor"), ("local_cap", "Cap local", "Local cap"),
                        ("global_floor", "Plancher global", "Global floor"), ("global_cap", "Cap global", "Global cap")):
        if getattr(req, key) is not None:
            bounds.append(inp(txt(fr, en), pct(getattr(req, key), 1), "contract"))
    return panel(inputs=market_inputs(req, req.maturity, ccy) + [maturity_input(req.maturity)] + bounds,
                 intro=txt("Un cliquet paie la somme de rendements périodiques bornés. Le calcul montre une période type.",
                           "A cliquet pays the sum of bounded period returns. The calculation shows one typical period."),
                 steps=steps, methods=methods, checks=checks, doc="11.3")


def _period_expect(fwd: float, var: float, lo, cap) -> float:
    from qplat.pricers.exotics import _undiscounted_call

    f = -1.0 if lo is None else lo
    e = f + _undiscounted_call(fwd, 1.0 + f, var)
    if cap is not None:
        e -= _undiscounted_call(fwd, 1.0 + cap, var)
    return e


# ----------------------------------------------------------------------------- barrier

def barrier(req, opt, results, vanilla_price: float, complement: float | None) -> dict:
    ccy = _ccy(req)
    r, q = _rq(opt)
    s, k, t, sig, h0 = opt.spot, opt.strike, opt.expiry, opt.vol, opt.barrier
    h = h0
    if opt.monitoring_per_year:
        shift = math.exp(BGK_BETA * sig * math.sqrt(1.0 / opt.monitoring_per_year))
        h = h0 * shift if opt.barrier_type.is_up else h0 / shift
    b, sst = r - q, sig * math.sqrt(t)
    mu = (b - 0.5 * sig * sig) / (sig * sig)
    lam = math.sqrt(mu * mu + 2 * r / (sig * sig))
    steps = [step(txt("Taux zéro à l'échéance", "Zero rate at expiry"), "r = −ln P(0,T) / T", pct(r, 3))]
    if opt.monitoring_per_year:
        steps.append(step(txt("Barrière corrigée (observation discrète)", "Barrier corrected (discrete monitoring)"),
                          "H·e^{±0,5826·σ·√Δt}", money(h, ccy, 4)))
    steps += [step(raw("μ"), "(r − q − σ²/2) / σ²", num(mu)), step(raw("λ"), "√(μ² + 2r/σ²)", num(lam)),
              step(raw("x₁"), "ln(S/K)/(σ√T) + (1+μ)σ√T", num(math.log(s / k) / sst + (1 + mu) * sst)),
              step(raw("y₁"), "ln(H²/(S·K))/(σ√T) + (1+μ)σ√T", num(math.log(h * h / (s * k)) / sst + (1 + mu) * sst)),
              step(txt("Prix", "Price"), "A…F (Reiner-Rubinstein)", money(results[0].greeks.price, ccy, 4))]
    checks = [check(txt("Barrière ≤ vanille", "Barrier ≤ vanilla"), "V_{H} ≤ V_{BS}",
                    txt("{0} ≤ {1}", "{0} ≤ {1}", num(results[0].greeks.price, 4), num(vanilla_price, 4)),
                    results[0].greeks.price <= vanilla_price + 1e-9 + (opt.rebate or 0),
                    txt("Sans remise, une option à barrière ne paie jamais plus que la vanille.", "Without a rebate, a barrier option never pays more than the vanilla."))]
    if complement is not None:
        checks.append(check(txt("In + out = vanille", "In + out = vanilla"), "V_{in} + V_{out} = V_{BS}",
                            txt("{0} + {1} = {2}", "{0} + {1} = {2}", num(results[0].greeks.price, 4), num(complement, 4), num(vanilla_price, 4)),
                            abs(results[0].greeks.price + complement - vanilla_price) < 1e-6 * max(vanilla_price, 1),
                            txt("Une option knock-in et la knock-out de même barrière font, à elles deux, la vanille.", "A knock-in and the knock-out with the same barrier make up the vanilla together.")))
    methods = [method(txt("Formule fermée (Reiner-Rubinstein)", "Closed form (Reiner-Rubinstein)"),
                      txt("Principe de réflexion du brownien : la probabilité de toucher la barrière est connue en formule fermée pour une observation continue.",
                          "Reflection principle of Brownian motion: the probability of hitting the barrier has a closed form for continuous monitoring."),
                      txt("Observation discrète : barrière décalée de e^{0,5826·σ√Δt} (Broadie-Glasserman-Kou)." if opt.monitoring_per_year else "Observation continue.",
                          "Discrete monitoring: barrier shifted by e^{0.5826·σ√Δt} (Broadie-Glasserman-Kou)." if opt.monitoring_per_year else "Continuous monitoring."),
                      txt("Exacte en continu ; la correction BGK est très précise sauf quand le spot est tout près de la barrière.",
                          "Exact for continuous monitoring; the BGK correction is very accurate except when the spot is very close to the barrier."),
                      value=money(results[0].greeks.price, ccy, 4), greeks=BUMPS, doc="8.2")]
    if len(results) > 1:
        mc = results[1]
        methods.append(method(raw("Monte Carlo"), txt("Trajectoires simulées pas à pas ; en observation continue, un pont brownien estime la probabilité d'avoir touché la barrière entre deux pas.",
                                                      "Paths simulated step by step; for continuous monitoring a Brownian bridge estimates the probability of a crossing between two steps."),
                              mc_settings(req.mc_paths, mc.std_error), txt("Contrôle indépendant, et seule méthode pour les cas que la formule ne couvre pas.", "Independent check, and the only method for cases the formula does not cover."),
                              value=money(mc.greeks.price, ccy, 4), greeks=BUMPS_MC, doc="8.4"))
        checks.append(mc_check(mc.greeks.price, mc.std_error, results[0].greeks.price, txt("Monte Carlo contre formule", "Monte Carlo against formula")))
    return panel(inputs=market_inputs(req, t, ccy) + [strike_input(k, s, ccy), maturity_input(t),
                                                      inp(txt("Barrière", "Barrier"), money(h0, ccy), "contract", txt("{0} du spot ; type {1}.", "{0} of spot; type {1}.", pct(h0 / s, 1), raw(req.barrier_type))),
                                                      inp(txt("Observation", "Monitoring"), raw(f"{req.monitoring_per_year}/an" if req.monitoring_per_year else "continue"), "contract")],
                 intro=txt("Le prix vient de la formule de Reiner-Rubinstein (Haug, section 4.17), refaite ici pour les termes principaux.",
                           "The price comes from the Reiner-Rubinstein formula (Haug, section 4.17), with its main terms redone here."),
                 steps=steps, methods=methods, checks=checks, doc="8.2")


# ----------------------------------------------------------------------------- autocall

def autocall(req, inst, a, n_paths: int) -> dict:
    ccy = _ccy(req)
    probs = np.asarray(a.redemption_probabilities, float)
    first = float(inst.observation_times[0])
    rows = market_inputs(req, req.maturity, ccy) + [maturity_input(req.maturity)] + [
        inp(txt("Coupon par période", "Coupon per period"), pct(req.coupon_rate, 2), "contract"),
        inp(txt("Barrière de rappel", "Autocall barrier"), pct(req.autocall_barrier, 0), "contract", txt("En % du niveau initial.", "As % of the initial level.")),
        inp(txt("Barrière de coupon", "Coupon barrier"), pct(req.coupon_barrier, 0), "contract"),
        inp(txt("Protection", "Protection"), pct(req.protection_barrier, 0), "contract", txt("Sous ce niveau à l'échéance, le capital suit la baisse.", "Below this level at maturity, capital follows the fall.")),
    ]
    steps = [step(txt("Dates de constatation", "Observation dates"), "t_i = i·Δt", txt("{0} dates, la 1re à {1} an", "{0} dates, the 1st at {1} y", num(len(inst.observation_times), 0), num(first, 3))),
             step(txt("Probabilité de rappel à la 1re date", "Probability of a call at the 1st date"), "P(S_{t₁} ≥ B_{call})", pct(float(probs[0]), 1)),
             step(txt("Durée de vie espérée", "Expected life"), "Σ t_i·P(τ = t_i)", num(a.expected_life, 2)),
             step(txt("Probabilité de perte en capital", "Probability of a capital loss"), "P(τ = T, S_T < B_{prot})", pct(a.loss_probability, 1)),
             step(txt("Prix", "Price"), "E[Σ P(0,t)·CF_t]", num(a.price, 3))]
    total = float(probs.sum())
    return panel(
        inputs=rows,
        intro=txt("Pas de formule fermée : le prix est la moyenne, sur des trajectoires simulées, des coupons et du remboursement actualisés.",
                  "No closed form: the price is the average, over simulated paths, of the discounted coupons and redemption."),
        steps=steps,
        methods=[method(raw("Monte Carlo"), txt("Cours simulés aux seules dates de constatation (simulation exacte du brownien géométrique) ; à chaque date, rappel si le cours dépasse la barrière, coupon (avec mémoire) s'il dépasse la barrière de coupon.",
                                                "Prices simulated on the observation dates only (exact geometric Brownian motion); at each date, early redemption above the autocall barrier, coupon (with memory) above the coupon barrier."),
                        mc_settings(n_paths, a.std_error), txt("Seule méthode possible pour ce payoff. La vol est constante : le marché, avec son skew, valorise davantage la protection.",
                                                                "The only possible method for this payoff. Vol is constant: the market, with its skew, values the protection more."),
                        value=num(a.price, 3), greeks=BUMPS_MC, doc="10")],
        checks=[check(txt("Probabilités de sortie", "Exit probabilities"), "Σ_i P(τ = t_i) = 1",
                      txt("total {0}, dont rappel anticipé {1}", "total {0}, of which early redemption {1}", pct(total, 2), pct(1 - float(probs[-1]), 1)),
                      abs(total - 1) < 1e-9,
                      txt("Chaque trajectoire sort une et une seule fois : rappelée à une date, ou remboursée à l'échéance.",
                          "Each path exits exactly once: called at a date, or redeemed at maturity."))],
        doc="10",
    )
