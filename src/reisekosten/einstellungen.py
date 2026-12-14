"""Einstellungen aus Umgebungsvariablen.

Alle Pfade sind per Umgebungsvariable umlenkbar, damit Tests nie echte Daten oder Systemdateien anfassen.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

STANDARD_PFAD_PRAEFIX = "/reisekosten"


class EinstellungsFehler(ValueError):
    """Eine Umgebungsvariable hat einen ungültigen Wert."""


@dataclass(frozen=True)
class Einstellungen:
    datenverzeichnis: Path
    pfad_praefix: str
    log_level: str
    cookie_secure: bool = True
    drive_schluessel: Path | None = None  # Schlüsseldatei des Dienstkontos (außerhalb des Repositorys)
    drive_ordner: str = ""  # ID des freigegebenen Drive-Ordners
    geheim: Path | None = None  # Ablage für Schlüssel/Tokens aus der App (außerhalb von Repo und Sicherung)
    steuerung: Path | None = None  # Austausch mit dem Server für Updates (anfrage/, status/); None = aus
    version: str = ""  # laufender Stand (Commit), vom Update-Befehl gesetzt


def _normalisiere_praefix(wert: str) -> str:
    wert = wert.strip()
    if wert in ("", "/"):
        return ""
    if not wert.startswith("/"):
        raise EinstellungsFehler(f"REISEKOSTEN_PFAD_PRAEFIX muss mit '/' beginnen: {wert!r}")
    return wert.rstrip("/")


def lade_einstellungen(umgebung: Mapping[str, str] | None = None) -> Einstellungen:
    """Liest die Einstellungen; ohne Angabe aus os.environ."""
    env = os.environ if umgebung is None else umgebung
    log_level = env.get("REISEKOSTEN_LOGLEVEL", "INFO").strip().upper()
    if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        raise EinstellungsFehler(f"REISEKOSTEN_LOGLEVEL ungültig: {log_level!r}")
    drive_schluessel = Path(s) if (s := env.get("REISEKOSTEN_DRIVE_SCHLUESSEL", "").strip()) else None
    geheim = Path(s) if (s := env.get("REISEKOSTEN_GEHEIM", "").strip()) else None
    return Einstellungen(
        datenverzeichnis=Path(env.get("REISEKOSTEN_DATENVERZEICHNIS", "daten")),
        pfad_praefix=_normalisiere_praefix(env.get("REISEKOSTEN_PFAD_PRAEFIX", STANDARD_PFAD_PRAEFIX)),
        log_level=log_level,
        # Nur für lokales Ausprobieren ohne HTTPS auf 0 setzen; im Betrieb immer 1.
        cookie_secure=env.get("REISEKOSTEN_COOKIE_SECURE", "1").strip() != "0",
        drive_schluessel=drive_schluessel,
        geheim=geheim or (drive_schluessel.parent if drive_schluessel else None),
        drive_ordner=env.get("REISEKOSTEN_DRIVE_ORDNER", "").strip(),
        steuerung=Path(s) if (s := env.get("REISEKOSTEN_STEUERUNG", "").strip()) else None,
        version=env.get("REISEKOSTEN_VERSION", "").strip(),
    )
