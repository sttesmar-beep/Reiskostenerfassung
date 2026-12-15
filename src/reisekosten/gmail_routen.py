"""Seiten für Gmail: passende Nachrichten anzeigen; je Nachricht „Als Buchung übernehmen“ (Mailtext als PDF)
oder je Anhang „Als Rechnung übernehmen“ – beides öffnet direkt das vorausgefüllte Wochenformular; Nachrichten
ausblenden; dazu der öffentliche Rückruf von Google nach der Erlaubnis (geschützt durch state und PKCE)."""

from __future__ import annotations

import io
import logging
import re
import sqlite3
import urllib.parse
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from reisekosten import belege, eingaben, geheimnisse, gmail, google_zugang, rechnung, textpdf
from reisekosten.berechnung import Aufenthalt
from reisekosten.drive_routen import beleg_jahr
from reisekosten.gmail import Gmail, GmailFehler, Nachricht
from reisekosten.seiten import rendere
from reisekosten.speicher import (
    Beleg,
    GmailEintrag,
    lade_entwurf,
    lege_entwurf_an,
    liste_aufenthalte,
    liste_gmail,
    loesche_entwurf,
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
    werte.setdefault("filter", Filter())
    werte.setdefault("arten", _ARTEN)
    werte.setdefault("weiter_url", "")
    werte.setdefault("neueste_url", "")
    werte.setdefault("ausgelassen", 0)
    werte.setdefault("vorschau", {})
    werte.setdefault("ansicht", "")
    html = rendere("gmail.html", titel="Gmail", basis=pfad(request, ""), aktiv="gmail.html", **werte)
    return HTMLResponse(html, status_code=status)


def _fehlerseite(request: Request, f: GmailFehler, **werte: Any) -> HTMLResponse:
    return _seite(request, 502, fehler=str(f), neu_verbinden=isinstance(f, gmail.NeuVerbinden), **werte)


_ARTEN = {"alle": "Alle", "buchung": "Nur Buchungen", "rechnung": "Nur mit Anhang"}
_SEITE = re.compile(r"[0-9A-Za-z_-]{1,200}")
_DATUM = re.compile(r"\d{4}-\d{2}-\d{2}")


@dataclass(frozen=True)
class Filter:
    """Filter der Gmail-Seite (aus der Adresse); gilt nur für die Anzeige, die gespeicherte Suche bleibt."""

    von: date | None = None
    bis: date | None = None
    art: str = "alle"
    weiter: str = ""

    def adresse(self, weiter: str = "") -> str:
        werte = {
            "von": self.von.isoformat() if self.von else "",
            "bis": self.bis.isoformat() if self.bis else "",
        }
        werte |= {"art": "" if self.art == "alle" else self.art, "weiter": weiter}
        return urllib.parse.urlencode({k: v for k, v in werte.items() if v})


def _datum(text: str, name: str) -> date | None:
    if not text:
        return None
    if not _DATUM.fullmatch(text):
        raise ValueError(f"{name}: Datum im Format JJJJ-MM-TT.")
    try:
        wert = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name}: kein gültiges Datum.") from None
    if wert.year < 2000:
        raise ValueError(f"{name}: Datum vor 2000.")
    return wert


def lies_filter(werte: Any) -> Filter:
    """Filter aus Adress- oder Formularwerten (ValueError bei ungültig)."""
    art = str(werte.get("art", "") or "alle")
    weiter = str(werte.get("weiter", "") or "")
    if art not in _ARTEN:
        raise ValueError("Unbekannte Auswahl.")
    if weiter and not _SEITE.fullmatch(weiter):
        raise ValueError("Ungültige Seitenangabe.")
    f = Filter(
        _datum(str(werte.get("von", "")), "Von"), _datum(str(werte.get("bis", "")), "Bis"), art, weiter
    )
    if f.von and f.bis and f.von > f.bis:
        raise ValueError("Zeitraum: „von“ liegt nach „bis“.")
    return f


def ansicht_sauber(ansicht: str) -> str:
    """Filter der Gmail-Seite als Adressteil, neu aufgebaut aus geprüften Werten ("" bei ungültig)."""
    try:
        werte = dict(urllib.parse.parse_qsl(ansicht, max_num_fields=4, strict_parsing=bool(ansicht)))
        if set(werte) <= {"von", "bis", "art", "weiter"}:
            return lies_filter(werte).adresse(werte.get("weiter", ""))
    except ValueError:
        pass
    return ""


def gmail_adresse(request: Request, ansicht: str = "") -> str:
    """Adresse der Gmail-Seite mit denselben Filtern (nur gültige Werte)."""
    sauber = ansicht_sauber(ansicht)
    return pfad(request, "/gmail") + (f"?{sauber}" if sauber else "")


def _zurueck(request: Request, ansicht: str = "") -> Response:
    return RedirectResponse(gmail_adresse(request, ansicht), status_code=303)


async def _ansicht(request: Request) -> str:
    form = await request.form()
    try:
        return str(form.get("ansicht", ""))[:1000]
    finally:
        await form.close()


