from pathlib import Path

import pytest

from reisekosten.einstellungen import EinstellungsFehler, lade_einstellungen


def test_standardwerte() -> None:
    e = lade_einstellungen({})
    assert e.pfad_praefix == "/reisekosten"
    assert e.datenverzeichnis == Path("daten")
    assert e.log_level == "INFO"


def test_pfade_per_umgebung_umlenkbar(tmp_path: Path) -> None:
    e = lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(tmp_path)})
    assert e.datenverzeichnis == tmp_path


@pytest.mark.parametrize(
    ("eingabe", "erwartet"),
    [("/reisekosten/", "/reisekosten"), (" /a/b ", "/a/b"), ("/", ""), ("", "")],
)
def test_praefix_wird_normalisiert(eingabe: str, erwartet: str) -> None:
    assert lade_einstellungen({"REISEKOSTEN_PFAD_PRAEFIX": eingabe}).pfad_praefix == erwartet


@pytest.mark.parametrize("eingabe", ["reisekosten", "http://x/reisekosten"])
def test_praefix_ohne_schraegstrich_wird_abgelehnt(eingabe: str) -> None:
    with pytest.raises(EinstellungsFehler):
        lade_einstellungen({"REISEKOSTEN_PFAD_PRAEFIX": eingabe})


def test_ungueltiges_loglevel_wird_abgelehnt() -> None:
    with pytest.raises(EinstellungsFehler):
        lade_einstellungen({"REISEKOSTEN_LOGLEVEL": "laut"})
