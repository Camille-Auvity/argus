"""Provenance panels of the portfolio: where the market inputs of the valuation come from, how each kind of position
is priced, and how the risk figures (stress, VaR, P&L explain) are built. See api/provenance.py."""

from __future__ import annotations

from api import services
from api.provenance import check, curve_input, date, inp, method, num, panel, pct, raw, step, txt
from qplat.data.market import FX_TICKERS

KIND_NAMES = {
    "equity": ("Actions", "Equities"), "option": ("Options vanille", "Vanilla options"), "barrier": ("Barrières", "Barriers"),
    "digital": ("Digitales", "Digitals"), "asian": ("Asiatiques", "Asians"), "cliquet": ("Cliquets", "Cliquets"), "autocall": ("Autocalls", "Autocalls"),
    "bond": ("Obligations", "Bonds"), "future": ("Futures", "Futures"), "cds": ("CDS", "CDS"), "capfloor": ("Caps et floors", "Caps and floors"),
    "fra": ("FRA", "FRAs"), "swaption": ("Swaptions", "Swaptions"), "fxoption": ("Options de change", "FX options"), "varswap": ("Swaps de variance", "Variance swaps"),
}

PRICERS = {
    "equity": ("cours × quantité", "price × quantity"),
    "option": ("Black-Scholes (européenne) ou arbre CRR de 200 pas (américaine)", "Black-Scholes (European) or 200-step CRR tree (American)"),
    "barrier": ("formule fermée de Reiner-Rubinstein, correction BGK en observation discrète", "Reiner-Rubinstein closed form, BGK correction for discrete monitoring"),
    "digital": ("formule fermée de Black-Scholes", "Black-Scholes closed form"),
    "asian": ("formule fermée (géométrique) ou Monte Carlo (arithmétique), fixings passés lus dans l'historique", "closed form (geometric) or Monte Carlo (arithmetic), past fixings read from history"),
    "cliquet": ("Monte Carlo, rendements des périodes passées lus dans l'historique", "Monte Carlo, returns of past periods read from history"),
    "autocall": ("Monte Carlo", "Monte Carlo"),
    "bond": ("flux actualisés sur la courbe, paiement le jour ouvré suivant", "cash flows discounted on the curve, paid on the next business day"),
    "future": ("portage : F = S·e^{−qT}/P(0,T), valeur = (F − prix d'entrée) × quantité", "carry: F = S·e^{−qT}/P(0,T), value = (F − entry price) × quantity"),
    "cds": ("courbe de défaut bootstrappée sur les spreads de la position", "default curve bootstrapped on the position's spreads"),
    "capfloor": ("Bachelier ou Black-76, échéancier daté en modified following", "Bachelier or Black-76, dated modified-following schedule"),
    "fra": ("réplication en zéro-coupons sur la courbe", "zero-coupon replication on the curve"),
    "swaption": ("Bachelier ou Black-76 sur le taux swap forward", "Bachelier or Black-76 on the forward swap rate"),
    "fxoption": ("Garman-Kohlhagen à la vol du smile Vanna-Volga de la position", "Garman-Kohlhagen at the vol of the position's Vanna-Volga smile"),
    "varswap": ("variance réalisée depuis le départ + variance juste répliquée sur le smile", "realised variance since start + fair variance replicated on the smile"),
}


def valuation(vals, snap, info: dict) -> dict:
    db = services.get_db()
    rows = []
    for t in sorted(snap.spots):
        h = db.spot_history(t)
        src = info["vol_source"].get(t, "")
        implied = src.startswith("surface")
        vol_fr = "ATM de la surface SVI, par maturité" if implied else "vol réalisée sur 1 an, la même à toutes les maturités"
        vol_en = "ATM of the SVI surface, by maturity" if implied else "1-year realised vol, the same at every maturity"
        rows.append(inp(raw(t), num(snap.spots[t], 2), "market",
                        txt(f"Dernier cours du {{0}}. Vol : {vol_fr} ({{1}} à 1 an). Dividende {{2}}.", f"Last price of {{0}}. Vol: {vol_en} ({{1}} at 1 y). Dividend {{2}}.",
                            date(h.date.iloc[-1].strftime("%Y-%m-%d")), pct(snap.vols[t](1.0)), pct(snap.dividends.get(t, 0.0), 3))))
    for c in sorted(snap.curves):
        rows.append(curve_input(c, 1.0, txt("Courbe {0}", "{0} curve", raw(c))))
    fx = db.spot_history(FX_TICKERS["EURUSD"])
    rows.append(inp(raw("EUR/USD"), num(info["eurusd"], 5), "market",
                    txt("Dernier cours du {0} : sert à convertir en euros les positions en dollars.", "Last price of {0}: converts dollar positions into euros.",
                        date(fx.date.iloc[-1].strftime("%Y-%m-%d") if not fx.empty else None))))
    kinds = sorted({v.position.kind for v in vals})
    return panel(
        inputs=rows,
        intro=txt("Chaque position est revalorisée avec les données du jour par le même moteur que les pages de pricing, puis convertie en euros.",
                  "Each position is revalued with today's data by the same engine as the pricing pages, then converted into euros."),
        methods=[method(txt(*KIND_NAMES.get(k, (k, k))), txt(PRICERS.get(k, (k, k))[0][:1].upper() + PRICERS.get(k, (k, k))[0][1:] + ".", PRICERS.get(k, (k, k))[1][:1].upper() + PRICERS.get(k, (k, k))[1][1:] + "."),
                        txt("{0} position(s).", "{0} position(s).", num(sum(v.position.kind == k for v in vals), 0)),
                        txt("P&L = (prix du jour − prix d'entrée) × quantité, converti au change du jour. Le prix d'entrée est le prix modèle au moment de l'ajout.",
                            "P&L = (today's price − entry price) × quantity, at today's FX rate. The entry price is the model price when the position was added."))
                 for k in kinds],
        doc="16")


