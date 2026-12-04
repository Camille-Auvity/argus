"""Revue 2026-12-04, lot volmodels (Heston, SVI, Dupire, swaps de variance, VIX).

Chaque test affirme le comportement ATTENDU et échoue tant que le défaut existe ; il est marqué xfail(strict)
pour que la suite officielle reste verte. Pour voir les échecs :

    python -m pytest tests/review/test_review_volmodels.py --runxfail -q -p no:cacheprovider

Aucun test ne lit la base : toutes les données sont synthétiques ou recopiées (25 points du smile QQQ).
"""

import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from qplat.curves import FlatCurve
from qplat.models.heston import BOUNDS_HI, BOUNDS_LO, HestonParams, calibrate_heston, heston_call_prices, heston_implied_vols
from qplat.models.svi import LocalVolPathModel, SviSlice, VolSurface, durrleman_g, fit_svi_slice
from qplat.pricers.black_scholes import bs_price, implied_volatility_vec
from qplat.pricers.variance import listed_variance, replicate_variance

# --------------------------------------------------------------------------- 1. SVI : aile non contrainte

# Smile QQQ, échéance 2027-09-17 (288 jours), photo du 2026-12-03T20:45Z de la base publiée
# (web/public/engine/qplat.db) : 25 des 81 points OTM gardés par build_surface, k = ln(K/F), arrondis à 1e-4.
QQQ_T = 0.789
QQQ_K = [-0.3908, -0.3594, -0.3289, -0.2897, -0.2612, -0.2336, -0.1979, -0.1719, -0.1466, -0.1138, -0.0899, -0.0665,
         -0.0362, -0.0141, 0.0076, 0.0358, 0.0564, 0.0766, 0.1029, 0.1222, 0.1411, 0.1658, 0.1839, 0.2017, 0.225]
QQQ_IV = [0.3477, 0.3393, 0.3301, 0.3189, 0.3107, 0.3021, 0.2918, 0.285, 0.279, 0.2704, 0.2651, 0.2581, 0.2523,
          0.2437, 0.2395, 0.2296, 0.2257, 0.2222, 0.2157, 0.2127, 0.2101, 0.2076, 0.206, 0.2043, 0.2034]


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : l'ajustement SVI n'est contraint que sur |k| <= 0,5 ; "
                                       "hors de cette zone l'aile explose et le strike de variance répliqué est faux")
def test_svi_fit_of_a_plain_skew_keeps_sane_wings_and_variance_strike():
    k, iv = np.array(QQQ_K), np.array(QQQ_IV)
    fit = fit_svi_slice(k, iv, QQQ_T)
    assert fit.rmse_vol < 0.002                                  # the fit itself is good where there is data
    rep = replicate_variance(lambda x: fit.implied_vol(x), QQQ_T, 100.0)
    # quotes lie between 20 % and 35 % vol (the CBOE strip on the same expiry gives 27.8 %): 67 % is not a fair strike
    assert rep.vol < 0.40
    # Lee (2004) moment formula: the total variance cannot grow faster than 2|k| in the wings
    assert fit.b * (1 + abs(fit.rho)) <= 2.0
    # no butterfly arbitrage over the strikes the replication actually integrates
    kk = np.linspace(rep.k[0], rep.k[-1], 2001)
    assert durrleman_g(fit.w(kk), fit.dw(kk), fit.d2w(kk), kk).min() >= -1e-5


# --------------------------------------------------------------------------- 2. VIX : règle des deux bids nuls

def _bs_chain(S=100.0, T=30 / 365, r=0.04, vol=0.2):
    F = S * math.exp(r * T)
    rows = []
    for K in np.arange(50, 160.5, 1.0):
        sq = vol * math.sqrt(T)
        d1 = (math.log(F / K) + 0.5 * sq * sq) / sq
        c = math.exp(-r * T) * (F * norm.cdf(d1) - K * norm.cdf(d1 - sq))
        p = c - math.exp(-r * T) * (F - K)
        for ot, px in (("call", c), ("put", p)):
            rows.append({"strike": K, "option_type": ot, "bid": px, "ask": px, "spot": S})
    return pd.DataFrame(rows)


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : les bids nuls sont filtrés avant la boucle, la règle "
                                       "« arrêt après deux bids nuls consécutifs » du livre blanc CBOE ne joue jamais")
def test_cboe_strip_stops_after_two_consecutive_zero_bids():
    T = 30 / 365
    chain = _bs_chain(T=T)
    # two consecutive puts without a bid (79 and 78), then quoted puts again further out of the money
    chain.loc[(chain.option_type == "put") & chain.strike.isin([79.0, 78.0]), "bid"] = 0.0
    # same on the call side: 121 and 122 have no bid
    chain.loc[(chain.option_type == "call") & chain.strike.isin([121.0, 122.0]), "bid"] = 0.0
    lr = listed_variance(chain, T, 0.04, 100.0)
    # white paper: "once two puts with consecutive strike prices are found to have zero bid prices,
    # no puts with lower strikes are considered for inclusion" (same for calls)
    assert lr.strikes.min() == 80.0
    assert lr.strikes.max() == 120.0


