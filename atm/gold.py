"""Recherche or (XAU/EUR) — simulation uniquement, demandée par Adam le 2026-11-29.

Protocole figé le 2026-11-29, AVANT tout téléchargement de prix de l'or par ce projet :

- données : XAU/EUR journalier, source publique gratuite (Stooq, sinon Yahoo GC=F converti
  par EURUSD=X). Données externes non fiables : contrôle qualité + contrôle croisé avec
  PAXG/EUR (Kraken, 720 derniers jours) quand il est disponible. L'or se négocierait en
  pratique via PAXG (jeton adossé à l'or) sur Kraken : mêmes frais que BTC (0,80 % taker
  + 0,10 % de glissement par ordre), mêmes limites de risque (20 €, 1 €/trade, 2 €/jour,
  arrêt 7 €, perte max 10 €, pas de levier).
- segments identiques à BTC : entraînement jusqu'au 2021-12-31, validation 2022-01-01 →
  2024-06-30, test or 2024-07-01 → dernière barre close (jamais vu pour l'or par ce projet).
- variantes, fixées d'avance, AUCUN réglage sur les données de l'or (3 essais) :
  1. trend_sma : paramètres du portefeuille principal (SMA 100, momentum 50, stop 3×ATR) ;
  2. trend_sma_fast : paramètres du fantôme BTC (SMA 50, momentum 30, stop 2×ATR) ;
  3. trend_sma_jours_ouvres : même logique que 1 en jours calendaires convertis en jours de
     cotation (l'or ne cote que 5 jours sur 7) : SMA 70, momentum 35, stop 3×ATR.
- passage de la validation (les quatre, pour une variante) : rendement net > 0 sur
  l'entraînement ET la validation ; perte max < 7 € ; aucune suspension ; frais < gain brut
  sur la validation.
- si aucune variante ne passe : or REJETÉ, le test n'est pas exécuté.
- sinon, une seule variante (meilleur Sharpe de validation parmi celles qui passent) est
  exécutée UNE fois sur le test, avec les critères du test final BTC : rendement net > 0,
  perte max < 7 €, aucune suspension. Achat-conservation rapporté pour information.
  Biais connu et assumé : l'or a fortement monté en 2024-2026, ce que tout le monde sait ;
  même un succès ne vaut que comme autorisation d'un fantôme sur données postérieures au
  2026-11-26 (règle permanente n° 1).
"""
from __future__ import annotations

import io
import json
import math
import urllib.request

import numpy as np
import pandas as pd

from .backtest.engine import run_backtest
from .backtest.metrics import buy_and_hold, deflated_sharpe, expected_max_sharpe, max_drawdown, summarize
from .config import Config
from .data.validate import validate_ohlcv
from .research import FINAL_TEST_START, SEGMENTS
from .strategies.trend import TrendSMA

ASSET = "XAU/EUR"
VARIANTS = {
    "trend_sma": {"sma_window": 100, "momentum_window": 50, "atr_window": 14, "stop_atr_multiple": 3.0},
    "trend_sma_fast": {"sma_window": 50, "momentum_window": 30, "atr_window": 14, "stop_atr_multiple": 2.0},
    "trend_sma_jours_ouvres": {"sma_window": 70, "momentum_window": 35, "atr_window": 14, "stop_atr_multiple": 3.0},
}
TEST_SEGMENT = (FINAL_TEST_START, "2100-01-01")
UA = {"User-Agent": "Mozilla/5.0 (research script; no account)"}


# --- Données ---------------------------------------------------------------------------------

def _get(url: str, timeout: int = 30) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def _finish(df: pd.DataFrame) -> pd.DataFrame:
    df = df[["open", "high", "low", "close", "volume"]].astype(float).dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0.0)
    df.index = pd.to_datetime(df.index, utc=True).normalize()
    df.index.name = "timestamp"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    # bougies incohérentes (arrondis de la source) : high/low élargis à open/close
    df["high"] = df[["high", "open", "close"]].max(axis=1)
    df["low"] = df[["low", "open", "close"]].min(axis=1)
    today = pd.Timestamp.now(tz="UTC").normalize()
    return df[df.index < today]


