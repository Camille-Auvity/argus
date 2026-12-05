"""Building blocks of the "where do these numbers come from?" panels.

Every pricing response can carry a `provenance` block built from the same objects as the prices it explains:

    inputs   each parameter: value, source (market / estimated / typed / contract / model / assumption) and where it
             comes from, with the date of the data
    steps    the calculation redone with today's numbers (formula, value)
    methods  how each method works, its actual settings, how the Greeks are obtained, why it is used and its limits
    checks   relations that must hold whatever the model (parity, bounds, convergence), with the values found
    notes    model assumptions

Texts are French / English pairs. Numbers inside texts are passed as arguments ({0}, {1}...) and formatted by the
interface in the reader's language, so the backend never formats a number for display.
"""

from __future__ import annotations

from typing import Any, Literal, Optional

import numpy as np
import pandas as pd

from api import services

Source = Literal["market", "estimated", "typed", "contract", "model", "assumption"]


# ----------------------------------------------------------------------------- values and texts

def num(v: float, d: int = 4) -> dict:
    return {"v": None if v is None or not np.isfinite(v) else float(v), "k": "num", "d": d}


def pct(v: float, d: int = 2) -> dict:
    return {"v": None if v is None or not np.isfinite(v) else float(v), "k": "pct", "d": d}


def bp(v: float, d: int = 1) -> dict:
    """A rate or spread given as a fraction, shown in basis points."""
    return {"v": None if v is None or not np.isfinite(v) else float(v), "k": "bp", "d": d}


def money(v: float, ccy: str, d: int = 2) -> dict:
    return {"v": None if v is None or not np.isfinite(v) else float(v), "k": "money", "d": d, "c": ccy}


def date(iso: Optional[str]) -> dict:
    return {"v": iso[:10] if iso else None, "k": "date"}


def raw(s: Any) -> dict:
    return {"v": str(s), "k": "str"}


def txt(fr: str, en: str, *args: dict) -> dict:
    """Bilingual text; {0}, {1}... are replaced by the formatted arguments."""
    return {"t": [fr, en], "a": list(args)}


def inp(label: dict, value: dict, source: Source, detail: dict | None = None) -> dict:
    return {"label": label, "value": value, "source": source, "detail": detail}


def step(label: dict, formula: str, value: dict) -> dict:
    return {"label": label, "formula": formula, "value": value}


def method(name: dict, how: dict, settings: dict, why: dict, value: dict | None = None, greeks: dict | None = None,
           doc: str | None = None) -> dict:
    return {"name": name, "value": value, "how": how, "settings": settings, "greeks": greeks, "why": why, "doc": doc}


def check(label: dict, formula: str, values: dict, ok: bool, note: dict | None = None) -> dict:
    return {"label": label, "formula": formula, "values": values, "ok": bool(ok), "note": note}


def panel(inputs: list, steps: list | None = None, methods: list | None = None, checks: list | None = None,
          intro: dict | None = None, greeks: list | None = None, notes: dict | None = None, doc: str | None = None) -> dict:
    """`doc`: methodology section number ("8.2"), opened by the interface."""
    return {"intro": intro, "inputs": inputs, "steps": steps or [], "greeks": greeks or [], "methods": methods or [],
            "checks": checks or [], "notes": notes, "doc": doc}


BUMPS = txt("Différences finies : spot ±1 %, vol ±1 point, taux ±1 bp, 1 jour.",
            "Finite differences: spot ±1%, vol ±1 point, rate ±1 bp, 1 day.")
BUMPS_MC = txt("Différences finies (spot ±1 %, vol ±1 point, taux ±1 bp, 1 jour), avec les mêmes nombres aléatoires à chaque "
               "calcul : sinon le bruit dominerait.",
               "Finite differences (spot ±1%, vol ±1 point, rate ±1 bp, 1 day), with the same random numbers on every repricing: "
               "otherwise noise would dominate.")


