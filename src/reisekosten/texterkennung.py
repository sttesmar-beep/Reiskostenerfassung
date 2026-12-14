"""Texterkennung (OCR) für Fotos und gescannte PDFs mit den Programmen tesseract und pdftoppm.

Kein Python-Paket: die Programme werden ohne Shell, mit Zeitlimit und in einem eigenen temporären Ordner
aufgerufen (Systempakete tesseract-ocr, tesseract-ocr-deu, poppler-utils). Fehlen sie, liefert das Modul
leeren Text und die Oberfläche sagt, dass von Hand ausgefüllt werden muss.
Es läuft höchstens eine Erkennung gleichzeitig (Arbeitsspeicher des Servers); Ergebnisse werden für die
zuletzt gelesenen Dateien zwischengespeichert, damit das erneute Anzeigen eines Entwurfs nicht neu rechnet.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

log = logging.getLogger(__name__)

SPRACHEN = "deu+eng"
MAX_SEITEN = 3  # Hotelrechnungen haben selten mehr; begrenzt die Rechenzeit
AUFLOESUNG = 300  # dpi für gescannte PDFs
ZEITLIMIT = 90  # Sekunden je Programmaufruf
MAX_ZWISCHENSPEICHER = 16
BILDENDUNGEN = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}

_sperre = threading.Lock()  # eine Erkennung gleichzeitig
_speicher_sperre = threading.Lock()
_speicher: OrderedDict[str, str] = OrderedDict()


def verfuegbar() -> bool:
    return shutil.which("tesseract") is not None and shutil.which("pdftoppm") is not None


def _umgebung() -> dict[str, str]:
    # Nur das Nötige weitergeben; ein Kern genügt und lässt dem Server Luft
    return {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "OMP_THREAD_LIMIT": "1", "LC_ALL": "C.UTF-8"}


def _starte(befehl: list[str], ordner: Path) -> str:
    ergebnis = subprocess.run(  # noqa: S603  # feste Programme, Argumente ohne Shell
        befehl,
        cwd=ordner,
        capture_output=True,
        timeout=ZEITLIMIT,
        check=True,
        env=_umgebung(),
    )
    return ergebnis.stdout.decode("utf-8", errors="replace")


def _tesseract(bild: Path, ordner: Path) -> str:
    return _starte(["tesseract", str(bild), "stdout", "-l", SPRACHEN, "--psm", "6"], ordner)


def _erkenne(inhalt: bytes, mime: str) -> str:
    with tempfile.TemporaryDirectory(prefix="ocr-") as tmp:
        ordner = Path(tmp)
        if mime == "application/pdf":
            (ordner / "eingang.pdf").write_bytes(inhalt)
            _starte(
                [
                    *("pdftoppm", "-r", str(AUFLOESUNG), "-gray", "-png"),
                    *("-f", "1", "-l", str(MAX_SEITEN), "eingang.pdf", "seite"),
                ],
                ordner,
            )
            seiten = sorted(ordner.glob("seite-*.png"))
        else:
            bild = ordner / f"eingang.{BILDENDUNGEN[mime]}"
            bild.write_bytes(inhalt)
            seiten = [bild]
        return "\n".join(_tesseract(seite, ordner) for seite in seiten)


def text_erkennen(inhalt: bytes, mime: str) -> str:
    """Text eines Fotos (JPEG/PNG/WebP) oder gescannten PDFs; leer bei Fehler oder ohne Programme."""
    if mime != "application/pdf" and mime not in BILDENDUNGEN:
        return ""
    if not verfuegbar():
        log.warning("Texterkennung nicht installiert (tesseract/pdftoppm fehlen)")
        return ""
    schluessel = hashlib.sha256(inhalt).hexdigest()
    with _speicher_sperre:
        if schluessel in _speicher:
            _speicher.move_to_end(schluessel)
            return _speicher[schluessel]
    try:
        with _sperre:
            text = _erkenne(inhalt, mime)
    except subprocess.TimeoutExpired:
        log.warning("Texterkennung nach %d s abgebrochen", ZEITLIMIT)
        return ""
    except (subprocess.CalledProcessError, OSError) as fehler:
        # stderr kann Dateiinhalte enthalten: nur Art des Fehlers protokollieren
        log.warning("Texterkennung fehlgeschlagen: %s", type(fehler).__name__)
        return ""
    with _speicher_sperre:
        _speicher[schluessel] = text
        while len(_speicher) > MAX_ZWISCHENSPEICHER:
            _speicher.popitem(last=False)
    return text
