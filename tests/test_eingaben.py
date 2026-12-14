from datetime import date, datetime
from decimal import Decimal as D

import pytest

from reisekosten import eingaben
from reisekosten.eingaben import Ungueltig


@pytest.mark.parametrize(
    ("text", "erwartet"),
    [
        ("166,95", "166.95"),
        ("1.234,56", "1234.56"),
        ("1234.56", "1234.56"),
        (" 12 € ", "12.00"),
        ("0", "0.00"),
        ("100000", "100000.00"),
        ("4.899,00", "4899.00"),
    ],
)
def test_betrag(text: str, erwartet: str) -> None:
    assert eingaben.betrag(text, "B") == D(erwartet)


@pytest.mark.parametrize("text", ["-1", "abc", "1,234", "NaN", "Infinity", "100000,01", "1e3x", "12,345"])
def test_betrag_abgelehnt(text: str) -> None:
    with pytest.raises(Ungueltig):
        eingaben.betrag(text, "B")


def test_leerer_betrag() -> None:
    assert eingaben.betrag("", "B", leer_erlaubt=True) is None
    with pytest.raises(Ungueltig):
        eingaben.pflichtbetrag(" ", "B")


def test_ganzzahl_und_datum() -> None:
    assert eingaben.ganzzahl("", "x") is None
    assert eingaben.ganzzahl(" 7 ", "x") == 7
    for falsch in ("-1", "1.5", "x", "10001"):
        with pytest.raises(Ungueltig):
            eingaben.ganzzahl(falsch, "x")
    assert eingaben.datum("2026-02-28", "d") == date(2026, 2, 28)
    for falsch in ("2026-02-30", "1999-12-31", "31.12.2026"):
        with pytest.raises(Ungueltig):
            eingaben.datum(falsch, "d")


def test_zeitpunkt() -> None:
    assert eingaben.zeitpunkt("2026-09-21T07:30", "z") == datetime.fromisoformat("2026-09-21T07:30")
    for falsch in ("", "2026-09-21", "2026-09-21T07:30+02:00", "kaputt"):
        with pytest.raises(Ungueltig):
            eingaben.zeitpunkt(falsch, "z")


def test_text() -> None:
    assert eingaben.text("  ibis 'Süd' \"; %_ ", "t") == "ibis 'Süd' \"; %_"
    with pytest.raises(Ungueltig):
        eingaben.text("a" * 501, "t")
    with pytest.raises(Ungueltig):
        eingaben.text("a\x00b", "t")


def test_anzeige() -> None:
    assert eingaben.euro(D("1234.5")) == "1.234,50 €"
    assert eingaben.euro(D("-5.6")) == "-5,60 €"
    assert eingaben.euro(None) == ""
    assert eingaben.zahl_de(D("166.95")) == "166,95"
    assert eingaben.wochentag(date(2026, 9, 22)) == "Di"
