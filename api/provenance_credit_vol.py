"""Provenance panels of credit (CDS, unwind, CDS-bond basis, Merton) and volatility (implied smile, Heston, SVI,
variance swaps). See api/provenance.py."""

from __future__ import annotations

import math

import numpy as np

from api.provenance import (
    bp, check, curve_input, date, inp, method, money, num, panel, pct, raw, rate_input, step, txt,
)

SPREADS_TYPED = txt("Saisie ou profil type (A, BBB, BB, B, stressé) : il n'existe pas de source gratuite de spreads CDS.",
                    "Typed or a typical profile (A, BBB, BB, B, distressed): there is no free source of CDS spreads.")
RECOVERY = txt("Convention de marché pour la dette senior non garantie.", "Market convention for senior unsecured debt.")


def _spreads_input(tenors, spreads) -> dict:
    return inp(txt("Spreads au pair", "Par spreads"), raw(" / ".join(f"{t:g}a:{s * 1e4:.0f}" for t, s in zip(tenors, spreads)) + " bp"), "typed", SPREADS_TYPED)


# ----------------------------------------------------------------------------- CDS

def cds(req, tenors, spreads, hazard, risk, table, curve) -> dict:
    from qplat.credit import CDS, bootstrap_hazard, cds_legs

    ccy, T = req.rate.currency, req.maturity
    # CS01 = RPV01 x N x 1 bp holds for a contract at par; off par, (S - c) dRPV01/dS adds to it. Check the identity on
    # the par contract (coupon = par spread), whose value after +1 bp on every spread is its CS01.
    bumped = bootstrap_hazard(tenors, np.asarray(spreads) + 1e-4, curve, req.recovery)
    cs01_par = cds_legs(CDS(maturity=T, recovery=req.recovery), bumped, curve).upfront(risk.par_spread) * req.notional
    rpv01_bp = risk.rpv01 * req.notional * 1e-4
    q_T = float(hazard.survival(T))
    protection = risk.par_spread * risk.rpv01
    worst = max(abs(r["model_bp"] - r["quoted_bp"]) for r in table)
    sign = 1 if req.side == "buyer" else -1
    return panel(
        inputs=[_spreads_input(tenors, spreads), inp(txt("Recouvrement", "Recovery"), pct(req.recovery, 0), "assumption", RECOVERY),
                rate_input(req.rate, T), inp(txt("Maturité", "Maturity"), num(T, 2), "contract"),
                inp(raw("Coupon"), bp(req.coupon_bp * 1e-4, 0), "contract", txt("Coupon standard depuis 2009 : 100 bp (investment grade) ou 500 bp (high yield).", "Standard coupon since 2009: 100 bp (investment grade) or 500 bp (high yield).")),
                inp(txt("Nominal", "Notional"), money(req.notional, ccy, 0), "contract")],
        intro=txt("On cherche l'intensité de défaut qui fait valoir chaque CDS coté exactement au pair, puis on valorise le contrat avec cette courbe.",
                  "The default intensity that makes each quoted CDS worth exactly par is solved for, then the contract is valued with that curve."),
        steps=[step(txt("Intensité du 1er segment", "Intensity of the 1st segment"), "s_{model}(T₁) = s_{quote}(T₁)", pct(hazard.hazards[0], 3)),
               step(txt("Intensité du dernier segment", "Intensity of the last segment"), "λ_n", pct(hazard.hazards[-1], 3)),
               step(txt("Survie à la maturité", "Survival to maturity"), "Q(T) = e^{−∫λ}", pct(q_T, 2)),
               step(raw("RPV01"), "Σ α_k P(t_k) Q(t_k) + ∫ α(t) P dF", num(risk.rpv01, 4)),
               step(txt("Jambe de protection (par unité)", "Protection leg (per unit)"), "(1 − R) ∫ P(t) dF(t)", num(protection, 5)),
               step(txt("Spread au pair", "Par spread"), "PV_{prot} / RPV01", bp(risk.par_spread, 2)),
               step(raw("Upfront"), "PV_{prot} − c·RPV01", pct(risk.upfront, 3)),
               step(txt("Valeur", "Value"), "±N·(PV_{prot} − c·RPV01)", money(risk.value, ccy, 0))],
        methods=[method(txt("Courbe de défaut bootstrappée (ISDA)", "Bootstrapped default curve (ISDA)"),
                        txt("Intensité constante par morceaux, résolue segment par segment ; jambes intégrées sur une grille hebdomadaire où la formule de l'ISDA Standard Model est exacte.",
                            "Piecewise-constant intensity solved segment by segment; legs integrated on a weekly grid where the ISDA Standard Model formula is exact."),
                        txt("Prime trimestrielle ACT/360, couru payé au défaut.", "Quarterly premium ACT/360, accrued paid on default."),
                        txt("Le standard de marché. Le recouvrement est une hypothèse : il change l'intensité, pas le spread coté.",
                            "The market standard. Recovery is an assumption: it changes the intensity, not the quoted spread."),
                        value=money(risk.value, ccy, 0),
                        greeks=txt("CS01 : +1 bp sur tous les spreads, courbe re-bootstrapée ; IR01 : +1 bp sur les taux.", "CS01: +1 bp on every spread, curve re-bootstrapped; IR01: +1 bp on rates."), doc="20")],
        checks=[check(txt("Chaque CDS coté est repricé", "Every quoted CDS is repriced"), "s_{model}(T_j) = s_{quote}(T_j)", txt("écart max {0} bp", "max gap {0} bp", num(worst, 8)), worst < 1e-6,
                      txt("Le bootstrap reproduit exactement les cotations.", "The bootstrap reproduces the quotes exactly.")),
                check(txt("CS01 au pair ≈ RPV01 × N × 1 bp", "CS01 at par ≈ RPV01 × N × 1 bp"), "CS01_{c = S} ≈ RPV01·N·10^{−4}",
                      txt("{0} contre {1}", "{0} against {1}", money(cs01_par, ccy, 0), money(rpv01_bp, ccy, 0)),
                      abs(cs01_par - rpv01_bp) < 0.05 * rpv01_bp,
                      txt("Égaux au premier ordre pour un contrat au pair. Hors du pair, le CS01 du contrat ajoute (S − c)·∂RPV01/∂S.",
                          "Equal to first order for a contract at par. Off par, the contract's CS01 adds (S − c)·∂RPV01/∂S."))],
        doc="20")


