"""Symbole (Inline-SVG) und Glas-Stil: nur bekannte Namen, CSP-tauglich, Export bleibt schlicht."""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

import pytest

from reisekosten import symbole
from reisekosten.seiten import rendere

VORLAGEN = Path(str(files("reisekosten").joinpath("vorlagen")))


def _verwendete_namen() -> set[str]:
    namen: set[str] = set()
    for datei in VORLAGEN.glob("*.html"):
        text = datei.read_text("utf-8")
        namen |= set(re.findall(r'symbol\("([a-z]+)"', text))
        namen |= set(re.findall(r'else "([a-z]+)"\)', text))  # symbol("a" if x else "b")
        if datei.name == "basis.html":  # Menü: (ziel, vorlagen, text, symbol, haupt)
            namen |= set(re.findall(r', "([a-z]+)", (?:true|false)\)', text))
        if datei.name == "system.html":  # Darstellung: (wert, text, symbol)
            namen |= set(re.findall(r'\("[a-z]+", "\w+", "([a-z]+)"\)', text))
    return namen


def test_alle_verwendeten_symbole_gibt_es() -> None:
    namen = _verwendete_namen()
    assert len(namen) >= 15, namen  # Menü (8) + Überschriften/Knöpfe
    assert namen <= symbole.NAMEN, namen - symbole.NAMEN


@pytest.mark.parametrize("name", sorted(symbole.NAMEN))
def test_symbol_ist_csp_tauglich(name: str) -> None:
    svg = str(symbole.symbol(name))
    assert svg.startswith('<svg class="symbol" viewBox="0 0 24 24" aria-hidden="true"')
    assert svg.endswith("</svg>")
    for verboten in ("style", "script", "data:", "href", "on"):  # kein Inline-Stil, kein Skript, kein Verweis
        assert not re.search(rf"\b{verboten}\w*\s*=", svg), verboten


def test_unbekannt_und_klasse() -> None:
    with pytest.raises(KeyError):
        symbole.symbol("gibtsnicht")
    assert 'class="symbol gross"' in str(symbole.symbol("zug", "gross"))
    for falsch in ('x" onload="1', "A B", "<"):
        with pytest.raises(ValueError):
            symbole.symbol("zug", falsch)


def test_glas_nur_in_der_app() -> None:
    """Export (eingebettetes CSS, kein Menü) bekommt die Klasse „app“ nicht – dort greift kein Glas."""
    app = rendere("fehler.html", titel="Test", meldung="x", basis="/r", aktiv="fehler.html")
    export = rendere("fehler.html", titel="Test", meldung="x", basis="/r", export=True, stil="", aktiv="")
    assert '<body class="app"' in app
    assert 'class="app"' not in export
    css = Path(str(files("reisekosten").joinpath("statisch", "stil.css"))).read_text("utf-8")
    # Jede Regel mit Weichzeichner gehört zur App (nicht zum Export)
    for regel in re.findall(r"([^{}]*)\{[^{}]*backdrop-filter", css):
        assert "body.app" in regel or "@media" in regel or "@supports" in regel, regel


EMOJI = re.compile("[\u2600-\u27bf\U0001f300-\U0001faff]")


def test_keine_emoji_in_vorlagen() -> None:
    """Projektregel: Status zeigen eigene Symbole (einheitlich, hell/dunkel, ohne Emoji-Schrift)."""
    funde = {
        datei.name: EMOJI.findall(datei.read_text("utf-8"))
        for datei in VORLAGEN.glob("*.html")
        if EMOJI.search(datei.read_text("utf-8"))
    }
    assert funde == {}


def test_status_symbole_haben_farbe_in_hell_und_dunkel() -> None:
    css = files("reisekosten").joinpath("statisch", "stil.css").read_text("utf-8")
    for klasse in ("gut", "warn", "schlecht", "neutral", "frei"):
        assert f".symbol.{klasse} {{ color:" in css, klasse
        assert f':root[data-thema="dunkel"] body.app .symbol.{klasse} {{ color:' in css, klasse
