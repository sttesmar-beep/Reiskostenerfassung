"""Texterkennung (OCR) für Fotos und gescannte PDFs – mit erfundenen Rechnungen (BL-02)."""

from __future__ import annotations

import subprocess
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reisekosten import texterkennung
from reisekosten.berechnung import Positionsart as P
from reisekosten.rechnung import Vorschlag, lies_datei, text_aus_pdf
from tests import rechnungen
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto

DESIGN = rechnungen.DESIGN.splitlines()
KETTE = rechnungen.KETTE.splitlines()


@pytest.fixture(autouse=True)
def _leerer_zwischenspeicher() -> Iterator[None]:
    texterkennung._speicher.clear()
    yield
    texterkennung._speicher.clear()


def _arten(v: Vorschlag) -> dict[P, D]:
    return {p.art: p.betrag for p in v.positionen}


def test_programme_installiert() -> None:
    """Server, Container und CI brauchen tesseract (mit Deutsch) und pdftoppm."""
    assert texterkennung.verfuegbar()
    sprachen = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, check=True)  # noqa: S607
    assert "deu" in sprachen.stdout.split()


@pytest.mark.parametrize("dpi", [200, 300])  # 200 dpi: „7 90,12“ wird zu „790,12“ (wie auf dem Server)
def test_foto_wird_gelesen(dpi: int) -> None:
    v = lies_datei(rechnungen._seitenbild(DESIGN, "png", dpi), "image/png")
    assert _arten(v) == {P.UEBERNACHTUNG: D("90.12")}
    assert (v.anreise, v.abreise) == (date(2026, 11, 3), date(2026, 11, 5))
    assert "Texterkennung" in v.hinweise[0]


def test_scan_pdf_wird_gelesen() -> None:
    pdf = rechnungen.scan_pdf(KETTE)
    assert text_aus_pdf(pdf).strip() == ""  # wirklich nur ein Bild
    v = lies_datei(pdf, "application/pdf")
    assert (v.anreise, v.abreise) == (date(2026, 9, 21), date(2026, 9, 24))
    assert _arten(v) == {P.UEBERNACHTUNG: D("166.95"), P.FRUEHSTUECK: D("40.50"), P.CITY_TAX: D("6.00")}
    assert v.gesamt == D("213.45")


def test_text_pdf_braucht_keine_texterkennung(monkeypatch: pytest.MonkeyPatch) -> None:
    def verboten(*_: object) -> str:
        raise AssertionError("Texterkennung nicht nötig")

    monkeypatch.setattr(texterkennung, "text_erkennen", verboten)
    v = lies_datei(rechnungen.pdf_mit_text(DESIGN), "application/pdf")
    assert _arten(v) == {P.UEBERNACHTUNG: D("90.12")}
    assert not any("Texterkennung" in h for h in v.hinweise)


def test_ohne_programme_nur_hinweis(monkeypatch: pytest.MonkeyPatch) -> None:
    bild = rechnungen.foto_png(DESIGN)
    monkeypatch.setenv("PATH", "/nicht/vorhanden")
    assert not texterkennung.verfuegbar()
    v = lies_datei(bild, "image/png")
    assert v.positionen == []
    assert any("keine Texterkennung" in h for h in v.hinweise)
    assert texterkennung.text_erkennen(b"\x89PNG\r\n\x1a\n", "image/png") == ""


def test_heic_nur_hinweis() -> None:
    v = lies_datei(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 50, "image/heic")
    assert v.positionen == []
    assert any("HEIC" in h for h in v.hinweise)
    assert texterkennung.text_erkennen(b"egal", "image/heic") == ""


@pytest.mark.parametrize(
    ("inhalt", "mime"),
    [
        (b"\x89PNG\r\n\x1a\n" + b"kaputt" * 100, "image/png"),
        (b"\xff\xd8\xff" + b"\x00" * 10, "image/jpeg"),
        (b"RIFF\x00\x00\x00\x00WEBP", "image/webp"),
        (b"%PDF-1.4\nkaputt", "application/pdf"),
        (b"", "image/png"),
    ],
)
def test_kaputte_dateien_ohne_absturz(inhalt: bytes, mime: str) -> None:
    v = lies_datei(inhalt, mime)
    assert v.positionen == []
    assert v.hinweise


def test_zeitlimit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(texterkennung, "ZEITLIMIT", 0.001)
    assert texterkennung.text_erkennen(rechnungen.foto_png(DESIGN), "image/png") == ""
    assert texterkennung._speicher == {}  # Fehlschlag wird nicht gemerkt


def test_zwischenspeicher(monkeypatch: pytest.MonkeyPatch) -> None:
    bild = rechnungen.foto_png(DESIGN)
    erster = texterkennung.text_erkennen(bild, "image/png")
    assert "90,12" in erster

    def verboten(*_: object) -> str:
        raise AssertionError("hätte den Zwischenspeicher nutzen sollen")

    monkeypatch.setattr(texterkennung, "_erkenne", verboten)
    assert texterkennung.text_erkennen(bild, "image/png") == erster
    monkeypatch.setattr(texterkennung, "MAX_ZWISCHENSPEICHER", 0)
    texterkennung._speicher.clear()
    with pytest.raises(AssertionError):
        texterkennung.text_erkennen(bild, "image/png")


def test_keine_temporaeren_dateien_bleiben(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", None)
    texterkennung.text_erkennen(rechnungen.scan_pdf(DESIGN), "application/pdf")
    assert list(tmp_path.iterdir()) == []


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    mit_konto(tmp_path)
    testclient = client(erzeuge_app(tmp_path))
    assert anmelden(testclient) == 303
    return testclient


def test_foto_hochladen_fuellt_formular(c: TestClient) -> None:
    antwort = c.post("/rechnungen", files={"datei": ("foto.png", rechnungen.foto_png(DESIGN), "image/png")})
    assert antwort.status_code == 303
    seite = c.get(antwort.headers["location"].removeprefix("/reisekosten")).text
    assert "Per Texterkennung gelesen" in seite
    assert 'value="2026-11-03T' in seite
    assert "90,12" in seite
