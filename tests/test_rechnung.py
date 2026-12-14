"""Hotelrechnung auslesen (Vorschlag) – mit erfundenen Rechnungen."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reisekosten.berechnung import Positionsart as P
from reisekosten.rechnung import lies_rechnung, text_aus_pdf
from tests import rechnungen
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto
from tests.testdaten import GEMEINE_TEXTE


def _arten(text: str) -> dict[P, D]:
    return {p.art: p.betrag for p in lies_rechnung(text).positionen}


def test_kettenhotel_je_nacht() -> None:
    v = lies_rechnung(rechnungen.KETTE)
    assert v.hotel == "ibis budget Musterstadt Ost"
    assert (v.anreise, v.abreise, v.naechte) == (date(2026, 9, 21), date(2026, 9, 24), 3)
    assert _arten(rechnungen.KETTE) == {
        P.UEBERNACHTUNG: D("166.95"),
        P.FRUEHSTUECK: D("40.50"),
        P.CITY_TAX: D("6.00"),
    }
    assert v.gesamt == v.summe == D("213.45")  # Zahlungszeile und Summen nicht doppelt
    assert v.hinweise == []


def test_designhotel_betrag_in_folgezeile_und_personen() -> None:  # UK-04
    v = lies_rechnung(rechnungen.DESIGN)
    assert v.hotel == "Bliss Design Hotel"
    assert (v.anreise, v.abreise) == (date(2026, 11, 3), date(2026, 11, 5))
    assert _arten(rechnungen.DESIGN) == {P.UEBERNACHTUNG: D("90.12")}  # nicht 45,06 pro Nacht
    assert v.personen == 2
    assert any("UK-04" in h for h in v.hinweise)
    assert "Max Muster" not in v.hotel


def test_nur_city_tax() -> None:  # UK-03, UK-05
    v = lies_rechnung(rechnungen.NUR_CITY_TAX)
    assert _arten(rechnungen.NUR_CITY_TAX) == {P.CITY_TAX: D("4.00")}
    assert (v.anreise, v.abreise) == (date(2026, 12, 1), date(2026, 12, 3))


def test_inkl_fruehstueck_parken_minibar_jahreswechsel() -> None:  # UK-01, UK-02
    v = lies_rechnung(rechnungen.GEMEIN)
    assert (v.anreise, v.abreise) == (date(2026, 12, 29), date(2027, 1, 2))
    assert [(p.art, p.betrag, p.naechte) for p in v.positionen] == [
        (P.UEBERNACHTUNG_INKL_FRUEHSTUECK, D("1040.00"), 4),
        (P.SONSTIGES, D("60.00"), 0),
    ]
    assert v.gesamt == D("1112.50")
    hinweise = " ".join(v.hinweise)
    assert "Minibar" in hinweise  # privat, nicht übernommen
    assert "Differenz 12,50" in hinweise


@pytest.mark.parametrize("text", ["", "   \n\n", "Nur Werbung ohne Zahlen", *GEMEINE_TEXTE])
def test_unbrauchbarer_text_ohne_absturz(text: str) -> None:
    v = lies_rechnung(text)
    assert v.positionen == []
    assert v.hinweise


def test_kaputte_pdfs_liefern_leeren_text() -> None:
    for kaputt in (b"", b"%PDF-1.4\nnichts", b"\x00" * 100, rechnungen.pdf_mit_text(["x"])[:50]):
        assert text_aus_pdf(kaputt) == ""


def test_pdf_text_wird_gelesen() -> None:
    pdf = rechnungen.pdf_mit_text(rechnungen.KETTE.splitlines())
    v = lies_rechnung(text_aus_pdf(pdf))
    assert v.summe == D("213.45")
    assert v.anreise == date(2026, 9, 21)


# --- Ablauf in der App ------------------------------------------------------------------------------


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    mit_konto(tmp_path)
    testclient = client(erzeuge_app(tmp_path))
    assert anmelden(testclient) == 303
    return testclient


def _hochladen(c: TestClient, text: str, name: str = "rechnung.pdf") -> int:
    pdf = rechnungen.pdf_mit_text(text.splitlines())
    antwort = c.post("/rechnungen", files={"datei": (name, pdf, "application/pdf")})
    assert antwort.status_code == 303, antwort.text
    treffer = re.search(r"/entwuerfe/(\d+)$", antwort.headers["location"])
    assert treffer
    return int(treffer.group(1))


def test_woche_aus_rechnung_anlegen(c: TestClient, tmp_path: Path) -> None:
    nr = _hochladen(c, rechnungen.KETTE)
    seite = c.get(f"/entwuerfe/{nr}").text
    assert 'value="2026-09-21T' in seite
    assert 'value="ibis budget Musterstadt Ost"' in seite
    assert 'value="166,95"' in seite
    assert "Uhrzeiten stehen nicht auf der Rechnung" in seite
    assert "rechnung.pdf" in c.get("/").text  # nicht verloren, solange nicht angelegt
    formular = {
        "anreise": "2026-09-21T06:00",
        "abreise": "2026-09-24T20:00",
        "unterkunft": "ibis budget Musterstadt Ost",
        "familienheimfahrt": "1",
        "gestellt_fruehstueck": "0",
        "gestellt_mittag_abend": "0",
        "entwurf": str(nr),
        "pos_ok_0": "1", "pos_art_0": "uebernachtung", "pos_betrag_0": "166,95",
        "pos_ok_1": "1", "pos_art_1": "fruehstueck", "pos_betrag_1": "40,50",
        "pos_art_2": "city_tax", "pos_betrag_2": "6,00",  # abgewählt
    }  # fmt: skip
    antwort = c.post("/aufenthalte", data=formular)
    assert antwort.status_code == 303
    woche = c.get(antwort.headers["location"].removeprefix("/reisekosten")).text
    assert "166,95 €" in woche and "40,50 €" in woche
    assert "City Tax / Beherbergungsabgabe</td>" not in woche
    assert "rechnung.pdf" in woche  # Beleg der Woche zugeordnet
    assert "Hochgeladene Rechnungen ohne Woche" not in c.get("/").text
    assert c.get(f"/entwuerfe/{nr}").status_code == 404
    assert len([p for p in (tmp_path / "belege").rglob("*.pdf")]) == 1


def test_fehler_im_vorschlag_speichert_nichts(c: TestClient) -> None:
    nr = _hochladen(c, rechnungen.DESIGN)
    formular = {
        "anreise": "2026-11-03T06:00", "abreise": "2026-11-05T20:00", "gestellt_fruehstueck": "0",
        "gestellt_mittag_abend": "0", "entwurf": str(nr),
        "pos_ok_0": "1", "pos_art_0": "uebernachtung", "pos_betrag_0": "-5",
    }  # fmt: skip
    antwort = c.post("/aufenthalte", data=formular)
    assert antwort.status_code == 400
    assert 'value="-5"' in antwort.text  # Eingabe bleibt stehen
    assert "Noch keine Aufenthalte" in c.get("/?jahr=2026").text
    assert c.get(f"/entwuerfe/{nr}").status_code == 200


def test_rechnung_verwerfen(c: TestClient, tmp_path: Path) -> None:
    nr = _hochladen(c, rechnungen.DESIGN)
    assert c.post(f"/entwuerfe/{nr}/loeschen").status_code == 303
    assert not [p for p in (tmp_path / "belege").rglob("*.pdf")]


def test_foto_wird_gespeichert_aber_nicht_gelesen(c: TestClient) -> None:
    from reisekosten.pwa import icon_png

    antwort = c.post("/rechnungen", files={"datei": ("foto.png", icon_png(16), "image/png")})
    assert antwort.status_code == 303
    assert (
        "Fotos werden noch nicht ausgelesen"
        in c.get(antwort.headers["location"].removeprefix("/reisekosten")).text
    )


def test_falscher_dateityp(c: TestClient) -> None:
    antwort = c.post("/rechnungen", files={"datei": ("x.pdf", b"MZ kein pdf", "application/pdf")})
    assert antwort.status_code == 400
    assert "Nur PDF, JPEG, PNG" in antwort.text


def test_kosten_aus_vorhandenem_beleg(c: TestClient) -> None:
    woche = {
        "anreise": "2026-12-01T06:00", "abreise": "2026-12-03T20:00", "familienheimfahrt": "1",
        "gestellt_fruehstueck": "0", "gestellt_mittag_abend": "0",
    }  # fmt: skip
    nr = int(c.post("/aufenthalte", data=woche).headers["location"].rsplit("/", 1)[1])
    pdf = rechnungen.pdf_mit_text(rechnungen.NUR_CITY_TAX.splitlines())
    c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("citytax.pdf", pdf, "application/pdf")})
    assert "Kosten auslesen" in c.get(f"/aufenthalte/{nr}").text
    vorschlag = c.get("/belege/1/auslesen").text
    assert 'value="4,00"' in vorschlag
    assert "richtige Woche" not in vorschlag  # Daten passen
    daten = {"pos_ok_0": "1", "pos_art_0": "city_tax", "pos_betrag_0": "4,00"}
    assert c.post(f"/aufenthalte/{nr}/positionen/mehrere", data=daten).status_code == 303
    assert "4,00 €" in c.get(f"/aufenthalte/{nr}").text


def test_zusammengezaehlte_zeilen_benannt() -> None:
    texte = {p.art: p.text for p in lies_rechnung(rechnungen.KETTE).positionen}
    assert texte[P.UEBERNACHTUNG].startswith("3 Zeilen zusammengezählt")
    assert texte[P.FRUEHSTUECK].startswith("6 Zeilen zusammengezählt")
