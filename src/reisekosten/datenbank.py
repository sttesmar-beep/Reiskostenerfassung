"""SQLite-Datenbank: Verbindung und Schema-Versionen.

Regeln: Abfragen nur mit Parametern; jede Schemaänderung als neue Version unten anhängen, nie alte ändern.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

log = logging.getLogger(__name__)

DATEINAME = "reisekosten.sqlite3"

# Version n = Index + 1. Nur anhängen!
SCHEMA_VERSIONEN: tuple[str, ...] = (
    """
    CREATE TABLE benutzer (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE,
        passwort_hash TEXT NOT NULL,
        fehlversuche INTEGER NOT NULL DEFAULT 0,
        gesperrt_bis TEXT
    );
    CREATE TABLE sitzung (
        token_hash TEXT PRIMARY KEY,
        benutzer_id INTEGER NOT NULL REFERENCES benutzer(id) ON DELETE CASCADE,
        erstellt TEXT NOT NULL,
        ablauf TEXT NOT NULL
    );
    CREATE INDEX sitzung_benutzer ON sitzung(benutzer_id);
    """,
)


def datenbankpfad(datenverzeichnis: Path) -> Path:
    return datenverzeichnis / DATEINAME


def verbinde(datenverzeichnis: Path) -> sqlite3.Connection:
    datenverzeichnis.mkdir(parents=True, exist_ok=True)
    verbindung = sqlite3.connect(datenbankpfad(datenverzeichnis), isolation_level=None)
    verbindung.row_factory = sqlite3.Row
    verbindung.execute("PRAGMA foreign_keys = ON")
    verbindung.execute("PRAGMA journal_mode = WAL")
    return verbindung


def aktuelle_version(verbindung: sqlite3.Connection) -> int:
    return int(verbindung.execute("PRAGMA user_version").fetchone()[0])


def migriere(verbindung: sqlite3.Connection) -> int:
    """Bringt das Schema auf den neuesten Stand; gibt die Version zurück."""
    version = aktuelle_version(verbindung)
    if version > len(SCHEMA_VERSIONEN):
        raise RuntimeError(f"Datenbank ist neuer (Version {version}) als dieses Programm")
    for nummer in range(version + 1, len(SCHEMA_VERSIONEN) + 1):
        log.info("Datenbank: Schema-Version %d einspielen", nummer)
        # executescript arbeitet ohne Parameter; die Texte sind feste Konstanten oben, keine Eingaben.
        skript = f"BEGIN; {SCHEMA_VERSIONEN[nummer - 1]} PRAGMA user_version = {nummer}; COMMIT;"
        verbindung.executescript(skript)  # sql-erlaubt: nur feste Konstanten
    return aktuelle_version(verbindung)