def unwind(req, r, risk) -> dict:
    ccy = req.rate.currency
    n = req.notional
    total = r.carry + r.rolldown + r.spread_pnl
    return panel(
        inputs=[_spreads_input(req.tenors, np.array(req.entry_spreads_bp) * 1e-4) | {"label": txt("Spreads à l'entrée", "Spreads at entry")},
                _spreads_input(req.tenors, np.array(req.spreads_bp) * 1e-4) | {"label": txt("Spreads du jour", "Spreads today")},
                inp(txt("Recouvrement", "Recovery"), pct(req.recovery, 0), "assumption", RECOVERY), rate_input(req.rate, r.remaining),
                inp(raw("Coupon"), bp(r.coupon, 1), "contract" if req.coupon_bp is not None else "model",
                    None if req.coupon_bp is not None else txt("Traité au pair : le coupon est le spread au pair à l'entrée.", "Traded at par: the coupon is the par spread at entry.")),
                inp(txt("Temps écoulé", "Elapsed time"), num(req.elapsed, 2), "contract")],
        intro=txt("Une fois signé, un CDS vaut (S(t) − coupon) × RPV01 pour l'acheteur de protection.", "Once signed, a CDS is worth (S(t) − coupon) × RPV01 to the protection buyer."),
        steps=[step(txt("Spread au pair aujourd'hui", "Par spread today"), "S(t, T − τ)", bp(r.par_now, 2)),
               step(raw("RPV01"), "Σ α_k P(t_k) Q(t_k)", num(r.rpv01, 4)),
               step(txt("Valeur clean", "Clean value"), "(S(t) − c) × RPV01 × N", money(r.clean * n, ccy, 0)),
               step(txt("Couru", "Accrued"), "c·Δ_{ACT/360}", money(r.accrued * n, ccy, 0)),
               step(txt("P&L depuis l'entrée", "P&L since entry"), "V_{clean} − V₀ − c·τ", money(r.total * n, ccy, 0))],
        methods=[method(txt("Réévaluation sur la courbe du jour", "Revaluation on today's curve"), txt("Courbe de défaut re-bootstrapée sur les spreads du jour, contrat de maturité restante.", "Default curve re-bootstrapped on today's spreads, contract of remaining maturity."),
                        txt("Même courbe de taux aux deux dates.", "Same rate curve at both dates."),
                        txt("Le P&L se décompose exactement en portage, roll-down et mouvement de spread ; l'effet des taux n'est pas mesuré.",
                            "The P&L splits exactly into carry, roll-down and spread move; the rate effect is not measured."), value=money(r.clean * n, ccy, 0), doc="20.7")],
        checks=[check(txt("Décomposition exacte", "Exact attribution"), "carry + roll-down + Δs = total", txt("{0} = {1}", "{0} = {1}", money(total * n, ccy, 0), money(r.total * n, ccy, 0)),
                      abs(total - r.total) < 1e-10, None),
                check(txt("Formule du cours", "Textbook formula"), "clean = (S(t) − c)·RPV01", txt("{0} = {1}", "{0} = {1}", num(r.clean, 6), num((1 if req.side == "buyer" else -1) * (r.par_now - r.coupon) * r.rpv01, 6)),
                      abs(r.clean - (1 if req.side == "buyer" else -1) * (r.par_now - r.coupon) * r.rpv01) < 1e-10, None)],
        doc="20.7")


