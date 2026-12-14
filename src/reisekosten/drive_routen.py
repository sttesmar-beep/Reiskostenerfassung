"""Seiten für den Drive-Ordner: neue Rechnungen anzeigen, als Entwurf übernehmen oder ignorieren."""

from __future__ import annotations

import io
import logging
import sqlite3
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from reisekosten import belege, eingaben, rechnung
from reisekosten.drive import Drive, DriveDatei, DriveFehler, DriveQuelle, gueltige_id
from reisekosten.seiten import rendere
from reisekosten.speicher import (
    Beleg,
    DriveEintrag,
    lege_entwurf_an,
    liste_drive,
    merke_drive,
    transaktion,
    vergiss_drive,
)
from reisekosten.web import Db, einstellungen, pfad, pflicht_anmeldung

log = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(pflicht_anmeldung)])

MAX_JE_AUFRUF = 20  # Dateien je „Übernehmen“ (Download dauert)


def quelle(request: Request) -> DriveQuelle | None:
    """Drive-Zugang aus den Einstellungen, einmal je App erzeugt (Token wird wiederverwendet)."""
    vorhanden: DriveQuelle | None = getattr(request.app.state, "drive", None)
    if vorhanden is not None:
        return vorhanden
    e = einstellungen(request)
    if e.drive_schluessel is None or not e.drive_ordner:
        return None
    neu = Drive(e.drive_schluessel, e.drive_ordner)  # DriveFehler bei falscher Einrichtung
    request.app.state.drive = neu
    return neu


def _seite(request: Request, status: int = 200, **werte: Any) -> HTMLResponse:
    werte.setdefault("eingerichtet", True)
    werte.setdefault("fehler", "")
    werte.setdefault("neu", [])
    werte.setdefault("ignoriert", [])
    werte.setdefault("uebernommen", [])
    werte.setdefault("konto", "")
    werte.setdefault("meldung", "")
    html = rendere("drive.html", titel="Drive", basis=pfad(request, ""), aktiv="drive.html", **werte)
    return HTMLResponse(html, status_code=status)


def _meldung(uebernommen: int, fehler: int) -> str:
    teile = []
    if uebernommen:
        teile.append(f"{uebernommen} Rechnung(en) übernommen – unter „Übersicht“ als Entwurf zum Prüfen.")
    if fehler:
        teile.append(f"{fehler} Datei(en) konnten nicht übernommen werden.")
    return " ".join(teile)


@router.get("/drive")
def drive_seite(request: Request, db: Db, uebernommen: int = 0, fehlgeschlagen: int = 0) -> HTMLResponse:
    meldung = _meldung(max(0, min(uebernommen, 999)), max(0, min(fehlgeschlagen, 999)))
    try:
        q = quelle(request)
        if q is None:
            return _seite(request, eingerichtet=False)
        dateien = q.dateien()
    except DriveFehler as f:
        return _seite(request, 502, fehler=str(f), meldung=meldung)
    gemerkt = liste_drive(db)
    return _seite(
        request,
        konto=q.konto,
        meldung=meldung,
        neu=[d for d in dateien if d.id not in gemerkt],
        ignoriert=[e for e in gemerkt.values() if e.status == "ignoriert"],
        uebernommen=[e for e in gemerkt.values() if e.status == "uebernommen"],
    )


def _jahr(d: DriveDatei, inhalt: bytes, ersatz: int) -> int:
    """Jahr der Anreise aus dem PDF-Text (schnell, ohne Texterkennung), sonst Änderungsjahr in Drive."""
    if d.mime == "application/pdf":
        v = rechnung.lies_rechnung(rechnung.text_aus_pdf(inhalt))
        if v.anreise:
            return v.anreise.year
    try:
        return datetime.fromisoformat(d.geaendert.replace("Z", "+00:00")).year
    except ValueError:
        return ersatz


def _uebernimm(request: Request, db: sqlite3.Connection, q: DriveQuelle, ids: list[str]) -> tuple[int, int]:
    verfuegbar = {d.id: d for d in q.dateien()}  # nur Dateien, die wirklich im Ordner liegen
    gemerkt = liste_drive(db)
    jetzt: datetime = request.app.state.uhr()
    datenverzeichnis = einstellungen(request).datenverzeichnis
    ok = fehler = 0
    for datei_id in ids:
        d = verfuegbar.get(datei_id)
        if d is None or datei_id in gemerkt:
            fehler += d is None
            continue
        try:
            inhalt = q.lade(d.id)
            relativ, mime, groesse = belege.speichere(
                datenverzeichnis, _jahr(d, inhalt, jetzt.year), io.BytesIO(inhalt)
            )
        except (DriveFehler, belege.BelegAbgelehnt) as f:
            log.warning("Drive-Datei nicht übernommen: %s", type(f).__name__)
            fehler += 1
            continue
        zeit = jetzt.isoformat(timespec="seconds")
        try:
            with transaktion(db):
                lege_entwurf_an(db, Beleg(0, None, None, relativ, d.name, mime, groesse, zeit))
                merke_drive(db, DriveEintrag(d.id, d.name, "uebernommen", zeit))
        except sqlite3.IntegrityError:  # gleichzeitig schon übernommen
            belege.loesche_dateien(datenverzeichnis, [relativ])
            continue
        ok += 1
    log.info("Drive: %d übernommen, %d fehlgeschlagen", ok, fehler)
    return ok, fehler


@router.post("/drive/uebernehmen")
async def drive_uebernehmen(request: Request, db: Db) -> Response:
    form = await request.form()
    try:
        ids = list(dict.fromkeys(str(w) for w in form.getlist("datei") if isinstance(w, str)))
    finally:
        await form.close()
    if not ids:
        return RedirectResponse(pfad(request, "/drive"), status_code=303)
    try:
        q = quelle(request)
        if q is None:
            return _seite(request, 400, eingerichtet=False)
        ok, fehler = await run_in_threadpool(_uebernimm, request, db, q, ids[:MAX_JE_AUFRUF])
    except DriveFehler as f:
        return _seite(request, 502, fehler=str(f))
    fehler += max(0, len(ids) - MAX_JE_AUFRUF)
    ziel = f"/drive?uebernommen={ok}&fehlgeschlagen={fehler}"
    return RedirectResponse(pfad(request, ziel), status_code=303)


@router.post("/drive/{datei_id}/ignorieren")
async def drive_ignorieren(request: Request, db: Db, datei_id: str) -> Response:
    if not gueltige_id(datei_id):
        return RedirectResponse(pfad(request, "/drive"), status_code=303)
    form = await request.form()
    try:
        name = eingaben.text(str(form.get("name", "")), "Name", 255) or datei_id
    except eingaben.Ungueltig:
        name = datei_id
    finally:
        await form.close()
    try:
        merke_drive(
            db,
            DriveEintrag(datei_id, name, "ignoriert", request.app.state.uhr().isoformat(timespec="seconds")),
        )
    except sqlite3.IntegrityError:
        pass  # schon gemerkt
    return RedirectResponse(pfad(request, "/drive"), status_code=303)


@router.post("/drive/{datei_id}/wieder")
def drive_wieder(request: Request, db: Db, datei_id: str) -> Response:
    vergiss_drive(db, datei_id)
    return RedirectResponse(pfad(request, "/drive"), status_code=303)
