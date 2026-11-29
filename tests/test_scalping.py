import numpy as np
import pandas as pd

from atm.scalping import COSTS, Risk, run_study, simulate


def _minutes(n=6000, seed=1, drift=0.0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-10-25", periods=n, freq="1min", tz="UTC")
    close = 80000 * np.exp(np.cumsum(rng.normal(drift, 0.0008, n)))
    open_ = np.r_[close[0], close[:-1]]
    hi = np.maximum(open_, close) * (1 + rng.uniform(0, 0.0004, n))
    lo = np.minimum(open_, close) * (1 - rng.uniform(0, 0.0004, n))
    return pd.DataFrame({"open": open_, "high": hi, "low": lo, "close": close, "volume": 1.0}, index=idx)


def test_random_walk_loses_with_fees_and_risk_limits_hold():
    df = _minutes()
    p = {"tf": 1, "n": 20, "k": 1.5, "hold": 10}
    free = simulate(df, "meanrev", p, 0.0, Risk())
    costly = simulate(df, "meanrev", p, COSTS["kraken_taker (actuel)"], Risk())
    assert costly["n_trades"] > 0
    assert costly["net_eur"] < free["net_eur"]
    assert costly["max_loss_eur"] <= 7.0 + 2.0  # arrêt à 7 € (+ dépassement d'une position)


def test_no_lookahead_signals_ignore_future_bars():
    from atm.scalping import signals
    df = _minutes()
    alt = df.copy()
    alt.iloc[3000:, :4] *= 1.5  # futur modifié
    for kind, p in (("meanrev", {"n": 20, "k": 1.5}), ("breakout", {"n": 20})):
        a, _, atr_a = signals(df, kind, p)
        b, _, atr_b = signals(alt, kind, p)
        assert (a[:3000] == b[:3000]).all()
        assert np.allclose(atr_a[20:3000], atr_b[20:3000])


def test_study_runs_and_selects_on_train():
    df = _minutes(n=40000)  # 25 oct -> ~22 nov : entraînement + validation
    res = run_study(df)
    assert res["n_variants"] == 32
    assert set(res["selected"]) == set(COSTS)
