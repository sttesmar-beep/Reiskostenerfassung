"""Seite „System“: laufende Version, verfügbares Update, Update starten (mit Passwort) und Fortschritt."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from reisekosten import systemupdate
from reisekosten.anmeldung import AnmeldeFehler, KontoGesperrt, pruefe_passwort
from reisekosten.seiten import rendere
from reisekosten.web import Angemeldet, Db, einstellungen, pfad, pflicht_anmeldung

log = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(pflicht_anmeldung)])

NICHT_EINGERICHTET = "Updates aus der App sind auf diesem Server nicht eingerichtet (siehe docs/betrieb.md)."


def _steuerung(request: Request) -> Path | None:
    return einstellungen(request).steuerung


def _jetzt(request: Request) -> datetime:
    jetzt: datetime = request.app.state.uhr()
    return jetzt


def _seite(request: Request, status: int = 200, **werte: Any) -> HTMLResponse:
    steuerung = _steuerung(request)
    version = einstellungen(request).version
    werte.setdefault("fehler", "")
    if steuerung is not None:
        werte.setdefault("update", systemupdate.lies_status(steuerung, _jetzt(request)))
        werte.setdefault("verfuegbar", systemupdate.lies_verfuegbar(steuerung, version))
    html = rendere(
        "system.html",
        titel="System",
        basis=pfad(request, ""),
        aktiv="system.html",
        eingerichtet=steuerung is not None,
        version=version[:7],
        schritte=systemupdate.SCHRITTE,
        **werte,
    )
    return HTMLResponse(html, status_code=status)


@router.get("/system")
def system(request: Request) -> HTMLResponse:
    return _seite(request)


@router.get("/system/status")
def system_status(request: Request) -> Response:
    """Fortschritt für die Anzeige (wird von app.js alle 2 Sekunden abgefragt)."""
    steuerung = _steuerung(request)
    if steuerung is None:
        return JSONResponse({"zustand": "keiner"}, status_code=404)
    s = systemupdate.lies_status(steuerung, _jetzt(request))
    return JSONResponse(
        {
            "zustand": s.zustand,
            "schritt": s.schritt,
            "schritte": s.schritte,
            "text": s.text,
            "grund": s.grund,
            "veraltet": s.veraltet,
            "protokoll": list(s.protokoll),
            "version": einstellungen(request).version[:7],
        }
    )


@router.post("/system/update")
async def update_starten(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    form = await request.form()
    passwort = form.get("passwort", "")
    await form.close()
    steuerung = _steuerung(request)
    if steuerung is None:
        return _seite(request, 400, fehler=NICHT_EINGERICHTET)
    if systemupdate.lies_status(steuerung, _jetzt(request)).laeuft:
        return _seite(request, 409, fehler="Ein Update ist bereits angefordert oder läuft.")
    try:
        pruefe_passwort(
            db, benutzer.name, passwort if isinstance(passwort, str) else "", request.app.state.uhr
        )
    except KontoGesperrt:
        return _seite(request, 400, fehler="Zu viele Fehlversuche – das Konto ist vorübergehend gesperrt.")
    except AnmeldeFehler:
        return _seite(request, 400, fehler="Passwort falsch – Update nicht gestartet.")
    try:
        systemupdate.fordere_an(steuerung, "update")
    except systemupdate.SteuerungFehler as fehler:
        return _seite(request, 500, fehler=str(fehler))
    log.info("Update aus der App angefordert")
    return RedirectResponse(pfad(request, "/system#fortschritt"), status_code=303)


@router.post("/system/pruefen")
def update_pruefen(request: Request) -> Response:
    steuerung = _steuerung(request)
    if steuerung is None:
        return _seite(request, 400, fehler=NICHT_EINGERICHTET)
    try:
        systemupdate.fordere_an(steuerung, "pruefen")
    except systemupdate.SteuerungFehler as fehler:
        return _seite(request, 500, fehler=str(fehler))
    return RedirectResponse(pfad(request, "/system#verfuegbar"), status_code=303)
