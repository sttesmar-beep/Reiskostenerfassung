"""Sprechende Belegnamen für ZIP und Einzel-Download (reisekosten.belegnamen)."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal

from reisekosten.belegnamen import belegnamen, dateiname, namensteil
from reisekosten.berechnung import Aufenthalt, BahnCard, Belegposition, Positionsart
from reisekosten.speicher import Beleg

P = Positionsart
UK = "1_Doppelte-Haushaltsfuehrung/Unterkunft/2027-KW01_2027-01-05_bis_01-06_"


def _beleg(nr: int, woche: int | None = 1, karte: int | None = None, endung: str = "pdf", **x: bool) -> Beleg:
    return Beleg(
        nr, woche, karte, f"belege/2027/{nr:032x}.{endung}", "egal.pdf", "application/pdf", 1, "x", **x
    )


def _woche(
    *positionen: tuple[P, str, int | None],
    anreise: str = "2027-01-05T07:30",
    abreise: str = "2027-01-06T17:00",
    hotel: str = "Hotel Mainblick",
) -> Aufenthalt:
    return Aufenthalt(
        id=1,
        anreise=datetime.fromisoformat(anreise),
        abreise=datetime.fromisoformat(abreise),
        unterkunft_name=hotel,
        positionen=tuple(Belegposition(art, Decimal(b), beleg_id=beleg) for art, b, beleg in positionen),
    )


def test_name_mit_kalenderwoche_art_unterkunft_und_betrag() -> None:
    woche = _woche((P.UEBERNACHTUNG, "89.00", 1), (P.FRUEHSTUECK, "14.50", 1), (P.CITY_TAX, "2.50", 2))
    namen = belegnamen([_beleg(2), _beleg(1)], [woche], [])
    assert namen == {
        1: UK + "Unterkunft_Hotel-Mainblick_103,50EUR.pdf",
        2: UK + "City-Tax_Hotel-Mainblick_2,50EUR.pdf",
    }


def test_von_hand_erfasste_positionen_zaehlen_nicht_zum_beleg() -> None:
    woche = _woche((P.UEBERNACHTUNG, "89.00", None))
    assert belegnamen([_beleg(1)], [woche], [])[1].endswith("_Rechnung_Hotel-Mainblick.pdf")


def test_sonstiges_und_buchung_in_eigenen_ordnern() -> None:
    woche = _woche((P.SONSTIGES, "12.00", 1), (P.UEBERNACHTUNG, "95.00", 2))
    namen = belegnamen([_beleg(1), _beleg(2, buchung=True)], [woche], [])
    assert (
        namen[1] == "1_Doppelte-Haushaltsfuehrung/Sonstige-Kosten/"
        "2027-KW01_2027-01-05_bis_01-06_Sonstiges_Hotel-Mainblick_12,00EUR.pdf"
    )
    # Buchungsbestätigung: kein Zahlungsbeleg, ohne Betrag, nicht zu WISO hochladen
    assert (
        namen[2]
        == "Nur-Nachweis_Buchungsbestaetigungen/2027-KW01_2027-01-05_bis_01-06_Buchung_Hotel-Mainblick.pdf"
    )


def test_gleiche_namen_bekommen_zusatz_nach_beleg_id() -> None:
    namen = belegnamen([_beleg(9, endung="PNG"), _beleg(3), _beleg(5)], [_woche()], [])
    assert [dateiname(namen[n]) for n in (3, 5, 9)] == [
        "2027-KW01_2027-01-05_bis_01-06_Rechnung_Hotel-Mainblick.pdf",
        "2027-KW01_2027-01-05_bis_01-06_Rechnung_Hotel-Mainblick_2.pdf",
        "2027-KW01_2027-01-05_bis_01-06_Rechnung_Hotel-Mainblick_3.png",  # Endung klein
    ]


def test_iso_kalenderwoche_am_jahreswechsel() -> None:
    """Anreise 29.12.2026 liegt in KW 53 des ISO-Jahres 2026, Abreise im neuen Jahr mit vollem Datum."""
    woche = _woche(anreise="2026-12-29T07:00", abreise="2027-01-02T12:00")
    assert dateiname(belegnamen([_beleg(1)], [woche], [])[1]).startswith(
        "2026-KW53_2026-12-29_bis_2027-01-02_Rechnung"
    )
    # 01.01.2027 (Freitag) gehört noch zur KW 53/2026, Montag 04.01.2027 ist KW 01/2027
    neujahr = _woche(anreise="2027-01-01T07:00", abreise="2027-01-01T20:00")
    assert dateiname(belegnamen([_beleg(1)], [neujahr], [])[1]).startswith("2026-KW53_2027-01-01_bis_01-01")


def test_gemeine_unterkunftsnamen() -> None:
    assert namensteil('Hôtel <Ä&%\'_;> "Straße" ../..') == "Hotel-Ae-Strasse"
    assert namensteil("Ünterkunft am Römer – Zimmer 12/3", 20) == "Uenterkunft-am-Roeme"
    assert namensteil("'%_;\"") == ""
    woche = _woche(hotel="'%_;")  # nichts Brauchbares übrig → Teil entfällt
    assert dateiname(belegnamen([_beleg(1)], [woche], [])[1]) == "2027-KW01_2027-01-05_bis_01-06_Rechnung.pdf"


def test_nur_sichere_zeichen_und_laenge() -> None:
    woche = _woche((P.UEBERNACHTUNG, "1234.5", 1), hotel="Ä" * 200 + " &/\\:*?")
    name = dateiname(belegnamen([_beleg(1)], [woche], [])[1])
    assert re.fullmatch(r"[A-Za-z0-9_.,-]+", name)
    assert len(name) <= 100
    assert name.endswith("_1.234,50EUR.pdf")


def test_bahncard() -> None:
    karte = BahnCard(date(2026, 9, 12), Decimal("4899"), True, id=4)
    benannt = BahnCard(date(2027, 9, 14), Decimal("4999"), True, id=5, bezeichnung="BahnCard 100 2. Klasse")
    namen = belegnamen([_beleg(1, None, 4), _beleg(2, None, 5)], [], [karte, benannt])
    assert namen[1] == "BahnCard/2026-KW37_2026-09-12_BahnCard-100_4.899,00EUR.pdf"
    assert namen[2] == "BahnCard/2027-KW37_2027-09-14_BahnCard-100-2-Klasse_4.999,00EUR.pdf"


def test_beleg_ohne_bekannte_woche_oder_karte_fehlt() -> None:
    assert belegnamen([_beleg(1, 7), _beleg(2, None, 8)], [_woche()], []) == {}