def basis(req, b, dirty: float, acc: float, pk: dict, fund: float) -> dict:
    ccy = req.rate.currency
    cheap = b.model_price - dirty
    return panel(
        inputs=[_spreads_input(req.tenors, np.array(req.spreads_bp) * 1e-4), inp(txt("Recouvrement", "Recovery"), pct(req.recovery, 0), "assumption", RECOVERY),
                rate_input(req.rate, req.maturity), inp(raw("Coupon"), pct(req.coupon_rate, 3), "contract"), inp(txt("Maturité", "Maturity"), num(req.maturity, 2), "contract"),
                inp(txt("Prix clean", "Clean price"), num(dirty - acc, 3), "typed" if req.clean_price is not None else "model",
                    None if req.clean_price is not None else txt("Déduit de la courbe CDS : base nulle par construction.", "Implied by the CDS curve: zero basis by construction."))],
        intro=txt("La base compare le spread du CDS à celui de l'obligation, mesuré de trois façons.", "The basis compares the CDS spread with the bond's, measured three ways."),
        steps=[step(txt("Prix plein", "Dirty price"), "P_{clean} + AI", num(dirty, 4)),
               step(raw("Z-spread"), "Σ CF_i P(0,t_i) e^{−z t_i} = P_{dirty}", bp(b.z_spread, 1)),
               step(txt("Asset swap au pair", "Par asset swap"), "(P_{rf} − P_{dirty}) / (100·A)", bp(b.asset_swap, 1)),
               step(txt("Prix déduit du CDS", "CDS-implied price"), "Σ CF_i P_i Q_i + 100·R·∫P dF", num(b.model_price, 4)),
               step(raw("PECS"), "s_{CDS}(k·λ) | B(k·λ) = P_{dirty}", bp(b.pecs, 1) if b.pecs is not None else raw("—")),
               step(txt("Base (PECS)", "Basis (PECS)"), "S_{CDS} − PECS", bp(b.cds_spread - b.pecs, 1) if b.pecs is not None else raw("—"))],
        methods=[method(txt("Trois mesures du spread", "Three spread measures"), txt("Z-spread et asset swap ne regardent que l'obligation ; le PECS la compare au CDS à recouvrement égal.",
                                                                                   "Z-spread and asset swap only look at the bond; the PECS compares it with the CDS at equal recovery."),
                        txt("Courbe d'État, annuité trimestrielle ACT/360.", "Government curve, quarterly ACT/360 annuity."),
                        txt("Le PECS est la comparaison la plus homogène ; aucune des trois n'intègre l'option de livraison, le repo ou le risque de contrepartie.",
                            "The PECS is the most like-for-like comparison; none of the three includes the delivery option, repo or counterparty risk."), doc="20.8")],
        checks=[check(txt("Espérance du montage = décote", "Expected package = cheapness"), "E[NPV] = B_{CDS} − B",
                      txt("{0} contre {1}", "{0} against {1}", num(pk["expected"], 4), num(cheap, 4)), fund != 0 or abs(pk["expected"] - cheap) < 0.01,
                      txt("Un CDS au pair vaut zéro : en moyenne, le montage gagne exactement la décote de l'obligation.", "A par CDS is worth zero: on average, the package earns exactly the bond's cheapness.")
                      if fund == 0 else txt("Avec un coût de financement, l'égalité ne tient plus : c'est attendu.", "With a funding cost the equality no longer holds: this is expected."))],
        doc="20.8")