# ----------------------------------------------------------------------------- market inputs

def _close(a: float, b: Optional[float], rel: float) -> bool:
    return b is not None and abs(a - b) <= rel * max(abs(b), 1e-12)


def ticker_market(ticker: Optional[str]) -> dict:
    """What the pages propose by default for this underlying, and where each value comes from."""
    if not ticker:
        return {}
    db = services.get_db()
    history = db.spot_history(ticker)
    if history.empty:
        return {}
    from qplat.data.market import realized_vol

    tickers = db.tickers()
    closes = history.close.astype(float)
    rets = np.log(closes).diff().dropna().tail(252)
    row = tickers[tickers.ticker == ticker]
    get = (lambda col: row[col].iloc[0] if not row.empty and pd.notna(row[col].iloc[0]) else None)
    rv = realized_vol(closes) if len(closes) > 30 else float("nan")
    return {
        "ticker": ticker, "spot": float(closes.iloc[-1]), "spot_date": history.date.iloc[-1].strftime("%Y-%m-%d"),
        "vol": float(rv) if np.isfinite(rv) else None, "vol_returns": int(len(rets)),
        "vol_from": history.date.iloc[-len(rets) - 1].strftime("%Y-%m-%d") if len(rets) else None,
        "dividend_yield": float(get("dividend_yield") or 0.0), "dividend_updated": get("updated_at"),
    }


def rate_input(spec, T: float, label: dict | None = None) -> dict:
    """Risk-free rate at maturity T: curve, source, date and the zero rate actually read."""
    label = label or txt("Taux sans risque", "Risk-free rate")
    if spec.mode == "flat":
        return inp(label, pct(spec.flat_rate, 3), "typed", txt("Taux constant, composition continue.", "Constant rate, continuously compounded."))
    return curve_input(spec.currency, T, label)


def curve_input(currency: str, T: float, label: dict | None = None) -> dict:
    curve = services.market_curve(currency)
    q = services.latest_quotes(currency)
    r, P = float(curve.zero_rate(max(T, 1e-6))), float(curve.discount(T))
    par = q.quote_type.iloc[0] == "par"
    flat = T < float(q.tenor_years.min())
    fr = ("Courbe {0} {1} du {2} (" + ("taux au pair bootstrappés" if par else "taux zéro") + "). Taux zéro continu lu à {3} an : "
          "r = −ln P(0,T)/T, avec P(0,T) = {4}." + (" Avant le premier pilier, le taux est prolongé à plat." if flat else ""))
    en = ("{0} {1} curve of {2} (" + ("par yields bootstrapped" if par else "zero rates") + "). Continuous zero rate read at {3} y: "
          "r = −ln P(0,T)/T, with P(0,T) = {4}." + (" Before the first pillar, the rate is extended flat." if flat else ""))
    return inp(label or txt("Taux sans risque", "Risk-free rate"), pct(r, 3), "market",
               txt(fr, en, raw(currency), raw(q.source.iloc[0]), date(str(q["asof"].iloc[0])), num(T, 3), num(P, 6)))


