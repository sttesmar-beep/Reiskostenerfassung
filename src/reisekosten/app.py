"""Web-Anwendung (FastAPI)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from reisekosten import __doc__ as beschreibung
from reisekosten import drive_routen, gmail_routen, pwa, routen, system_routen
from reisekosten.anmeldung import (
    SITZUNGSDAUER,
    AnmeldeFehler,
    KontoGesperrt,
    jetzt_utc,
    melde_ab,
    melde_an,
)
from reisekosten.datenbank import migriere, verbinde
from reisekosten.einstellungen import Einstellungen, lade_einstellungen
from reisekosten.protokoll import richte_logging_ein
from reisekosten.seiten import rendere
from reisekosten.web import (
    COOKIE_NAME,
    Db,
    NichtAngemeldet,
    angemeldeter_benutzer,
    einstellungen,
    pfad,
)

__all__ = ["COOKIE_NAME", "Db", "erstelle_app", "innere_app"]

log = logging.getLogger(__name__)

SICHERHEITS_HEADER = {
    "Content-Security-Policy": (
        "default-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Cache-Control": "no-store",
}


_einstellungen = einstellungen
_pfad = pfad
_angemeldeter_benutzer = angemeldeter_benutzer


def gesundheit() -> dict[str, str]:
    """Für die Start-/Seitenprüfung und den Update-Befehl (ohne Anmeldung)."""
    return {"status": "ok"}


def _anmeldeseite(request: Request, fehler: str = "", status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        rendere(
            "anmelden.html",
            titel="Anmelden",
            fehler=fehler,
            ziel=_pfad(request, "/anmelden"),
            basis=_pfad(request, ""),
        ),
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


async def _zur_anmeldung(request: Request, _fehler: Exception) -> Response:
    return RedirectResponse(_pfad(request, "/anmelden"), status_code=303)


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
    app.include_router(routen.router)
    app.include_router(drive_routen.router)
    app.include_router(system_routen.router)
    app.include_router(gmail_routen.router)
    app.include_router(gmail_routen.oeffentlich)
    app.include_router(pwa.router)
    app.mount("/statisch", StaticFiles(packages=[("reisekosten", "statisch")]), name="statisch")
    app.add_exception_handler(NichtAngemeldet, _zur_anmeldung)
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
