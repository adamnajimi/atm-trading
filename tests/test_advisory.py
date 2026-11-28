from atm.advisory import CLIENTS, report_html, simulate
from atm.data.synthetic import random_walk_ohlcv


def test_advisory_simulation_and_report(cfg):
    data = random_walk_ohlcv(1500, start="2019-01-01", seed=7)
    res = [simulate(cfg, c, data, "2021-06-01") for c in CLIENTS]
    for r in res:
        assert abs(sum(r["allocation"].values()) - 1) < 1e-9
        assert r["valeur_finale"] > 0 and r["baisse_max"] <= 0
    # le prudent (95 % liquidités) varie moins que le dynamique
    assert abs(res[0]["baisse_max"]) <= abs(res[2]["baisse_max"])
    page = report_html(res)
    assert "pas un conseil en investissement" in page and "Client fictif C" in page and "<svg" in page
