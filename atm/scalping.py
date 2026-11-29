"""Étude de faisabilité du scalping (demandée par Adam le 2026-11-29). Simulation uniquement.

Question : avec 20 € (ou 50 €), des frais Kraken (0,80 % taker) ou Bitvavo (0,25 % taker),
un trade de quelques minutes peut-il gagner plus que ce qu'il coûte ?

Protocole figé avant de voir les données minute :
- source : bougies 1 minute BTC-EUR de l'API publique Bitvavo (sans clé, sans compte) ;
- découpage chronologique : entraînement < 2026-11-01, validation 2026-11-01 -> 2026-11-26,
  test >= 2026-11-27 (données postérieures au test final consommé, règle 1 du journal) ;
- 32 variantes (16 retour à la moyenne + 16 cassure), long seulement, sans levier ;
- 5 scénarios de coûts dont un scénario « sans frais » pour mesurer l'avantage brut ;
- choix de la meilleure variante sur l'entraînement uniquement, puis lecture validation/test ;
- Sharpe déflaté sur les 32 essais de validation (correction du nombre de variantes) ;
- limites de risque inchangées : 1 €/trade (×1,5 gap), 2 €/jour, arrêt à 7 €, ordre min 5 €.

Rejet si, avec des frais réels, la meilleure variante ne bat ni le cash ni l'achat-conservation
en validation, ou si son Sharpe déflaté est < 95 %.
"""
from __future__ import annotations

import itertools
import json
import math
import time
import urllib.request
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .backtest.metrics import deflated_sharpe, expected_max_sharpe

SPLITS = {
    "entrainement": (None, "2026-11-01"),
    "validation": ("2026-11-01", "2026-11-27"),
    "test": ("2026-11-27", None),
    # Vue demandée par Adam le 2026-11-29 : la semaine écoulée. Elle chevauche validation et test ;
    # elle ne sert jamais au choix des paramètres. Une semaine ne prouve rien statistiquement.
    "semaine_22_29_nov": ("2026-11-22", None),
}

# Coût d'un ordre (frais + glissement), palier le plus bas, relevé le 2026-11-28.
# Le glissement de 0,1 % par ordre au marché est l'hypothèse du projet ; il couvre le demi-écart.
# Ordres limites : pas de glissement, mais remplissage non garanti (hypothèse optimiste).
COSTS = {
    "sans_frais (brut)": 0.0,
    "bitvavo_maker": 0.0015,
    "bitvavo_taker": 0.0025 + 0.0010,
    "kraken_maker": 0.0040,
    "kraken_taker (actuel)": 0.0080 + 0.0010,
}

GRID_MEANREV = {"tf": [1, 5], "n": [20, 60], "k": [1.5, 2.5], "hold": [10, 30]}
GRID_BREAKOUT = {"tf": [1, 5], "n": [20, 60], "target_atr": [1.0, 2.0], "hold": [10, 30]}
STOP_ATR = 1.5


@dataclass
class Risk:
    initial_eur: float = 20.0
    per_trade_eur: float = 1.0
    gap_factor: float = 1.5
    daily_eur: float = 2.0
    stop_eur: float = 7.0
    min_order_eur: float = 5.0


# --------------------------------------------------------------------------- données