def merton(req, fit, r: float, inputs: dict | None) -> dict:
    from qplat.credit.merton import merton_equity
    from qplat.pricers.black_scholes import bs_price

    ccy = req.currency
    e_back, se_back = merton_equity(fit.assets, fit.asset_vol, req.debt_face, req.horizon, r)
    debt_put = req.debt_face * math.exp(-r * req.horizon) - float(bs_price(fit.assets, req.debt_face, req.horizon, r, 0.0, fit.asset_vol, -1))
    if inputs:
        eq_src = "market" if abs(req.equity - inputs["equity"]) <= 1e-6 * inputs["equity"] else "typed"
        vol_src = "estimated" if abs(req.equity_vol - inputs["equity_vol"]) <= 1e-6 else "typed"
        debt_src = "market" if any(abs(req.debt_face - inputs[k]) <= 1e-6 * max(inputs[k], 1) for k in ("kmv_default_point", "total_debt")) else "typed"
    else:
        eq_src = vol_src = debt_src = "typed"
    rows = [inp(txt("Valeur des actions", "Equity value"), money(req.equity, ccy, 0), eq_src,
                txt("Cours × nombre d'actions ({0}, bilan Yahoo Finance du {1}).", "Price × shares outstanding ({0}, Yahoo Finance balance sheet of {1}).",
                    raw(inputs["ticker"]), date(inputs.get("fundamentals_at"))) if inputs and eq_src == "market" else None),
            inp(txt("Vol des actions", "Equity vol"), pct(req.equity_vol), vol_src, raw(inputs["equity_vol_source"]) if inputs and vol_src == "estimated" else None),
            inp(txt("Point de défaut D", "Default point D"), money(req.debt_face, ccy, 0), debt_src,
                txt("Convention KMV : dette court terme + ½ dette long terme.", "KMV convention: short-term debt + ½ long-term debt.") if debt_src == "market" else None),
            inp(txt("Horizon", "Horizon"), num(req.horizon, 2), "assumption"), curve_input(ccy, req.horizon)]
    return panel(
        inputs=rows,
        intro=txt("L'action est un call sur les actifs de l'entreprise : on retrouve la valeur et la vol des actifs à partir de celles des actions, puis la probabilité de défaut.",
                  "Equity is a call on the firm's assets: asset value and vol are backed out from the equity's, then the default probability."),
        steps=[step(txt("Valeur des actifs", "Asset value"), "E = C_{BS}(V, σ_V)", money(fit.assets, ccy, 0)),
               step(txt("Vol des actifs", "Asset vol"), "σ_E·E = N(d₁)·σ_V·V", pct(fit.asset_vol)),
               step(raw("d₂"), "[ln(V/D) + (r − σ_V²/2)T] / (σ_V√T)", num(fit.d2)),
               step(txt("Probabilité de défaut (risque-neutre)", "Default probability (risk-neutral)"), "N(−d₂)", pct(fit.default_probability, 3)),
               step(txt("Valeur de la dette", "Debt value"), "B = V − E", money(fit.debt_value, ccy, 0)),
               step(txt("Spread de crédit", "Credit spread"), "−ln(B / (D·e^{−rT})) / T", bp(fit.spread, 2))],
        methods=[method(txt("Merton (1974)", "Merton (1974)"), txt("Deux équations : E = call de Black-Scholes sur V, et σ_E·E = N(d₁)·σ_V·V ; résolues par moindres carrés.",
                                                                   "Two equations: E = Black-Scholes call on V, and σ_E·E = N(d₁)·σ_V·V; solved by least squares."),
                        txt("Tolérance 10^{−14} ; variables logarithmiques normalisées par E.", "Tolerance 10^{−14}; log variables scaled by E."),
                        txt("Spreads trop faibles pour les grandes entreprises peu endettées (credit spread puzzle) : le défaut ne peut arriver que par une baisse continue.",
                            "Spreads too low for large, little-indebted firms (credit spread puzzle): default can only come from a continuous decline."), doc="20.5")],
        checks=[check(txt("Les deux équations sont vérifiées", "Both equations hold"), "E(V, σ_V) = E, σ_E(V, σ_V) = σ_E",
                      txt("{0} et {1}", "{0} and {1}", money(e_back, ccy, 0), pct(se_back)), abs(e_back / req.equity - 1) < 1e-8 and abs(se_back / req.equity_vol - 1) < 1e-8,
                      txt("La calibration reproduit exactement la valeur et la vol des actions.", "The calibration reproduces equity value and vol exactly.")),
                check(txt("Dette = sans risque − put", "Debt = risk-free − put"), "B = D·e^{−rT} − Put(V, D)", txt("{0} = {1}", "{0} = {1}", money(fit.debt_value, ccy, 0), money(debt_put, ccy, 0)),
                      abs(fit.debt_value - debt_put) < 1e-6 * req.debt_face, txt("Le prêteur a vendu aux actionnaires le droit de lui rendre les actifs.", "The lender sold the shareholders the right to hand over the assets."))],
        doc="20.5")


