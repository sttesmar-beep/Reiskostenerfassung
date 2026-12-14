"""Web-Anwendung (FastAPI)."""

from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

from reisekosten import __doc__ as beschreibung
from reisekosten.einstellungen import Einstellungen, lade_einstellungen
from reisekosten.protokoll import richte_logging_ein
from reisekosten.seiten import rendere

log = logging.getLogger(__name__)


def gesundheit() -> dict[str, str]:
    """Für die Start-/Seitenprüfung und den Update-Befehl."""
    return {"status": "ok"}


def startseite() -> HTMLResponse:
    return HTMLResponse(rendere("start.html", titel="Übersicht", hinweis="Im Aufbau."))


def erstelle_app(einstellungen: Einstellungen | None = None) -> FastAPI:
    einstellungen = einstellungen or lade_einstellungen()
    richte_logging_ein(einstellungen.log_level)
    app = FastAPI(
        title="Reisekosten",
        description=beschreibung or "",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    # Die App läuft hinter Traefik unter einem Unterpfad. Der Präfix kommt aus den Einstellungen und wird
    # beim Serverstart als Root-Path gesetzt (FastAPI rät vom Parameter root_path ab).
    app.state.pfad_praefix = einstellungen.pfad_praefix
    app.add_api_route("/", startseite, methods=["GET"], response_class=HTMLResponse)
    app.add_api_route("/gesundheit", gesundheit, methods=["GET"])
    log.info("App erstellt (Präfix %r)", einstellungen.pfad_praefix)
    return app
