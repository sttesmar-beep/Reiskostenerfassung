"""Belegdateien: Typ an den ersten Bytes erkennen, Größe begrenzen, unter zufälligem Namen ablegen.

BL-01: Belege werden nie automatisch gelöscht, nur auf ausdrücklichen Wunsch des Nutzers.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
from pathlib import Path
from typing import BinaryIO

log = logging.getLogger(__name__)

MAX_GROESSE = 20 * 1024 * 1024  # 20 MB (Handyfotos, mehrseitige PDFs)
_BLOCK = 1024 * 1024


class BelegAbgelehnt(ValueError):
    pass


def erkenne_typ(kopf: bytes) -> tuple[str, str] | None:
    """(Endung, MIME-Typ) anhand der Dateisignatur – die Endung des Dateinamens zählt nicht."""
    if kopf.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if kopf.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if kopf.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if kopf[:4] == b"RIFF" and kopf[8:12] == b"WEBP":
        return "webp", "image/webp"
    if kopf[4:8] == b"ftyp" and kopf[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
        return "heic", "image/heic"
    return None


def speichere(datenverzeichnis: Path, jahr: int, quelle: BinaryIO) -> tuple[str, str, int]:
    """Schreibt die Datei; gibt (relativer Pfad, MIME-Typ, Größe) zurück oder wirft BelegAbgelehnt."""
    kopf = quelle.read(16)
    typ = erkenne_typ(kopf)
    if typ is None:
        raise BelegAbgelehnt("Nur PDF, JPEG, PNG, WebP oder HEIC.")
    endung, mime = typ
    relativ = f"belege/{jahr:04d}/{uuid.uuid4().hex}.{endung}"
    ziel = datenverzeichnis / relativ
    ziel.parent.mkdir(parents=True, exist_ok=True)
    groesse = len(kopf)
    try:
        fd = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as aus:
            aus.write(kopf)
            while block := quelle.read(_BLOCK):
                groesse += len(block)
                if groesse > MAX_GROESSE:
                    raise BelegAbgelehnt(f"Datei größer als {MAX_GROESSE // (1024 * 1024)} MB.")
                aus.write(block)
    except BaseException:
        ziel.unlink(missing_ok=True)
        raise
    log.info("Beleg gespeichert: %s (%d Bytes)", relativ, groesse)
    return relativ, mime, groesse


def pfad(datenverzeichnis: Path, relativ: str) -> Path:
    """Absoluter Pfad; nur Dateien unterhalb von belege/ (Schutz gegen manipulierte Einträge)."""
    basis = (datenverzeichnis / "belege").resolve()
    ziel = (datenverzeichnis / relativ).resolve()
    if not ziel.is_relative_to(basis):
        raise BelegAbgelehnt("Ungültiger Belegpfad.")
    return ziel


def loesche_dateien(datenverzeichnis: Path, dateien: list[str]) -> None:
    for relativ in dateien:
        pfad(datenverzeichnis, relativ).unlink(missing_ok=True)
        log.info("Beleg gelöscht: %s", relativ)


def sicherer_dateiname(name: str) -> str:
    """Anzeigename für Download/ZIP: nur unkritische Zeichen, höchstens 80 Zeichen."""
    erlaubt = "".join(z if z.isalnum() or z in "-_." else "_" for z in Path(name).name)
    return erlaubt.strip("._")[:80] or "beleg"


def pruefsumme(datenverzeichnis: Path, relativ: str) -> str:
    """SHA-256 des Dateiinhalts – erkennt dieselbe Rechnung, auch unter anderem Namen."""
    h = hashlib.sha256()
    with pfad(datenverzeichnis, relativ).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()
