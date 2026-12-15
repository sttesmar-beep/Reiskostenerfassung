"""Seiten für Gmail: passende Nachrichten anzeigen; je Nachricht „Als Buchung übernehmen“ (Mailtext als PDF)
oder je Anhang „Als Rechnung übernehmen“ – beides öffnet direkt das vorausgefüllte Wochenformular; Nachrichten
ausblenden; dazu der öffentliche Rückruf von Google nach der Erlaubnis (geschützt durch state und PKCE)."""

from __future__ import annotations

import io
import logging
import re
import sqlite3
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from reisekosten import belege, eingaben, geheimnisse, gmail, google_zugang, textpdf
from reisekosten.drive_routen import beleg_jahr
from reisekosten.gmail import Gmail, GmailFehler
from reisekosten.seiten import rendere
from reisekosten.speicher import (
    Beleg,
    DriveEintrag,
    lege_entwurf_an,
    liste_gmail,
    merke_gmail,
    transaktion,
    vergiss_gmail,
)
from reisekosten.system_routen import nimm_anmeldung
from reisekosten.web import Db, einstellungen, pfad, pflicht_anmeldung

log = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(pflicht_anmeldung)])
oeffentlich = APIRouter()  # nur der Rückruf von Google (das Sitzungs-Cookie kommt dort nicht mit)


def _seite(request: Request, status: int = 200, **werte: Any) -> HTMLResponse:
    werte.setdefault("eingerichtet", True)
    werte.setdefault("fehler", "")
    werte.setdefault("neu_verbinden", False)
    werte.setdefault("nachrichten", [])
    werte.setdefault("gemerkt", {})
    werte.setdefault("ignoriert", [])
    werte.setdefault("konto", "")
    werte.setdefault("suche", "")
    html = rendere("gmail.html", titel="Gmail", basis=pfad(request, ""), aktiv="gmail.html", **werte)
    return HTMLResponse(html, status_code=status)


def _fehlerseite(request: Request, f: GmailFehler, **werte: Any) -> HTMLResponse:
    return _seite(request, 502, fehler=str(f), neu_verbinden=isinstance(f, gmail.NeuVerbinden), **werte)


def _zurueck(request: Request) -> Response:
    return RedirectResponse(pfad(request, "/gmail"), status_code=303)


@router.get("/gmail")
async def gmail_seite(request: Request, db: Db) -> HTMLResponse:
    suche = google_zugang.gmail_suche(db)
    try:
        q = google_zugang.gmail_quelle(request)
        if q is None:
            return _seite(request, eingerichtet=False)
        nachrichten = await run_in_threadpool(q.suche, suche)
    except GmailFehler as f:
        return _fehlerseite(request, f, suche=suche)
    gemerkt = liste_gmail(db)
    return _seite(
        request,
        konto=q.konto,
        suche=suche,
        nachrichten=[n for n in nachrichten if n.id not in gemerkt],
        gemerkt=gemerkt,
        ignoriert=[e for e in gemerkt.values() if e.status == "ignoriert"],
    )


def _als_entwurf(
    request: Request,
    db: sqlite3.Connection,
    kennung: str,
    name: str,
    inhalt: bytes,
    eingang: str,
    buchung: bool,
) -> int:
    """Legt die Datei als Entwurf an und merkt sich die Kennung (beides oder nichts)."""
    jetzt: datetime = request.app.state.uhr()
    datenverzeichnis = einstellungen(request).datenverzeichnis
    relativ, mime, groesse = belege.speichere(
        datenverzeichnis, beleg_jahr(inhalt, eingang, jetzt.year), io.BytesIO(inhalt)
    )
    zeit = jetzt.isoformat(timespec="seconds")
    try:
        with transaktion(db):
            neu = lege_entwurf_an(db, Beleg(0, None, None, relativ, name, mime, groesse, zeit, buchung))
            merke_gmail(db, DriveEintrag(kennung, name, "uebernommen", zeit))
    except sqlite3.IntegrityError:  # gleichzeitig schon übernommen
        belege.loesche_dateien(datenverzeichnis, [relativ])
        raise
    return neu


def _buchung(request: Request, db: sqlite3.Connection, q: Gmail, nachricht_id: str) -> int:
    n = q.nachricht(nachricht_id)
    kopf = f"Betreff: {n.betreff}\nVon: {n.absender}\nEingang: {n.datum}\n\n"
    pdf = textpdf.pdf_aus_text("Mail aus Gmail", kopf + q.mailtext(nachricht_id))
    betreff = " ".join("".join(z for z in n.betreff if z <= "\uffff").split())  # ohne Emoji
    name = f"Mail {n.datum} {betreff}"[:200].strip() + ".pdf"
    return _als_entwurf(request, db, f"{nachricht_id}:mail", name, pdf, n.datum, buchung=True)


def _rechnung(request: Request, db: sqlite3.Connection, q: Gmail, anhang_id: str) -> int:
    a, n = q.anhang(anhang_id)  # nur Anhänge, die es in Gmail wirklich gibt
    return _als_entwurf(request, db, anhang_id, a.name, q.lade(anhang_id), n.datum, buchung=False)


