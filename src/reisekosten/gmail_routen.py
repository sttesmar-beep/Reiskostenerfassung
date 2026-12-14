"""Seiten für Gmail: passende Nachrichten mit Anhängen anzeigen, Anhänge als Entwurf übernehmen oder
ignorieren; dazu der öffentliche Rückruf von Google nach der Erlaubnis (geschützt durch state und PKCE)."""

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

from reisekosten import belege, eingaben, geheimnisse, gmail, google_zugang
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

MAX_JE_AUFRUF = 20


def _seite(request: Request, status: int = 200, **werte: Any) -> HTMLResponse:
    werte.setdefault("eingerichtet", True)
    werte.setdefault("fehler", "")
    werte.setdefault("neu_verbinden", False)
    werte.setdefault("nachrichten", [])
    werte.setdefault("gemerkt", {})
    werte.setdefault("ignoriert", [])
    werte.setdefault("uebernommen", [])
    werte.setdefault("konto", "")
    werte.setdefault("suche", "")
    werte.setdefault("meldung", "")
    html = rendere("gmail.html", titel="Gmail", basis=pfad(request, ""), aktiv="gmail.html", **werte)
    return HTMLResponse(html, status_code=status)


def _meldung(uebernommen: int, fehler: int) -> str:
    teile = []
    if uebernommen:
        teile.append(f"{uebernommen} Anhang/Anhänge übernommen – unter „Übersicht“ als Entwurf zum Prüfen.")
    if fehler:
        teile.append(f"{fehler} Anhang/Anhänge konnten nicht übernommen werden.")
    return " ".join(teile)


def _fehlerseite(request: Request, f: GmailFehler, **werte: Any) -> HTMLResponse:
    return _seite(request, 502, fehler=str(f), neu_verbinden=isinstance(f, gmail.NeuVerbinden), **werte)


@router.get("/gmail")
async def gmail_seite(
    request: Request, db: Db, uebernommen: int = 0, fehlgeschlagen: int = 0
) -> HTMLResponse:
    meldung = _meldung(max(0, min(uebernommen, 999)), max(0, min(fehlgeschlagen, 999)))
    suche = google_zugang.gmail_suche(db)
    try:
        q = google_zugang.gmail_quelle(request)
        if q is None:
            return _seite(request, eingerichtet=False)
        nachrichten = await run_in_threadpool(q.suche, suche)
    except GmailFehler as f:
        return _fehlerseite(request, f, meldung=meldung, suche=suche)
    gemerkt = liste_gmail(db)
    return _seite(
        request,
        konto=q.konto,
        suche=suche,
        meldung=meldung,
        nachrichten=nachrichten,
        gemerkt=gemerkt,
        ignoriert=[e for e in gemerkt.values() if e.status == "ignoriert"],
        uebernommen=[e for e in gemerkt.values() if e.status == "uebernommen"],
    )


def _uebernimm(request: Request, db: sqlite3.Connection, q: Gmail, ids: list[str]) -> tuple[int, int]:
    gemerkt = liste_gmail(db)
    jetzt: datetime = request.app.state.uhr()
    datenverzeichnis = einstellungen(request).datenverzeichnis
    ok = fehler = 0
    for anhang_id in ids:
        if anhang_id in gemerkt:
            continue
        try:
            a, n = q.anhang(anhang_id)  # nur Anhänge, die es in Gmail wirklich gibt
            inhalt = q.lade(anhang_id)
            relativ, mime, groesse = belege.speichere(
                datenverzeichnis, beleg_jahr(inhalt, n.datum, jetzt.year), io.BytesIO(inhalt)
            )
        except (GmailFehler, belege.BelegAbgelehnt) as f:
            if isinstance(f, gmail.NeuVerbinden):
                raise
            log.warning("Gmail-Anhang nicht übernommen: %s", type(f).__name__)
            fehler += 1
            continue
        zeit = jetzt.isoformat(timespec="seconds")
        try:
            with transaktion(db):
                lege_entwurf_an(db, Beleg(0, None, None, relativ, a.name, mime, groesse, zeit))
                merke_gmail(db, DriveEintrag(anhang_id, a.name, "uebernommen", zeit))
        except sqlite3.IntegrityError:  # gleichzeitig schon übernommen
            belege.loesche_dateien(datenverzeichnis, [relativ])
            continue
        ok += 1
    log.info("Gmail: %d übernommen, %d fehlgeschlagen", ok, fehler)
    return ok, fehler


@router.post("/gmail/uebernehmen")
async def gmail_uebernehmen(request: Request, db: Db) -> Response:
    form = await request.form()
    try:
        ids = list(dict.fromkeys(str(w) for w in form.getlist("anhang") if isinstance(w, str)))
    finally:
        await form.close()
    ids = [i for i in ids if gmail.gueltige_anhang_id(i)]
    if not ids:
        return RedirectResponse(pfad(request, "/gmail"), status_code=303)
    try:
        q = google_zugang.gmail_quelle(request)
        if q is None:
            return _seite(request, 400, eingerichtet=False)
        ok, fehler = await run_in_threadpool(_uebernimm, request, db, q, ids[:MAX_JE_AUFRUF])
    except GmailFehler as f:
        return _fehlerseite(request, f)
    fehler += max(0, len(ids) - MAX_JE_AUFRUF)
    return RedirectResponse(
        pfad(request, f"/gmail?uebernommen={ok}&fehlgeschlagen={fehler}"), status_code=303
    )


@router.post("/gmail/{anhang_id}/ignorieren")
async def gmail_ignorieren(request: Request, db: Db, anhang_id: str) -> Response:
    if not gmail.gueltige_anhang_id(anhang_id):
        return RedirectResponse(pfad(request, "/gmail"), status_code=303)
    form = await request.form()
    try:
        name = eingaben.text(str(form.get("name", "")), "Name", 255) or anhang_id
    except eingaben.Ungueltig:
        name = anhang_id
    finally:
        await form.close()
    try:
        merke_gmail(
            db,
            DriveEintrag(anhang_id, name, "ignoriert", request.app.state.uhr().isoformat(timespec="seconds")),
        )
    except sqlite3.IntegrityError:
        pass  # schon gemerkt
    return RedirectResponse(pfad(request, "/gmail"), status_code=303)


@router.post("/gmail/{anhang_id}/wieder")
def gmail_wieder(request: Request, db: Db, anhang_id: str) -> Response:
    vergiss_gmail(db, anhang_id)
    return RedirectResponse(pfad(request, "/gmail"), status_code=303)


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