# ----------------------------------------------------------------------------- volatility

def smile(ticker: str, asof: str, spot: float, q: float, spec, smile_df, atm) -> dict:
    exp = atm.iloc[0] if len(atm) else None
    rows = [inp(txt("Chaîne d'options", "Option chain"), date(asof), "market", txt("Photo Yahoo Finance de {0} : bid, ask et dernier prix de chaque option cotée.", "Yahoo Finance snapshot of {0}: bid, ask and last price of every listed option.", raw(ticker))),
            inp(raw("Spot"), num(spot, 2), "market", txt("Cours au moment de la photo.", "Price at the time of the snapshot.")),
            inp(txt("Dividende", "Dividend"), pct(q, 3), "market", txt("Rendement sur 12 mois glissants, traité comme un taux continu.", "Trailing 12-month yield, treated as a continuous rate.")),
            rate_input(spec, float(exp["T"]) if exp is not None else 0.25)]
    steps = []
    if exp is not None:
        pt = smile_df[smile_df["expiry"] == exp["expiry"]].assign(d=lambda d: (d["moneyness"] - 1).abs()).sort_values("d").iloc[0]
        steps = [step(txt("Option la plus proche de la monnaie", "Option closest to the money"), "K ≈ S", txt("{0} {1}, échéance {2}", "{0} {1}, expiry {2}", raw(pt["option_type"]), num(pt["strike"], 2), date(str(pt["expiry"])))),
                 step(txt("Prix retenu", "Price used"), "(bid + ask)/2 | last", num(pt["mid"], 4)),
                 step(txt("Durée", "Time to expiry"), "T = (16:00 NY − asof) / 365", num(pt["T"], 4)),
                 step(txt("Vol implicite", "Implied vol"), "BS(σ) = V_{mid}", pct(pt["iv"], 2))]
    vendor = smile_df.dropna(subset=["vendor_iv"])
    gap = float(np.median(np.abs(vendor["iv"] - vendor["vendor_iv"]))) if len(vendor) else float("nan")
    return panel(
        inputs=rows,
        intro=txt("Chaque point du smile est la volatilité qui, mise dans Black-Scholes, redonne le prix observé de l'option.",
                  "Each point of the smile is the volatility that, put into Black-Scholes, gives back the option's observed price."),
        steps=steps,
        methods=[method(txt("Inversion de Black-Scholes", "Black-Scholes inversion"), txt("Options hors de la monnaie seulement (puts sous le spot, calls au-dessus), les plus liquides ; moneyness entre 70 et 130 %.",
                                                                                         "Out-of-the-money options only (puts below spot, calls above), the most liquid; moneyness between 70 and 130%."),
                        txt("Brent sur [0,0001 ; 5], échéances d'au moins 2 jours.", "Brent on [0.0001, 5], expiries of at least 2 days."),
                        txt("Le prix milieu peut être loin d'un vrai prix de transaction sur les options peu liquides : les ailes sont plus bruitées.",
                            "The mid price can be far from a real trade on illiquid options: the wings are noisier."), doc="5.4")],
        checks=[check(txt("Comparaison avec la vol de Yahoo", "Comparison with Yahoo's vol"), "median |σ − σ_{Yahoo}|", txt("{0} point(s) de vol", "{0} vol point(s)", num(gap * 100, 2)),
                      bool(np.isfinite(gap) and gap < 0.03),
                      txt("Yahoo calcule sa vol avec ses propres conventions (dernier prix, taux, dividende) : quelques dixièmes de point d'écart sont normaux.",
                          "Yahoo computes its vol with its own conventions (last price, rate, dividend): a few tenths of a point of gap are normal."))],
        doc="5.4")


