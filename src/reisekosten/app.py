"""Web-Anwendung (FastAPI)."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Awaitable, Callable, Iterator
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from reisekosten import __doc__ as beschreibung
from reisekosten.anmeldung import (
    SITZUNGSDAUER,
    AnmeldeFehler,
    Benutzer,
    KontoGesperrt,
    benutzer_zur_sitzung,
    jetzt_utc,
    melde_ab,
    melde_an,
)
from reisekosten.datenbank import migriere, verbinde
from reisekosten.einstellungen import Einstellungen, lade_einstellungen
from reisekosten.protokoll import richte_logging_ein
from reisekosten.seiten import rendere

log = logging.getLogger(__name__)

COOKIE_NAME = "reisekosten_sitzung"

SICHERHEITS_HEADER = {
    "Content-Security-Policy": (
        "default-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def _einstellungen(request: Request) -> Einstellungen:
    wert: Einstellungen = request.app.state.einstellungen
    return wert


def _db(request: Request) -> Iterator[sqlite3.Connection]:
    verbindung = verbinde(_einstellungen(request).datenverzeichnis)
    try:
        yield verbindung
    finally:
        verbindung.close()


Db = Annotated[sqlite3.Connection, Depends(_db)]


def _pfad(request: Request, ziel: str) -> str:
    """Pfad inklusive Unterpfad hinter Traefik (relativ zum Host, kein fremder Host möglich)."""
    return f"{request.scope.get('root_path', '')}{ziel}"


def _angemeldeter_benutzer(request: Request, db: Db) -> Benutzer | None:
    return benutzer_zur_sitzung(db, request.cookies.get(COOKIE_NAME), request.app.state.uhr)


def gesundheit() -> dict[str, str]:
    """Für die Start-/Seitenprüfung und den Update-Befehl (ohne Anmeldung)."""
    return {"status": "ok"}


def startseite(request: Request, db: Db) -> Response:
    benutzer = _angemeldeter_benutzer(request, db)
    if benutzer is None:
        return RedirectResponse(_pfad(request, "/anmelden"), status_code=303)
    return HTMLResponse(
        rendere(
            "start.html",
            titel="Übersicht",
            hinweis="Im Aufbau.",
            benutzer=benutzer.name,
            abmelden_url=_pfad(request, "/abmelden"),
        )
    )


def _anmeldeseite(request: Request, fehler: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        rendere("anmelden.html", titel="Anmelden", fehler=fehler, ziel=_pfad(request, "/anmelden")),
        status_code=status,
    )


def anmelden_seite(request: Request) -> HTMLResponse:
    return _anmeldeseite(request)


def anmelden(
    request: Request, db: Db, name: Annotated[str, Form()] = "", passwort: Annotated[str, Form()] = ""
) -> Response:
    try:
        token = melde_an(db, name, passwort, request.app.state.uhr)
    except KontoGesperrt:
        return _anmeldeseite(request, "Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.", 429)
    except AnmeldeFehler:
        return _anmeldeseite(request, "Name oder Passwort falsch.", 401)
    antwort = RedirectResponse(_pfad(request, "/"), status_code=303)
    antwort.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(SITZUNGSDAUER.total_seconds()),
        path=_pfad(request, "/"),
        secure=_einstellungen(request).cookie_secure,
        httponly=True,
        samesite="strict",
    )
    return antwort


def abmelden(request: Request, db: Db) -> Response:
    melde_ab(db, request.cookies.get(COOKIE_NAME))
    antwort = RedirectResponse(_pfad(request, "/anmelden"), status_code=303)
    antwort.delete_cookie(COOKIE_NAME, path=_pfad(request, "/"))
    return antwort


async def _sicherheit(request: Request, weiter: Callable[[Request], Awaitable[Response]]) -> Response:
    # Schutz gegen fremde Formulare (zusätzlich zu SameSite=Strict): Origin muss zum eigenen Host passen.
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            log.warning("Anfrage mit fremdem Origin abgelehnt: %s", origin)
            return JSONResponse({"fehler": "fremder Ursprung"}, status_code=403)
    antwort = await weiter(request)
    for name, wert in SICHERHEITS_HEADER.items():
        antwort.headers.setdefault(name, wert)
    return antwort


def _erstelle_innere_app(einstellungen: Einstellungen) -> FastAPI:
    app = FastAPI(
        title="Reisekosten",
        description=beschreibung or "",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.einstellungen = einstellungen
    app.state.uhr = jetzt_utc
    app.add_api_route("/", startseite, methods=["GET"])
    app.add_api_route("/anmelden", anmelden_seite, methods=["GET"])
    app.add_api_route("/anmelden", anmelden, methods=["POST"])
    app.add_api_route("/abmelden", abmelden, methods=["POST"])
    app.add_api_route("/gesundheit", gesundheit, methods=["GET"])
    return app


def innere_app(app: FastAPI) -> FastAPI:
    """Die eigentliche App (bei Präfix unter dem Unterpfad eingehängt)."""
    innen: FastAPI = getattr(app.state, "innen", app)
    return innen


def erstelle_app(einstellungen: Einstellungen | None = None) -> FastAPI:
    einstellungen = einstellungen or lade_einstellungen()
    richte_logging_ein(einstellungen.log_level)
    verbindung = verbinde(einstellungen.datenverzeichnis)
    try:
        version = migriere(verbindung)
    finally:
        verbindung.close()
    innen = _erstelle_innere_app(einstellungen)
    praefix = einstellungen.pfad_praefix
    if praefix:
        # Traefik leitet den vollen Pfad (/reisekosten/...) weiter; die App hängt selbst unter dem Präfix.
        # So gilt derselbe Weg im Test, lokal und im Betrieb (kein Root-Path-Sonderweg im Server).
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        app.add_api_route(
            praefix, lambda: RedirectResponse(f"{praefix}/", status_code=308), include_in_schema=False
        )
        app.mount(praefix, innen)
        app.state.innen = innen
    else:
        app = innen
    app.state.pfad_praefix = praefix
    app.middleware("http")(_sicherheit)
    log.info("App erstellt (Präfix %r, Datenbank-Version %d)", praefix, version)
    return app
