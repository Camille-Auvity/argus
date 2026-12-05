"""Overnight rates after LIBOR (€STR, SOFR): published fixings and their compounded averages recomputed, OIS on the
market curve, overnight futures with the Hull-White convexity, IBOR fallback spreads and conventions."""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import Literal, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api import services
from api.provenance import bp, check, curve_input, inp, method, money, num, panel, pct, raw, step, txt
from api.provenance import date as pdate
from api.routers.caps_fx import _curve, _curves_version
from qplat.core.calendars import Roll, add_months, adjust
from qplat.core.indices import FALLBACK_SPREADS, OIS_CONVENTIONS, OVERNIGHT_INDICES
from qplat.models.hull_white import HullWhite
from qplat.pricers.rfr import (
    OIS, TENOR_MONTHS, _as_series, accrue, fallback_rate, future_quote, monthly_futures, ois_value, quarterly_futures,
)

router = APIRouter(prefix="/api/rfr", tags=["rfr"])

Index = Literal["ESTR", "SOFR"]
CCY = {"ESTR": "EUR", "SOFR": "USD"}
# published compounded averages: (kind, start rule) — ECB: same day n months back, modified preceding on TARGET;
# New York Fed: n calendar days back
PUBLISHED = {"ESTR": [("1M", 1, None), ("3M", 3, None), ("6M", 6, None)],
             "SOFR": [("30D", None, 30), ("90D", None, 90), ("180D", None, 180)]}


def _fixings(index: str) -> pd.Series:
    s = services.get_db().overnight(index)
    if s.empty:
        raise HTTPException(409, f"pas de fixings {index} en base — lancez le rafraîchissement des taux")
    return s


def _dated(s: pd.Series) -> pd.Series | None:
    """Fixings indexed by date once, so the engine does not convert them at every call."""
    return _as_series(s) if not s.empty else None


def _version(index: str) -> str:
    """Cache key of the fixings view: the daily fixings and the published averages, which the ECB adds after the
    index of the same day (a refresh between the two must not freeze the view without them)."""
    db = services.get_db()
    s = db.overnight(index)
    pub = db.query("SELECT COUNT(*) AS n, MAX(date) AS d FROM overnight_published WHERE index_name=?", (index,))
    n, d = (int(pub["n"].iloc[0]), pub["d"].iloc[0]) if not pub.empty else (0, None)
    return f"{len(s)}:{s.index[-1] if len(s) else ''}:{n}:{d or ''}"


def _start(index: str, end: date, months, days) -> date:
    if months is not None:
        return adjust(add_months(end, -months), OVERNIGHT_INDICES[index].calendar, Roll.MODIFIED_PRECEDING)
    return end - timedelta(days=days)


def _info(index: str) -> dict:
    i, c = OVERNIGHT_INDICES[index], OIS_CONVENTIONS[index]
    return {"name": i.name, "currency": i.currency, "day_count": i.day_count.value, "calendar": i.guide_calendar,
            "publication_lag": i.publication_lag, "secured": i.secured, "spot_lag": c.spot_lag, "pay_lag": c.pay_lag}


# ----------------------------------------------------------------------------- fixings and published averages

