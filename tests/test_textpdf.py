"""Text als einfaches PDF (für Mails ohne Anhang): Text bleibt lesbar, auch über mehrere Seiten."""

from __future__ import annotations

from reisekosten import rechnung, textpdf
from tests.testdaten import GEMEINE_TEXTE


def test_text_bleibt_lesbar() -> None:
    zeilen = ["Ärger (mit) Klammern \\ und € 1.234,56", "Lumière – „Anführung“", *GEMEINE_TEXTE]
    pdf = textpdf.pdf_aus_text("Betreff: Test 🛄", "\n".join(zeilen))
    assert pdf.startswith(b"%PDF-1.4")
    text = rechnung.text_aus_pdf(pdf)
    assert "Betreff: Test" in text and "🛄" not in text  # nicht darstellbare Zeichen fallen weg
    assert "Ärger (mit) Klammern \\ und € 1.234,56" in text
    assert "Lumière – „Anführung“" in text


def test_lange_zeilen_und_viele_seiten() -> None:
    lang = "Wort " * 60
    pdf = textpdf.pdf_aus_text("", "\n".join([lang, *(f"Zeile {i}" for i in range(200))]))
    text = rechnung.text_aus_pdf(pdf)
    assert "Zeile 0" in text and "Zeile 199" in text
    assert max(len(z) for z in text.splitlines()) <= textpdf.ZEICHEN_JE_ZEILE + 1
    assert pdf.count(b"/Type /Page ") >= 4


def test_leer() -> None:
    assert "kein Text" in rechnung.text_aus_pdf(textpdf.pdf_aus_text("", ""))
