"""Seite „System“: laufende Version, verfügbares Update, Update starten (mit Passwort) und Fortschritt;
Anbindung von Google Drive (Schlüssel, Ordner) und Gmail (OAuth-Client, Verbindung, Suche)."""

from __future__ import annotations

import logging
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.datastructures import UploadFile

from reisekosten import drive, geheimnisse, gmail, google_zugang, systemupdate
from reisekosten.anmeldung import AnmeldeFehler, Benutzer, KontoGesperrt, pruefe_passwort
from reisekosten.seiten import rendere
from reisekosten.speicher import setze_einstellung
from reisekosten.web import Angemeldet, Db, einstellungen, pfad, pflicht_anmeldung

log = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(pflicht_anmeldung)])

NICHT_EINGERICHTET = "Updates aus der App sind auf diesem Server nicht eingerichtet (siehe docs/betrieb.md)."


def _steuerung(request: Request) -> Path | None:
    return einstellungen(request).steuerung


def _jetzt(request: Request) -> datetime:
    jetzt: datetime = request.app.state.uhr()
    return jetzt


def _seite(request: Request, db: sqlite3.Connection, status: int = 200, **werte: Any) -> HTMLResponse:
    steuerung = _steuerung(request)
    version = einstellungen(request).version
    werte.setdefault("fehler", "")
    werte.setdefault("meldung", "")
    werte.setdefault("google_link", "")
    for name, wert in google_zugang.status_werte(request, db).items():
        werte.setdefault(name, wert)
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
def system(request: Request, db: Db, meldung: str = "") -> HTMLResponse:
    return _seite(request, db, meldung=MELDUNGEN.get(meldung, ""))  # nur feste Texte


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


def _passwort_fehler(db: sqlite3.Connection, request: Request, benutzer: Benutzer, passwort: object) -> str:
    """Leer, wenn das Passwort stimmt; sonst der Text für die Seite (Fehlversuche zählen zur Sperre)."""
    try:
        pruefe_passwort(
            db, benutzer.name, passwort if isinstance(passwort, str) else "", request.app.state.uhr
        )
    except KontoGesperrt:
        return "Zu viele Fehlversuche – das Konto ist vorübergehend gesperrt."
    except AnmeldeFehler:
        return "Passwort falsch – nichts geändert."
    return ""


