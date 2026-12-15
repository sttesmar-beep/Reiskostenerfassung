"""Kostenübersicht: nur tatsächlich gezahlte Beträge (keine Steuerwerte), nach Wochen und Monaten."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D
from typing import Any

from reisekosten.berechnung import (
    Aufenthalt,
    Belegposition,
    Positionsart,
    Stand,
    kostenuebersicht,
)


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
    k = kostenuebersicht([a], 2026)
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
    (w,) = kostenuebersicht([a], 2026).wochen
    assert w.zimmer == D("200.00")  # keine Kürzung um Frühstückspauschale (das ist nur Steuer)
    assert w.erstattung == D("50.00")
    assert w.summe == D("150.00")


def test_woche_ohne_hotelrechnung_hat_keinen_durchschnitt() -> None:
    a = woche("2026-10-06T06:00", "2026-10-08T18:00", 1)
    (w,) = kostenuebersicht([a], 2026).wochen
    assert w.summe == D("0.00")
    assert w.zimmer_je_nacht is None
    assert w.alles_je_nacht is None


def test_monate_nach_anreise_mit_durchschnitt_nur_ueber_wochen_mit_rechnung() -> None:
    wochen = [
        woche("2026-09-29T06:00", "2026-10-01T18:00", 1, (U, "100.00"), (C, "4.00")),  # Anreise September
        woche("2026-10-06T06:00", "2026-10-09T18:00", 2, (U, "270.00")),  # 3 Nächte
        woche("2026-10-13T06:00", "2026-10-15T18:00", 3),  # ohne Rechnung: zählt nicht im Schnitt
    ]
    k = kostenuebersicht(wochen, 2026)
    sep, okt = k.monate
    assert (sep.monat, sep.wochen, sep.naechte, sep.summe) == (date(2026, 9, 1), 1, 2, D("104.00"))
    assert (okt.monat, okt.wochen, okt.naechte, okt.summe) == (date(2026, 10, 1), 2, 5, D("270.00"))
    assert okt.zimmer_je_nacht == D("90.00")  # 270 / 3, nicht / 5
    assert okt.alles_je_nacht == D("90.00")
    assert k.jahr.summe == D("374.00")
    assert k.jahr.zimmer_je_nacht == D("74.00")  # 370 / 5


def test_gebuchte_wochen_getrennt() -> None:
    """„Gebucht“ hängt am Stand, nicht am Datum: auch eine vergangene Woche ohne Rechnung ist offen."""
    G = Stand.GEBUCHT
    wochen = [
        woche("2026-11-10T06:00", "2026-11-12T18:00", 1, (U, "100.00")),
        woche("2026-11-15T06:00", "2026-11-17T18:00", 2, (U, "120.00"), stand=G),  # vorbei, Rechnung fehlt
        woche("2026-11-17T06:00", "2026-11-19T18:00", 3, (U, "140.00"), stand=G),
        woche("2026-12-01T06:00", "2026-12-03T18:00", 4, (U, "160.00")),  # Vorauszahlung: abgerechnet
    ]
    k = kostenuebersicht(wochen, 2026)
    assert [w.geplant for w in k.wochen] == [False, True, True, False]
    nov, dez = k.monate
    assert (nov.summe, nov.geplant) == (D("360.00"), D("260.00"))
    assert (dez.summe, dez.geplant) == (D("160.00"), D("0.00"))
    assert (k.jahr.summe, k.jahr.geplant) == (D("520.00"), D("260.00"))
    assert k.jahr.bisher == D("260.00")


def test_nur_wochen_des_jahres_nach_anreise_sortiert() -> None:
    wochen = [
        woche("2027-01-05T06:00", "2027-01-07T18:00", 3, (U, "1")),
        woche("2026-12-29T06:00", "2027-01-01T18:00", 2, (U, "2")),  # Jahreswechsel: zählt zu 2026
        woche("2026-12-01T06:00", "2026-12-03T18:00", 1, (U, "3")),
    ]
    k = kostenuebersicht(wochen, 2026)
    assert [w.aufenthalt.id for w in k.wochen] == [1, 2]
    assert [m.monat for m in k.monate] == [date(2026, 12, 1)]
    assert kostenuebersicht(wochen, 2027).jahr.summe == D("1")


def test_leeres_jahr() -> None:
    k = kostenuebersicht([], 2026)
    assert k.wochen == () and k.monate == ()
    assert k.jahr.summe == D("0.00") and k.jahr.zimmer_je_nacht is None


def test_gegenprobe_kosten_und_steuer_aus_denselben_positionen() -> None:
    """Kosten-Seite und Steuer lesen dieselben Positionen: je Woche ergibt das Gezahlte abzüglich Frühstück
    (UK-01) und Frühstückskürzung bei „inkl.“ (UK-02) genau die angesetzte Unterkunft; Sonstiges und
    Erstattung stimmen überein; gebuchte Wochen fehlen in der Steuer, aber nicht in den Kosten."""
    from reisekosten.berechnung import Grunddaten, Postenart, abgerechnet, berechne
    from reisekosten.steuersaetze import saetze
    from tests.testdaten import zufall

    rng = zufall()
    wochen = []
    for nr in range(1, 30):  # alle Anreisen in 2026 (bis 25.12.)
        an = date(2026, 9, 15) + timedelta(days=7 * (nr - 1) // 2)
        naechte = rng.randint(1, 3)
        positionen = tuple(
            Belegposition(art, D(rng.randint(0, 20000)) / 100, naechte if art == UF else 0)
            for art in rng.sample([U, UF, F, C, S], rng.randint(0, 4))
        )
        wochen.append(
            Aufenthalt(
                id=nr,
                anreise=datetime.combine(an, datetime.min.time()).replace(hour=7),
                abreise=datetime.combine(an + timedelta(days=naechte), datetime.min.time()).replace(hour=18),
                positionen=positionen,
                erstattung_arbeitgeber=D(rng.randint(0, 3000)) / 100,
                stand=Stand.GEBUCHT if rng.random() < 0.3 else Stand.ABGERECHNET,
            )
        )
    g = Grunddaten(dhf_beginn=date(2026, 9, 15), km_familienheimfahrt=390, km_arbeitsweg=2)
    steuer = berechne(abgerechnet(wochen), g)
    kosten = {w.aufenthalt.id: w for w in kostenuebersicht(wochen, 2026).wochen}
    assert set(kosten) == {a.id for a in wochen}  # Kosten zeigen alle, auch gebuchte
    for a in wochen:
        w = kosten[a.id]
        posten = [p for p in steuer.posten if p.aufenthalt_id == a.id]
        summe = {art: sum((p.betrag for p in posten if p.art == art), D("0.00")) for art in Postenart}
        if a.stand == Stand.GEBUCHT:
            assert posten == []
            assert w.geplant
            continue
        kuerzung_uf = sum(
            (
                min(p.betrag, p.naechte * saetze(2026).kuerzung_fruehstueck)
                for p in a.positionen
                if p.art == UF
            ),
            D("0.00"),
        )
        assert summe[Postenart.UNTERKUNFT] == w.zimmer + w.city_tax - kuerzung_uf
        assert summe[Postenart.WEITERE] == w.sonstiges
        assert -summe[Postenart.ERSTATTUNG] == w.erstattung
        assert w.summe == w.zimmer + w.fruehstueck + w.city_tax + w.sonstiges - w.erstattung