# --------------------------------------------------------------------------- 3. Dupire : repricing des vanilles

def _spy_like_surface():
    # SVI slices fitted on SPY on 2026-12-03 (8, 15, 28, 57 and 85 days), parameters rounded to 5 decimals
    slices = [
        SviSlice(0.0219, -0.00887, 0.05136, -0.0910, 0.0048, 0.1815),
        SviSlice(0.0411, -0.01152, 0.06247, -0.1476, 0.0074, 0.1984),
        SviSlice(0.0767, -0.01293, 0.06869, -0.1582, 0.0204, 0.2079),
        SviSlice(0.1562, -0.01541, 0.08308, -0.1834, 0.0446, 0.2155),
        SviSlice(0.2329, -0.01592, 0.09169, -0.1590, 0.0705, 0.2117),
    ]
    return VolSurface(slices, 100.0, 0.0, FlatCurve(0.04))


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : sur une surface avec skew, le Monte Carlo sous vol locale "
                                       "surévalue la vol ATM à 28 jours de 3,7 % (0,1517 contre 0,1463 ; la méthodologie "
                                       "annonce 1 % ; avec une grille de vol locale et un pas fins l'écart tombe à 0,3 %)")
def test_local_vol_mc_reprices_atm_vanilla_on_a_skewed_surface():
    surf = _spy_like_surface()
    T = 0.0767
    # the surface is arbitrage-free where the 28-day distribution lives (ATM std ~ 0.04)
    kk = np.linspace(-0.15, 0.15, 61)
    for s in surf.slices:
        assert durrleman_g(s.w(kk), s.dw(kk), s.d2w(kk), kk).min() > 0
    curve = FlatCurve(0.04)
    st = LocalVolPathModel(surf, steps_per_year=252).simulate(100.0, 0.0, curve, np.array([T]), 200_000, 7)[:, 0]
    fwd = float(surf.forward(T))
    price = float(curve.discount(T)) * np.maximum(st - fwd, 0.0).mean()
    iv_mc = float(implied_volatility_vec(np.array([price]), 100.0, np.array([fwd]), np.array([T]), np.array([0.04]), 0.0,
                                         np.array(["call"]))[0])
    iv_surface = float(surf.implied_vol(0.0, T))
    # docs/METHODOLOGIE.md §15.4: "le Monte Carlo sous volatilité locale reprice les vanilles du marché à environ 1 % près"
    assert iv_mc == pytest.approx(iv_surface, rel=0.02)


# --------------------------------------------------------------------------- 4. Heston : calibration en butée

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : une calibration dont un paramètre finit sur sa borne est "
                                       "rendue avec success=True, sans aucun indicateur de butée")
def test_heston_calibration_flags_parameters_stuck_on_a_bound():
    true = HestonParams(0.05, 4.0, 0.06, 4.5, -0.6)          # vol of vol beyond the calibration box (sigma <= 3)
    strikes, ts, types, ivs = [], [], [], []
    for t in (0.1, 0.25, 0.5, 1.0, 1.5):
        ks = 100 * np.exp(np.linspace(-0.3, 0.2, 12) * np.sqrt(t) * 1.5)
        v = heston_implied_vols(100, ks, t, 0.03, 0.01, true)
        ok = np.isfinite(v)
        strikes += list(ks[ok])
        ts += [t] * int(ok.sum())
        types += ["put" if k < 100 else "call" for k in ks[ok]]
        ivs += list(v[ok])
    res = calibrate_heston(100, strikes, ts, types, ivs, [0.03] * len(strikes), 0.01)
    x = res.params.as_array()
    on_bound = bool(np.any((x - BOUNDS_LO) < 1e-6) or np.any((BOUNDS_HI - x) < 1e-6))
    assert on_bound                                          # the optimiser is pinned on the box...
    assert not res.success or getattr(res, "at_bounds", None)  # ...and the result must say so


# --------------------------------------------------------------------------- 5. Heston : limites numériques

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : pour T < ~1e-5 an (5 minutes) la borne d'intégration (3000) "
                                       "tronque l'intégrale de Lewis (+1,8 % à 1e-5, +58 % à 1e-6) ; moteur seul, "
                                       "aucun chemin de l'API n'y mène")
def test_heston_very_short_expiry_tends_to_black_scholes():
    p = HestonParams(0.04, 2.0, 0.04, 1e-3, 0.0)             # no vol of vol: Black-Scholes with 20 % vol
    T = 1e-6                                                 # about 30 seconds
    k = np.array([100.0, 120.0])
    heston = heston_call_prices(100, k, T, 0.0, 0.0, p)
    bs = bs_price(100, k, T, 0.0, 0.0, 0.2, 1)
    assert heston[0] == pytest.approx(bs[0], rel=0.01)       # at the money: 0.00798
    assert heston[1] < 1e-8                                  # 20 % out of the money, 30 seconds to go: worthless


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : pour sigma < ~5e-7 la fonction caractéristique perd sa précision "
                                       "(annulation en (a - d) / sigma^2 : 3e-5 d'erreur à 1e-6, 2,1 à 1e-8) ; moteur seul, "
                                       "la calibration impose sigma >= 0,01")