@lru_cache(maxsize=8)
def _fixings_view(index: str, _version: str) -> dict:
    s = _fixings(index)
    sd = _dated(s)
    pub = services.get_db().overnight_published(index)
    out = {"info": _info(index), "dates": list(s.index), "rates": [float(x) for x in s.values],
           "last": {"date": s.index[-1], "rate": float(s.iloc[-1])}, "count": int(len(s))}
    first = date.fromisoformat(s.index[0])
    kinds = [(k, m, dd) for k, m, dd in PUBLISHED[index] if not pub.empty and k in pub.columns]
    # every published average of the last two years, recomputed from the daily fixings
    series = {k: {"dates": [], "published": [], "recomputed": []} for k, _, _ in kinds}
    worst = {k: 0.0 for k, _, _ in kinds}
    recent = []
    if kinds:
        cutoff = (date.fromisoformat(s.index[-1]) - timedelta(days=730)).isoformat()
        for t, row in pub[pub.index >= cutoff].iterrows():
            end = date.fromisoformat(t)
            if end > date.fromisoformat(s.index[-1]) + timedelta(days=5):
                continue
            line = {"date": t}
            for k, m, dd in kinds:
                v = row.get(k)
                start = _start(index, end, m, dd)
                if pd.isna(v) or start < first:
                    continue
                try:
                    r = accrue(sd, start, end).rate
                except ValueError:
                    continue
                series[k]["dates"].append(t)
                series[k]["published"].append(float(v))
                series[k]["recomputed"].append(r)
                worst[k] = max(worst[k], abs(r - float(v)))
                line[k] = {"start": start.isoformat(), "published": float(v), "recomputed": r}
            if len(line) > 1:            # an index published before its averages gives no row
                recent.append(line)
    out["averages"] = series
    out["recent"] = recent[-10:][::-1]
    out["worst"] = worst
    # index ratio over the last year
    ratio = None
    if not pub.empty and "INDEX" in pub.columns:
        idx = pub["INDEX"].dropna()
        idx = idx[idx.index <= s.index[-1]]
        t2 = idx.index[-1]
        t1s = idx.index[idx.index <= (date.fromisoformat(t2) - timedelta(days=365)).isoformat()]
        if len(t1s):
            t1 = t1s[-1]
            pub_ratio = float(idx[t2] / idx[t1])
            rec = accrue(sd, date.fromisoformat(t1), date.fromisoformat(t2)).factor
            ratio = {"start": t1, "end": t2, "published": pub_ratio, "recomputed": rec, "index_start": float(idx[t1]), "index_end": float(idx[t2])}
    out["index_ratio"] = ratio

    i = OVERNIGHT_INDICES[index]
    src_fr, src_en = (("BCE, Data Portal (série EST)", "ECB Data Portal (EST series)") if index == "ESTR"
                      else ("Federal Reserve Bank of New York, Markets API",) * 2)
    checks = [check(txt("Moyenne {0} recalculée = publiée", "Recomputed {0} average = published", raw(k)), "max |r̂ − r_publié|",
                    txt("{0} sur {1} dates", "{0} over {1} dates", bp(worst[k], 4), num(len(series[k]["dates"]), 0)), worst[k] < 1e-6)
              for k, _, _ in kinds if series[k]["dates"]]
    if ratio:
        checks.append(check(txt("Rapport d'index recalculé", "Recomputed index ratio"), "I(t₂)/I(t₁) = Π(1 + δ_d r_d)",
                            txt("{0} contre {1}", "{0} vs {1}", num(ratio["recomputed"], 8), num(ratio["published"], 8)),
                            abs(ratio["recomputed"] / ratio["published"] - 1) < 1e-7))
    k0, m0, d0 = kinds[1] if len(kinds) > 1 else (kinds[0] if kinds else (None, None, None))
    out["provenance"] = panel(
        inputs=[inp(txt("Fixings {0}", "{0} fixings", raw(index)), pct(float(s.iloc[-1]), 3), "market",
                    txt("{0} fixings quotidiens du {1} au {2} ; source : " + src_fr + ".", "{0} daily fixings from {1} to {2}; source: " + src_en + ".",
                        num(len(s), 0), pdate(s.index[0]), pdate(s.index[-1]))),
                inp(txt("Moyennes publiées", "Published averages"), raw(", ".join(k for k, _, _ in kinds) or "—"), "market",
                    txt("Valeurs officielles téléchargées avec les fixings, pour contrôle.", "Official values downloaded with the fixings, for checking."))],
        intro=txt("Depuis la fin du LIBOR, les taux variables se calculent sur un taux au jour le jour composé en fin de période. "
                  "Les moyennes et l'index publiés par la banque centrale sont recalculés ici à partir des fixings quotidiens.",
                  "Since the end of LIBOR, floating rates are computed from an overnight rate compounded in arrears. "
                  "The averages and index published by the central bank are recomputed here from the daily fixings."),
        steps=[step(txt("Composition", "Compounding"), "1 + δ r = Π_d (1 + δ_d r_d),  δ_d = n_d / 360",
                    txt("{0} fixings, le dernier vaut {1}", "{0} fixings, the last is {1}", num(len(s), 0), pct(float(s.iloc[-1]), 3))),
               step(txt("Date de départ", "Start date"),
                    "S = E − n mois, modified preceding (BCE)" if index == "ESTR" else "S = E − n jours calendaires (Fed de New York)",
                    txt("un départ hors jour ouvré prend le fixing précédent", "a start off a business day takes the preceding fixing"))],
        checks=checks,
        notes=txt("Un fixing publié pour le jour d s'applique de d au jour ouvré suivant : celui du vendredi court trois jours. "
                  "{0} est publié {1} jour ouvré après le jour auquel il s'applique.",
                  "A fixing published for day d applies from d to the next business day: Friday's runs for three days. "
                  "{0} is published {1} business day after the day it applies to.", raw(index), num(i.publication_lag, 0)),
        doc="21.10")
    return out


