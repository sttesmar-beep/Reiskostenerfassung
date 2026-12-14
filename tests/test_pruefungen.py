"""Prüfungen über mehrere Wochen: Überschneidungen (doppelt gezählte Tage)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

from reisekosten.berechnung import Aufenthalt, Belegposition, Positionsart
from reisekosten.pruefungen import (
    Wochenstatus,
    fehlende_wochen,
    hinweise_fuer_jahr,
    kalenderbalken,
    planung,
    ueberschneidung,
    ueberschneidungen,
)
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


# --- Planung über mehrere Monate -------------------------------------------------------------------


def _mit_hotel(a: Aufenthalt, betrag: str = "150.00") -> Aufenthalt:
    return replace(a, positionen=(Belegposition(Positionsart.UEBERNACHTUNG, D(betrag)),))


def test_planung_status_je_woche() -> None:
    heute = date(2026, 12, 14)
    gebucht = _mit_hotel(aufenthalt("2026-12-15T07:00", "2026-12-17T18:00", 1))
    ohne_preis = aufenthalt("2026-12-22T07:00", "2026-12-24T18:00", 2)
    frei = {date(2026, 12, 28): "Urlaub", date(2026, 12, 15): "falsch"}  # 15.12. ist kein Montag
    wochen = planung([ohne_preis, gebucht], frei, beginn=None, heute=heute, monate=2)
    status = {w.montag: w.status for w in wochen}
    assert status[date(2026, 12, 14)] == Wochenstatus.GEBUCHT
    assert status[date(2026, 12, 21)] == Wochenstatus.OHNE_PREIS
    assert status[date(2026, 12, 28)] == Wochenstatus.FREI
    assert status[date(2027, 1, 4)] == Wochenstatus.FEHLT
    w = next(w for w in wochen if w.montag == date(2026, 12, 28))
    assert w.grund == "Urlaub"
    assert next(w for w in wochen if w.montag == date(2026, 12, 14)).aufenthalte == (gebucht,)


def test_planung_zeitraum_nach_donnerstag_der_woche() -> None:
    # Dezember 2026: 1.12. ist Dienstag → Woche ab 30.11. (Donnerstag 3.12.) gehört zum Dezember.
    wochen = planung([], {}, beginn=None, heute=date(2026, 12, 14), monate=3)
    assert wochen[0].montag == date(2026, 11, 30) and wochen[0].monat == date(2026, 12, 1)
    assert wochen[-1].montag == date(2027, 2, 22)  # Donnerstag 25.02.; ab 01.03. gehört zum März
    # Januar 2027: 1.1. ist Freitag → Woche 28.12. (Do 31.12.) bleibt im Dezember
    assert next(w for w in wochen if w.montag == date(2026, 12, 28)).monat == date(2026, 12, 1)
    assert [w.montag.weekday() for w in wochen] == [0] * len(wochen)
    assert len({w.montag for w in wochen}) == len(wochen) == 13


def test_planung_ab_beginn_und_lange_woche_belegt_zwei_wochen() -> None:
    lang = _mit_hotel(aufenthalt("2026-09-17T07:00", "2026-09-23T18:00", 1))  # Do → Mi der Folgewoche
    wochen = planung([lang], {}, beginn=date(2026, 9, 15), heute=date(2026, 9, 20), monate=2)
    assert [w.montag for w in wochen][:2] == [date(2026, 9, 14), date(2026, 9, 21)]  # vor dem 14.09. nichts
    assert [w.status for w in wochen][:2] == [Wochenstatus.GEBUCHT, Wochenstatus.GEBUCHT]
    assert wochen[2].status == Wochenstatus.FEHLT


def test_planung_aufenthalt_schlaegt_bestaetigung() -> None:
    a = aufenthalt("2027-01-05T07:00", "2027-01-07T18:00", 1)
    (w,) = [
        w
        for w in planung([a], {date(2027, 1, 4): "Urlaub"}, None, date(2027, 1, 1), 1)
        if w.montag == date(2027, 1, 4)
    ]
    assert w.status == Wochenstatus.OHNE_PREIS


# --- Kalenderansicht: Balken je Woche --------------------------------------------------------------


def test_kalenderbalken_aufenthalte_frei_und_fehlt() -> None:
    heute = date(2026, 12, 14)
    lang = aufenthalt("2026-12-10T07:00", "2026-12-15T18:00", 1)  # Do → Di der Folgewoche, ohne Preis
    gebucht = _mit_hotel(aufenthalt("2026-12-16T07:00", "2026-12-17T18:00", 2))
    wochen = planung([gebucht, lang], {date(2026, 12, 21): "Urlaub"}, None, heute, 1)
    balken = {w.montag: kalenderbalken(w, heute) for w in wochen}
    assert [(b.von, b.bis, b.art, b.aufenthalt) for b in balken[date(2026, 12, 7)]] == [
        (3, 6, Wochenstatus.OHNE_PREIS, lang)  # abgeschnitten am Sonntag
    ]
    assert [(b.von, b.bis, b.art) for b in balken[date(2026, 12, 14)]] == [
        (0, 1, Wochenstatus.OHNE_PREIS),  # Fortsetzung bis Dienstag
        (2, 3, Wochenstatus.GEBUCHT),
    ]
    (frei,) = balken[date(2026, 12, 21)]
    assert (frei.von, frei.bis, frei.art, frei.text) == (0, 6, Wochenstatus.FREI, "Urlaub")
    (fehlt,) = balken[date(2026, 11, 30)]
    assert (fehlt.von, fehlt.bis, fehlt.art) == (0, 6, Wochenstatus.FEHLT)


def test_planung_ab_einem_anderen_monat() -> None:
    wochen = planung([], {}, beginn=None, heute=date(2026, 12, 14), monate=1, ab=date(2027, 3, 1))
    assert wochen[0].montag == date(2027, 3, 1) and wochen[-1].montag == date(
        2027, 3, 22
    )  # 29.03.: Do im April
    assert {w.monat for w in wochen} == {date(2027, 3, 1)}
