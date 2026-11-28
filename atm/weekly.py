"""Revue hebdomadaire automatique, en Python (aucun quota Claude).

Lit uniquement les fichiers du dépôt (événements, rapports, états) et écrit state/weekly/AAAA-Wss.md.
Elle constate ; elle ne modifie aucun paramètre ni aucune limite.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .events import read_events

PROMOTION = {"jours_min": 60, "allers_retours_min": 10}  # critères figés dans docs/RESEARCH_LOG.md


def _since(spec_since: str | None, today) -> int:
    try:
        return (today - datetime.fromisoformat(spec_since).date()).days + 1
    except (TypeError, ValueError):
        return 0


def review(root: str | Path = ".", now: datetime | None = None, shadow_specs: dict | None = None) -> tuple[str, str]:
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    start = now - timedelta(days=7)
    evs = [e for e in read_events(root / "state" / "events.jsonl") if e.get("ts", "") >= start.isoformat()]
    year, week, _ = now.isocalendar()
    name = f"{year}-W{week:02d}"
    reports = sorted(p.stem for p in (root / "state" / "reports").glob("*.md") if p.stem >= start.date().isoformat())
    decisions = Counter((e["task"].split(" ")[0], e["result"].get("action")) for e in evs if e["type"] == "decision" and e.get("result"))
    states = {}
    for e in evs:
        if e["type"] == "etat":
            states[e["task"]] = e["result"]
    orders = [e for e in evs if e["type"] == "ordre_fictif"]
    incidents = [e for e in evs if e["status"] == "erreur"]
    news = [e for e in evs if e["agent"] == "veille"]
    def _ret(st):
        if not st or not st.get("initial_eur"):
            return None
        return st["equity_eur"] / st["initial_eur"] - 1
    main_ret = _ret(states.get("principal"))

    L = [f"# Revue hebdomadaire {name} (simulation)", "",
         f"Période : {start.date()} → {now.date()}. Générée automatiquement par `python -m atm.cli weekly`, sans Claude.", "",
         "## Fonctionnement", "",
         f"- Cycles enregistrés : {len(reports)} sur 7 jours attendus ({', '.join(reports) or 'aucun'})",
         f"- Incidents : {len(incidents)}" + ("".join(f"\n  - {e['ts'][:16]} {e['agent']} : {'; '.join(e['errors'])[:200]}" for e in incidents[-10:])),
         f"- Collectes de veille officielle : {len(news)}", "",
         "## Portefeuilles fictifs (dernier état connu)", "",
         "| Portefeuille | Valeur | Frais | Ordres cumulés | Distance avant l'arrêt | Suspendu | Jours d'évaluation | Critères de promotion |",
         "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for label, s in states.items():
        if label == "principal":
            crit = "référence"
            days = "—"
        else:
            d = _since((shadow_specs or {}).get(label, {}).get("since"), now.date())
            days = str(d)
            ok_days = d >= PROMOTION["jours_min"]
            rt = s.get("n_trades", 0) // 2
            r = _ret(s)
            beats = main_ret is not None and r is not None and r > main_ret  # en rendement, capitaux différents
            crit = (f"jours {'✓' if ok_days else '✗'} ({d}/{PROMOTION['jours_min']}), "
                    f"allers-retours {'✓' if rt >= PROMOTION['allers_retours_min'] else '✗'} ({rt}/{PROMOTION['allers_retours_min']}), "
                    f"rendement > principal {'✓' if beats else '✗'}")
        L.append(f"| {label} | {s.get('equity_eur', 0):.2f} € | {s.get('fees_eur', 0):.2f} € | {s.get('n_trades', 0)} | "
                 f"{s.get('distance_to_stop_eur', 0):.2f} € | {'oui' if s.get('suspended') else 'non'} | {days} | {crit} |")
    if not states:
        L.append("| — | aucune donnée | | | | | | |")
    L += ["", "## Décisions de la semaine", ""]
    L += [f"- {pf} : {act} × {n}" for (pf, act), n in sorted(decisions.items())] or ["- aucune"]
    L += ["", f"## Ordres fictifs : {len(orders)}", ""]
    L += [f"- {e['ts'][:10]} {e['task']} : {e['result'].get('side')} {e['result'].get('notional_eur') or e['result'].get('quantity')}" for e in orders] or ["- aucun"]
    L += ["", "## À regarder", "",
          "- Un cycle manquant = vérifier les créneaux GitHub Actions." if len(reports) < 7 else "- Tous les cycles ont tourné.",
          "- Aucune promotion n'est possible avant 60 jours d'évaluation et 10 allers-retours (règle figée).", ""]
    return name, "\n".join(L)


def write(root: str | Path = ".", shadow_specs: dict | None = None, now: datetime | None = None) -> Path:
    name, text = review(root, now, shadow_specs)
    out = Path(root) / "state" / "weekly" / f"{name}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return out
