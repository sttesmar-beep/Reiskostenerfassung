"""Monatsdiagramm: nur Geometrie, Beträge unverändert aus der Monatszeile; Grenzfälle leer, klein."""

from __future__ import annotations

from decimal import Decimal as D

from reisekosten.berechnung import Monatszeile
from reisekosten.diagramm import ARTEN, HOEHE, monatsdiagramm


def zeile(
    monat: int, v: str = "0", f: str = "0", u: str = "0", w: str = "0", e: str = "0", h: str = "0"
) -> Monatszeile:
    return Monatszeile(monat, D(v), D(f), D(u), D(w), D(e), D(h))


def test_nichts_darzustellen() -> None:
    assert monatsdiagramm([]) is None
    assert monatsdiagramm([zeile(9), zeile(10)]) is None  # nur Nullen


def test_saeulen_proportional_und_im_bild() -> None:
    d = monatsdiagramm([zeile(9, "100", "50", "250"), zeile(10, "200", "100", "500", "40.50")])
    assert d is not None
    sep, okt = d.saeulen
    assert [s.monat for s in d.saeulen] == [9, 10]
    assert sep.summe == D("400") and okt.summe == D("840.50")  # Summe aus berechnung.py
    assert [t.art for t in okt.teile] == [a for a, _ in ARTEN][:4]  # Reihenfolge = Legende
    assert [t.art for t in sep.teile] == ["verpflegung", "fahrten", "unterkunft"]  # Null-Teile fehlen
    for s in d.saeulen:
        assert 0 <= s.oben < d.grundlinie <= HOEHE
        unten = d.grundlinie
        for t in s.teile:  # von unten nach oben, ohne Überlappung, mit Lücke
            assert t.y + t.hoehe <= unten + 0.01
            unten = t.y
        assert abs(s.teile[0].y + s.teile[0].hoehe - d.grundlinie) < 0.01  # steht auf der Grundlinie
    # doppelte Unterkunft → (fast) doppelte Höhe (Lücke 2 px abgezogen)
    assert abs(okt.teile[2].hoehe + 2 - 2 * (sep.teile[2].hoehe + 2)) < 0.1
    assert sep.x + sep.breite < okt.x


def test_runde_hilfslinien() -> None:
    d = monatsdiagramm([zeile(1, "1234.56")])
    assert d is not None
    werte = [linie.wert for linie in d.linien]
    assert werte[0] == 0 and werte == sorted(werte)
    assert 3 <= len(werte) <= 6
    schritt = werte[1]
    assert all(w % schritt == 0 for w in werte)
    assert schritt.normalize() in {D(s).normalize() for s in ("250", "500", "200", "100", "1000")}
    assert werte[-1] >= D("1234.56")


def test_kleiner_teil_bleibt_sichtbar_und_erstattung_wird_gemeldet() -> None:
    d = monatsdiagramm([zeile(3, "0.01", "0", "900", "0", "50")])
    assert d is not None
    assert d.saeulen[0].teile[0].hoehe >= 1
    assert d.saeulen[0].summe == D("850.01")
    assert d.mit_erstattung
    d2 = monatsdiagramm([zeile(3, "10")])
    assert d2 is not None and not d2.mit_erstattung


def test_euro_ganz_kaufmaennisch_gerundet() -> None:
    from reisekosten.eingaben import euro_ganz

    assert euro_ganz(D("1487.50")) == "1.488"
    assert euro_ganz(D("2.50")) == "3"  # nicht Banker-Rundung
    assert euro_ganz(D("1234567.49")) == "1.234.567"
    assert euro_ganz(D("0")) == "0"


def test_homeoffice_als_fuenfte_art() -> None:
    d = monatsdiagramm([zeile(11, "0", "300", "720", h="60")])
    assert d is not None
    assert [t.art for t in d.saeulen[0].teile] == ["fahrten", "unterkunft", "homeoffice"]
    assert d.saeulen[0].summe == D("1080")