def parse_stooq(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    df.columns = [c.strip().lower() for c in df.columns]
    if "date" not in df.columns or "close" not in df.columns:
        raise ValueError(f"réponse Stooq inattendue : {text[:120]!r}")
    if "volume" not in df.columns:
        df["volume"] = 0.0
    return _finish(df.set_index("date"))


def fetch_stooq(symbol: str = "xaueur") -> pd.DataFrame:
    return parse_stooq(_get(f"https://stooq.com/q/d/l/?s={symbol}&i=d").decode("utf-8", "replace"))


def parse_yahoo(payload: dict) -> pd.DataFrame:
    r = payload["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    df = pd.DataFrame({k: q.get(k) for k in ("open", "high", "low", "close", "volume")},
                      index=pd.to_datetime(r["timestamp"], unit="s", utc=True))
    return _finish(df)


def fetch_yahoo(symbol: str) -> pd.DataFrame:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=0&period2=9999999999&interval=1d"
    return parse_yahoo(json.loads(_get(url)))


def usd_to_eur(gold_usd: pd.DataFrame, eurusd: pd.DataFrame) -> pd.DataFrame:
    fx = eurusd["close"].reindex(gold_usd.index).ffill()
    out = gold_usd.loc[fx.notna()].copy()
    for c in ("open", "high", "low", "close"):
        out[c] = out[c] / fx[fx.notna()]
    return _finish(out)


def fetch_gold() -> tuple[pd.DataFrame, str, list[str]]:
    """Essaie les sources gratuites dans l'ordre ; renvoie (données, source, journal des échecs)."""
    fails: list[str] = []
    try:
        df = fetch_stooq("xaueur")
        if len(df) > 2000:
            return df, "Stooq XAUEUR (spot)", fails
        fails.append(f"Stooq : seulement {len(df)} barres")
    except Exception as e:  # noqa: BLE001 — source externe, on consigne et on passe à la suivante
        fails.append(f"Stooq : {type(e).__name__}: {str(e)[:120]}")
    try:
        df = usd_to_eur(fetch_yahoo("GC=F"), fetch_yahoo("EURUSD=X"))
        return df, "Yahoo GC=F (contrat à terme le plus proche) / EURUSD=X", fails
    except Exception as e:  # noqa: BLE001
        fails.append(f"Yahoo : {type(e).__name__}: {str(e)[:120]}")
    raise RuntimeError("aucune source d'or gratuite disponible : " + " | ".join(fails))


def cross_check(gold: pd.DataFrame, other: pd.DataFrame) -> dict:
    """Écart des clôtures sur les dates communes (PAXG/EUR vs XAU/EUR)."""
    j = pd.concat([gold["close"], other["close"]], axis=1, keys=["xau", "o"]).dropna()
    if j.empty:
        return {"n": 0}
    rel = (j["o"] / j["xau"] - 1).abs()
    return {"n": int(len(j)), "median_gap": float(rel.median()), "max_gap": float(rel.max()),
            "n_gap_gt_3pct": int((rel > 0.03).sum())}


# --- Recherche -------------------------------------------------------------------------------

def _run(cfg: Config, params: dict, data: pd.DataFrame, start: str, end: str) -> dict | None:
    strat = TrendSMA(**params)
    s, e = pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC")
    seg = data[(data.index >= s) & (data.index <= e)]
    if len(seg) < 60:
        return None
    pre = data[data.index < seg.index[0]].iloc[-(strat.warmup - 1):]
    res = run_backtest(cfg, [strat], ASSET, pd.concat([pre, seg]))
    eq = res.equity[res.equity.index >= seg.index[0]]
    st = summarize(eq, res.final_state, cfg, periods_per_year=252)
    gross = (st["final_eur"] - st["initial_eur"]) + st["fees_eur"]
    bh = buy_and_hold(seg, cfg)
    return {"start": str(seg.index[0].date()), "end": str(seg.index[-1].date()), "n_days": len(seg),
            "stats": st, "gross_eur": gross,
            "buy_hold_return": float(bh.iloc[-1] / cfg.risk.initial_eur - 1), "buy_hold_mdd": max_drawdown(bh)}


def passes_validation(train: dict | None, val: dict | None) -> tuple[bool, list[str]]:
    why = []
    if not train or not val:
        return False, ["segment trop court"]
    for name, r in (("entraînement", train), ("validation", val)):
        st = r["stats"]
        if not st["net_return"] > 0:
            why.append(f"{name} : rendement net {st['net_return']:+.1%} ≤ 0")
        if not st["max_loss_eur"] < 7.0:
            why.append(f"{name} : perte max {st['max_loss_eur']:.2f} € ≥ 7 €")
        if st["suspended"]:
            why.append(f"{name} : suspension")
    if not val["stats"]["fees_eur"] < val["gross_eur"]:
        why.append(f"validation : frais {val['stats']['fees_eur']:.2f} € ≥ gain brut {val['gross_eur']:.2f} €")
    return not why, why


def run_gold(cfg: Config, data: pd.DataFrame, source: str = "") -> dict:
    rep = validate_ohlcv(data, max_jump=0.15)
    out: dict = {"asset": ASSET, "source": source, "protocol": {"segments": SEGMENTS, "test": TEST_SEGMENT,
                 "variants": VARIANTS}, "data": {"first": str(data.index[0].date()), "last": str(data.index[-1].date()),
                 "rows": len(data), "ok": rep.ok, "errors": rep.errors, "warnings": rep.warnings},
                 "variants": {}, "test": None, "verdict": "rejeté"}
    if not rep.ok:
        out["verdict"] = "données invalides"
        return out
    research = data[data.index < pd.Timestamp(FINAL_TEST_START, tz="UTC")]
    for name, params in VARIANTS.items():
        tr = _run(cfg, params, research, *SEGMENTS["entrainement"])
        va = _run(cfg, params, research, *SEGMENTS["validation"])
        ok, why = passes_validation(tr, va)
        out["variants"][name] = {"entrainement": tr, "validation": va, "passes": ok, "reasons": why}
    vals = [v["validation"]["stats"] for v in out["variants"].values() if v["validation"]]
    srs = [s["sr_period"] for s in vals if not math.isnan(s["sr_period"])]
    var = float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0
    for v in out["variants"].values():
        s = v["validation"]["stats"] if v["validation"] else None
        v["dsr"] = deflated_sharpe(s["sr_period"], s["n_obs"], s["skew"], s["kurtosis"], len(srs), var) if s else float("nan")
    out["sr0_period"] = expected_max_sharpe(len(srs), var)
    passing = [n for n, v in out["variants"].items() if v["passes"]]
    if not passing:
        out["verdict"] = "rejeté (aucune variante ne passe entraînement + validation ; test non exécuté)"
        return out
    chosen = max(passing, key=lambda n: out["variants"][n]["validation"]["stats"]["sr_period"])
    t = _run(cfg, VARIANTS[chosen], data, *TEST_SEGMENT)
    st = t["stats"]
    ok = st["net_return"] > 0 and st["max_loss_eur"] < 7.0 and not st["suspended"]
    out["test"] = {"variant": chosen, **t, "passes": ok}
    out["verdict"] = (f"test réussi ({chosen}) : candidat à un fantôme sur données postérieures au 2026-11-26"
                      if ok else f"rejeté au test ({chosen})")
    return out


def _p(x):
    return "—" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:+.1%}"


