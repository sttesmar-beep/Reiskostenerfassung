"""Ablage von Schlüsseln und Tokens, die in der App hochgeladen oder erzeugt werden.

Ort: eigener Ordner außerhalb des Repositorys und der Sicherung (im Container /geheim), Dateien mit Rechten
600. Geschrieben wird atomar (temporäre Datei im selben Ordner, dann umbenennen), sodass ein Abbruch nie
einen halben Schlüssel hinterlässt und ein untergeschobener Link nur ersetzt, nie verfolgt wird.
Inhalte werden nie protokolliert.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

NAMEN = ("drive.json", "gmail-client.json", "gmail-token.json")


NICHT_BESCHREIBBAR = (
    "Ablage nicht beschreibbar – auf dem Server einmalig tools/einrichten.sh ausführen (docs/betrieb.md)."
)


class GeheimFehler(Exception):
    """Ablage nicht möglich; Text für die Oberfläche."""


def _pruefe_name(name: str) -> None:
    if name not in NAMEN:
        raise ValueError(f"Unbekannter Name für ein Geheimnis: {name!r}")


def beschreibbar(ordner: Path) -> bool:
    return ordner.is_dir() and os.access(ordner, os.W_OK | os.X_OK)


def schreibe(ordner: Path, name: str, inhalt: bytes) -> None:
    _pruefe_name(name)
    try:
        fd, tmp = tempfile.mkstemp(dir=ordner, prefix=".neu-", suffix=".tmp")
    except OSError as fehler:
        log.error("Geheim-Ordner nicht beschreibbar: %s", type(fehler).__name__)
        raise GeheimFehler(NICHT_BESCHREIBBAR) from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(inhalt)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, ordner / name)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise GeheimFehler("Speichern fehlgeschlagen.") from None
    log.info("Geheimnis gespeichert: %s", name)


def loesche(ordner: Path, name: str) -> None:
    _pruefe_name(name)
    try:
        (ordner / name).unlink(missing_ok=True)
    except OSError:
        raise GeheimFehler("Löschen fehlgeschlagen – Ablage nicht beschreibbar.") from None
    log.info("Geheimnis gelöscht: %s", name)
