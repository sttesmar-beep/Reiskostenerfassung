from pathlib import Path

import pytest

from reisekosten.datenbank import SCHEMA_VERSIONEN, aktuelle_version, migriere, verbinde


def test_migration_ist_wiederholbar(tmp_path: Path) -> None:
    db = verbinde(tmp_path)
    assert migriere(db) == len(SCHEMA_VERSIONEN)
    assert migriere(db) == len(SCHEMA_VERSIONEN)
    db.close()


def test_neuere_datenbank_wird_nicht_angefasst(tmp_path: Path) -> None:
    db = verbinde(tmp_path)
    db.execute(f"PRAGMA user_version = {len(SCHEMA_VERSIONEN) + 1}")  # sql-erlaubt: Testkonstante
    with pytest.raises(RuntimeError, match="neuer"):
        migriere(db)
    assert aktuelle_version(db) == len(SCHEMA_VERSIONEN) + 1
    db.close()


def test_datenverzeichnis_wird_angelegt(tmp_path: Path) -> None:
    ziel = tmp_path / "neu" / "unter"
    verbinde(ziel).close()
    assert (ziel / "reisekosten.sqlite3").exists()


def test_bestehende_datenbank_v1_wird_angehoben(tmp_path: Path) -> None:
    """Wie auf dem Server: Schema 1 mit Konto und Sitzung → neueste Version, nichts geht verloren."""
    from reisekosten.anmeldung import lege_konto_an, melde_an
    from tests.hilfen import NAME, PASSWORT, StellbareUhr

    db = verbinde(tmp_path)
    db.executescript(
        f"BEGIN; {SCHEMA_VERSIONEN[0]} PRAGMA user_version = 1; COMMIT;"
    )  # sql-erlaubt: Konstante
    lege_konto_an(db, NAME, PASSWORT)
    melde_an(db, NAME, PASSWORT, StellbareUhr())
    assert migriere(db) == len(SCHEMA_VERSIONEN)
    assert db.execute("SELECT COUNT(*) FROM benutzer").fetchone()[0] == 1
    assert db.execute("SELECT COUNT(*) FROM sitzung").fetchone()[0] == 1
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