def to_markdown(res: dict) -> str:
    d = res["data"]
    L = ["# Recherche or (XAU/EUR) — simulation", "", f"Source : {res['source']}", "",
         f"Données : {d['first']} → {d['last']}, {d['rows']} barres, valide : {'oui' if d['ok'] else 'NON ' + str(d['errors'])}. "
         f"Avertissements : {'; '.join(d['warnings']) or '—'}", "",
         "| Variante | Segment | Période | Rendement net | Max DD | Perte max (€) | Allers-retours | Frais (€) | Gain brut (€) | Achat-conservation | DD achat-cons. |",
         "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    rows = []
    for n, v in res["variants"].items():
        for seg in ("entrainement", "validation"):
            rows.append((n, seg, v[seg]))
    if res.get("test"):
        rows.append((res["test"]["variant"], "TEST (une fois)", res["test"]))
    for n, seg, r in rows:
        if not r:
            L.append(f"| {n} | {seg} | trop court | | | | | | | | |")
            continue
        st = r["stats"]
        L.append(f"| {n} | {seg} | {r['start']} → {r['end']} | {_p(st['net_return'])} | {_p(st['max_drawdown'])} | "
                 f"{st['max_loss_eur']:.2f} | {st['n_round_trips']} | {st['fees_eur']:.2f} | {r['gross_eur']:.2f} | "
                 f"{_p(r['buy_hold_return'])} | {_p(r['buy_hold_mdd'])} |")
    L += ["", "| Variante | Passe la validation | Raisons | Sharpe déflaté (validation, 3 essais) |", "| --- | --- | --- | --- |"]
    for n, v in res["variants"].items():
        dsr = v["dsr"]
        L.append(f"| {n} | {'oui' if v['passes'] else 'non'} | {'; '.join(v['reasons']) or '—'} | "
                 f"{'—' if isinstance(dsr, float) and math.isnan(dsr) else f'{dsr:.1%}'} |")
    if res.get("cross_check"):
        L += ["", f"Contrôle croisé PAXG/EUR (Kraken) : {res['cross_check']}"]
    L += ["", f"**Verdict : {res['verdict']}**"]
    return "\n".join(L) + "\n"


def dump(res: dict) -> str:
    return json.dumps(res, indent=2, default=str, ensure_ascii=False)
