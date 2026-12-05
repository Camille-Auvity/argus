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
