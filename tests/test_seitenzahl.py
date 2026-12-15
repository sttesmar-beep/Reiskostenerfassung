"""Mehrseitige PDFs: Text-PDFs bis 30 Seiten, Scans bis 3 Seiten auslesen; darüber ein Hinweis."""

from __future__ import annotations

import re

import pytest

from reisekosten import rechnung, texterkennung
from reisekosten.rechnung import lies_datei, text_aus_pdf
from tests import rechnungen

RECHNUNG = ["Hotel Probe", "Anreise 03.11.2026 Abreise 05.11.2026", "2 Übernachtung 90,12"]


def _text_pdf(seiten: int) -> bytes:
    return rechnungen.mehrseitig(
        [rechnungen.pdf_mit_text([f"MARKE SEITE {n}"]) for n in range(1, seiten + 1)]
    )


def _marken(text: str) -> list[int]:
    return sorted(int(m) for m in re.findall(r"MARKE SEITE (\d+)", text))


def test_grenzen() -> None:
    assert rechnung.MAX_SEITEN == 30
    assert texterkennung.MAX_SEITEN == 3


def test_text_pdf_bis_30_seiten_ohne_hinweis() -> None:
    pdf = _text_pdf(30)
    assert _marken(text_aus_pdf(pdf)) == list(range(1, 31))
    v = lies_datei(pdf, "application/pdf")
    assert not any("Seiten" in h for h in v.hinweise)


def test_text_pdf_ueber_30_seiten_mit_hinweis() -> None:
    pdf = _text_pdf(31)
    assert _marken(text_aus_pdf(pdf)) == list(range(1, 31))
    v = lies_datei(pdf, "application/pdf")
    assert "Das PDF hat 31 Seiten – ausgelesen wurden nur die ersten 30." in " ".join(v.hinweise)


def _scan(seiten: int, monkeypatch: pytest.MonkeyPatch) -> rechnung.Vorschlag:
    # Inhalt der Texterkennung ist hier egal (eigene Tests); nur die Seitenzahl zählt
    monkeypatch.setattr(texterkennung, "verfuegbar", lambda: True)
    monkeypatch.setattr(texterkennung, "text_erkennen", lambda *_: "\n".join(RECHNUNG))
    seite = rechnungen.scan_pdf(["leer"])
    return lies_datei(rechnungen.mehrseitig([seite] * seiten), "application/pdf")


def test_scan_bis_3_seiten_ohne_hinweis(monkeypatch: pytest.MonkeyPatch) -> None:
    v = _scan(3, monkeypatch)
    assert not any("Seiten" in h for h in v.hinweise)


def test_scan_ueber_3_seiten_mit_hinweis(monkeypatch: pytest.MonkeyPatch) -> None:
    v = _scan(4, monkeypatch)
    assert "Texterkennung" in v.hinweise[0]
    assert "Das PDF hat 4 Seiten – ausgelesen wurden nur die ersten 3." in " ".join(v.hinweise)


def test_kaputtes_pdf_ohne_seitenhinweis() -> None:
    v = lies_datei(b"%PDF-1.4 kaputt", "application/pdf")
    assert not any("ausgelesen wurden nur" in h for h in v.hinweise)
