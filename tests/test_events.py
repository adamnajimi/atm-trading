import pytest

from atm.events import emit, read_events, span


def test_span_records_success_and_error(tmp_path):
    p = tmp_path / "ev.jsonl"
    with span(p, "donnees", "telechargement", "x") as sp:
        sp.result = {"api_key": "abc", "n": 3}
    with pytest.raises(RuntimeError):
        with span(p, "donnees", "telechargement", "y"):
            raise RuntimeError("panne")
    a, b = read_events(p)
    assert a["status"] == "termine" and a["result"]["api_key"] == "***"  # jamais de secret
    assert b["status"] == "erreur" and "panne" in b["errors"][0]


def test_bad_status_and_corrupt_line(tmp_path):
    p = tmp_path / "ev.jsonl"
    with pytest.raises(ValueError):
        emit(p, "a", "t", "x", "en_cours_invente")
    emit(p, "a", "t", "x", "termine")
    with open(p, "a") as f:
        f.write("{abîmé\n")
    assert len(read_events(p)) == 1


def test_dashboard_without_data(tmp_path):
    from atm.dashboard import build
    page = build(tmp_path)
    assert "aucun" in page and "<script" in page


def test_virtual_office_rooms(tmp_path):
    from atm.dashboard import build
    from atm.events import emit
    emit(tmp_path / "state" / "events.jsonl", "risque", "verdict", "principal BTC/EUR", "termine", run_id="r1")
    page = build(tmp_path)
    assert "Virtual Office" in page and "Gestion des risques" in page and "Rejouer le dernier cycle" in page


def test_weekly_review_from_real_events(tmp_path):
    from datetime import datetime, timezone
    from atm.events import emit
    from atm.weekly import write
    ev = tmp_path / "state" / "events.jsonl"
    emit(ev, "strategie:trend_sma", "decision", "principal BTC/EUR", "termine", {"action": "NO_TRADE"})
    emit(ev, "portefeuille", "etat", "principal", "termine", {"initial_eur": 20.0, "equity_eur": 20.0, "fees_eur": 0, "distance_to_stop_eur": 7,
         "positions": {}, "suspended": False, "n_trades": 0})
    emit(ev, "portefeuille", "etat", "trend_sma_cap50", "termine", {"initial_eur": 50.0, "equity_eur": 51.0, "fees_eur": 0, "distance_to_stop_eur": 12,
         "positions": {}, "suspended": False, "n_trades": 0})
    emit(ev, "donnees", "telechargement", "BTC", "erreur", errors=["panne"])
    text = write(tmp_path, {"trend_sma_cap50": {"since": "2026-11-28"}}).read_text(encoding="utf-8")
    assert "Revue hebdomadaire" in text and "trend_sma_cap50" in text and "Incidents : 1" in text
    assert "principal : NO_TRADE × 1" in text and "rendement > principal ✓" in text