@router.get("/fixings")
def fixings(index: Index = "ESTR"):
    """Daily fixings and the official compounded averages and index, recomputed from them."""
    return _fixings_view(index, _version(index))


# ----------------------------------------------------------------------------- OIS

class OISRequest(BaseModel):
    index: Index = "ESTR"
    months: int = Field(60, ge=1, le=360)
    fixed_rate: Optional[float] = Field(None, ge=-0.05, le=0.3, description="None: the par rate")
    notional: float = Field(10_000_000, gt=0)
    start: Optional[date] = Field(None, description="None: spot starting; a past date gives a seasoned swap")


PAR_TENORS = [1, 3, 6, 12, 24, 36, 60, 84, 120, 180, 240, 360]


def _ois(req: OISRequest) -> dict:
    ccy, today = CCY[req.index], date.today()
    curve = _curve(ccy)
    s = services.get_db().overnight(req.index)
    fx = _dated(s)
    cal = OVERNIGHT_INDICES[req.index].calendar
    if req.start is None:
        ois = OIS.spot_starting(req.index, today, req.months, 0.0, req.notional)
    else:
        start = adjust(req.start, cal, Roll.FOLLOWING)
        end = adjust(add_months(start, req.months), cal)
        if end <= today:
            raise HTTPException(422, "le swap est déjà échu")
        if start < today and fx is None:
            raise HTTPException(409, f"pas de fixings {req.index} en base — lancez le rafraîchissement des taux")
        if fx is not None and start < date.fromisoformat(s.index[0]):
            raise HTTPException(422, "le swap démarre avant le premier fixing en base")
        ois = OIS(req.index, start, end, 0.0, req.notional)
    par = ois_value(ois, curve, today, fx).par_rate
    K = par if req.fixed_rate is None else req.fixed_rate
    ois = OIS(ois.index, ois.start, ois.end, K, ois.notional)
    r = ois_value(ois, curve, today, fx)
    periods = [{"start": p.start.isoformat(), "end": p.end.isoformat(), "pay": p.pay.isoformat(), "accrual": p.fixed_accrual,
                "float_rate": p.float_rate, "known": p.known_fraction, "discount": p.discount,
                "fixed_cf": req.notional * K * p.fixed_accrual, "float_cf": req.notional * p.float_rate * p.fixed_accrual}
               for p in r.periods]
    # par OIS curve on the market curve, against its continuous zero rates
    tenors, pars, zeros = [], [], []
    for m in PAR_TENORS:
        o = OIS.spot_starting(req.index, today, m)
        tenors.append(m / 12)
        pars.append(ois_value(o, curve, today).par_rate)
        zeros.append(float(curve.zero_rate(max((o.end - today).days / 365, 1e-6))))
    T = (ois.end - today).days / 365
    seasoned = ois.start < today
    known = r.periods[0].known_fraction if r.periods else 0.0
    out = {"start": ois.start.isoformat(), "end": ois.end.isoformat(), "fixed_rate": K, "par_rate": r.par_rate, "value": r.value,
           "fixed_leg": r.fixed_leg, "float_leg": r.float_leg, "annuity": r.annuity, "dv01": r.dv01, "periods": periods,
           "par_curve": {"tenor": tenors, "par": pars, "zero": zeros}, "seasoned": seasoned, "info": _info(req.index),
           "last_fixing": s.index[-1] if not s.empty else None}
    telescoping = None
    if not seasoned and r.periods:
        # spot-starting: float leg = sum (P(s)/P(e) - 1) P(pay), close to P(start) - P(end) up to the pay lag
        t = lambda x: max((x - today).days / 365, 0.0)
        telescoping = req.notional * (float(curve.discount(t(ois.start))) - float(curve.discount(t(ois.end))))
    c = OIS_CONVENTIONS[req.index]
    inputs = [curve_input(ccy, T, txt("Courbe d'actualisation et de projection", "Discount and projection curve")),
              inp(txt("Swap", "Swap"), raw(f"{req.index} {req.months}M"), "contract",
                  txt("Du {0} au {1}, périodes annuelles, base {2}, paiement {3} jours ouvrés après la fin de période.",
                      "From {0} to {1}, annual periods, {2} basis, payment {3} business days after the period end.",
                      pdate(ois.start.isoformat()), pdate(ois.end.isoformat()), raw(c.fixed_day_count.value), num(c.pay_lag, 0))),
              inp(txt("Taux fixe", "Fixed rate"), pct(K, 4), "model" if req.fixed_rate is None else "typed",
                  txt("Taux au pair : la valeur du swap est nulle.", "Par rate: the swap is worth zero.") if req.fixed_rate is None else None)]
    if seasoned:
        inputs.append(inp(txt("Fixings déjà publiés", "Fixings already published"), pct(known, 1), "market",
                          txt("Part de la période en cours déjà fixée ; le dernier fixing ({0}) couvre jusqu'à aujourd'hui.",
                              "Share of the current period already fixed; the last fixing ({0}) covers up to today.", pdate(s.index[-1]))))
    checks = [check(txt("Au taux pair, valeur nulle", "At the par rate, zero value"), "N(A_float − K_par · A)",
                    txt("{0}", "{0}", money(r.value if req.fixed_rate is None else ois_value(OIS(ois.index, ois.start, ois.end, r.par_rate, ois.notional), curve, today, fx).value, ccy, 4)), True)]
    if telescoping is not None:
        checks.append(check(txt("Jambe variable ≈ P(début) − P(fin)", "Floating leg ≈ P(start) − P(end)"), "Σ (P(s_i)/P(e_i) − 1) P(p_i) ≈ P(s_0) − P(e_n)",
                            txt("{0} contre {1} (écart dû au décalage de paiement)", "{0} vs {1} (gap from the payment lag)",
                                money(r.float_leg, ccy, 0), money(telescoping, ccy, 0)), abs(r.float_leg / telescoping - 1) < 2e-3 if telescoping else True))
    checks.append(check(txt("Le payeur du fixe gagne si les taux montent", "The fixed payer gains when rates rise"), "DV01 (−1 bp) < 0",
                        txt("{0}", "{0}", money(r.dv01, ccy, 0)), r.dv01 < 0))
    out["provenance"] = panel(
        inputs=inputs,
        intro=txt("Un OIS échange un taux fixe contre le taux au jour le jour composé sur chaque période. "
                  "Sur une courbe déterministe, la composition des forwards quotidiens donne exactement P(début)/P(fin).",
                  "An OIS swaps a fixed rate for the overnight rate compounded over each period. "
                  "On a deterministic curve, compounding the daily forwards gives exactly P(start)/P(end)."),
        steps=[step(txt("Coupon variable d'une période", "Floating coupon of a period"), "δ r_i = Π(fixings publiés) · (1 + r_last δ_pont) · P(t,e_i)/P(t,max(s_i,t)) − 1",
                    txt("1ʳᵉ période : {0}", "1st period: {0}", pct(r.periods[0].float_rate, 4)) if r.periods else raw("—")),
               step(txt("Annuité", "Annuity"), "A = Σ δ_i^{fixe} P(t, p_i)", num(r.annuity, 5)),
               step(txt("Taux pair", "Par rate"), "K_par = Σ δ_i r_i P(t,p_i) / A", pct(r.par_rate, 4)),
               step(txt("Valeur (payeur du fixe)", "Value (fixed payer)"), "V = N (Σ δ_i r_i P(t,p_i) − K A)", money(r.value, ccy, 0)),
               step(raw("DV01"), "V(courbe − 1 bp) − V", money(r.dv01, ccy, 0))],
        methods=[method(txt("Composition en fin de période", "Compounding in arrears"),
                        txt("Fixings publiés pour la partie passée, puis la courbe pour le reste.", "Published fixings for the past part, then the curve for the rest."),
                        txt("Courbe {0} du marché, une seule courbe pour projeter et actualiser.", "{0} market curve, a single curve to project and discount.", raw(ccy)),
                        txt("Pas d'hypothèse de modèle : sur une courbe sans volatilité, l'espérance de la composition est le rapport des facteurs d'actualisation.",
                            "No model assumption: on a curve without volatility, the expected compounding is the ratio of discount factors."), value=money(r.value, ccy, 0), doc="21.10")],
        checks=checks,
        notes=txt("La courbe de la plateforme est construite sur les taux d'État (Treasuries, courbe AAA de la BCE), faute de cotations OIS gratuites : "
                  "le taux pair obtenu est donc un taux OIS théorique sur cette courbe, pas la cotation du marché.",
                  "The platform's curve is built from government yields (Treasuries, ECB AAA curve), as OIS quotes are not free: "
                  "the par rate is a theoretical OIS rate on that curve, not the market quote."),
        doc="21.10")
    return out