def heston(ticker: str, asof: str, spot: float, q: float, fit) -> dict:
    p, res = fit.result.params, fit.result
    return panel(
        inputs=[inp(txt("Chaîne d'options", "Option chain"), date(asof), "market", txt("Photo Yahoo Finance de {0}.", "Yahoo Finance snapshot of {0}.", raw(ticker))),
                inp(txt("Points de calibration", "Calibration points"), num(res.n_points, 0), "model",
                    txt("Partie liquide du smile : échéances d'au moins 14 jours, |ln K/S| ≤ max(0,08 ; 0,35√T), 25 points au plus par échéance.",
                        "Liquid part of the smile: expiries of at least 14 days, |ln K/S| ≤ max(0.08, 0.35√T), at most 25 points per expiry.")),
                inp(raw("Spot"), num(spot, 2), "market"), inp(txt("Dividende", "Dividend"), pct(q, 3), "market")],
        intro=txt("On cherche les 5 paramètres de Heston dont les vols implicites collent le mieux à celles du marché.", "The 5 Heston parameters whose implied vols best match the market's are searched for."),
        steps=[step(txt("Variance initiale", "Initial variance"), "v₀", num(p.v0, 5)),
               step(txt("Variance de long terme", "Long-run variance"), "θ", num(p.theta, 5)),
               step(txt("Vitesse de retour", "Mean-reversion speed"), "κ", num(p.kappa, 4)),
               step(txt("Vol de la variance", "Vol of variance"), "σ", num(p.sigma, 4)),
               step(txt("Corrélation spot / variance", "Spot / variance correlation"), "ρ", num(p.rho, 4)),
               step(txt("Erreur moyenne", "Mean error"), "RMSE(σ_{model} − σ_{mkt})", pct(res.rmse_vol, 2))],
        methods=[method(txt("Heston, formule de Lewis + moindres carrés", "Heston, Lewis formula + least squares"),
                        txt("Prix par intégrale de Fourier (Lewis), vols implicites par inversion, écart minimisé sur les 5 paramètres.",
                            "Prices by Fourier integral (Lewis), implied vols by inversion, gap minimised over the 5 parameters."),
                        txt("{0} évaluations, {1} s.", "{0} evaluations, {1} s.", num(res.n_evaluations, 0), num(fit.elapsed_s, 1)),
                        txt("Un seul jeu de paramètres pour toutes les échéances : le court terme est souvent mal ajusté.", "One parameter set for all expiries: the short end is often poorly fitted."), doc="14")],
        checks=[check(txt("Condition de Feller", "Feller condition"), "2κθ ≥ σ²", txt("{0} contre {1}", "{0} against {1}", num(2 * p.kappa * p.theta, 4), num(p.sigma**2, 4)), 2 * p.kappa * p.theta >= p.sigma**2,
                      txt("Non respectée : la variance peut toucher 0, ce qui est fréquent en calibration et n'empêche pas de pricer." if 2 * p.kappa * p.theta < p.sigma**2 else "Respectée : la variance reste strictement positive.",
                          "Not met: variance can reach 0, which is common in calibration and does not prevent pricing." if 2 * p.kappa * p.theta < p.sigma**2 else "Met: variance stays strictly positive.")),
                check(txt("Paramètres à l'intérieur de leurs bornes", "Parameters inside their bounds"),
                      "v₀, θ ∈ [10⁻⁴ ; 1,5], κ ∈ [0,05 ; 15], σ ∈ [0,01 ; 3], ρ ∈ [−0,99 ; 0,99]",
                      raw(", ".join(res.at_bounds) or "—"), not res.at_bounds,
                      txt("En butée : l'optimiseur s'arrête sur la contrainte, pas sur un optimum. Le marché demande un paramètre hors du domaine du modèle, et la valeur affichée est celle de la borne."
                          if res.at_bounds else "Aucun paramètre sur une borne : la solution est un optimum intérieur.",
                          "At a bound: the optimiser stops on the constraint, not at an optimum. The market asks for a parameter outside the model's domain, and the value shown is the bound."
                          if res.at_bounds else "No parameter on a bound: the solution is an interior optimum."))],
        doc="14")


