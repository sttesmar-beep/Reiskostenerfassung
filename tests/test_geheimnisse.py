"""Ablage von Schlüsseln und Tokens aus der App: atomar, nur für den Dienst lesbar, nie über Links."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from reisekosten import geheimnisse
from reisekosten.einstellungen import lade_einstellungen


def test_schreiben_atomar_mit_rechten_600(tmp_path: Path) -> None:
    alt = tmp_path / "drive.json"
    alt.write_text("alt")
    alt.chmod(0o400)  # so liegt der bisherige Schlüssel auf dem Server
    geheimnisse.schreibe(tmp_path, "drive.json", b"neu")
    assert alt.read_bytes() == b"neu"
    assert oct(alt.stat().st_mode)[-3:] == "600"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["drive.json"]  # keine Reste


def test_link_wird_ersetzt_nicht_verfolgt(tmp_path: Path) -> None:
    fremd = tmp_path / "fremd.txt"
    fremd.write_text("bleibt")
    ordner = tmp_path / "geheim"
    ordner.mkdir()
    (ordner / "drive.json").symlink_to(fremd)
    geheimnisse.schreibe(ordner, "drive.json", b"neu")
    assert fremd.read_text() == "bleibt"
    assert not (ordner / "drive.json").is_symlink()
    geheimnisse.loesche(ordner, "drive.json")
    assert not (ordner / "drive.json").exists()
    geheimnisse.loesche(ordner, "drive.json")  # schon weg: kein Fehler


@pytest.mark.parametrize("name", ["../x.json", "a/b.json", "", ".versteckt", "x.txt"])
def test_nur_feste_namen(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError):
        geheimnisse.schreibe(tmp_path, name, b"x")


def test_nicht_beschreibbar(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root darf trotz fehlender Rechte schreiben")
    tmp_path.chmod(0o500)
    try:
        assert not geheimnisse.beschreibbar(tmp_path)
        with pytest.raises(geheimnisse.GeheimFehler):
            geheimnisse.schreibe(tmp_path, "drive.json", b"x")
    finally:
        tmp_path.chmod(0o700)


def test_ordner_aus_einstellungen() -> None:
    assert lade_einstellungen({"REISEKOSTEN_GEHEIM": "/geheim"}).geheim == Path("/geheim")
    # ohne eigene Angabe: Ordner der bisherigen Schlüsseldatei
    e = lade_einstellungen({"REISEKOSTEN_DRIVE_SCHLUESSEL": "/geheim/drive.json"})
    assert e.geheim == Path("/geheim")
    assert lade_einstellungen({}).geheim is None