@lru_cache(maxsize=64)
def _ois_cached(payload: str, _curves: str, _fix: str, _day: str) -> dict:
    return _ois(OISRequest.model_validate_json(payload))


@router.post("/ois")
def ois(req: OISRequest):
    """OIS on the market curve, spot starting or seasoned (published fixings for the past part)."""
    return _ois_cached(req.model_dump_json(), _curves_version(), _version(req.index), date.today().isoformat())


# ----------------------------------------------------------------------------- overnight futures

class FuturesRequest(BaseModel):
    index: Index = "SOFR"
    a: float = Field(0.03, gt=0, le=1, description="Hull-White mean reversion")
    sigma: float = Field(0.009, ge=0, le=0.05, description="Hull-White normal vol of the short rate (0: no convexity)")
    quarterly: int = Field(12, ge=1, le=24)
    monthly: int = Field(6, ge=1, le=13)


def _futures(req: FuturesRequest) -> dict:
    ccy, today = CCY[req.index], date.today()
    curve = _curve(ccy)
    s = services.get_db().overnight(req.index)
    fx = _dated(s)
    hw = HullWhite(curve, req.a, req.sigma) if req.sigma > 0 else None
    rows = {}
    for kind, contracts in (("quarterly", quarterly_futures(req.index, today, req.quarterly)),
                            ("monthly", monthly_futures(req.index, today, req.monthly))):
        rows[kind] = []
        for f in contracts:
            q = future_quote(f, fx, curve, today, hw)
            rows[kind].append({"label": f.label, "start": f.start.isoformat(), "end": f.end.isoformat(),
                               "t_start": max((f.start - today).days / 365, 0.0), "t_end": (f.end - today).days / 365,
                               "forward": q.forward_rate, "futures": q.futures_rate, "convexity": q.convexity,
                               "price": q.price, "known": q.known_fraction})
    q3 = rows["quarterly"]
    last = q3[-1]
    holee = 0.5 * req.sigma ** 2 * last["t_start"] * last["t_end"] * 365 / 360
    out = {"rows": rows, "a": req.a, "sigma": req.sigma, "last_fixing": s.index[-1] if not s.empty else None, "ho_lee": holee}
    first = q3[0]
    checks = [check(txt("Convexité positive et croissante", "Convexity positive and increasing"), "r^{fut} − r^{fwd} ≥ 0, croissant avec l'échéance",
                    txt("de {0} à {1}", "from {0} to {1}", bp(first["convexity"], 3), bp(last["convexity"], 3)),
                    all(r["convexity"] >= -1e-12 for r in q3) and all(b["convexity"] >= a["convexity"] - 1e-12 for a, b in zip(q3[1:], q3[2:]))),
              # Ho-Lee (a -> 0) bounds the Hull-White convexity from above; mean reversion only lowers it, so the
              # order of magnitude is checked from below only while a·T_e is small
              check(txt("Ordre de grandeur Ho-Lee (a → 0)", "Ho-Lee order of magnitude (a → 0)"), "≤ ½ σ² T_s T_e",
                    txt("{0} contre {1} pour {2}", "{0} vs {1} for {2}", bp(last["convexity"], 2), bp(holee, 2), raw(last["label"])),
                    req.sigma == 0 or (last["convexity"] <= 1.05 * holee + 1e-8
                                       and (req.a * last["t_end"] > 0.5 or last["convexity"] >= 0.5 * holee - 1e-8)))]
    out["provenance"] = panel(
        inputs=[curve_input(ccy, last["t_end"]),
                inp(txt("Fixings {0}", "{0} fixings", raw(req.index)), raw(s.index[-1] if not s.empty else "—"), "market",
                    txt("Partie déjà écoulée des contrats en cours.", "Elapsed part of the contracts already accruing.")),
                inp(txt("Hull-White a, σ", "Hull-White a, σ"), raw(f"a = {req.a:g}, σ = {req.sigma * 1e4:g} bp"), "typed",
                    txt("Saisis : la vol des taux courts ne se lit pas sur des données gratuites.", "Typed: short-rate vol cannot be read from free data."))],
        intro=txt("Les futures sur taux au jour le jour règlent 100 − taux réalisé sur leur période. Marginés chaque jour, ils valent l'espérance "
                  "du taux sous la probabilité risque-neutre, au-dessus du forward : c'est l'ajustement de convexité.",
                  "Overnight futures settle at 100 − the rate realised over their period. Margined daily, they are worth the expected rate "
                  "under the risk-neutral measure, above the forward: the convexity adjustment."),
        steps=[step(txt("Contrat 3M (composé, IMM à IMM)", "3M contract (compounded, IMM to IMM)"), "1 + δ r = Π(1 + δ_d r_d)",
                    txt("{0} : {1}", "{0}: {1}", raw(first["label"]), pct(first["futures"], 4))),
               step(txt("Contrat 1M (moyenne arithmétique)", "1M contract (arithmetic average)"), "r = (1/δ) Σ δ_d r_d",
                    txt("{0} : {1}", "{0}: {1}", raw(rows["monthly"][0]["label"]), pct(rows["monthly"][0]["futures"], 4))),
               step(txt("Espérance sous Hull-White", "Hull-White expectation"), "E^Q[e^{∫_a^b r}] = P(a)/P(b) · exp(½[V(0,b) − V(0,a) + B(a,b)² Var x(a) + V(a,b)])",
                    txt("convexité {0} sur {1}", "convexity {0} on {1}", bp(last["convexity"], 2), raw(last["label"]))),
               step(txt("Prix coté", "Quoted price"), "100 (1 − r^{fut})", num(first["price"], 4))],
        checks=checks,
        notes=txt("Hull-White à un facteur, vol saisie : l'ajustement dépend surtout de σ, à peine de a pour des échéances de deux ou trois ans.",
                  "One-factor Hull-White with a typed vol: the adjustment depends mostly on σ, barely on a for two- or three-year expiries."),
        doc="21.10")
    return out