def test_heston_vanishing_vol_of_vol_tends_to_black_scholes():
    k = np.array([80.0, 100.0, 120.0])
    bs = bs_price(100, k, 1.0, 0.03, 0.01, 0.2, 1)
    for sigma in (1e-3, 1e-6, 1e-8):
        heston = heston_call_prices(100, k, 1.0, 0.03, 0.01, HestonParams(0.04, 2.0, 0.04, sigma, 0.0))
        assert heston == pytest.approx(bs, abs=1e-4), f"sigma={sigma}"


# --------------------------------------------------------------------------- 6. Historique de surface : jour sans cotation

def _bs_smile_chain(asof: str, spot: float, level: float, skew: float, quoted: bool = True, r: float = 0.04):
    """OTM options priced in Black-Scholes on the smile sigma(k) = level - skew * k. `quoted=False` mimics a
    pre-market download: bid = ask = 0, only the last traded price is filled."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    t0 = pd.Timestamp(asof)
    rows = []
    for days in (30, 61, 91, 182, 365):
        expiry = (t0 + pd.Timedelta(days=days)).strftime("%Y-%m-%d")
        d = pd.Timestamp(expiry)
        T = (datetime(d.year, d.month, d.day, 16, tzinfo=ZoneInfo("America/New_York")) - t0).total_seconds() / (365 * 86400)
        fwd = spot * np.exp(r * T)
        for K in np.arange(0.75, 1.26, 0.025) * spot:
            ot = "call" if K >= spot else "put"
            price = float(bs_price(spot, K, T, r, 0.0, level - skew * np.log(K / fwd), 1 if ot == "call" else -1))
            rows.append({"asof": asof, "ticker": "TST", "expiry": expiry, "strike": float(K), "option_type": ot,
                         "bid": price if quoted else 0.0, "ask": price if quoted else 0.0, "last": price, "volume": 1.0,
                         "open_interest": 1.0, "vendor_iv": None, "spot": spot})
    return rows


@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : un jour dont le seul relevé n'a aucun bid/ask (pré-marché) est "
                                       "quand même calibré sur les derniers prix traités et entre dans l'historique de surface")
def test_surface_history_skips_a_day_whose_only_snapshot_has_no_quotes(tmp_path):
    from qplat.data.db import Database
    from qplat.models import surface_history

    db = Database(tmp_path / "h.db")
    db.upsert_ticker(ticker="TST", name="Test", dividend_yield=0.0, currency="USD")
    db.upsert_rates([{"asof": "2026-11-01", "tenor_years": t, "rate": 0.04, "source": "Treasury", "quote_type": "zero"}
                     for t in (0.1, 0.5, 1, 2, 5)])
    # day 1: a normal two-sided chain at 20 % vol, 15:45 New York
    db.upsert_options(_bs_smile_chain("2026-11-02T20:45:00+00:00", 100.0, 0.20, 0.15))
    # day 2: the only download is pre-market (03:30 New York): no bid, no ask, stale last trades at 26 % vol
    db.upsert_options(_bs_smile_chain("2026-11-03T08:30:00+00:00", 100.0, 0.26, 0.15, quoted=False))
    surface_history.update(db, "TST")
    h = db.vol_surface_history("TST")
    # a snapshot without a single two-sided quote is not a market observation: the day must be left out
    assert list(h["date"]) == ["2026-11-02"]


# --------------------------------------------------------------------------- 7. Theta sous Heston : nombres aléatoires communs

@pytest.mark.xfail(strict=True, reason="revue 2026-12-04 : sous HestonPathModel le bump de temps (1/365) change le nombre de pas, "
                                       "donc les tirages : le theta n'est plus en common random numbers (bruit de l'ordre de "
                                       "100 % d'une graine à l'autre) ; moteur seul, l'API n'affiche que des prix sous modèle")
def test_theta_under_heston_paths_is_stable_across_seeds():
    from qplat.instruments import BarrierOption
    from qplat.models.heston import HestonPathModel
    from qplat.pricers import MonteCarloBarrierPricer

    p = HestonParams(0.0272, 4.0253, 0.0532, 1.3927, -0.7474)       # SPY calibration of 2026-12-03 (published base)
    b = BarrierOption(spot=100.0, vol=0.2, rate=FlatCurve(0.04), dividend_yield=0.0, strike=100.0, expiry=0.5,
                      barrier=85.0, barrier_type="down-and-out", option_type="call", monitoring_per_year=252)
    thetas = [MonteCarloBarrierPricer(n_paths=20_000, seed=s, model=HestonPathModel(p, 252)).theta(b) for s in (1, 2)]
    gbm = [MonteCarloBarrierPricer(n_paths=20_000, seed=s).theta(b) for s in (1, 2)]
    assert gbm[0] == pytest.approx(gbm[1], rel=0.10)             # the flat-vol pricer keeps its random numbers
    assert thetas[0] == pytest.approx(thetas[1], rel=0.25)       # the model path must do the same
