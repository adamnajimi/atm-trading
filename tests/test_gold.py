import pandas as pd

from atm.data.synthetic import random_walk_ohlcv
from atm.gold import VARIANTS, parse_stooq, parse_yahoo, passes_validation, run_gold, to_markdown, usd_to_eur


def _bdays(n, seed):
    df = random_walk_ohlcv(int(n * 1.45), start="2010-01-01", price0=1500, vol=0.01, seed=seed)
    return df[df.index.dayofweek < 5].iloc[:n]


def test_gold_protocol_fixed_and_markdown(cfg):
    res = run_gold(cfg, _bdays(4500, 3), "synthétique")
    assert set(res["variants"]) == set(VARIANTS) and len(VARIANTS) == 3
    for v in res["variants"].values():
        assert pd.Timestamp(v["validation"]["end"]) < pd.Timestamp("2024-07-01")
    if not any(v["passes"] for v in res["variants"].values()):
        assert res["test"] is None and res["verdict"].startswith("rejeté")
    md = to_markdown(res)
    assert "Verdict" in md and "Sharpe déflaté" in md


def test_test_segment_only_after_validation_pass():
    ok, why = passes_validation(None, None)
    assert not ok and why
    st = {"net_return": 0.1, "max_loss_eur": 1.0, "suspended": False, "fees_eur": 3.0}
    good = {"stats": st, "gross_eur": 5.0}
    assert passes_validation(good, good)[0]
    assert not passes_validation(good, {"stats": st, "gross_eur": 2.0})[0]  # frais ≥ gain brut


def test_parsers():
    df = parse_stooq("Date,Open,High,Low,Close\n2024-01-02,1900,1910,1890,1905\n2024-01-03,1905,1906,1880,1907\n")
    assert len(df) == 2 and (df["high"] >= df["close"]).all() and df.index.tz is not None
    y = {"chart": {"result": [{"timestamp": [1704182400, 1704268800],
                               "indicators": {"quote": [{"open": [2000, 2010], "high": [2020, 2030],
                                                         "low": [1990, 2000], "close": [2010, 2020], "volume": [1, None]}]}}]}}
    usd = parse_yahoo(y)
    fx = usd.copy()
    fx[["open", "high", "low", "close"]] = 1.1
    eur = usd_to_eur(usd, fx)
    assert abs(eur["close"].iloc[0] - 2010 / 1.1) < 1e-9