def surface(ticker: str, asof: str, spot: float, payload: dict) -> dict:
    sl = payload["slices"]
    arb = payload["arbitrage"]
    ok = all(b["ok"] for b in arb["butterfly"]) and all(c["ok"] for c in arb["calendar"])
    s0 = sl[min(2, len(sl) - 1)]
    return panel(
        inputs=[inp(txt("Chaîne d'options", "Option chain"), date(asof), "market", txt("Photo Yahoo Finance de {0}.", "Yahoo Finance snapshot of {0}.", raw(ticker))),
                inp(txt("Échéances ajustées", "Expiries fitted"), num(len(sl), 0), "model", txt("Au moins 7 jours et 6 points dans |k| ≤ 0,5.", "At least 7 days and 6 points within |k| ≤ 0.5."))],
        intro=txt("Chaque échéance est ajustée par 5 paramètres SVI ; la vol locale de Dupire se déduit des dérivées de la surface.",
                  "Each expiry is fitted with 5 SVI parameters; Dupire local vol follows from the surface's derivatives."),
        steps=[step(txt("Échéance montrée", "Expiry shown"), "T", txt("{0} jours", "{0} days", num(s0["days"], 0))),
               step(raw("SVI"), "w(k) = a + b[ρ(k − m) + √((k − m)² + s²)]", txt("a={0} b={1} ρ={2} m={3} s={4}", "a={0} b={1} ρ={2} m={3} s={4}", num(s0["a"], 4), num(s0["b"], 4), num(s0["rho"], 3), num(s0["m"], 4), num(s0["s"], 4))),
               step(txt("Erreur de l'ajustement", "Fit error"), "RMSE(σ_{SVI} − σ)", pct(s0["rmse_vol"], 2)),
               step(txt("Vol locale", "Local vol"), "σ²_{loc} = (∂w/∂T) / g(k)", raw("—"))],
        methods=[method(raw("SVI + Dupire"), txt("Moindres carrés par échéance avec pénalités de non-arbitrage ; interpolation de la variance totale entre échéances.",
                                                  "Least squares per expiry with no-arbitrage penalties; total variance interpolated between expiries."),
                        txt("Pénalités papillon (g ≥ 0) et calendrier (w croissant).", "Butterfly (g ≥ 0) and calendar (w increasing) penalties."),
                        txt("La vol locale amplifie le bruit des données dans les ailes courtes.", "Local vol amplifies data noise in the short-dated wings."), doc="15")],
        checks=[check(txt("Absence d'arbitrage", "No arbitrage"), "g(k) ≥ 0, ∂w/∂T ≥ 0", txt("{0} papillons, {1} calendriers", "{0} butterflies, {1} calendars", num(len(arb["butterfly"]), 0), num(len(arb["calendar"]), 0)), ok,
                      txt("Une violation signale des cotations incohérentes : la vol locale n'existe pas à ces endroits.", "A violation flags inconsistent quotes: local vol does not exist there."))],
        doc="15")


