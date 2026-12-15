"""Buchungsbestätigungen von Booking.com auslesen (für Planung und Woche) – erfundene Testdaten (BL-02)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from reisekosten import rechnung, textpdf
from reisekosten.berechnung import Positionsart
from tests.rechnungen import BOOKING, BOOKING_INKL


def _arten(v: rechnung.Vorschlag) -> list[tuple[Positionsart, Decimal]]:
    return [(p.art, p.betrag) for p in v.positionen]


def test_booking_bestaetigung() -> None:  # UK-03, UK-05
    v = rechnung.lies_rechnung(BOOKING)
    assert v.hotel == 'Hotel Beispielhof "Am Fluss" & Söhne by XY'
    assert (v.anreise, v.abreise) == (date(2027, 3, 9), date(2027, 3, 11))
    assert v.personen == 1
    # Zimmer + ausgewiesene Mehrwertsteuer = Übernachtung; Übernachtungssteuer = City Tax
    assert _arten(v) == [
        (Positionsart.UEBERNACHTUNG, Decimal("126.26")),
        (Positionsart.CITY_TAX, Decimal("4.00")),
    ]
    assert v.gesamt == Decimal("130.26") and v.summe == v.gesamt
    assert v.notiz == "Booking.com 1234567890 – kostenlos stornierbar bis 07.03.2027 23:59"
    assert v.buchung and v.storno_bis == datetime.fromisoformat("2027-03-07T23:59")
    assert any("Buchungsbestätigung" in h and "Rechnung" in h for h in v.hinweise)
    assert any("Frühstück nicht im Preis" in h for h in v.hinweise)
    assert any("vor Ort" in h and "4,00" in h for h in v.hinweise)
    assert not any("nicht erkannt" in h for h in v.hinweise)


def test_booking_inkl_fruehstueck_und_mwst_enthalten() -> None:  # UK-02
    v = rechnung.lies_rechnung(BOOKING_INKL)
    assert _arten(v) == [
        (Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK, Decimal("1118.00")),
        (Positionsart.CITY_TAX, Decimal("4.00")),
    ]
    assert v.positionen[0].naechte == 2
    assert v.summe == v.gesamt == Decimal("1122.00")


def test_booking_ueber_pdf() -> None:
    """Weg in der App: Mailtext → PDF → Text aus dem PDF → Vorschlag."""
    v = rechnung.lies_datei(textpdf.pdf_aus_text("Betreff: Buchung bestätigt", BOOKING), "application/pdf")
    assert v.hotel == 'Hotel Beispielhof "Am Fluss" & Söhne by XY'
    assert (v.anreise, v.abreise) == (date(2027, 3, 9), date(2027, 3, 11))
    assert v.summe == Decimal("130.26")


def test_booking_unvollstaendig_ohne_absturz() -> None:
    teil = BOOKING.split("Preisangaben")[0]
    v = rechnung.lies_rechnung(teil)
    assert (v.anreise, v.abreise) == (date(2027, 3, 9), date(2027, 3, 11))
    assert v.positionen == []
    assert any("Keine Kostenpositionen" in h for h in v.hinweise)
    kaputt = BOOKING.replace("9. März 2027", "31. Februar 2027")
    assert rechnung.lies_rechnung(kaputt).anreise is None


def test_andere_texte_unveraendert() -> None:
    """Ohne die Merkmale von Booking.com bleibt es beim allgemeinen Leser."""
    v = rechnung.lies_rechnung(BOOKING.replace("Booking.com", "Portal"))
    assert v.notiz == ""
    assert not v.buchung and v.storno_bis is None


def test_booking_unmoegliche_stornozeit() -> None:
    v = rechnung.lies_rechnung(BOOKING.replace("bis um 23:59 Uhr", "bis um 25:61 Uhr"))
    assert v.storno_bis is None  # Notiz übernimmt den Text, die Frist bleibt leer