@router.get("/gmail")
async def gmail_seite(request: Request, db: Db) -> HTMLResponse:
    suche = google_zugang.gmail_suche(db)
    try:
        f = lies_filter(request.query_params)
        ausdruck = gmail.suchausdruck(suche, f.von, f.bis, f.art)
    except ValueError as fehler:
        return _seite(request, 400, fehler=str(fehler), suche=suche)
    try:
        q = google_zugang.gmail_quelle(request)
        if q is None:
            return _seite(request, eingerichtet=False)
        nachrichten, weiter = await run_in_threadpool(q.suche_seite, ausdruck, f.weiter)
    except GmailFehler as fehler:
        return _fehlerseite(request, fehler, suche=ausdruck, filter=f)
    gemerkt = liste_gmail(db)
    neu = [n for n in nachrichten if n.id not in gemerkt]
    vorschau = await run_in_threadpool(_vorschauen, q, neu, liste_aufenthalte(db))
    basis = pfad(request, "/gmail")
    return _seite(
        request,
        konto=q.konto,
        suche=ausdruck,
        filter=f,
        ansicht=f.adresse(f.weiter),
        vorschau=vorschau,
        nachrichten=neu,
        ausgelassen=len(nachrichten) - len(neu),
        weiter_url=f"{basis}?{f.adresse(weiter)}" if weiter else "",
        neueste_url=f"{basis}?{f.adresse()}".rstrip("?") if f.weiter else "",
        gemerkt=gemerkt,
        ignoriert=[e for e in gemerkt.values() if e.status == "ignoriert"],
    )


@dataclass(frozen=True)
class Vorschau:
    """Was eine erkannte Buchungsmail enthält – zum Ansehen vor dem Übernehmen."""

    anreise: date
    abreise: date
    kw: int
    naechte: int
    betrag: str
    storno: str
    woche: Aufenthalt | None  # schon erfasste Woche mit überschneidenden Nächten


def _vorschau(q: Gmail, n: Nachricht, wochen: list[Aufenthalt]) -> Vorschau | None:
    """Liest die Mail wie „Als Buchung übernehmen“ (gleicher Leser); nur erkannte Buchungen."""
    try:
        v = rechnung.lies_rechnung(q.mailtext(n.id))
    except (GmailFehler, ValueError):
        return None
    if not (v.buchung and v.anreise and v.abreise and v.abreise > v.anreise):
        return None
    an, ab = v.anreise, v.abreise
    woche = next(
        (
            a
            for a in sorted(wochen, key=lambda a: (a.anreise, a.id))
            if a.anreise.date() < ab and an < a.abreise.date()
        ),
        None,
    )
    betrag = v.gesamt if v.gesamt is not None else (v.summe or None)
    storno = eingaben.zeit_de(v.storno_bis) if v.storno_bis else ""
    return Vorschau(
        an, ab, an.isocalendar().week, (ab - an).days, eingaben.euro(betrag) if betrag else "", storno, woche
    )


def _vorschauen(q: Gmail, nachrichten: list[Nachricht], wochen: list[Aufenthalt]) -> dict[str, Vorschau]:
    vorschauen = gmail.parallel(lambda n: _vorschau(q, n, wochen), nachrichten)
    return {n.id: v for n, v in zip(nachrichten, vorschauen, strict=True) if v is not None}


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
            merke_gmail(db, GmailEintrag(kennung, name, "uebernommen", zeit, entwurf_id=neu))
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
    ansicht = ansicht_sauber(await _ansicht(request))
    gemerkt = liste_gmail(db)
    if kennung in gemerkt or f"{kennung}:mail" in gemerkt:
        return _zurueck(request, ansicht)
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
        return _zurueck(request, ansicht)
    log.info("Gmail: %s als Entwurf %d übernommen", "Buchung" if art == "buchung" else "Rechnung", neu)
    # direkt in das vorausgefüllte Formular (neue Woche oder zu einer vorhandenen Woche); die Filter der
    # Gmail-Seite gehen mit, damit „Zurück zu Gmail“ dorthin führt
    zusatz = "?" + urllib.parse.urlencode({"ansicht": ansicht}) if ansicht else ""
    return RedirectResponse(pfad(request, f"/entwuerfe/{neu}") + zusatz, status_code=303)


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
    ansicht = str(form.get("ansicht", ""))[:1000]
    try:
        name = eingaben.text(str(form.get("name", "")), "Name", 255) or nachricht_id
    except eingaben.Ungueltig:
        name = nachricht_id
    finally:
        await form.close()
    try:
        merke_gmail(
            db,
            GmailEintrag(
                nachricht_id, name, "ignoriert", request.app.state.uhr().isoformat(timespec="seconds")
            ),
        )
    except sqlite3.IntegrityError:
        pass  # schon gemerkt
    return _zurueck(request, ansicht)


@router.post("/gmail/{kennung}/wieder")
async def gmail_wieder(request: Request, db: Db, kennung: str) -> Response:
    ansicht = await _ansicht(request)
    vergiss_gmail(db, kennung)
    return _zurueck(request, ansicht)


def setze_zurueck(request: Request, db: sqlite3.Connection, kennung: str) -> None:
    """Mail/Anhang wieder als neu zeigen. Ein noch offener Entwurf daraus wird gelöscht; ein Beleg, der schon
    zu einer Woche gehört, bleibt (dort von Hand löschen – nichts verschwindet ungefragt)."""
    e = liste_gmail(db).get(kennung)
    if e is None:
        return
    entwurf = lade_entwurf(db, e.entwurf_id) if e.entwurf_id else None
    with transaktion(db):
        if entwurf is not None:
            loesche_entwurf(db, entwurf.id)
        vergiss_gmail(db, kennung)
    if entwurf is not None:
        belege.loesche_dateien(einstellungen(request).datenverzeichnis, [entwurf.datei])
    log.info("Gmail: Übernahme zurückgesetzt%s", " (Entwurf gelöscht)" if entwurf else "")


@router.post("/gmail/{kennung}/zuruecksetzen")
async def gmail_zuruecksetzen(request: Request, db: Db, kennung: str) -> Response:
    ansicht = await _ansicht(request)
    setze_zurueck(request, db, kennung)
    return _zurueck(request, ansicht)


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
