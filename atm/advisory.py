"""Wealth Advisory — simulateur pédagogique avec clients FICTIFS.

Ce n'est pas un conseil en investissement : en France, le conseil est réservé aux professionnels
habilités (CIF enregistré auprès de l'ORIAS, contrôlé par l'AMF). Le simulateur montre comment un
profil de risque se traduit en allocation et ce qu'elle aurait donné historiquement, frais inclus.
Univers limité à ce que le système étudie : liquidités (rendement 0 %, hypothèse prudente) et BTC.
Un vrai conseiller diversifierait (fonds euros, ETF actions/obligations) : c'est écrit dans le rapport.
"""
from __future__ import annotations

import html
import math
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd

from .backtest.engine import run_backtest
from .backtest.metrics import buy_and_hold, max_drawdown
from .config import Config
from .strategies.trend import TrendSMA


@dataclass(frozen=True)
class Client:
    code: str
    profil: str
    capital_eur: float
    horizon_ans: int
    perte_max_toleree: float      # baisse maximale acceptée du portefeuille total
    objectif: str
    part_tendance: float          # BTC via la stratégie trend_sma
    part_btc_conserve: float      # BTC acheté et conservé


CLIENTS = [  # personnes fictives
    Client("A", "Prudent", 10_000, 3, 0.05, "Préserver le capital, découvrir la crypto sans risque important", 0.05, 0.0),
    Client("B", "Équilibré", 25_000, 5, 0.12, "Croissance modérée, accepte une baisse passagère", 0.10, 0.05),
    Client("C", "Dynamique", 50_000, 10, 0.25, "Croissance à long terme, accepte de fortes variations", 0.15, 0.15),
]


def simulate(cfg: Config, client: Client, data: pd.DataFrame, start: str) -> dict:
    seg_start = pd.Timestamp(start, tz="UTC")
    strat = TrendSMA(**cfg.strategies.get("trend_sma", {}).get("params", {}))
    pre = data[data.index < seg_start].iloc[-(strat.warmup - 1):]
    seg = data[data.index >= seg_start]
    bt = run_backtest(cfg, [strat], "BTC/EUR", pd.concat([pre, seg]))
    trend = bt.equity[bt.equity.index >= seg.index[0]]
    trend = trend / cfg.risk.initial_eur              # 1 € investi dans la stratégie
    hold = buy_and_hold(seg, cfg) / cfg.risk.initial_eur
    cash_w = 1 - client.part_tendance - client.part_btc_conserve
    total = client.capital_eur * (cash_w + client.part_tendance * trend + client.part_btc_conserve * hold)
    monthly = total.resample("ME").last().pct_change().dropna()
    mdd = max_drawdown(total)
    return {
        "client": client, "debut": str(seg.index[0].date()), "fin": str(seg.index[-1].date()),
        "allocation": {"Liquidités": cash_w, "BTC (stratégie de tendance)": client.part_tendance,
                       "BTC conservé": client.part_btc_conserve},
        "valeur_finale": float(total.iloc[-1]), "rendement": float(total.iloc[-1] / client.capital_eur - 1),
        "baisse_max": mdd, "pire_mois": float(monthly.min()) if len(monthly) else float("nan"),
        "respecte_tolerance": abs(mdd) <= client.perte_max_toleree,
        "serie": total.resample("W").last(),
    }


def _svg(serie: pd.Series, w=560, h=160) -> str:
    v = serie.dropna().values
    if len(v) < 2:
        return ""
    lo, hi = float(v.min()), float(v.max())
    rng = hi - lo or 1.0
    pts = " ".join(f"{i * w / (len(v) - 1):.1f},{h - (x - lo) / rng * (h - 10) - 5:.1f}" for i, x in enumerate(v))
    return (f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Évolution de la valeur du portefeuille" '
            f'style="width:100%;height:auto"><polyline fill="none" stroke="var(--acc)" stroke-width="2" points="{pts}"/></svg>')