def fetch_bitvavo_1m(market: str = "BTC-EUR", days: int = 62, pause: float = 0.15) -> pd.DataFrame:
    """Bougies 1 minute, de la plus récente vers la plus ancienne (1440 par appel, poids 1)."""
    end = int(time.time() // 60 * 60 * 1000)
    stop = end - days * 86_400_000
    rows: list = []
    while end > stop:
        url = f"https://api.bitvavo.com/v2/{market}/candles?interval=1m&limit=1440&end={end}"
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.loads(r.read())
        if not batch:
            break
        rows.extend(batch)
        oldest = min(int(b[0]) for b in batch)
        if oldest >= end:
            break
        end = oldest - 1
        time.sleep(pause)
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
    df["ts"] = pd.to_datetime(df["ts"].astype("int64"), unit="ms", utc=True)
    df = df.set_index("ts").sort_index().astype(float)
    df = df[df.index >= pd.Timestamp(stop, unit="ms", tz="UTC")]
    return df.iloc[:-1]  # la dernière minute n'est pas close


def spread_snapshots(n: int = 5, pause: float = 3.0) -> dict:
    """Écart achat/vente observé (carnet public), Bitvavo et Kraken."""
    out: dict = {"bitvavo": [], "kraken": []}
    for _ in range(n):
        try:
            with urllib.request.urlopen("https://api.bitvavo.com/v2/BTC-EUR/book?depth=1", timeout=15) as r:
                b = json.loads(r.read())
            bid, ask = float(b["bids"][0][0]), float(b["asks"][0][0])
            out["bitvavo"].append((ask - bid) / ((ask + bid) / 2))
        except Exception as e:  # noqa: BLE001 — mesure facultative
            out.setdefault("errors", []).append(f"bitvavo: {e}")
        try:
            with urllib.request.urlopen("https://api.kraken.com/0/public/Ticker?pair=XBTEUR", timeout=15) as r:
                k = json.loads(r.read())["result"]
            t = next(iter(k.values()))
            bid, ask = float(t["b"][0]), float(t["a"][0])
            out["kraken"].append((ask - bid) / ((ask + bid) / 2))
        except Exception as e:  # noqa: BLE001
            out.setdefault("errors", []).append(f"kraken: {e}")
        time.sleep(pause)
    return out


def resample(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    if minutes == 1:
        return df
    return df.resample(f"{minutes}min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()


def gaps_report(df: pd.DataFrame) -> dict:
    d = df.index.to_series().diff().dt.total_seconds().div(60).dropna()
    return {"rows": len(df), "first": str(df.index[0]), "last": str(df.index[-1]),
            "missing_minutes": int((d - 1).clip(lower=0).sum()), "max_gap_min": float(d.max())}


# --------------------------------------------------------------------------- mouvement vs coût

def move_vs_cost(df: pd.DataFrame, tfs=(1, 5, 15, 60)) -> list[dict]:
    out = []
    for tf in tfs:
        b = resample(df, tf)
        body = (b["close"] / b["open"] - 1).abs()
        rng = b["high"] / b["low"] - 1
        row = {"tf_min": tf, "bars": len(b), "median_abs_move": float(body.median()),
               "mean_abs_move": float(body.mean()), "median_range": float(rng.median())}
        for name, c in COSTS.items():
            if c > 0:
                row[f"share_move_gt_{name}"] = float((body > 2 * c).mean())
        out.append(row)
    return out


# --------------------------------------------------------------------------- backtest

def _atr(b: pd.DataFrame, n: int) -> np.ndarray:
    pc = b["close"].shift()
    tr = pd.concat([b["high"] - b["low"], (b["high"] - pc).abs(), (b["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean().to_numpy()


def signals(b: pd.DataFrame, kind: str, p: dict) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Signal calculé à la clôture de la barre i (exécuté à l'ouverture de i+1)."""
    atr = _atr(b, p["n"])
    c = b["close"]
    if kind == "meanrev":
        ema = c.ewm(span=p["n"], adjust=False).mean().to_numpy()
        entry = c.to_numpy() < ema - p["k"] * atr
        return entry, ema, atr
    hh = b["high"].rolling(p["n"]).max().shift().to_numpy()
    entry = c.to_numpy() > hh
    return entry, np.full(len(b), np.nan), atr


def simulate(b: pd.DataFrame, kind: str, p: dict, cost: float, risk: Risk) -> dict:
    entry, ema, atr = signals(b, kind, p)
    o, h, l, c = (b[x].to_numpy() for x in ("open", "high", "low", "close"))
    days = b.index.normalize()
    cash, qty = risk.initial_eur, 0.0
    equity = np.empty(len(b))
    pnls, gross, fees = [], [], 0.0
    in_pos, entry_px, stop_px, tgt_px, bars_held, cost_in = False, 0.0, 0.0, 0.0, 0, 0.0
    day, day_start_eq, blocked_day, halted, halts_day = None, cash, False, False, 0
    pending_exit = False
    for i in range(len(b)):
        if days[i] != day:
            day, blocked_day = days[i], False
            day_start_eq = cash + qty * o[i]
        if in_pos:
            exit_px = None
            if pending_exit:
                exit_px = o[i]
            elif l[i] <= stop_px:
                exit_px = min(stop_px, o[i])  # gap : sortie à l'ouverture si elle est sous le stop
            elif kind == "breakout" and h[i] >= tgt_px:
                exit_px = max(tgt_px, o[i])
            if exit_px is not None:
                proceeds = qty * exit_px * (1 - cost)
                fees += qty * exit_px * cost
                pnls.append(proceeds - cost_in)
                gross.append(exit_px / entry_px - 1)
                cash += proceeds
                qty, in_pos, pending_exit = 0.0, False, False
            else:
                bars_held += 1
                if bars_held >= p["hold"] or (kind == "meanrev" and c[i] >= ema[i]):
                    pending_exit = True
        eq = cash + qty * c[i]
        equity[i] = eq
        if eq - day_start_eq <= -risk.daily_eur and not blocked_day:
            blocked_day, halts_day = True, halts_day + 1
        if risk.initial_eur - eq >= risk.stop_eur:
            halted = True
        if (not in_pos and not halted and not blocked_day and i + 1 < len(b)
                and entry[i] and not math.isnan(atr[i]) and atr[i] > 0):
            px = o[i + 1]
            stop_dist = STOP_ATR * atr[i] / c[i] + 2 * cost
            size = min(cash, risk.per_trade_eur / (stop_dist * risk.gap_factor))
            if size >= risk.min_order_eur:
                # l'ordre part à l'ouverture de i+1 ; la position est comptée à partir de i+1
                qty = size * (1 - cost) / px
                fees += size * cost
                cash -= size
                cost_in, entry_px = size, px
                stop_px = px - STOP_ATR * atr[i]
                tgt_px = px + p.get("target_atr", 0) * atr[i]
                in_pos, bars_held = True, 0
    if in_pos:  # clôture forcée à la fin du segment
        proceeds = qty * c[-1] * (1 - cost)
        fees += qty * c[-1] * cost
        pnls.append(proceeds - cost_in)
        gross.append(c[-1] / entry_px - 1)
        cash += proceeds
        equity[-1] = cash
    eq = pd.Series(equity, index=b.index)
    daily = eq.resample("1D").last().dropna()
    rets = daily.pct_change().dropna()
    sd = float(rets.std()) if len(rets) > 1 else 0.0
    return {"final_eur": float(eq.iloc[-1]), "net_eur": float(eq.iloc[-1] - risk.initial_eur),
            "max_loss_eur": float(risk.initial_eur - eq.min()), "n_trades": len(pnls),
            "win_rate": float(np.mean([x > 0 for x in pnls])) if pnls else float("nan"),
            "gross_per_trade": float(np.mean(gross)) if gross else float("nan"),
            "fees_eur": fees, "halted": halted, "days_blocked": halts_day,
            "sr_period": float(rets.mean() / sd) if sd > 0 else float("nan"),
            "skew": float(rets.skew()) if len(rets) > 2 else float("nan"),
            "kurtosis": float(rets.kurt() + 3) if len(rets) > 3 else float("nan"),
            "n_obs": int(len(rets))}


def variants() -> list[tuple[str, dict]]:
    out = []
    for vals in itertools.product(*GRID_MEANREV.values()):
        out.append(("meanrev", dict(zip(GRID_MEANREV, vals))))
    for vals in itertools.product(*GRID_BREAKOUT.values()):
        out.append(("breakout", dict(zip(GRID_BREAKOUT, vals))))
    return out


def split(df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    out = {}
    for name, (s, e) in SPLITS.items():
        m = np.ones(len(df), bool)
        if s:
            m &= df.index >= pd.Timestamp(s, tz="UTC")
        if e:
            m &= df.index < pd.Timestamp(e, tz="UTC")
        out[name] = df[m]
    return out


def buy_hold_eur(seg: pd.DataFrame, cost: float, risk: Risk) -> float:
    if seg.empty:
        return float("nan")
    return risk.initial_eur * (1 - cost) ** 2 * float(seg["close"].iloc[-1] / seg["open"].iloc[0]) - risk.initial_eur


def run_study(df: pd.DataFrame, risk: Risk | None = None) -> dict:
    risk = risk or Risk()
    segs = split(df)
    rows = []
    for (kind, p), (cname, cost) in itertools.product(variants(), COSTS.items()):
        b_all = resample(df, p["tf"])
        for sname, seg in segs.items():
            if seg.empty:
                continue
            b = b_all[(b_all.index >= seg.index[0]) & (b_all.index <= seg.index[-1])]
            if len(b) < 100:
                continue
            r = simulate(b, kind, p, cost, risk)
            rows.append({"kind": kind, "params": p, "costs": cname, "segment": sname, **r})
    out = {"risk": risk.__dict__, "data": gaps_report(df), "move_vs_cost": move_vs_cost(df),
           "n_variants": len(variants()), "rows": rows, "selected": {}, "buy_hold": {}}
    for sname, seg in segs.items():
        out["buy_hold"][sname] = {c: buy_hold_eur(seg, cost, risk) for c, cost in COSTS.items()}
    # Choix sur l'entraînement uniquement, par scénario de coûts
    for cname in COSTS:
        train = [r for r in rows if r["costs"] == cname and r["segment"] == "entrainement"]
        if not train:
            continue
        best = max(train, key=lambda r: r["net_eur"])
        key = (best["kind"], json.dumps(best["params"], sort_keys=True))
        sel = {s: next((r for r in rows if r["costs"] == cname and r["segment"] == s
                        and (r["kind"], json.dumps(r["params"], sort_keys=True)) == key), None)
               for s in SPLITS}
        val = [r for r in rows if r["costs"] == cname and r["segment"] == "validation"]
        srs = [r["sr_period"] for r in val if not math.isnan(r["sr_period"])]
        var = float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0
        v = sel.get("validation")
        dsr = (deflated_sharpe(v["sr_period"], v["n_obs"], v["skew"], v["kurtosis"], len(val), var)
               if v else float("nan"))
        out["selected"][cname] = {"kind": best["kind"], "params": best["params"], "by_segment": sel,
                                  "deflated_sharpe_validation": dsr,
                                  "expected_max_sr_by_chance": expected_max_sharpe(len(val), var),
                                  "n_positive_validation": sum(r["net_eur"] > 0 for r in val),
                                  "n_validation": len(val)}
    return out


# --------------------------------------------------------------------------- rapport

def _pct(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:.3f} %"


def _eur(x):
    return "n/a" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:+.2f} €"


def report_md(res: dict, spreads: dict | None = None) -> str:
    L = ["# Étude scalping BTC-EUR (simulation)", "", f"Données : {json.dumps(res['data'])}", ""]
    if spreads:
        for k in ("bitvavo", "kraken"):
            v = spreads.get(k) or []
            if v:
                L.append(f"Écart achat/vente {k} : médiane {_pct(float(np.median(v)))} sur {len(v)} relevés")
        if spreads.get("errors"):
            L.append(f"Erreurs relevés d'écart : {spreads['errors'][:3]}")
        L.append("")
    L += ["## Mouvement d'une bougie vs coût aller-retour", "",
          "Coût aller-retour = 2 × coût d'un ordre : " + ", ".join(f"{k} {_pct(2 * v)}" for k, v in COSTS.items() if v), "",
          "| Bougie | Barres | Mouvement médian | Range médian | % bougies > AR Bitvavo maker | > Bitvavo taker | > Kraken maker | > Kraken taker |",
          "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in res["move_vs_cost"]:
        L.append(f"| {r['tf_min']} min | {r['bars']} | {_pct(r['median_abs_move'])} | {_pct(r['median_range'])} | "
                 f"{_pct(r['share_move_gt_bitvavo_maker'])} | {_pct(r['share_move_gt_bitvavo_taker'])} | "
                 f"{_pct(r['share_move_gt_kraken_maker'])} | {_pct(r['share_move_gt_kraken_taker (actuel)'])} |")
    L += ["", f"## Meilleure variante choisie sur l'entraînement ({res['n_variants']} variantes)", "",
          "| Coûts | Variante | Entr. € | Valid. € | Test € | Semaine 22-29 nov € | Trades (V) | Brut/trade (V) | Frais (V) | Perte max (V) | Arrêt 7 € | Sharpe déflaté (V) | Variantes > 0 en V |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for c, s in res["selected"].items():
        bs = s["by_segment"]
        g = lambda seg, k: bs[seg][k] if bs.get(seg) else float("nan")  # noqa: E731
        L.append(f"| {c} | {s['kind']} {s['params']} | {_eur(g('entrainement', 'net_eur'))} | {_eur(g('validation', 'net_eur'))} | "
                 f"{_eur(g('test', 'net_eur'))} | {_eur(g('semaine_22_29_nov', 'net_eur'))} ({g('semaine_22_29_nov', 'n_trades')} trades) | {g('validation', 'n_trades')} | {_pct(g('validation', 'gross_per_trade'))} | "
                 f"{g('validation', 'fees_eur'):.2f} € | {g('validation', 'max_loss_eur'):.2f} € | "
                 f"{bs['validation']['halted'] if bs.get('validation') else 'n/a'} | {_pct(s['deflated_sharpe_validation'])} | "
                 f"{s['n_positive_validation']}/{s['n_validation']} |")
    L += ["", "## Achat-conservation (20 €, un aller-retour)", "", "| Segment | " + " | ".join(COSTS) + " |",
          "| --- |" + " --- |" * len(COSTS)]
    for seg, d in res["buy_hold"].items():
        L.append(f"| {seg} | " + " | ".join(_eur(v) for v in d.values()) + " |")
    L += ["", "## Toutes variantes, validation, médiane par scénario de coûts", "",
          "| Coûts | Gain médian € | Meilleur € | Pire € | Trades médians | Brut/trade médian |", "| --- | --- | --- | --- | --- | --- |"]
    for c in COSTS:
        v = [r for r in res["rows"] if r["costs"] == c and r["segment"] == "validation"]
        if v:
            L.append(f"| {c} | {_eur(float(np.median([r['net_eur'] for r in v])))} | {_eur(max(r['net_eur'] for r in v))} | "
                     f"{_eur(min(r['net_eur'] for r in v))} | {int(np.median([r['n_trades'] for r in v]))} | "
                     f"{_pct(float(np.nanmedian([r['gross_per_trade'] for r in v])))} |")
    L += ["", "## Semaine du 22 au 29 novembre 2026, toutes variantes (demande d'Adam)", "",
          "Une semaine ne prouve rien : quelques dizaines de trades, un seul régime de marché.", "",
          "| Coûts | Gain médian € | Meilleur € | Pire € | Variantes > 0 | Trades médians |", "| --- | --- | --- | --- | --- | --- |"]
    for c in COSTS:
        v = [r for r in res["rows"] if r["costs"] == c and r["segment"] == "semaine_22_29_nov"]
        if v:
            L.append(f"| {c} | {_eur(float(np.median([r['net_eur'] for r in v])))} | {_eur(max(r['net_eur'] for r in v))} | "
                     f"{_eur(min(r['net_eur'] for r in v))} | {sum(r['net_eur'] > 0 for r in v)}/{len(v)} | "
                     f"{int(np.median([r['n_trades'] for r in v]))} |")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    import argparse
    from pathlib import Path
    ap = argparse.ArgumentParser(description="Étude scalping (simulation, données publiques)")
    ap.add_argument("--days", type=int, default=62)
    ap.add_argument("--out", default="results")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    df = fetch_bitvavo_1m(days=a.days)
    df.to_csv(out / "btc_eur_1m_bitvavo.csv", index_label="timestamp")
    spreads = spread_snapshots()
    res = run_study(df)
    md = report_md(res, spreads)
    (out / "scalping.md").write_text(md, encoding="utf-8")
    (out / "scalping.json").write_text(json.dumps({**res, "spreads": spreads}, default=str), encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
