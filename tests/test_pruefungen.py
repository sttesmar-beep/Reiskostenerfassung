"""Prüfungen über mehrere Wochen: Überschneidungen (doppelt gezählte Tage)."""

from __future__ import annotations

from datetime import date

from reisekosten.pruefungen import fehlende_wochen, hinweise_fuer_jahr, ueberschneidung, ueberschneidungen
from tests.test_berechnung import aufenthalt


def test_ueberschneidung_erkannt() -> None:
    a = aufenthalt("2026-09-22T07:00", "2026-09-24T18:00", 1)
    b = aufenthalt("2026-09-24T08:00", "2026-09-25T18:00", 2)  # gleicher Tag, Zeiten überlappen
    assert ueberschneidung(b, [a]) == a
    assert ueberschneidungen([b, a]) == [(a, b)]


def test_direkt_aneinander_ist_erlaubt() -> None:
    a = aufenthalt("2026-09-22T07:00", "2026-09-24T18:00", 1)
    b = aufenthalt("2026-09-24T18:00", "2026-09-25T18:00", 2)  # Ankunft = nächste Abfahrt
    c = aufenthalt("2026-09-29T07:00", "2026-10-01T18:00", 3)
    assert ueberschneidung(b, [a, c]) is None
    assert ueberschneidungen([a, b, c]) == []


def test_eigene_woche_beim_aendern_zaehlt_nicht() -> None:
    a = aufenthalt("2026-09-22T07:00", "2026-09-24T18:00", 1)
    geaendert = aufenthalt("2026-09-22T06:00", "2026-09-24T19:00", 1)
    assert ueberschneidung(geaendert, [a]) is None


def test_eine_lange_woche_ueber_mehreren() -> None:
    lang = aufenthalt("2026-09-21T07:00", "2026-10-02T18:00", 1)
    b = aufenthalt("2026-09-22T07:00", "2026-09-24T18:00", 2)
    c = aufenthalt("2026-09-29T07:00", "2026-10-01T18:00", 3)
    assert ueberschneidungen([c, b, lang]) == [(lang, b), (lang, c)]


# --- fehlende Wochen -------------------------------------------------------------------------------

BEGINN = date(2026, 9, 15)  # Dienstag, KW 38


def test_fehlende_wochen_ab_beginn_bis_letzte_abgeschlossene() -> None:
    wochen = [
        aufenthalt("2026-09-15T07:00", "2026-09-17T18:00", 1),  # KW 38
        aufenthalt("2026-09-29T07:00", "2026-10-01T18:00", 2),  # KW 40
    ]
    heute = date(2026, 10, 14)  # Mittwoch KW 42: KW 42 läuft noch
    assert fehlende_wochen(wochen, BEGINN, 2026, heute, set()) == [date(2026, 9, 21), date(2026, 10, 5)]
    assert fehlende_wochen(wochen, BEGINN, 2026, heute, {date(2026, 9, 21)}) == [date(2026, 10, 5)]
    assert fehlende_wochen(wochen, None, 2026, heute, set()) == []  # ohne Beginn keine Aussage


def test_woche_ueber_sonntag_deckt_beide_wochen() -> None:
    wochen = [aufenthalt("2026-09-20T18:00", "2026-09-22T18:00", 1)]  # So KW 38 – Di KW 39
    assert fehlende_wochen(wochen, BEGINN, 2026, date(2026, 9, 28), set()) == []


def test_jahreswechsel_nach_iso_woche() -> None:
    heute = date(2027, 1, 13)
    alle_2026 = fehlende_wochen([], date(2026, 12, 14), 2026, heute, set())
    alle_2027 = fehlende_wochen([], date(2026, 12, 14), 2027, heute, set())
    assert alle_2026 == [date(2026, 12, 14), date(2026, 12, 21), date(2026, 12, 28)]  # KW 53/2026
    assert alle_2027 == [date(2027, 1, 4)]


def test_hinweise_fuer_jahr() -> None:
    a = aufenthalt("2026-09-15T07:00", "2026-09-17T18:00", 1)
    b = aufenthalt("2026-09-16T07:00", "2026-09-18T18:00", 2)
    texte = hinweise_fuer_jahr([a, b], BEGINN, 2026, date(2026, 10, 1), set())
    assert any("überschneiden sich" in t and "Di 15.09.2026" in t for t in texte)
    assert any("1 Kalenderwoche(n) ohne Aufenthalt" in t and "KW 39" in t for t in texte)
