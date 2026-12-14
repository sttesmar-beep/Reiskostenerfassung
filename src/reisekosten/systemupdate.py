"""Update aus der App: Anfrage für den Server ablegen, Fortschritt und verfügbare Version lesen.

Die App startet nichts selbst. Sie legt nur eine leere Datei in `anfrage/` ab; ein systemd-Dienst auf dem
Server (deploy/systemd, tools/anfrage.sh) startet daraufhin das Update als root. Der Server schreibt
`status/update-status.txt`, `status/update-lauf.log` und `status/verfuegbar.txt` (key=value-Zeilen); die App
liest sie nur (im Container schreibgeschützt eingebunden).
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

log = logging.getLogger(__name__)

MAX_GROESSE = 64 * 1024
PROTOKOLL_ZEILEN = 30
VERALTET_NACH = timedelta(minutes=60)  # so lange dauert kein Update; danach „hängt?“
ZUSTAENDE = ("laeuft", "erfolgreich", "aktuell", "fehlgeschlagen")
SCHRITTE = (
    "Neuen Stand holen",
    "Tests im Container",
    "Prüfung mit einer Kopie der echten Daten",
    "Sicherung vor dem Update",
    "Neue Version starten",
    "Erreichbarkeit über HTTPS prüfen",
)
_COMMIT = re.compile(r"[0-9a-f]{7,40}")

Anfrage = Literal["update", "pruefen"]


class SteuerungFehler(Exception):
    """Anfrage konnte nicht abgelegt werden (Einrichtung auf dem Server unvollständig)."""


@dataclass(frozen=True)
class Updatestatus:
    zustand: str  # keiner, angefordert oder einer aus ZUSTAENDE
    schritt: int = 0
    schritte: int = len(SCHRITTE)
    text: str = ""
    grund: str = ""
    beginn: str = ""
    ende: str = ""
    alt: str = ""
    neu: str = ""
    veraltet: bool = False
    protokoll: tuple[str, ...] = ()

    @property
    def laeuft(self) -> bool:
        return self.zustand in ("laeuft", "angefordert")


@dataclass(frozen=True)
class Verfuegbar:
    geprueft: str
    laufend: str
    neu: str
    aenderungen: tuple[str, ...]
    neu_verfuegbar: bool


def _lies(datei: Path) -> str | None:
    try:
        with datei.open("rb") as f:
            return f.read(MAX_GROESSE).decode("utf-8", errors="replace")
    except OSError:
        return None


def _paare(text: str) -> list[tuple[str, str]]:
    paare = []
    for zeile in text.splitlines():
        schluessel, gleich, wert = zeile.partition("=")
        if gleich and schluessel.strip():
            paare.append((schluessel.strip(), wert.strip()))
    return paare


def _commit(wert: str) -> str:
    return wert if _COMMIT.fullmatch(wert) else ""


def _zahl(wert: str, standard: int, hoechstens: int) -> int:
    return min(int(wert), hoechstens) if wert.isdigit() else standard


def lies_status(steuerung: Path, jetzt: datetime) -> Updatestatus:
    felder = dict(_paare(_lies(steuerung / "status" / "update-status.txt") or ""))
    zustand = felder.get("zustand", "")
    if zustand not in ZUSTAENDE:
        zustand = "keiner"
    schritte = _zahl(felder.get("schritte", ""), len(SCHRITTE), len(SCHRITTE))
    beginn = felder.get("beginn", "")
    veraltet = False
    if zustand == "laeuft":
        try:
            veraltet = jetzt - datetime.fromisoformat(beginn) > VERALTET_NACH
        except (ValueError, TypeError):
            veraltet = False
    if zustand != "laeuft" and (steuerung / "anfrage" / "update").exists():
        zustand = "angefordert"
    protokoll = (_lies(steuerung / "status" / "update-lauf.log") or "").splitlines()[-PROTOKOLL_ZEILEN:]
    return Updatestatus(
        zustand=zustand,
        schritt=_zahl(felder.get("schritt", ""), 0, schritte),
        schritte=schritte,
        text=felder.get("text", ""),
        grund=felder.get("grund", ""),
        beginn=beginn,
        ende=felder.get("ende", ""),
        alt=_commit(felder.get("alt", "")),
        neu=_commit(felder.get("neu", "")),
        veraltet=veraltet,
        protokoll=tuple(protokoll),
    )


def lies_verfuegbar(steuerung: Path, version: str) -> Verfuegbar | None:
    text = _lies(steuerung / "status" / "verfuegbar.txt")
    if text is None:
        return None
    paare = _paare(text)
    felder = dict(paare)
    laufend, neu = _commit(felder.get("laufend", "")), _commit(felder.get("neu", ""))
    aktuell = version or laufend
    return Verfuegbar(
        geprueft=felder.get("geprueft", ""),
        laufend=laufend,
        neu=neu,
        aenderungen=tuple(v for k, v in paare if k == "aenderung"),
        neu_verfuegbar=bool(neu) and neu != aktuell,
    )


def fordere_an(steuerung: Path, art: Anfrage) -> None:
    """Legt die Anfrage-Datei an (ohne Inhalt von Bedeutung); folgt keinem untergeschobenen Link."""
    datei = steuerung / "anfrage" / art
    try:
        fd = os.open(datei, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    except OSError as fehler:
        log.error("Anfrage %s nicht ablegbar: %s", art, fehler)
        raise SteuerungFehler(
            "Die Anfrage konnte nicht abgelegt werden – Einrichtung auf dem Server prüfen (docs/betrieb.md)."
        ) from fehler
    os.close(fd)
    log.info("Anfrage abgelegt: %s", art)
