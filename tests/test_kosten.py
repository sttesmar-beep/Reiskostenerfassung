"""Kostenübersicht: nur tatsächlich gezahlte Beträge (keine Steuerwerte), nach Wochen und Monaten."""

from datetime import date, datetime
from decimal import Decimal as D
from typing import Any

from reisekosten.berechnung import (
    Aufenthalt,
    Belegposition,
    Positionsart,
    kostenuebersicht,
)

HEUTE = date(2026, 11, 15)


def woche(anreise: str, abreise: str, nr: int, *pos: tuple[Positionsart, str], **weitere: Any) -> Aufenthalt:
    return Aufenthalt(
        id=nr,
        anreise=datetime.fromisoformat(anreise),
        abreise=datetime.fromisoformat(abreise),
        positionen=tuple(Belegposition(art, D(betrag), naechte=2) for art, betrag in pos),
        **weitere,
    )


U, UF, F, C, S = (
    Positionsart.UEBERNACHTUNG,
    Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK,
    Positionsart.FRUEHSTUECK,
    Positionsart.CITY_TAX,
    Positionsart.SONSTIGES,
)


def test_woche_alle_gezahlten_positionen_ohne_steuerkuerzung() -> None:
    a = woche("2026-09-22T06:00", "2026-09-24T18:00", 1, (U, "166.95"), (F, "40.50"), (C, "6.00"), (S, "3"))
    k = kostenuebersicht([a], 2026, HEUTE)
    (w,) = k.wochen
    assert (w.naechte, w.zimmer, w.fruehstueck, w.city_tax, w.sonstiges) == (
        2,
        D("166.95"),
        D("40.50"),
        D("6.00"),
        D("3"),
    )
    assert w.summe == D("216.45")  # Frühstück zählt mit – es wurde bezahlt
    assert w.zimmer_je_nacht == D("83.48")  # 83,475 kaufmännisch gerundet
    assert w.alles_je_nacht == D("108.23")  # 108,225
    assert not w.geplant


def test_inkl_fruehstueck_voll_als_zimmer_und_erstattung_abgezogen() -> None:
    a = woche("2026-10-06T06:00", "2026-10-08T18:00", 1, (UF, "200.00"), erstattung_arbeitgeber=D("50.00"))
    (w,) = kostenuebersicht([a], 2026, HEUTE).wochen
    assert w.zimmer == D("200.00")  # keine Kürzung um Frühstückspauschale (das ist nur Steuer)
    assert w.erstattung == D("50.00")
    assert w.summe == D("150.00")


def test_woche_ohne_hotelrechnung_hat_keinen_durchschnitt() -> None:
    a = woche("2026-10-06T06:00", "2026-10-08T18:00", 1)
    (w,) = kostenuebersicht([a], 2026, HEUTE).wochen
    assert w.summe == D("0.00")
    assert w.zimmer_je_nacht is None
    assert w.alles_je_nacht is None


def test_monate_nach_anreise_mit_durchschnitt_nur_ueber_wochen_mit_rechnung() -> None:
    wochen = [
        woche("2026-09-29T06:00", "2026-10-01T18:00", 1, (U, "100.00"), (C, "4.00")),  # Anreise September
        woche("2026-10-06T06:00", "2026-10-09T18:00", 2, (U, "270.00")),  # 3 Nächte
        woche("2026-10-13T06:00", "2026-10-15T18:00", 3),  # ohne Rechnung: zählt nicht im Schnitt
    ]
    k = kostenuebersicht(wochen, 2026, HEUTE)
    sep, okt = k.monate
    assert (sep.monat, sep.wochen, sep.naechte, sep.summe) == (date(2026, 9, 1), 1, 2, D("104.00"))
    assert (okt.monat, okt.wochen, okt.naechte, okt.summe) == (date(2026, 10, 1), 2, 5, D("270.00"))
    assert okt.zimmer_je_nacht == D("90.00")  # 270 / 3, nicht / 5
    assert okt.alles_je_nacht == D("90.00")
    assert k.jahr.summe == D("374.00")
    assert k.jahr.zimmer_je_nacht == D("74.00")  # 370 / 5


def test_geplante_buchungen_getrennt() -> None:
    wochen = [
        woche("2026-11-10T06:00", "2026-11-12T18:00", 1, (U, "100.00")),
        woche("2026-11-15T06:00", "2026-11-17T18:00", 2, (U, "120.00")),  # Anreise heute: nicht geplant
        woche("2026-11-17T06:00", "2026-11-19T18:00", 3, (U, "140.00")),  # Zukunft: geplant
        woche("2026-12-01T06:00", "2026-12-03T18:00", 4, (U, "160.00")),
    ]
    k = kostenuebersicht(wochen, 2026, HEUTE)
    assert [w.geplant for w in k.wochen] == [False, False, True, True]
    nov, dez = k.monate
    assert (nov.summe, nov.geplant) == (D("360.00"), D("140.00"))
    assert (dez.summe, dez.geplant) == (D("160.00"), D("160.00"))
    assert (k.jahr.summe, k.jahr.geplant) == (D("520.00"), D("300.00"))
    assert k.jahr.bisher == D("220.00")


def test_nur_wochen_des_jahres_nach_anreise_sortiert() -> None:
    wochen = [
        woche("2027-01-05T06:00", "2027-01-07T18:00", 3, (U, "1")),
        woche("2026-12-29T06:00", "2027-01-01T18:00", 2, (U, "2")),  # Jahreswechsel: zählt zu 2026
        woche("2026-12-01T06:00", "2026-12-03T18:00", 1, (U, "3")),
    ]
    k = kostenuebersicht(wochen, 2026, HEUTE)
    assert [w.aufenthalt.id for w in k.wochen] == [1, 2]
    assert [m.monat for m in k.monate] == [date(2026, 12, 1)]
    assert kostenuebersicht(wochen, 2027, HEUTE).jahr.summe == D("1")


def test_leeres_jahr() -> None:
    k = kostenuebersicht([], 2026, HEUTE)
    assert k.wochen == () and k.monate == ()
    assert k.jahr.summe == D("0.00") and k.jahr.zimmer_je_nacht is None