def market_inputs(req, T: float, ccy: str) -> list[dict]:
    """Spot, volatility, dividend and rate of an equity pricing request (`MarketParams` with an optional ticker)."""
    m = ticker_market(getattr(req, "ticker", None))
    rows = []
    if _close(req.spot, m.get("spot"), 1e-6):
        rows.append(inp(raw("Spot"), money(req.spot, ccy), "market",
                        txt("Dernier cours en base (Yahoo Finance) de {0}, du {1}.", "Last price stored (Yahoo Finance) of {0}, {1}.",
                            raw(m["ticker"]), date(m["spot_date"]))))
    else:
        rows.append(inp(raw("Spot"), money(req.spot, ccy), "typed",
                        txt("Dernier cours en base : {0} ({1}).", "Last price stored: {0} ({1}).", money(m["spot"], ccy), date(m["spot_date"]))
                        if m else None))
    if _close(req.vol, m.get("vol"), 1e-4):
        rows.append(inp(txt("Volatilité", "Volatility"), pct(req.vol), "estimated",
                        txt("Vol réalisée : √252 × écart-type des {0} derniers rendements quotidiens ln(Sₜ/Sₜ₋₁), du {1} au {2}. "
                            "C'est la vol passée, pas la vol implicite des options : le prix est celui du modèle, pas du marché.",
                            "Realised vol: √252 × standard deviation of the last {0} daily returns ln(Sₜ/Sₜ₋₁), from {1} to {2}. "
                            "It is past vol, not the options' implied vol: the price is the model's, not the market's.",
                            num(m["vol_returns"], 0), date(m["vol_from"]), date(m["spot_date"]))))
    else:
        rows.append(inp(txt("Volatilité", "Volatility"), pct(req.vol), "typed",
                        txt("Vol réalisée sur 1 an : {0}.", "1-year realised vol: {0}.", pct(m["vol"])) if m.get("vol") else None))
    if m and _close(req.dividend_yield, m.get("dividend_yield"), 1e-9) or (not m and req.dividend_yield == 0):
        rows.append(inp(txt("Dividende", "Dividend"), pct(req.dividend_yield, 3), "market",
                        txt("Rendement du dividende sur 12 mois glissants (Yahoo Finance), mis à jour le {0} ; traité comme un taux continu q.",
                            "Trailing 12-month dividend yield (Yahoo Finance), updated {0}; treated as a continuous rate q.",
                            date(m.get("dividend_updated"))) if m else None))
    else:
        rows.append(inp(txt("Dividende", "Dividend"), pct(req.dividend_yield, 3), "typed",
                        txt("Valeur en base : {0}.", "Stored value: {0}.", pct(m["dividend_yield"], 3)) if m else None))
    rows.append(rate_input(req.rate, T))
    return rows


def maturity_input(T: float, label: dict | None = None) -> dict:
    days = round(T * 365)
    return inp(label or txt("Maturité", "Maturity"), num(T, 4), "contract",
               txt("T = {0} jours / 365 = {1} an (ACT/365F, jours calendaires).", "T = {0} days / 365 = {1} y (ACT/365F, calendar days).",
                   num(days, 0), num(T, 4)))


def strike_input(K: float, spot: float, ccy: str, label: dict | None = None) -> dict:
    return inp(label or raw("Strike"), money(K, ccy), "contract", txt("{0} du spot.", "{0} of spot.", pct(K / spot, 1)))


def mc_settings(paths: int, se: Optional[float]) -> dict:
    return txt("{0} trajectoires antithétiques (Z, −Z), graine fixe ; erreur type ± {1}.",
               "{0} antithetic paths (Z, −Z), fixed seed; standard error ± {1}.", num(paths, 0), num(se if se is not None else float("nan"), 4))


def mc_check(price: float, se: Optional[float], ref: float, label: dict) -> dict:
    gap = price - ref
    if not se:
        # every path pays the same (e.g. a digital deep in the money): no noise, the prices must simply agree
        same = abs(gap) <= 1e-8 * max(1.0, abs(ref))
        return check(label, "SE = 0 ⇒ V_{MC} = V", txt("écart {0}, erreur type nulle", "gap {0}, zero standard error", num(gap, 4)), same,
                     txt("Toutes les trajectoires paient la même chose : pas de bruit, les deux prix doivent coïncider.",
                         "Every path pays the same: no noise, both prices must agree."))
    z = gap / se
    return check(label, "|V_{MC} − V| / SE < 3", txt("écart {0} = {1} erreur(s) type", "gap {0} = {1} standard error(s)", num(gap, 4), num(z, 2)),
                 bool(np.isfinite(z) and abs(z) < 3),
                 txt("Moins de 2 à 3 erreurs types : c'est du bruit statistique.", "Below 2 to 3 standard errors: statistical noise."))
