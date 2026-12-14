"""Gemeinsame Bausteine der Web-Schicht: Datenbank je Anfrage, Pfade, Anmeldepflicht."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request

from reisekosten.anmeldung import Benutzer, benutzer_zur_sitzung
from reisekosten.datenbank import verbinde
from reisekosten.einstellungen import Einstellungen

COOKIE_NAME = "reisekosten_sitzung"


class NichtAngemeldet(Exception):
    """Wird zur Weiterleitung auf die Anmeldeseite (siehe app.py)."""


def einstellungen(request: Request) -> Einstellungen:
    wert: Einstellungen = request.app.state.einstellungen
    return wert


def _db(request: Request) -> Iterator[sqlite3.Connection]:
    verbindung = verbinde(einstellungen(request).datenverzeichnis)
    try:
        yield verbindung
    finally:
        verbindung.close()


Db = Annotated[sqlite3.Connection, Depends(_db)]


def pfad(request: Request, ziel: str) -> str:
    """Pfad inklusive Unterpfad hinter Traefik (relativ zum Host, kein fremder Host möglich)."""
    return f"{request.scope.get('root_path', '')}{ziel}"


def angemeldeter_benutzer(request: Request, db: Db) -> Benutzer | None:
    return benutzer_zur_sitzung(db, request.cookies.get(COOKIE_NAME), request.app.state.uhr)


def pflicht_anmeldung(request: Request, db: Db) -> Benutzer:
    benutzer = angemeldeter_benutzer(request, db)
    if benutzer is None:
        raise NichtAngemeldet
    return benutzer


Angemeldet = Annotated[Benutzer, Depends(pflicht_anmeldung)]
