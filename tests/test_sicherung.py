from pathlib import Path

import pytest

from reisekosten.__main__ import main
from reisekosten.datenbank import SCHEMA_VERSIONEN, verbinde
from reisekosten.sicherung import pruefe_daten, sichere
from tests.hilfen import NAME, PASSWORT, anmelden, client, erzeuge_app, mit_konto


def _daten_mit_beleg(ordner: Path) -> Path:
    mit_konto(ordner)
    (ordner / "belege" / "2026").mkdir(parents=True)
    (ordner / "belege" / "2026" / "hotel'; DROP.pdf").write_bytes(b"%PDF-Testbeleg")
    return ordner


def test_sicherung_und_wiederherstellung(tmp_path: Path) -> None:
    daten = _daten_mit_beleg(tmp_path / "daten")
    sichere(daten, tmp_path / "sicherung")
    befund = pruefe_daten(tmp_path / "sicherung")
    assert befund.benutzer == 1
    assert befund.weitere_dateien == 1  # der Beleg
    assert befund.schema_version == len(SCHEMA_VERSIONEN)
    assert (tmp_path / "sicherung" / "belege" / "2026" / "hotel'; DROP.pdf").read_bytes() == b"%PDF-Testbeleg"
    # Mit der Sicherung lässt sich die App starten und anmelden
    c = client(erzeuge_app(tmp_path / "sicherung"))
    assert anmelden(c, NAME, PASSWORT) == 303


def test_sicherung_bei_offener_sitzung_konsistent(tmp_path: Path) -> None:
    daten = _daten_mit_beleg(tmp_path / "daten")
    offen = verbinde(daten)
    offen.execute("BEGIN")
    offen.execute("UPDATE benutzer SET fehlversuche = 3")
    sichere(daten, tmp_path / "sicherung")  # nicht abgeschlossene Änderung darf nicht in der Sicherung sein
    offen.execute("ROLLBACK")
    offen.close()
    db = verbinde(tmp_path / "sicherung")
    assert db.execute("SELECT fehlversuche FROM benutzer").fetchone()[0] == 0
    db.close()


def test_sicherung_ueberschreibt_nichts(tmp_path: Path) -> None:
    daten = _daten_mit_beleg(tmp_path / "daten")
    ziel = tmp_path / "ziel"
    ziel.mkdir()
    (ziel / "alt.txt").write_text("alt")
    with pytest.raises(ValueError, match="nicht leer"):
        sichere(daten, ziel)


def test_pruefung_erkennt_fehlende_und_kaputte_daten(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        pruefe_daten(tmp_path / "leer")
    kaputt = tmp_path / "kaputt"
    kaputt.mkdir()
    (kaputt / "reisekosten.sqlite3").write_bytes(b"kein sqlite" * 100)
    with pytest.raises(Exception, match=r"not a database|beschädigt"):
        pruefe_daten(kaputt)


def test_befehle_sichern_und_pruefen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    daten = _daten_mit_beleg(tmp_path / "daten")
    monkeypatch.setenv("REISEKOSTEN_DATENVERZEICHNIS", str(daten))
    assert main(["sichern", str(tmp_path / "s")]) == 0
    monkeypatch.setenv("REISEKOSTEN_DATENVERZEICHNIS", str(tmp_path / "s"))
    assert main(["pruefe-daten"]) == 0
    monkeypatch.setenv("REISEKOSTEN_DATENVERZEICHNIS", str(tmp_path / "gibt-es-nicht"))
    assert main(["pruefe-daten"]) == 1