def report_html(results: list[dict]) -> str:
    e = html.escape
    eur = lambda x: f"{x:,.0f}".replace(",", "\u202f") + " €"
    pct = lambda x: "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:+.1%}"
    cards = []
    for r in results:
        c = r["client"]
        alloc = "".join(f"<tr><td>{e(k)}</td><td>{v:.0%}</td></tr>" for k, v in r["allocation"].items() if v > 0)
        verdict = ("dans la tolérance" if r["respecte_tolerance"]
                   else "AU-DELÀ de la tolérance : l'allocation devrait être réduite")
        cards.append(f"""<section><h2>Client fictif {e(c.code)} — profil {e(c.profil)}</h2>
<p>{e(c.objectif)}. Capital {eur(c.capital_eur)}, horizon {c.horizon_ans} ans, baisse maximale acceptée {c.perte_max_toleree:.0%}.</p>
<table><tr><th>Allocation proposée</th><th>Poids</th></tr>{alloc}</table>
<p>Simulation du {r['debut']} au {r['fin']} (frais et glissement inclus) :</p>
<table><tr><td>Valeur finale</td><td>{eur(r['valeur_finale'])}</td></tr>
<tr><td>Rendement</td><td>{pct(r['rendement'])}</td></tr>
<tr><td>Baisse maximale</td><td>{pct(r['baisse_max'])} — <b class="{'ok' if r['respecte_tolerance'] else 'err'}">{verdict}</b></td></tr>
<tr><td>Pire mois</td><td>{pct(r['pire_mois'])}</td></tr></table>{_svg(r['serie'])}</section>""")
    return f"""<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Wealth Advisory Simulator</title><style>
:root{{--bg:#f6f7f9;--panel:#fff;--ink:#16181d;--muted:#5d6470;--line:#e2e5ea;--ok:#1a7f4b;--err:#c0362c;--acc:#2856c4}}
@media (prefers-color-scheme:dark){{:root{{--bg:#0f1115;--panel:#171a21;--ink:#e8eaee;--muted:#9aa1ad;--line:#272b35;--ok:#4cc38a;--err:#ff6b5e;--acc:#7aa2ff}}}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,sans-serif}}main{{max-width:760px;margin:0 auto;padding:16px}}
section{{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;margin:12px 0}}h1{{font-size:22px}}h2{{font-size:16px;margin-top:0}}
table{{width:100%;border-collapse:collapse;margin:8px 0;font-variant-numeric:tabular-nums}}td,th{{padding:6px 4px;border-bottom:1px solid var(--line);text-align:left}}
.ok{{color:var(--ok)}}.err{{color:var(--err)}}.muted{{color:var(--muted)}}</style></head><body><main>
<h1>Wealth Advisory Simulator</h1>
<p class="muted">Généré le {datetime.now(timezone.utc):%d/%m/%Y} par le projet ATM. Clients fictifs. Données de prix publiques BTC/EUR.</p>
<section><h2>Avertissement</h2><p>Document pédagogique, pas un conseil en investissement. En France, le conseil en investissement est réservé aux
professionnels habilités (CIF enregistrés à l'ORIAS, sous le contrôle de l'AMF). Les performances passées ne préjugent pas des performances futures.
L'univers est volontairement limité aux liquidités (rendement supposé nul) et au bitcoin : un conseil réel diversifierait (fonds euros, ETF actions et obligations).
La stratégie de tendance n'a pas d'avantage statistiquement prouvé (Sharpe déflaté 22 %).</p></section>
{''.join(cards)}
<section><h2>Méthode</h2><p>Profil de risque → poids en liquidités et en BTC → simulation quotidienne avec le moteur de backtest du projet
(décision à la clôture, exécution le lendemain, frais 0,8 % + 0,1 % de glissement par ordre). Aucun rééquilibrage.
Le verdict compare la baisse maximale simulée à la tolérance déclarée du client.</p></section>
</main></body></html>"""
