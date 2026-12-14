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