def risk(var: dict, history_days: int, stress: dict) -> dict:
    steps = []
    if var.get("n_scenarios"):
        steps = [step(txt("Scénarios historiques", "Historical scenarios"), "r_{t,s}, s = 1…n", num(var["n_scenarios"], 0)),
                 step(txt("P&L d'un scénario", "P&L of a scenario"), "Σ_t Δ_t·r_t + ½·Γ_t S_t²·r_t²", raw("—")),
                 step(raw("VaR 99 %"), "−q_{1%}(P&L)", num(var.get("var_99"), 0)),
                 step(raw("Expected shortfall 99 %"), "−E[P&L | P&L ≤ −VaR]", num(var.get("es_99"), 0)),
                 step(txt("VaR paramétrique 99 %", "Parametric VaR 99%"), "2,326·√(Δᵀ·Σ·Δ)", num(var.get("parametric_var_99"), 0))]
    checks = []
    if var.get("n_scenarios"):
        checks.append(check(raw("ES ≥ VaR"), "ES_{99} ≥ VaR_{99}", txt("{0} ≥ {1}", "{0} ≥ {1}", num(var["es_99"], 0), num(var["var_99"], 0)), var["es_99"] >= var["var_99"] - 1e-9,
                            txt("La perte moyenne au-delà du seuil dépasse toujours le seuil.", "The average loss beyond the threshold always exceeds it.")))
    flat = stress["pnl"][stress["vol_shocks"].index(0.0)][stress["spot_shocks"].index(0.0)]
    checks.append(check(txt("Choc nul = P&L nul", "Zero shock = zero P&L"), "P&L(0, 0) = 0", txt("{0}", "{0}", num(flat, 2)), abs(flat) < 1e-6 * max(abs(stress["base_value"]), 1),
                        txt("La grille de stress part bien de la valeur du jour.", "The stress grid does start from today's value.")))
    return panel(
        inputs=[inp(txt("Historique", "History"), num(history_days, 0), "market", txt("Rendements quotidiens communs à tous les sous-jacents du book, sur l'historique stocké (2 ans).", "Daily returns common to every underlying of the book, over the stored history (2 years).")),
                inp(txt("Chocs de spot (actions)", "Spot shocks (equities)"), raw(" / ".join(f"{s:+.0%}" for s in stress["spot_shocks"])), "assumption"),
                inp(txt("Chocs de vol", "Vol shocks"), raw(" / ".join(f"{v * 100:+.0f} pt" for v in stress["vol_shocks"])), "assumption"),
                inp(txt("Chocs de taux", "Rate shocks"), raw(" / ".join(f"{r * 1e4:+.0f} bp" for r in (x["shift"] for x in stress["rate_shocks"]))), "assumption"),
                inp(txt("Chocs EUR/USD", "EUR/USD shocks"), raw(" / ".join(f"{x['shift']:+.0%}" for x in stress.get("fx_shocks", []))), "assumption",
                    txt("Options de change et conversion en euros des positions en dollars.", "FX options and conversion into euros of dollar positions."))],
        intro=txt("Le stress revalorise tout le book sous chaque choc ; la VaR historique rejoue les rendements passés avec une approximation delta-gamma par sous-jacent.",
                  "The stress test revalues the whole book under each shock; historical VaR replays past returns with a delta-gamma approximation per underlying."),
        steps=steps,
        methods=[method(txt("Stress : revalorisation complète", "Stress: full revaluation"), txt("Chaque position est repricée avec le spot, la vol ou les taux choqués.", "Each position is repriced with the shocked spot, vol or rates."),
                        txt("Monte Carlo à 10 000 trajectoires pour les produits qui en ont besoin.", "10,000-path Monte Carlo for products that need it."),
                        txt("Exacte pour le choc donné ; le choc de spot est uniforme sur tous les sous-jacents actions, EUR/USD a ses propres chocs.", "Exact for the given shock; the spot shock is uniform across equity underlyings, EUR/USD has its own shocks."), doc="16"),
                 method(txt("VaR historique delta-gamma", "Delta-gamma historical VaR"), txt("Chaque jour passé donne un scénario de rendements ; le P&L est approché par delta et gamma.", "Each past day gives a return scenario; the P&L is approximated with delta and gamma."),
                        txt("Horizon 1 jour, niveaux 95 % et 99 %.", "1-day horizon, 95% and 99% levels."),
                        txt("Ne couvre que les sous-jacents actions : taux, crédit et change passent par les chocs. Delta-gamma sous-estime les produits très non linéaires (barrières près de la barrière).",
                            "Only covers equity underlyings: rates, credit and FX go through the shocks. Delta-gamma underestimates very non-linear products (barriers near the barrier)."), doc="16")],
        checks=checks, doc="16")
