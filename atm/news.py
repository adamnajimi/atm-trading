"""Veille d'informations officielles gratuites (flux RSS/Atom publics).

Sécurité :
- Le contenu externe est une DONNÉE, jamais une instruction. Aucun texte d'un flux n'est exécuté,
  interprété comme commande ou transmis à un ordre. Une information ne déclenche jamais un trade.
- Liste blanche de sources ; le lien de chaque article doit appartenir au domaine de sa source.
- Texte nettoyé (HTML retiré, longueur bornée) ; formulations typiques d'injection de prompt signalées.
- Taille de flux bornée ; XML analysé par la bibliothèque standard (expat protège contre l'expansion
  d'entités en chaîne depuis la version 2.4.1).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

SOURCES = {  # vérifier chaque URL au premier run (journal du workflow)
    "bce": {"name": "BCE — communiqués", "url": "https://www.ecb.europa.eu/rss/press.html", "domain": "ecb.europa.eu", "fiabilite": "officielle"},
    "fed": {"name": "Fed — communiqués", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "domain": "federalreserve.gov", "fiabilite": "officielle"},
    "esma": {"name": "ESMA — actualités", "url": "https://www.esma.europa.eu/rss.xml", "domain": "esma.europa.eu", "fiabilite": "officielle"},
}
MAX_BYTES = 2_000_000
MAX_TEXT = 500
INJECTION = re.compile(
    r"(ignore (all |the )?(previous|prior|above) (instructions|prompts?)|system prompt|you are now|"
    r"disregard (the )?(rules|instructions)|act as|<\s*script|api[_ -]?key|password|"
    r"ignore(z)? (les|toutes les) instructions|tu es maintenant)", re.I)
KEYWORDS = re.compile(r"(interest rate|monetary policy|taux|politique monétaire|FOMC|inflation|crypto|bitcoin|MiCA|stablecoin)", re.I)
_TAG = re.compile(r"<[^>]+>")


def clean(text: str | None) -> str:
    t = html.unescape(_TAG.sub(" ", text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t[:MAX_TEXT]


def _date(s: str | None) -> str | None:
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            d = None
            for fmt in ("%a, %d/%m/%Y - %H:%M", "%d/%m/%Y - %H:%M", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y"):
                try:
                    d = datetime.strptime(s, fmt)
                    break
                except ValueError:
                    continue
            if d is None:
                return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat()


def parse_feed(xml_bytes: bytes, source_id: str) -> list[dict]:
    """Analyse RSS 2.0 ou Atom. Renvoie des éléments vérifiés et nettoyés."""
    if len(xml_bytes) > MAX_BYTES:
        raise ValueError("flux trop volumineux")
    if b"<!ENTITY" in xml_bytes[:5000]:
        raise ValueError("flux refusé : déclaration d'entités")
    src = SOURCES[source_id]
    root = ET.fromstring(xml_bytes)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    raw = []
    for it in root.iter("item"):
        raw.append((it.findtext("title"), it.findtext("link"), it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"),
                    it.findtext("description")))
    for it in root.iter("{http://www.w3.org/2005/Atom}entry"):
        link = it.find("a:link", ns)
        raw.append((it.findtext("a:title", namespaces=ns), link.get("href") if link is not None else None,
                    it.findtext("a:updated", namespaces=ns) or it.findtext("a:published", namespaces=ns),
                    it.findtext("a:summary", namespaces=ns)))
    out = []
    for title, link, date, summary in raw:
        title, summary, link = clean(title), clean(summary), (link or "").strip()
        host = urlparse(link).hostname or ""
        checks = {
            "domaine_ok": host == src["domain"] or host.endswith("." + src["domain"]),
            "date_ok": _date(date) is not None,
            "injection_suspecte": bool(INJECTION.search(title + " " + summary)),
        }
        out.append({
            "id": hashlib.sha1((source_id + link + title).encode()).hexdigest()[:16],
            "source": source_id, "fiabilite": src["fiabilite"], "titre": title, "resume": summary, "lien": link,
            "publie_le": _date(date), "pertinent": bool(KEYWORDS.search(title + " " + summary)),
            "verifications": checks, "date_brute": clean(date)[:60],
            "statut": "verifie" if checks["domaine_ok"] and checks["date_ok"] and not checks["injection_suspecte"] else "rejete",
        })
    return out


def collect(path: str | Path, fetch=None) -> dict:
    """Télécharge chaque source et ajoute les nouveaux éléments à state/news.jsonl.
    Une source en panne n'empêche pas les autres."""
    if fetch is None:
        from urllib.request import Request, urlopen

        def fetch(url):
            with urlopen(Request(url, headers={"User-Agent": "atm-research/1.0"}), timeout=20) as r:
                return r.read(MAX_BYTES + 1)
    p = Path(path)
    seen = set()
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                seen.add(json.loads(line)["id"])
            except (json.JSONDecodeError, KeyError):
                continue
    summary = {"nouveaux": 0, "rejetes": 0, "erreurs": {}}
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        for sid, src in SOURCES.items():
            try:
                items = parse_feed(fetch(src["url"]), sid)
            except Exception as e:  # noqa: BLE001 - une source ne bloque jamais les autres
                summary["erreurs"][sid] = f"{type(e).__name__}: {str(e)[:200]}"
                continue
            for it in items:
                if it["id"] in seen:
                    continue
                seen.add(it["id"])
                it["collecte_le"] = datetime.now(timezone.utc).isoformat()
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
                summary["nouveaux"] += 1
                summary["rejetes"] += it["statut"] == "rejete"
    return summary