def variance_swap(ticker: str, asof: str, req, out: dict, F: float, T: float, atm: float) -> dict:
    rows_m = out["models"]
    rep = rows_m[0]["fair_vol"]
    lv = next((r for r in rows_m if r["model"].startswith("Volatilité locale")), None)
    listed = out.get("listed")
    checks = []
    if lv:
        checks.append(check(txt("Vol locale contre réplication", "Local vol against replication"), "E[σ²_{realised}] = K_{var}", txt("{0} contre {1}", "{0} against {1}", pct(lv["fair_vol"], 2), pct(rep, 2)),
                            abs(lv["fair_vol"] - rep) < 0.01, txt("Un modèle calé sur tout le smile doit retrouver le prix de réplication.", "A model fitted on the whole smile must recover the replication price.")))
    if listed:
        checks.append(check(txt("Formule du VIX sur strikes cotés", "VIX formula on listed strikes"), "(2/T) Σ ΔK/K²·e^{rT}·Q(K) − (F/K₀ − 1)²/T", txt("{0} contre {1} (surface)", "{0} against {1} (surface)", pct(listed["listed_vol"], 2), pct(listed["surface_vol"], 2)),
                            abs(listed["listed_vol"] - listed["surface_vol"]) < 0.02, txt("Même échéance, avec les seuls strikes cotés.", "Same expiry, with listed strikes only.")))
    return panel(
        inputs=[inp(txt("Chaîne d'options", "Option chain"), date(asof), "market", txt("Photo Yahoo Finance de {0}, ajustée par SVI.", "Yahoo Finance snapshot of {0}, fitted with SVI.", raw(ticker))),
                inp(txt("Maturité", "Maturity"), num(req.maturity_days, 0), "contract"), inp(txt("Notionnel vega", "Vega notional"), num(req.vega_notional, 0), "contract")],
        intro=txt("Le strike juste d'un swap de variance est le prix d'un portefeuille statique d'options, pondérées par 1/K² : il ne dépend que du smile du jour.",
                  "The fair strike of a variance swap is the price of a static portfolio of options weighted by 1/K²: it only depends on today's smile."),
        steps=[step(txt("Forward", "Forward"), "F = S·e^{−qT}/P(0,T)", num(F, 4)),
               step(txt("Variance juste", "Fair variance"), "(2/T)·∫ OTM(K)/K² dK", num(rep**2, 6)),
               step(txt("Strike juste (en vol)", "Fair strike (in vol)"), "√K_{var}", pct(rep, 2)),
               step(txt("Vol ATM", "ATM vol"), "σ(k = 0, T)", pct(atm, 2)),
               step(txt("Écart dû au skew", "Gap due to skew"), "√K_{var} − σ_{ATM}", pct(rep - atm, 2))],
        methods=[method(txt("Réplication statique", "Static replication"), txt("Intégrale sur ±10 écarts-types de prix d'options hors de la monnaie lus sur la surface SVI.",
                                                                                "Integral over ±10 standard deviations of out-of-the-money option prices read on the SVI surface."),
                        txt("4 001 points de strike.", "4,001 strike points."),
                        txt("Sans modèle de dynamique ; suppose un smile continu et des sauts absents.", "No dynamic model; assumes a continuous smile and no jumps."), doc="12.2")],
        checks=checks, doc="12")
