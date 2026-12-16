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
    # 2: Fachdaten. Beträge als Text (Decimal, exakt), Zeitpunkte als ISO-Text in Ortszeit.
    """
    CREATE TABLE grunddaten (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        dhf_beginn TEXT,
        wohnort TEXT NOT NULL DEFAULT '',
        arbeitsort TEXT NOT NULL DEFAULT '',
        km_familienheimfahrt INTEGER,
        km_arbeitsweg INTEGER,
        fahrtkostenvariante TEXT NOT NULL DEFAULT 'pauschalen'
    );
    CREATE TABLE aufenthalt (
        id INTEGER PRIMARY KEY,
        anreise TEXT NOT NULL,
        abreise TEXT NOT NULL,
        unterkunft TEXT NOT NULL DEFAULT '',
        notiz TEXT NOT NULL DEFAULT '',
        familienheimfahrt INTEGER NOT NULL DEFAULT 1,
        buerotage INTEGER,
        km_arbeitsweg INTEGER,
        gestellt_fruehstueck INTEGER NOT NULL DEFAULT 0,
        gestellt_mittag_abend INTEGER NOT NULL DEFAULT 0,
        erstattung_arbeitgeber TEXT NOT NULL DEFAULT '0.00',
        vergleichspreis TEXT,
        personen_hinweis INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX aufenthalt_abreise ON aufenthalt(abreise);
    CREATE TABLE belegposition (
        id INTEGER PRIMARY KEY,
        aufenthalt_id INTEGER NOT NULL REFERENCES aufenthalt(id) ON DELETE CASCADE,
        art TEXT NOT NULL,
        betrag TEXT NOT NULL,
        naechte INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX belegposition_aufenthalt ON belegposition(aufenthalt_id);
    CREATE TABLE bahncard (
        id INTEGER PRIMARY KEY,
        bezeichnung TEXT NOT NULL DEFAULT '',
        zahlungsdatum TEXT NOT NULL,
        preis TEXT NOT NULL,
        versteuert INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE beleg (
        id INTEGER PRIMARY KEY,
        aufenthalt_id INTEGER REFERENCES aufenthalt(id) ON DELETE CASCADE,
        bahncard_id INTEGER REFERENCES bahncard(id) ON DELETE CASCADE,
        datei TEXT NOT NULL UNIQUE,
        originalname TEXT NOT NULL,
        typ TEXT NOT NULL,
        groesse INTEGER NOT NULL,
        hochgeladen TEXT NOT NULL,
        CHECK ((aufenthalt_id IS NULL) != (bahncard_id IS NULL))
    );
    CREATE INDEX beleg_aufenthalt ON beleg(aufenthalt_id);
    CREATE INDEX beleg_bahncard ON beleg(bahncard_id);
    """,
    # 3: Hochgeladene Rechnung, noch keiner Woche zugeordnet (Formular nicht abgeschickt) – geht nie verloren.
    """
    CREATE TABLE entwurf (
        id INTEGER PRIMARY KEY,
        datei TEXT NOT NULL UNIQUE,
        originalname TEXT NOT NULL,
        typ TEXT NOT NULL,
        groesse INTEGER NOT NULL,
        hochgeladen TEXT NOT NULL
    );
    """,
    # 4: Dateien aus dem Drive-Ordner, die schon übernommen oder bewusst ignoriert sind (kein Doppelimport).
    """
    CREATE TABLE drive_datei (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('uebernommen', 'ignoriert')),
        geaendert TEXT NOT NULL
    );
    """,
    # 5: Kalenderwochen ohne Aufenthalt, die der Nutzer als richtig bestätigt hat (z. B. Urlaub).
    """
    CREATE TABLE woche_bestaetigt (
        montag TEXT PRIMARY KEY,
        grund TEXT NOT NULL,
        bestaetigt TEXT NOT NULL
    );
    """,
    # 6: Einstellungen aus der App (z. B. Drive-Ordner, Gmail-Suche) und schon übernommene Gmail-Anhänge.
    """
    CREATE TABLE einstellung (
        name TEXT PRIMARY KEY,
        wert TEXT NOT NULL
    );
    CREATE TABLE gmail_anhang (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('uebernommen', 'ignoriert')),
        geaendert TEXT NOT NULL
    );
    """,
    # 7: Buchung oder Rechnung. Eine Woche ist „gebucht“ (vorläufig, zählt nicht zur Steuer) oder
    # „abgerechnet“;
    # Belege und Entwürfe wissen, ob sie eine Buchungsbestätigung sind; Positionen, aus welchem Beleg sie
    # stammen (damit die Rechnung genau die Beträge ihrer Buchung ersetzt).
    # Übernahme: Wochen mit Anreise in der Zukunft sind noch nicht abgerechnet; die Stornofrist steht bei
    # Booking.com-Buchungen in der Notiz („… stornierbar bis TT.MM.JJJJ hh:mm“); „Mail …“-Belege künftiger
    # Wochen sind Buchungsbestätigungen aus Gmail; hat eine Woche genau einen Beleg, gehören ihre
    # Positionen dazu.
    """
    ALTER TABLE aufenthalt ADD COLUMN stand TEXT NOT NULL DEFAULT 'abgerechnet'
        CHECK (stand IN ('gebucht', 'abgerechnet'));
    ALTER TABLE aufenthalt ADD COLUMN storno_bis TEXT;
    ALTER TABLE beleg ADD COLUMN buchung INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE entwurf ADD COLUMN buchung INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE belegposition ADD COLUMN beleg_id INTEGER REFERENCES beleg(id) ON DELETE SET NULL;
    UPDATE aufenthalt SET stand = 'gebucht' WHERE anreise > strftime('%Y-%m-%dT%H:%M', 'now', 'localtime');
    UPDATE aufenthalt SET storno_bis = (
        SELECT substr(f, 7, 4) || '-' || substr(f, 4, 2) || '-' || substr(f, 1, 2) || 'T' || substr(f, 12, 5)
        FROM (SELECT substr(notiz, instr(notiz, 'stornierbar bis ') + 16, 16) AS f)
        WHERE f GLOB '[0-3][0-9].[01][0-9].[12][0-9][0-9][0-9] [0-2][0-9]:[0-5][0-9]'
    ) WHERE stand = 'gebucht' AND instr(notiz, 'stornierbar bis ') > 0;
    UPDATE beleg SET buchung = 1 WHERE originalname LIKE 'Mail %.pdf'
        AND aufenthalt_id IN (SELECT id FROM aufenthalt WHERE stand = 'gebucht');
    UPDATE belegposition SET beleg_id = (
        SELECT b.id FROM beleg b WHERE b.aufenthalt_id = belegposition.aufenthalt_id
    ) WHERE (SELECT COUNT(*) FROM beleg b WHERE b.aufenthalt_id = belegposition.aufenthalt_id) = 1;
    CREATE INDEX belegposition_beleg ON belegposition(beleg_id);
    """,
    # 8: Gmail-Übernahmen wissen, welcher Entwurf bzw. Beleg aus ihnen entstand (Zurück, Zurücksetzen).
    # Übernahme: Verknüpfung über den Dateinamen (der Name der Übernahme ist der Name des Belegs).
    """
    ALTER TABLE gmail_anhang ADD COLUMN entwurf_id INTEGER REFERENCES entwurf(id) ON DELETE SET NULL;
    ALTER TABLE gmail_anhang ADD COLUMN beleg_id INTEGER REFERENCES beleg(id) ON DELETE SET NULL;
    UPDATE gmail_anhang SET entwurf_id = (
        SELECT MAX(e.id) FROM entwurf e WHERE e.originalname = gmail_anhang.name
    ) WHERE status = 'uebernommen';
    UPDATE gmail_anhang SET beleg_id = (
        SELECT MAX(b.id) FROM beleg b WHERE b.originalname = gmail_anhang.name
    ) WHERE status = 'uebernommen' AND entwurf_id IS NULL;
    CREATE INDEX gmail_anhang_entwurf ON gmail_anhang(entwurf_id);
    CREATE INDEX gmail_anhang_beleg ON gmail_anhang(beleg_id);
    """,
    # 9: Gültigkeit der BahnCard (BC-04) – vorhandene Karten bleiben leer, Nutzer trägt nach
    """
    ALTER TABLE bahncard ADD COLUMN gueltig_ab TEXT;
    ALTER TABLE bahncard ADD COLUMN gueltig_bis TEXT;
    """,
    # 10: Homeoffice-Tage (HO-01) – nur bestätigte Monate zählen; Bundesland für den Feiertags-Vorschlag
    """
    ALTER TABLE grunddaten ADD COLUMN bundesland TEXT NOT NULL DEFAULT 'HE';
    CREATE TABLE homeoffice_monat (
        monat TEXT PRIMARY KEY CHECK (monat GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
        bestaetigt TEXT NOT NULL
    );
    CREATE TABLE homeoffice_tag (
        tag TEXT PRIMARY KEY,
        monat TEXT NOT NULL REFERENCES homeoffice_monat(monat) ON DELETE CASCADE,
        CHECK (substr(tag, 1, 7) = monat)
    );
    """,
)


def datenbankpfad(datenverzeichnis: Path) -> Path:
    return datenverzeichnis / DATEINAME


def verbinde(datenverzeichnis: Path) -> sqlite3.Connection:
    datenverzeichnis.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False: die Verbindung entsteht im Threadpool (Abhängigkeit) und wird in der Route
    # genutzt – je Anfrage eine eigene Verbindung, nie gleichzeitig aus zwei Threads.
    verbindung = sqlite3.connect(
        datenbankpfad(datenverzeichnis), isolation_level=None, check_same_thread=False
    )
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