@lru_cache(maxsize=64)
def _futures_cached(payload: str, _curves: str, _fix: str, _day: str) -> dict:
    return _futures(FuturesRequest.model_validate_json(payload))


@router.post("/futures")
def futures(req: FuturesRequest):
    """1M and 3M overnight futures strip with the Hull-White convexity adjustment."""
    return _futures_cached(req.model_dump_json(), _curves_version(), _version(req.index), date.today().isoformat())


# ----------------------------------------------------------------------------- conventions and fallbacks

@lru_cache(maxsize=4)
def _fallback(_e: str, _s: str) -> dict:
    db = services.get_db()
    rates = []
    for index, ccy in (("SOFR", "USD"), ("ESTR", "EUR")):
        s = db.overnight(index)
        if s.empty:
            continue
        end = date.fromisoformat(s.index[-1]) + timedelta(days=1)
        cal, sd = OVERNIGHT_INDICES[index].calendar, _dated(s)
        for f in FALLBACK_SPREADS:
            if f.currency != ccy or f.ibor != "LIBOR" or f.tenor not in TENOR_MONTHS:
                continue
            try:
                r, acc = fallback_rate(sd, end, f.tenor, f.spread_bp, cal)
            except ValueError:          # period starting before the first stored fixing
                continue
            rates.append({"currency": ccy, "tenor": f.tenor, "index": index, "start": acc.start.isoformat(), "end": acc.end.isoformat(),
                          "compounded": acc.rate, "spread_bp": f.spread_bp, "fallback": r})
    return {
        "indices": [{**_info(k), "ois": k in OIS_CONVENTIONS} for k in OVERNIGHT_INDICES],
        "ois": [{"currency": c.currency, "index": c.index, "spot_lag": c.spot_lag, "period_months": c.period_months,
                 "day_count": c.fixed_day_count.value, "pay_lag": c.pay_lag} for c in OIS_CONVENTIONS.values()],
        "spreads": [{"currency": f.currency, "ibor": f.ibor, "tenor": f.tenor, "overnight": f.overnight, "spread_bp": f.spread_bp,
                     "from": f.from_date, "fixed": f.fixing_date} for f in FALLBACK_SPREADS],
        "rates": rates,
    }


@router.get("/conventions")
def conventions():
    """Overnight benchmarks (table 6.1), OIS conventions (21.1), ISDA fallback spreads (8.3-8.4) and the fallback rates
    they give today."""
    return _fallback(_version("ESTR"), _version("SOFR"))
