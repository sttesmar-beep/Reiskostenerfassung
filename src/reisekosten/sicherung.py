"""Sicherung und Datenprüfung (für tools/sicherung.sh, tools/update.sh, tools/probe-wiederherstellung.sh)."""

from __future__ import annotations

import logging
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from reisekosten.datenbank import DATEINAME, aktuelle_version, migriere, verbinde

log = logging.getLogger(__name__)

# SQLite-Hilfsdateien werden nicht kopiert; die Datenbank selbst kommt über die Backup-API (konsistent).
_NICHT_KOPIEREN = {DATEINAME, f"{DATEINAME}-wal", f"{DATEINAME}-shm"}


@dataclass(frozen=True)
class Datenbefund:
    schema_version: int
    benutzer: int
    weitere_dateien: int  # alles außer der Datenbank (Belege)


def sichere(datenverzeichnis: Path, ziel: Path) -> None:
    """Konsistente Kopie von Datenbank und allen übrigen Dateien (Belege) nach `ziel` (muss leer sein)."""
    if ziel.exists() and any(ziel.iterdir()):
        raise ValueError(f"Zielordner ist nicht leer: {ziel}")
    ziel.mkdir(parents=True, exist_ok=True)
    quelle = verbinde(datenverzeichnis)
    kopie = sqlite3.connect(ziel / DATEINAME)
    try:
        quelle.backup(kopie)
    finally:
        kopie.close()
        quelle.close()
    for eintrag in sorted(datenverzeichnis.iterdir()):
        if eintrag.name in _NICHT_KOPIEREN:
            continue
        if eintrag.is_dir():
            shutil.copytree(eintrag, ziel / eintrag.name)
        else:
            shutil.copy2(eintrag, ziel / eintrag.name)
    log.info("Sicherung erstellt: %s", ziel)


def pruefe_daten(datenverzeichnis: Path, migrieren: bool = False) -> Datenbefund:
    """Liest die Daten vollständig; wirft bei Fehlern. Mit `migrieren` nur auf Kopien verwenden."""
    if not (datenverzeichnis / DATEINAME).exists():
        raise FileNotFoundError(f"Keine Datenbank in {datenverzeichnis}")
    db = verbinde(datenverzeichnis)
    try:
        ergebnis = db.execute("PRAGMA integrity_check").fetchone()[0]
        if ergebnis != "ok":
            raise RuntimeError(f"Datenbank beschädigt: {ergebnis}")
        version = migriere(db) if migrieren else aktuelle_version(db)
        benutzer = int(db.execute("SELECT COUNT(*) FROM benutzer").fetchone()[0])
    finally:
        db.close()
    weitere = sum(1 for p in datenverzeichnis.rglob("*") if p.is_file() and p.name not in _NICHT_KOPIEREN)
    return Datenbefund(schema_version=version, benutzer=benutzer, weitere_dateien=weitere)