@router.post("/system/update")
async def update_starten(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    form = await request.form()
    passwort = form.get("passwort", "")
    await form.close()
    steuerung = _steuerung(request)
    if steuerung is None:
        return _seite(request, db, 400, fehler=NICHT_EINGERICHTET)
    if systemupdate.lies_status(steuerung, _jetzt(request)).laeuft:
        return _seite(request, db, 409, fehler="Ein Update ist bereits angefordert oder läuft.")
    if fehler := _passwort_fehler(db, request, benutzer, passwort):
        return _seite(request, db, 400, fehler=fehler.replace("nichts geändert", "Update nicht gestartet"))
    try:
        systemupdate.fordere_an(steuerung, "update")
    except systemupdate.SteuerungFehler as f:
        return _seite(request, db, 500, fehler=str(f))
    log.info("Update aus der App angefordert")
    return RedirectResponse(pfad(request, "/system#fortschritt"), status_code=303)


@router.post("/system/pruefen")
def update_pruefen(request: Request, db: Db) -> Response:
    steuerung = _steuerung(request)
    if steuerung is None:
        return _seite(request, db, 400, fehler=NICHT_EINGERICHTET)
    try:
        systemupdate.fordere_an(steuerung, "pruefen")
    except systemupdate.SteuerungFehler as fehler:
        return _seite(request, db, 500, fehler=str(fehler))
    return RedirectResponse(pfad(request, "/system#verfuegbar"), status_code=303)


# --- Google Drive --------------------------------------------------------------------------------
async def _formular(
    request: Request, datei_feld: str = "", max_bytes: int = 0
) -> tuple[dict[str, str], bytes]:
    """Textfelder und (optional) den Inhalt einer hochgeladenen Datei, höchstens max_bytes + 1 Bytes."""
    form = await request.form()
    try:
        felder = {k: v for k, v in form.items() if isinstance(v, str)}
        datei = form.get(datei_feld) if datei_feld else None
        inhalt = await datei.read(max_bytes + 1) if isinstance(datei, UploadFile) else b""
    finally:
        await form.close()
    return felder, inhalt


def _ablage(request: Request) -> Path | None:
    return einstellungen(request).geheim


def _nach(request: Request, anker: str, meldung: str = "") -> Response:
    ziel = f"/system?meldung={meldung}#{anker}" if meldung else f"/system#{anker}"
    return RedirectResponse(pfad(request, ziel), status_code=303)


MELDUNGEN = {
    "ordner": "Drive-Ordner gespeichert.",
    "ordner-zurueck": "Drive-Ordner zurückgesetzt – es gilt wieder die Einstellung des Servers.",
    "schluessel": "Drive-Schlüssel geprüft (Anmeldung bei Google erfolgreich) und gespeichert.",
    "schluessel-weg": "Drive-Schlüssel entfernt.",
    "client": "Gmail-Client geprüft und gespeichert. Jetzt „Mit Gmail verbinden“.",
    "client-weg": "Gmail-Client und Verbindung entfernt.",
    "verbunden": "Gmail verbunden.",
    "getrennt": "Gmail getrennt.",
    "suche": "Gmail-Suche gespeichert.",
}


def _speichere_geheim(request: Request, name: str, inhalt: bytes) -> str:
    """Leer bei Erfolg, sonst Fehlertext."""
    ablage = _ablage(request)
    if ablage is None:
        return ABLAGE_FEHLT
    try:
        geheimnisse.schreibe(ablage, name, inhalt)
    except geheimnisse.GeheimFehler as f:
        return str(f)
    google_zugang.vergiss_verbindungen(request)
    return ""


def _loesche_geheim(request: Request, *namen: str) -> str:
    ablage = _ablage(request)
    if ablage is None:
        return ABLAGE_FEHLT
    try:
        for name in namen:
            geheimnisse.loesche(ablage, name)
    except geheimnisse.GeheimFehler as f:
        return str(f)
    google_zugang.vergiss_verbindungen(request)
    return ""


ABLAGE_FEHLT = "Keine Ablage für Schlüssel eingerichtet (REISEKOSTEN_GEHEIM, siehe docs/betrieb.md)."


@router.post("/system/drive/ordner")
async def drive_ordner(request: Request, db: Db) -> Response:
    felder, _ = await _formular(request)
    text = felder.get("ordner", "").strip()
    if felder.get("zuruecksetzen"):
        setze_einstellung(db, google_zugang.EINSTELLUNG_ORDNER, None)
        google_zugang.vergiss_verbindungen(request)
        return _nach(request, "drive", "ordner-zurueck")
    ordner = drive.ordner_aus_link(text)
    if ordner is None:
        return _seite(
            request,
            db,
            400,
            fehler="Kein Drive-Ordner erkannt – den Link aus der Adresszeile von Drive einfügen.",
        )
    setze_einstellung(db, google_zugang.EINSTELLUNG_ORDNER, ordner)
    google_zugang.vergiss_verbindungen(request)
    log.info("Drive-Ordner in der App eingestellt")
    return _nach(request, "drive", "ordner")


def _drive_testen(request: Request, db: sqlite3.Connection) -> str:
    q = google_zugang.drive_quelle(request, db)
    if q is None:
        raise drive.DriveFehler("Drive ist nicht vollständig eingerichtet (Schlüssel und Ordner nötig).")
    name = q.ordner() if isinstance(q, drive.Drive) else ""
    anzahl = len(q.dateien())
    return f"Verbindung in Ordnung: Ordner „{name}“, {anzahl} Rechnungsdatei(en) (PDF/Fotos)."


@router.post("/system/drive/testen")
async def drive_testen(request: Request, db: Db) -> Response:
    try:
        meldung = await run_in_threadpool(_drive_testen, request, db)
    except drive.DriveFehler as f:
        return _seite(request, db, 502, fehler=f"Drive: {f}")
    return _seite(request, db, meldung=meldung)


def _pruefe_drive_schluessel(request: Request, inhalt: bytes) -> str:
    """Prüft Format und Anmeldung bei Google; gibt das Dienstkonto zurück (DriveFehler sonst)."""
    d = drive.Drive(inhalt, "", transport=google_zugang.drive_transport(request))
    d.anmeldung_testen()
    return d.konto


@router.post("/system/drive/schluessel")
async def drive_schluessel(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, inhalt = await _formular(request, "datei", drive.MAX_SCHLUESSEL)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    if not inhalt:
        return _seite(request, db, 400, fehler="Bitte die Schlüsseldatei (JSON) auswählen.")
    if len(inhalt) > drive.MAX_SCHLUESSEL:
        return _seite(request, db, 400, fehler="Datei zu groß für einen Schlüssel.")
    try:
        konto = await run_in_threadpool(_pruefe_drive_schluessel, request, inhalt)
    except drive.DriveFehler as f:
        return _seite(request, db, 400, fehler=f"Schlüssel nicht gespeichert: {f}")
    if fehler := _speichere_geheim(request, google_zugang.DRIVE_SCHLUESSEL, inhalt):
        return _seite(request, db, 500, fehler=fehler)
    log.info("Drive-Schlüssel in der App hinterlegt (Dienstkonto %s)", konto)
    return _nach(request, "drive", "schluessel")


@router.post("/system/drive/schluessel/entfernen")
async def drive_schluessel_entfernen(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, _ = await _formular(request)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    if fehler := _loesche_geheim(request, google_zugang.DRIVE_SCHLUESSEL):
        return _seite(request, db, 500, fehler=fehler)
    return _nach(request, "drive", "schluessel-weg")


# --- Gmail ---------------------------------------------------------------------------------------
_monoton = time.monotonic  # im Test ersetzbar
GUELTIGKEIT_ANMELDUNG = 600  # Sekunden zwischen „Verbinden“ und Rückkehr von Google
MAX_OFFENE_ANMELDUNGEN = 5


@router.post("/system/gmail/client")
async def gmail_client(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, inhalt = await _formular(request, "datei", gmail.MAX_CLIENT)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    if not inhalt:
        return _seite(request, db, 400, fehler="Bitte die Client-Datei (JSON) auswählen.")
    if len(inhalt) > gmail.MAX_CLIENT:
        return _seite(request, db, 400, fehler="Datei zu groß für einen OAuth-Client.")
    try:
        gmail.lies_client(inhalt)
    except gmail.GmailFehler as f:
        return _seite(request, db, 400, fehler=f"Client nicht gespeichert: {f}")
    if fehler := _speichere_geheim(request, google_zugang.GMAIL_CLIENT, inhalt):
        return _seite(request, db, 500, fehler=fehler)
    log.info("Gmail-Client in der App hinterlegt")
    return _nach(request, "gmail", "client")


def _trenne(request: Request) -> str:
    """Erlaubnis bei Google widerrufen (wenn möglich) und Token-Datei löschen."""
    q = google_zugang.gmail_quelle_oder_none(request)
    if q is not None and not q.widerrufe():
        log.warning("Gmail-Erlaubnis konnte bei Google nicht widerrufen werden")
    return _loesche_geheim(request, google_zugang.GMAIL_TOKEN)


@router.post("/system/gmail/client/entfernen")
async def gmail_client_entfernen(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, _ = await _formular(request)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    fehler = await run_in_threadpool(_trenne, request) or _loesche_geheim(request, google_zugang.GMAIL_CLIENT)
    if fehler:
        return _seite(request, db, 500, fehler=fehler)
    return _nach(request, "gmail", "client-weg")


@router.post("/system/gmail/verbinden")
async def gmail_verbinden(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, _ = await _formular(request)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    client = google_zugang.gmail_client(request)
    if client is None:
        return _seite(request, db, 400, fehler="Zuerst die Client-Datei von Google hochladen.")
    if not google_zugang.ablage_beschreibbar(request):
        fehler = ABLAGE_FEHLT if _ablage(request) is None else geheimnisse.NICHT_BESCHREIBBAR
        return _seite(request, db, 500, fehler=fehler)
    state, verifier, challenge = gmail.neue_anmeldung()
    rueckruf = google_zugang.rueckruf_adresse(request)
    offen = _offene_anmeldungen(request)
    while len(offen) >= MAX_OFFENE_ANMELDUNGEN:
        offen.pop(next(iter(offen)))
    offen[state] = (verifier, rueckruf, _monoton() + GUELTIGKEIT_ANMELDUNG)
    link = gmail.anmeldeadresse(client, rueckruf, state, challenge)
    # Kein Weiterleiten aus dem Formular (CSP form-action 'self'): normaler Link auf der Seite.
    return _seite(request, db, google_link=link)


def _offene_anmeldungen(request: Request) -> dict[str, tuple[str, str, float]]:
    offen: dict[str, tuple[str, str, float]] | None = getattr(request.app.state, "gmail_anmeldungen", None)
    if offen is None:
        offen = {}
        request.app.state.gmail_anmeldungen = offen
    jetzt = _monoton()
    for state in [s for s, (_, _, ablauf) in offen.items() if ablauf < jetzt]:
        del offen[state]
    return offen


def nimm_anmeldung(request: Request, state: str) -> tuple[str, str] | None:
    """(code_verifier, Rückruf-Adresse) zu einem state – nur einmal und nur innerhalb der Gültigkeit."""
    eintrag = _offene_anmeldungen(request).pop(state, None)
    return (eintrag[0], eintrag[1]) if eintrag else None


@router.post("/system/gmail/trennen")
async def gmail_trennen(request: Request, db: Db, benutzer: Angemeldet) -> Response:
    felder, _ = await _formular(request)
    if fehler := _passwort_fehler(db, request, benutzer, felder.get("passwort", "")):
        return _seite(request, db, 400, fehler=fehler)
    if fehler := await run_in_threadpool(_trenne, request):
        return _seite(request, db, 500, fehler=fehler)
    return _nach(request, "gmail", "getrennt")


@router.post("/system/gmail/suche")
async def gmail_suche(request: Request, db: Db) -> Response:
    felder, _ = await _formular(request)
    if felder.get("zuruecksetzen"):
        setze_einstellung(db, google_zugang.EINSTELLUNG_SUCHE, None)
        return _nach(request, "gmail", "suche")
    try:
        suche = gmail.pruefe_suche(felder.get("suche", ""))
    except ValueError as f:
        return _seite(request, db, 400, fehler=str(f))
    setze_einstellung(db, google_zugang.EINSTELLUNG_SUCHE, suche)
    return _nach(request, "gmail", "suche")
