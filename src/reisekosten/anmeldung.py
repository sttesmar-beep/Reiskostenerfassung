"""Anmeldung: eigenes Konto, Passwort nur als Argon2-Hash, Sperre nach Fehlversuchen, Sitzungen."""

from __future__ import annotations

import hashlib
import logging
import secrets
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

log = logging.getLogger(__name__)

MAX_FEHLVERSUCHE = 5
SPERRDAUER = timedelta(minutes=15)
SITZUNGSDAUER = timedelta(days=30)
MIN_PASSWORTLAENGE = 12

Uhr = Callable[[], datetime]

_hasher = PasswordHasher()
# Vergleichs-Hash, damit unbekannte Namen gleich lange brauchen wie falsche Passwörter.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def jetzt_utc() -> datetime:
    return datetime.now(UTC)


class AnmeldeFehler(Exception):
    """Absichtlich ohne Unterscheidung zwischen unbekanntem Namen und falschem Passwort."""


class KontoGesperrt(AnmeldeFehler):
    pass


@dataclass(frozen=True)
class Benutzer:
    id: int
    name: str


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def pruefe_passwortregeln(passwort: str) -> None:
    if len(passwort) < MIN_PASSWORTLAENGE:
        raise ValueError(f"Passwort muss mindestens {MIN_PASSWORTLAENGE} Zeichen haben")


def lege_konto_an(db: sqlite3.Connection, name: str, passwort: str) -> Benutzer:
    name = name.strip()
    if not name:
        raise ValueError("Name darf nicht leer sein")
    pruefe_passwortregeln(passwort)
    cursor = db.execute(
        "INSERT INTO benutzer (name, passwort_hash) VALUES (?, ?)", (name, _hasher.hash(passwort))
    )
    log.info("Konto angelegt: %s", name)
    return Benutzer(id=int(cursor.lastrowid or 0), name=name)


def setze_passwort(db: sqlite3.Connection, name: str, passwort: str) -> None:
    pruefe_passwortregeln(passwort)
    cursor = db.execute(
        "UPDATE benutzer SET passwort_hash = ?, fehlversuche = 0, gesperrt_bis = NULL WHERE name = ?",
        (_hasher.hash(passwort), name.strip()),
    )
    if cursor.rowcount != 1:
        raise ValueError("Konto nicht gefunden")
    db.execute(
        "DELETE FROM sitzung WHERE benutzer_id = (SELECT id FROM benutzer WHERE name = ?)", (name.strip(),)
    )
    log.info("Passwort neu gesetzt, alle Sitzungen beendet: %s", name)


def melde_an(db: sqlite3.Connection, name: str, passwort: str, uhr: Uhr = jetzt_utc) -> str:
    """Prüft Name und Passwort; gibt bei Erfolg ein neues Sitzungs-Token zurück."""
    jetzt = uhr()
    benutzer_id = pruefe_passwort(db, name, passwort, uhr)
    db.execute("DELETE FROM sitzung WHERE ablauf <= ?", (jetzt.isoformat(),))
    token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sitzung (token_hash, benutzer_id, erstellt, ablauf) VALUES (?, ?, ?, ?)",
        (_token_hash(token), benutzer_id, jetzt.isoformat(), (jetzt + SITZUNGSDAUER).isoformat()),
    )
    log.info("Anmeldung erfolgreich (id %s)", benutzer_id)
    return token


def pruefe_passwort(db: sqlite3.Connection, name: str, passwort: str, uhr: Uhr = jetzt_utc) -> int:
    """Prüft Name und Passwort (mit Fehlversuchen und Sperre), ohne eine Sitzung anzulegen – auch für die
    erneute Bestätigung heikler Aktionen. Gibt die Benutzer-ID zurück."""
    jetzt = uhr()
    zeile = db.execute(
        "SELECT id, passwort_hash, fehlversuche, gesperrt_bis FROM benutzer WHERE name = ?", (name.strip(),)
    ).fetchone()
    if zeile is None:
        try:
            _hasher.verify(_DUMMY_HASH, passwort)
        except VerificationError:
            pass
        log.warning("Anmeldung fehlgeschlagen (unbekannter Name)")
        raise AnmeldeFehler
    if zeile["gesperrt_bis"] and datetime.fromisoformat(zeile["gesperrt_bis"]) > jetzt:
        log.warning("Anmeldung abgelehnt: Konto gesperrt (id %s)", zeile["id"])
        raise KontoGesperrt
    try:
        _hasher.verify(zeile["passwort_hash"], passwort)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        fehlversuche = int(zeile["fehlversuche"]) + 1
        gesperrt_bis = (jetzt + SPERRDAUER).isoformat() if fehlversuche >= MAX_FEHLVERSUCHE else None
        db.execute(
            "UPDATE benutzer SET fehlversuche = ?, gesperrt_bis = ? WHERE id = ?",
            (0 if gesperrt_bis else fehlversuche, gesperrt_bis, zeile["id"]),
        )
        log.warning("Anmeldung fehlgeschlagen (id %s, Versuch %d)", zeile["id"], fehlversuche)
        if gesperrt_bis:
            raise KontoGesperrt from None
        raise AnmeldeFehler from None
    if _hasher.check_needs_rehash(zeile["passwort_hash"]):
        db.execute(
            "UPDATE benutzer SET passwort_hash = ? WHERE id = ?", (_hasher.hash(passwort), zeile["id"])
        )
    db.execute("UPDATE benutzer SET fehlversuche = 0, gesperrt_bis = NULL WHERE id = ?", (zeile["id"],))
    return int(zeile["id"])


def benutzer_zur_sitzung(db: sqlite3.Connection, token: str | None, uhr: Uhr = jetzt_utc) -> Benutzer | None:
    if not token:
        return None
    zeile = db.execute(
        "SELECT b.id, b.name, s.ablauf FROM sitzung s JOIN benutzer b ON b.id = s.benutzer_id "
        "WHERE s.token_hash = ?",
        (_token_hash(token),),
    ).fetchone()
    if zeile is None or datetime.fromisoformat(zeile["ablauf"]) <= uhr():
        return None
    return Benutzer(id=int(zeile["id"]), name=str(zeile["name"]))


def melde_ab(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sitzung WHERE token_hash = ?", (_token_hash(token),))