async def _uebernimm(request: Request, db: sqlite3.Connection, kennung: str, art: str) -> Response:
    if kennung in liste_gmail(db):
        return _zurueck(request)
    try:
        q = google_zugang.gmail_quelle(request)
        if q is None:
            return _seite(request, 400, eingerichtet=False)
        schritt = _buchung if art == "buchung" else _rechnung
        neu = await run_in_threadpool(schritt, request, db, q, kennung)
    except GmailFehler as f:
        return _fehlerseite(request, f)
    except belege.BelegAbgelehnt as f:
        return _seite(request, 400, fehler=f"Nicht übernommen: {f}")
    except sqlite3.IntegrityError:
        return _zurueck(request)
    log.info("Gmail: %s als Entwurf %d übernommen", "Buchung" if art == "buchung" else "Rechnung", neu)
    # direkt in das vorausgefüllte Formular (neue Woche oder zu einer vorhandenen Woche)
    return RedirectResponse(pfad(request, f"/entwuerfe/{neu}"), status_code=303)


@router.post("/gmail/{nachricht_id}/buchung")
async def gmail_buchung(request: Request, db: Db, nachricht_id: str) -> Response:
    if not gmail.gueltige_nachricht_id(nachricht_id):
        return _zurueck(request)
    return await _uebernimm(request, db, nachricht_id, "buchung")


@router.post("/gmail/{anhang_id}/rechnung")
async def gmail_rechnung(request: Request, db: Db, anhang_id: str) -> Response:
    if not gmail.gueltige_anhang_id(anhang_id):
        return _zurueck(request)
    return await _uebernimm(request, db, anhang_id, "rechnung")


@router.post("/gmail/{nachricht_id}/ignorieren")
async def gmail_ignorieren(request: Request, db: Db, nachricht_id: str) -> Response:
    if not gmail.gueltige_nachricht_id(nachricht_id):
        return _zurueck(request)
    form = await request.form()
    try:
        name = eingaben.text(str(form.get("name", "")), "Name", 255) or nachricht_id
    except eingaben.Ungueltig:
        name = nachricht_id
    finally:
        await form.close()
    try:
        merke_gmail(
            db,
            DriveEintrag(
                nachricht_id, name, "ignoriert", request.app.state.uhr().isoformat(timespec="seconds")
            ),
        )
    except sqlite3.IntegrityError:
        pass  # schon gemerkt
    return _zurueck(request)


@router.post("/gmail/{kennung}/wieder")
def gmail_wieder(request: Request, db: Db, kennung: str) -> Response:
    vergiss_gmail(db, kennung)
    return _zurueck(request)


# --- Rückruf von Google --------------------------------------------------------------------------
_STATE = re.compile(r"[A-Za-z0-9_-]{20,100}")


def _rueckruf_seite(request: Request, status: int, ok: bool, text: str) -> HTMLResponse:
    html = rendere("gmail_rueckruf.html", titel="Gmail", basis=pfad(request, ""), ok=ok, text=text)
    return HTMLResponse(html, status_code=status, headers={"Cache-Control": "no-store"})


def _verbinde(request: Request, code: str, verifier: str, rueckruf: str) -> str:
    client = google_zugang.gmail_client(request)
    if client is None:
        raise GmailFehler("Die Client-Datei fehlt – unter „System“ erneut hochladen.")
    transport = google_zugang.gmail_transport(request)
    token = gmail.tausche_code(client, code, rueckruf, verifier, transport)
    vorlaeufig = gmail.Verbindung("", "", token)
    email = Gmail(client, vorlaeufig, transport=transport).profil()
    zeit: datetime = request.app.state.uhr()
    ablage = einstellungen(request).geheim
    if ablage is None:
        raise GmailFehler("Keine Ablage für Schlüssel eingerichtet.")
    try:
        geheimnisse.schreibe(
            ablage,
            google_zugang.GMAIL_TOKEN,
            gmail.verbindung_json(gmail.Verbindung(email, zeit.isoformat(timespec="seconds"), token)),
        )
    except geheimnisse.GeheimFehler as f:
        raise GmailFehler(str(f)) from None
    google_zugang.vergiss_verbindungen(request)
    log.info("Gmail verbunden")
    return email


@oeffentlich.get("/gmail/rueckruf")
async def gmail_rueckruf(request: Request, state: str = "", code: str = "", error: str = "") -> HTMLResponse:
    anmeldung = nimm_anmeldung(request, state) if _STATE.fullmatch(state) else None
    if anmeldung is None:
        log.warning("Gmail-Rückruf ohne gültige Anmeldung")
        return _rueckruf_seite(
            request,
            400,
            False,
            "Diese Anmeldung ist ungültig oder abgelaufen. Bitte unter „System“ neu starten.",
        )
    if error or not code or len(code) > 2048:
        text = (
            "Zugriff wurde bei Google nicht erlaubt."
            if error == "access_denied"
            else "Google hat abgebrochen."
        )
        return _rueckruf_seite(request, 400, False, text)
    verifier, rueckruf = anmeldung
    try:
        email = await run_in_threadpool(_verbinde, request, code, verifier, rueckruf)
    except GmailFehler as f:
        return _rueckruf_seite(request, 502, False, str(f))
    return _rueckruf_seite(request, 200, True, f"Gmail verbunden: {email}")
