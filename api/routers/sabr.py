"""SABR: calibration on a real equity smile, and a laboratory on the model's parameters (rates)."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Literal, Optional

import numpy as np
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from api.provenance import check, date, inp, method, num, panel, pct, raw, step, txt
from api.routers.models import _chain_version, _market, _surface
from qplat.models import zabr
from qplat.models.sabr import (
    SabrParams, alpha_from_atm, black_undiscounted, calibrate, density, implied_black_vol, lognormal_vol, normal_vol, simulate,
)

router = APIRouter(prefix="/api/sabr", tags=["sabr"])


def _or_none(f):
    try:
        v = f()
        return None if v is None or not np.isfinite(v) else float(v)
    except (ValueError, ZeroDivisionError):
        return None


# ----------------------------------------------------------------------------- calibration on a listed smile

@lru_cache(maxsize=32)
def _equity(ticker: str, asof: str, expiry: Optional[str], beta: float) -> dict:
    smile, spot, q, curve = _market(ticker, asof)
    surface = _surface(ticker, asof)
    expiries = sorted({(e, float(g["T"].iloc[0])) for e, g in smile.groupby("expiry") if g["T"].iloc[0] >= 14 / 365}, key=lambda x: x[1])
    if not expiries:
        raise HTTPException(422, "pas assez d'échéances cotées")
    if expiry is None:                       # default: the expiry closest to 3 months
        expiry = min(expiries, key=lambda x: abs(x[1] - 0.25))[0]
    T = next((t for e, t in expiries if e == expiry), None)
    if T is None:
        raise HTTPException(422, "échéance inconnue")
    F = float(surface.forward(T))
    g = smile[smile["expiry"] == expiry]
    k = np.log(g["strike"].to_numpy(float) / F)
    keep = np.abs(k) <= max(0.1, 0.5 * math.sqrt(T))
    strikes, vols = g["strike"].to_numpy(float)[keep], g["iv"].to_numpy(float)[keep]
    try:
        fit = calibrate(F, T, strikes, vols, beta=beta)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    p = fit.params
    grid = np.linspace(strikes.min(), strikes.max(), 80)
    svi = np.asarray(surface.implied_vol_strike(grid, T), float)
    dens = density(F, T, p, grid)
    atm = float(lognormal_vol(F, F, T, p))
    prov = panel(
        inputs=[inp(txt("Chaîne d'options", "Option chain"), date(asof), "market", txt("Photo Yahoo Finance de {0}, échéance du {1}.", "Yahoo Finance snapshot of {0}, expiry {1}.", raw(ticker), date(expiry))),
                inp(txt("Points calibrés", "Points fitted"), num(fit.n_points, 0), "market",
                    txt("Vols implicites des options hors de la monnaie, |ln K/F| ≤ max(0,1 ; 0,5√T).", "Implied vols of out-of-the-money options, |ln K/F| ≤ max(0.1, 0.5√T).")),
                inp(raw("Forward"), num(F, 2), "model", txt("S·e^{−qT}/P(0,T), lu sur la surface SVI.", "S·e^{−qT}/P(0,T), read on the SVI surface.")),
                inp(raw("β"), num(beta, 2), "assumption", txt("Fixé, comme le veut la pratique : β et ρ créent tous deux du skew, les calibrer ensemble est mal posé.",
                                                             "Fixed, as is market practice: β and ρ both create skew, calibrating them together is ill-posed."))],
        intro=txt("On cherche α, ρ et ν (β fixé) qui minimisent l'écart entre la vol de Hagan et les vols implicites observées.",
                  "α, ρ and ν (β fixed) are searched for that minimise the gap between Hagan's vol and the observed implied vols."),
        steps=[step(txt("Niveau", "Level"), "α", num(p.alpha, 4)), step(txt("Corrélation (skew)", "Correlation (skew)"), "ρ", num(p.rho, 3)),
               step(txt("Vol de la vol (smile)", "Vol of vol (smile)"), "ν", num(p.nu, 3)),
               step(txt("Vol ATM du modèle", "Model ATM vol"), "σ_B(F, F)", pct(atm, 2)),
               step(txt("Erreur moyenne", "Mean error"), "RMSE(σ_{SABR} − σ)", pct(fit.rmse_vol, 2))],
        methods=[method(txt("Formule de Hagan + moindres carrés", "Hagan formula + least squares"),
                        txt("Vol de Black approchée par le développement asymptotique de Hagan et al. (2002), ajustée par moindres carrés sur (ρ, ν, α).",
                            "Black vol approximated by Hagan et al.'s (2002) asymptotic expansion, fitted by least squares on (ρ, ν, α)."),
                        txt("Trois points de départ, tolérance 10^{−12}.", "Three starting points, tolerance 10^{−12}."),
                        txt("Une seule échéance à la fois ; l'approximation se dégrade loin de la monnaie et aux longues maturités.",
                            "One expiry at a time; the approximation degrades far from the money and at long maturities."), doc="21.6")],
        checks=[check(txt("Densité positive", "Positive density"), "∂²C/∂K² ≥ 0", txt("minimum {0}", "minimum {0}", num(float(dens.min()), 6)), bool(dens.min() > -1e-6),
                      txt("Une densité négative signalerait un arbitrage papillon dans le smile ajusté.", "A negative density would flag a butterfly arbitrage in the fitted smile."))],
        doc="21.6")
    return {"ticker": ticker, "asof": asof, "expiry": expiry, "T": T, "forward": F, "spot": spot, "beta": beta,
            "expiries": [{"expiry": e, "days": round(t * 365)} for e, t in expiries],
            "params": {"alpha": p.alpha, "beta": p.beta, "rho": p.rho, "nu": p.nu},
            "fit": {"rmse_vol": fit.rmse_vol, "max_error_vol": fit.max_error_vol, "n_points": fit.n_points},
            "market": {"strike": strikes.tolist(), "vol": vols.tolist(), "model": lognormal_vol(F, strikes, T, p).tolist()},
            "curve": {"strike": grid.tolist(), "sabr": lognormal_vol(F, grid, T, p).tolist(), "svi": svi.tolist(), "density": dens.tolist()},
            "provenance": prov}


@router.get("/equity/{ticker}")
def equity(ticker: str, expiry: Optional[str] = None, beta: float = 1.0):
    """SABR calibrated on one expiry of the stored option chain, against the SVI fit of the same smile."""
    if not 0 <= beta <= 1:
        raise HTTPException(422, "β doit être entre 0 et 1")
    return _equity(ticker, _chain_version(ticker), expiry, round(beta, 4))


# ----------------------------------------------------------------------------- laboratory

class LabRequest(BaseModel):
    forward: float = Field(0.03, ge=-0.05, le=0.3)
    expiry: float = Field(2.0, gt=0.05, le=30)
    atm_vol_normal: float = Field(0.009, gt=0, le=0.1, description="ATM normal vol (bp / 1e4): sets alpha")
    beta: float = Field(0.5, ge=0, le=1)
    rho: float = Field(-0.3, gt=-0.999, lt=0.999)
    nu: float = Field(0.4, ge=0, le=3)
    shift: float = Field(0.0, ge=0, le=0.1)
    mc_paths: int = Field(40_000, ge=5_000, le=200_000)


def alpha_error(exc: ValueError) -> str:
    """French message of a failed alpha_from_atm (the API translates it back for the English interface)."""
    msg = str(exc)
    if msg.startswith("no alpha reproduces"):
        return "aucun α ne reproduit la vol ATM dans le développement de Hagan : réduire ρ, ν ou l'échéance"
    if msg.startswith("no positive alpha"):
        return "aucun α positif ne reproduit cette vol ATM"
    return msg


def _lab(req: LabRequest) -> dict:
    F, T, s = req.forward, req.expiry, req.shift
    if F + s <= 0:
        raise HTTPException(422, "le forward doit dépasser −shift (taux négatifs : augmenter le shift)")
    f = F + s
    # ATM normal vol -> ATM Black vol (shifted) -> alpha
    try:
        atm_black = implied_black_vol(F, F, T, req.atm_vol_normal * math.sqrt(T) / math.sqrt(2 * math.pi), 1, s)
    except ValueError as exc:
        raise HTTPException(422, "vol normale trop forte pour ce forward : augmenter le shift") from exc
    try:
        a = alpha_from_atm(atm_black, F, T, req.beta, req.rho, req.nu, s)
        p = SabrParams(a, req.beta, req.rho, req.nu, s)
    except ValueError as exc:
        raise HTTPException(422, alpha_error(exc)) from exc
    lo = max(-s + 0.15 * f, F - 4 * req.atm_vol_normal * math.sqrt(T))
    hi = F + 4 * req.atm_vol_normal * math.sqrt(T)
    k = np.linspace(lo, hi, 81)
    black = lognormal_vol(F, k, T, p)
    normal = [_or_none(lambda kk=kk, b=b: normal_vol(F, kk, T, b, s)) for kk, b in zip(k, black)]

    def variant(**kw):
        """Smile of a comparison curve; all None when no alpha fits the ATM vol for it (the page drops that curve,
        the user's own parameters are unaffected)."""
        q = dict(beta=req.beta, rho=req.rho, nu=req.nu)
        q.update(kw)
        try:
            aa = alpha_from_atm(atm_black, F, T, q["beta"], q["rho"], q["nu"], s)
        except ValueError:
            return [None] * len(k)
        v = lognormal_vol(F, k, T, SabrParams(aa, q["beta"], q["rho"], q["nu"], s))
        return [_or_none(lambda kk=kk, b=b: normal_vol(F, kk, T, b, s)) for kk, b in zip(k, v)]

    effects = {
        "rho": [{"value": r, "normal": variant(rho=r)} for r in (-0.6, 0.0, 0.6)],
        "nu": [{"value": n, "normal": variant(nu=n)} for n in (0.1, 0.5, 1.0)],
        "beta": [{"value": b, "normal": variant(beta=b)} for b in (0.0, 0.5, 1.0)],
    }
    # backbone: alpha fixed, the forward moves; where does the ATM normal vol go?
    moves = np.linspace(-0.01, 0.01, 21)
    backbone = []
    for b in (0.0, 0.5, 1.0):
        try:
            ab = alpha_from_atm(atm_black, F, T, b, req.rho, req.nu, s)
        except ValueError:
            backbone.append({"beta": b, "atm_normal": [None] * len(moves)})
            continue
        pts = []
        for m in moves:
            fm = F + m
            if fm + s <= 0:
                pts.append(None)
                continue
            vb = float(lognormal_vol(fm, fm, T, SabrParams(ab, b, req.rho, req.nu, s)))
            pts.append(_or_none(lambda fm=fm, vb=vb: normal_vol(fm, fm, T, vb, s)))
        backbone.append({"beta": b, "atm_normal": pts})
    kd = np.linspace(max(-s + 1e-4, F - 6 * req.atm_vol_normal * math.sqrt(T)), F + 6 * req.atm_vol_normal * math.sqrt(T), 200)
    dens = density(F, T, p, kd)
    # Monte Carlo of the true SABR dynamics against Hagan's expansion
    fT = simulate(F, T, p, n_paths=req.mc_paths, steps=max(50, min(400, int(T * 50))), seed=5)
    mc = []
    for kk in np.linspace(F - 2 * req.atm_vol_normal * math.sqrt(T), F + 2 * req.atm_vol_normal * math.sqrt(T), 7):
        if kk + s <= 0:
            continue
        phi = 1 if kk >= F else -1
        price = float(np.mean(np.maximum(phi * (fT - kk), 0.0)))
        vb = _or_none(lambda kk=kk, price=price, phi=phi: implied_black_vol(F, kk, T, price, phi, s))
        mc.append({"strike": float(kk), "mc_normal": _or_none(lambda kk=kk, vb=vb: normal_vol(F, kk, T, vb, s)) if vb else None,
                   "hagan_normal": _or_none(lambda kk=kk: normal_vol(F, kk, T, float(lognormal_vol(F, kk, T, p)), s))})
    gaps = [abs(r["mc_normal"] - r["hagan_normal"]) for r in mc if r["mc_normal"] and r["hagan_normal"]]
    absorbed = float(np.mean(fT + s <= 1e-12))
    prov = panel(
        inputs=[inp(raw("Forward"), pct(F, 3), "typed", txt("Taux forward du sous-jacent (swap ou caplet).", "Forward rate of the underlying (swap or caplet).")),
                inp(txt("Vol ATM normale", "ATM normal vol"), num(req.atm_vol_normal * 1e4, 1), "typed", txt("En bp par an ; fixe α. Saisie : pas de source gratuite de vols de taux.", "In bp a year; sets α. Typed: no free source of rate vols.")),
                inp(raw("β, ρ, ν"), raw(f"{req.beta:g} / {req.rho:g} / {req.nu:g}"), "typed"), inp(raw("Shift"), pct(s, 2), "assumption" if s else "typed",
                                                                                                    txt("Décalage des taux pour autoriser des forwards négatifs.", "Rate shift that allows negative forwards."))],
        intro=txt("α est déduit de la vol ATM ; ρ et ν déforment le smile autour. Les courbes sont tracées en vol normale (bp), l'unité des marchés de taux.",
                  "α is backed out from the ATM vol; ρ and ν bend the smile around it. Curves are drawn in normal vol (bp), the unit of rate markets."),
        steps=[step(txt("Vol ATM de Black (shiftée)", "ATM Black vol (shifted)"), "V_{Bachelier}(σ_N) = V_{Black}(σ_B)", pct(atm_black, 2)),
               step(raw("α"), "σ_B(F, F; α) = σ_{ATM}", num(a, 5)),
               step(txt("Vol à un écart-type sous le forward", "Vol one standard deviation below the forward"), "σ_B(F, K_{−1σ})", pct(float(lognormal_vol(F, max(F - req.atm_vol_normal * math.sqrt(T), lo), T, p)), 2))],
        methods=[method(txt("Développement de Hagan", "Hagan's expansion"), txt("Formule fermée approchée de la vol de Black.", "Approximate closed form of the Black vol."), raw("—"),
                        txt("Instantané, mais inexacte loin de la monnaie et aux longues échéances.", "Instant, but inaccurate far from the money and at long expiries."), doc="21.6"),
                 method(raw("Monte Carlo"), txt("Simulation de la vraie dynamique SABR : α log-normal exact, F par Euler, absorbé en 0 si β < 1.",
                                                "Simulation of the true SABR dynamics: exact lognormal α, F by Euler, absorbed at 0 if β < 1."),
                        txt("{0} trajectoires antithétiques.", "{0} antithetic paths.", num(req.mc_paths, 0)),
                        txt("Référence pour juger l'approximation ; bruitée dans les ailes.", "Reference to judge the approximation; noisy in the wings."), doc="21.6")],
        checks=[check(txt("Hagan contre Monte Carlo", "Hagan against Monte Carlo"), "max |σ_N^{Hagan} − σ_N^{MC}|", txt("{0} bp", "{0} bp", num(max(gaps) * 1e4 if gaps else float("nan"), 2)),
                      bool(gaps) and max(gaps) < 0.0005, txt("Au-delà de 5 bp, l'approximation n'est plus fiable pour ces paramètres.", "Beyond 5 bp the approximation is no longer reliable for these parameters.")),
                check(txt("Densité positive", "Positive density"), "∂²C/∂K² ≥ 0", txt("minimum {0}", "minimum {0}", num(float(dens.min()), 3)), bool(dens.min() > -1e-6),
                      txt("Négative : la formule de Hagan crée un arbitrage papillon dans l'aile basse (écueil connu, corrigé par des variantes sans arbitrage).",
                          "Negative: Hagan's formula creates a butterfly arbitrage in the low wing (a known pitfall, fixed by arbitrage-free variants)."))],
        doc="21.6")
    return {"alpha": a, "atm_black": atm_black, "strikes": k.tolist(), "black": black.tolist(), "normal": normal, "effects": effects,
            "backbone": {"moves": moves.tolist(), "series": backbone},
            "density": {"strike": kd.tolist(), "pdf": dens.tolist(), "min": float(dens.min())},
            "mc": mc, "absorbed": absorbed, "provenance": prov}


@lru_cache(maxsize=64)
def _lab_cached(payload: str) -> dict:
    return _lab(LabRequest.model_validate_json(payload))


@router.post("/lab")
def lab(req: LabRequest):
    """Smile in Black and normal vol, effect of each parameter, backbone, density and Monte Carlo check."""
    return _lab_cached(req.model_dump_json())


# ----------------------------------------------------------------------------- ZABR

class ZabrRequest(BaseModel):
    forward: float = Field(0.03, ge=-0.05, le=0.3)
    expiry: float = Field(10.0, gt=0.05, le=30)
    atm_vol_normal: float = Field(0.009, gt=0, le=0.1)
    beta: float = Field(0.5, ge=0, le=1)
    rho: float = Field(-0.3, gt=-0.99, lt=0.99)
    nu: float = Field(0.4, ge=0, le=2)
    gamma: float = Field(1.0, ge=0, le=1.5)
    shift: float = Field(0.0, ge=0, le=0.1)


def _zabr(req: ZabrRequest) -> dict:
    F, T, s, atm = req.forward, req.expiry, req.shift, req.atm_vol_normal
    if req.beta > 0 and F + s <= 0:
        raise HTTPException(422, "le forward doit dépasser −shift (taux négatifs : augmenter le shift)")
    sd = atm * math.sqrt(T)
    lo = F - 3 * sd if req.beta == 0 else max(-s + 0.1 * (F + s), F - 3 * sd)
    k = np.linspace(lo, F + 4 * sd, 71)
    try:
        a_exp = zabr.alpha_for_atm(F, T, atm, req.beta, req.rho, req.nu, req.gamma, s, method="expansion")
        p_exp = zabr.ZabrParams(a_exp, req.beta, req.rho, req.nu, req.gamma, s)
        exp_vol, _ = zabr.expansion(F, k, p_exp)
        a_pde = zabr.alpha_for_atm(F, T, atm, req.beta, req.rho, req.nu, req.gamma, s)
        p_pde = zabr.ZabrParams(a_pde, req.beta, req.rho, req.nu, req.gamma, s)
        q = zabr.pde(F, T, p_pde)
        gammas = [{"value": g, "normal": zabr.expansion(F, k, zabr.ZabrParams(a_exp, req.beta, req.rho, req.nu, g, s))[0].tolist()}
                  for g in (0.0, 0.5, 1.0, 1.3)]
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    inside = (q.strikes >= k[0]) & (q.strikes <= k[-1])
    pde_vol = np.interp(k, q.strikes[inside & np.isfinite(q.normal_vol)], q.normal_vol[inside & np.isfinite(q.normal_vol)])
    loc = np.interp(k, q.strikes, q.local_vol)

    hagan, h_dens, h_min = None, None, None
    kd = q.strikes[(q.strikes > q.strikes[0]) & (q.strikes <= F + 5 * sd)]
    if F + s > 0:
        try:
            atm_black = implied_black_vol(F, F, T, atm * math.sqrt(T / (2 * math.pi)), 1, s)
            ph = SabrParams(alpha_from_atm(atm_black, F, T, req.beta, req.rho, req.nu, s), req.beta, req.rho, req.nu, s)
            hagan = [_or_none(lambda kk=kk: normal_vol(F, kk, T, float(lognormal_vol(F, kk, T, ph)), s)) for kk in k]
            h_dens = density(F, T, ph, kd)
            h_min = float(h_dens.min())
        except ValueError:
            hagan = None
    h = q.strikes[1] - q.strikes[0]
    lower = zabr.absorbed(q)                       # beta > 0: absorption at -shift; beta = 0: left tail cut at the grid edge
    absorbed = lower if req.beta > 0 else 0.0
    upper = float(-(q.calls[-1] - q.calls[-2]) / h)
    mass = lower + float(np.sum(q.density[1:-1]) * h) + upper
    mean = lower * q.strikes[0] + float(np.sum(q.density[1:-1] * q.strikes[1:-1]) * h) + upper * q.strikes[-1]
    step_d = max(1, len(kd) // 200)
    pd_min = float(q.density[1:-1].min())
    # the implicit scheme is arbitrage-free by construction (M-matrix): a negative minimum below 1e-9 of the peak is
    # rounding, not arbitrage (-8.5e-10 against a peak of 141 at 0.1 year)
    pd_floor = -1e-9 * float(q.density.max())
    g1 = zabr.ZabrParams(a_exp, req.beta, req.rho, req.nu, 1.0, s)
    closed_gap = float(np.max(np.abs(zabr.expansion(F, k, g1)[0] - zabr.sabr_order0(F, k, g1))))
    prov = panel(
        inputs=[inp(raw("Forward"), pct(F, 3), "typed"), inp(txt("Échéance", "Expiry"), num(T, 2), "typed"),
                inp(txt("Vol ATM normale", "ATM normal vol"), num(atm * 1e4, 1), "typed",
                    txt("En bp par an ; fixe α dans chaque méthode. Saisie : pas de source gratuite de vols de taux.", "In bp a year; sets α in each method. Typed: no free source of rate vols.")),
                inp(raw("β, ρ, ν, γ"), raw(f"{req.beta:g} / {req.rho:g} / {req.nu:g} / {req.gamma:g}"), "typed",
                    txt("γ = 1 : SABR. La vol de vol vaut ν·z^γ, normalisée pour valoir ν·α en z = α.", "γ = 1: SABR. The vol of vol is ν·z^γ, scaled to equal ν·α at z = α.")),
                inp(raw("Shift"), pct(s, 2), "typed")],
        intro=txt("Le ZABR généralise le SABR par l'exposant γ de la vol de vol. Le développement à courte échéance se résout par caractéristiques ; "
                  "il fournit une vol locale effective, d'où une EDP dont les prix sont sans arbitrage.",
                  "ZABR generalises SABR through the exponent γ of the vol of vol. The short-expiry expansion is solved by characteristics; "
                  "it yields an effective local vol, hence a PDE whose prices are arbitrage-free."),
        steps=[step(txt("Distance x(K)", "Distance x(K)"), "z²x_y² + ε(z)²x_z² + 2ρzε(z)x_y x_z = 1,  x(0, z) = 0", txt("résolue par caractéristiques", "solved by characteristics")),
               step(txt("Vol normale (ordre 0)", "Normal vol (order 0)"), "σ_N(K) = (F − K) / x(K)", txt("ATM : {0} bp", "ATM: {0} bp", num(float(np.interp(F, k, exp_vol)) * 1e4, 1))),
               step(txt("Vol locale effective", "Effective local vol"), "σ_loc(K) = (K + s)^β · z_s(K)", txt("au forward : {0} bp", "at the forward: {0} bp", num(float(np.interp(F, k, loc)) * 1e4, 1))),
               step(raw("α (EDP)"), "C^{EDP}(F) = σ_{ATM}√(T/2π)", num(a_pde, 5)),
               step(txt("Masse absorbée en −shift", "Mass absorbed at −shift"), "1 + ∂C/∂K (K_min)", pct(absorbed, 1))],
        methods=[method(txt("Développement ZABR", "ZABR expansion"), txt("Équation eikonale d[x] = dt, rayons en quadrature de Gauss-Legendre.", "Eikonal equation d[x] = dt, rays by Gauss-Legendre quadrature."),
                        txt("Ordre 0 en T : pas de terme correctif en T, contrairement à Hagan.", "Order 0 in T: no T correction term, unlike Hagan."),
                        txt("Vaut pour tout γ ; avec γ = 1, c'est la formule SABR à l'ordre 0.", "Holds for any γ; with γ = 1 it is the order-0 SABR formula."), doc="21.8"),
                 method(txt("EDP sans arbitrage", "Arbitrage-free PDE"), txt("∂C/∂T = ½σ_loc²(K)∂²C/∂K², pas implicites.", "∂C/∂T = ½σ_loc²(K)∂²C/∂K², implicit steps."),
                        txt("1 201 strikes, 100 pas de temps, ∂²C/∂K² = 0 aux bords.", "1,201 strikes, 100 time steps, ∂²C/∂K² = 0 at the edges."),
                        txt("Chaque pas est une M-matrice : prix convexes, masse et moyenne conservées.", "Each step is an M-matrix: convex prices, mass and mean conserved."), doc="21.8")],
        checks=[check(txt("γ = 1 : formule fermée SABR retrouvée", "γ = 1: SABR closed form recovered"), "max |σ_N^{rayons} − σ_N^{fermée}|",
                      txt("{0} bp", "{0} bp", num(closed_gap * 1e4, 3)), closed_gap < 5e-6),
                check(txt("Densité EDP positive", "Positive PDE density"), "∂²C/∂K² ≥ 0", txt("minimum {0}", "minimum {0}", num(pd_min, 4)), pd_min >= pd_floor),
                check(txt("Masse totale et martingale", "Total mass and martingale"), "∫p = 1,  ∫K p = F",
                      txt("{0} et {1}", "{0} and {1}", num(mass, 8), pct(mean, 4)), abs(mass - 1) < 1e-8 and abs(mean - F) < 1e-9),
                *([check(txt("Densité de Hagan positive", "Positive Hagan density"), "∂²C^{Hagan}/∂K² ≥ 0", txt("minimum {0}", "minimum {0}", num(h_min, 2)), h_min > -1e-6,
                         txt("Négative : arbitrage papillon de la formule de Hagan, que l'EDP n'a pas.", "Negative: butterfly arbitrage of Hagan's formula, which the PDE does not have."))]
                  if h_min is not None else [])],
        notes=txt("Masse au bord supérieur du domaine : {0} (queue droite coupée à F + 36 écarts types).", "Mass at the upper edge of the grid: {0} (right tail cut at F + 36 standard deviations).", pct(upper, 3)),
        doc="21.8")
    return {
        "alpha_expansion": a_exp, "alpha_pde": a_pde, "strikes": k.tolist(), "expansion": exp_vol.tolist(), "pde": pde_vol.tolist(),
        "hagan": hagan, "local_vol": loc.tolist(), "gammas": gammas, "absorbed": absorbed, "upper_mass": upper,
        "density": {"strike": kd[::step_d].tolist(), "pde": np.interp(kd, q.strikes, q.density)[::step_d].tolist(),
                    "hagan": None if h_dens is None else h_dens[::step_d].tolist(), "min_pde": pd_min, "min_hagan": h_min},
        "provenance": prov,
    }


@lru_cache(maxsize=64)
def _zabr_cached(payload: str) -> dict:
    return _zabr(ZabrRequest.model_validate_json(payload))


@router.post("/zabr")
def zabr_lab(req: ZabrRequest):
    """ZABR: expansion by characteristics for any gamma, Hagan's SABR and the arbitrage-free PDE on the same ATM vol."""
    return _zabr_cached(req.model_dump_json())
