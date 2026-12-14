"""Fachliche Seiten: Grunddaten, Aufenthalte, Belege, BahnCard, Steuerjahr (WISO-Eingabehilfe, Export).

Alle Routen hier verlangen eine Anmeldung (Router-Abhängigkeit). Beträge kommen ausschließlich aus
reisekosten.berechnung; diese Schicht zeigt nur an und speichert Eingaben.
"""

from __future__ import annotations

import io
import logging
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.datastructures import FormData, UploadFile

from reisekosten import belege, eingaben, export, rechnung
from reisekosten.berechnung import (
    POSITIONSART_TEXT,
    Aufenthalt,
    BahnCard,
    Belegposition,
    EingabeFehler,
    Ergebnis,
    Fahrtkostenvariante,
    Grunddaten,
    Jahresauswertung,
    Positionsart,
    berechne,
    dhf_verpflegungsende,
    vergleiche_bahncard,
    werte_jahr_aus,
)
from reisekosten.eingaben import Ungueltig
from reisekosten.seiten import rendere
from reisekosten.speicher import (
    Beleg,
    entwurf_zuordnen,
    fuege_position_hinzu,
    lade_aufenthalt,
    lade_beleg,
    lade_entwurf,
    lade_grunddaten,
    lege_bahncard_an,
    lege_beleg_an,
    lege_entwurf_an,
    liste_aufenthalte,
    liste_bahncards,
    liste_belege,
    liste_entwuerfe,
    loesche_aufenthalt,
    loesche_bahncard,
    loesche_beleg,
    loesche_entwurf,
    loesche_position,
    speichere_aufenthalt,
    speichere_grunddaten,
    transaktion,
)
from reisekosten.steuersaetze import UnbekanntesSteuerjahr
from reisekosten.web import Angemeldet, Db, einstellungen, pfad, pflicht_anmeldung

log = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(pflicht_anmeldung)])

MAX_ANFRAGE = 5 * belege.MAX_GROESSE  # mehrere Belege in einem Formular


def _seite(request: Request, vorlage: str, titel: str, status: int = 200, **werte: Any) -> HTMLResponse:
    return HTMLResponse(
        rendere(vorlage, titel=titel, basis=pfad(request, ""), aktiv=vorlage, **werte), status_code=status
    )


def _weiter(request: Request, ziel: str) -> RedirectResponse:
    return RedirectResponse(pfad(request, ziel), status_code=303)


def _feld(form: FormData, name: str) -> str:
    wert = form.get(name, "")
    return wert if isinstance(wert, str) else ""


def _haken(form: FormData, name: str) -> bool:
    return _feld(form, name) == "1"


def _aktuelles_jahr(request: Request) -> int:
    jetzt: datetime = request.app.state.uhr()
    return jetzt.year


def _nicht_gefunden(request: Request) -> HTMLResponse:
    return _seite(request, "fehler.html", "Nicht gefunden", 404, meldung="Diesen Eintrag gibt es nicht.")


# --- Übersicht --------------------------------------------------------------------------------------


def _auswertung(
    ergebnis: Ergebnis, jahr: int, g: Grunddaten, karten: tuple[BahnCard, ...]
) -> Jahresauswertung | str:
    try:
        return werte_jahr_aus(ergebnis, jahr, g, karten)
    except UnbekanntesSteuerjahr as fehler:
        return str(fehler)


@router.get("/")
def uebersicht(request: Request, db: Db, benutzer: Angemeldet, jahr: int | None = None) -> HTMLResponse:
    jahr = jahr or _aktuelles_jahr(request)
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    g = lade_grunddaten(db)
    alle = liste_aufenthalte(db)
    ergebnis = berechne(alle, g)
    im_jahr = [a for a in alle if jahr in (a.anreise.year, a.abreise.year)]
    jahre = sorted(
        {_aktuelles_jahr(request), jahr} | {a.abreise.year for a in alle} | {a.anreise.year for a in alle}
    )
    belegzahl: dict[int, int] = {}
    for b in liste_belege(db):
        if b.aufenthalt_id is not None:
            belegzahl[b.aufenthalt_id] = belegzahl.get(b.aufenthalt_id, 0) + 1
    return _seite(
        request,
        "start.html",
        "Übersicht",
        benutzer=benutzer.name,
        jahr=jahr,
        jahre=jahre,
        aufenthalte=im_jahr,
        zeilen={a.id: _summen_je_aufenthalt(ergebnis, a.id) for a in im_jahr},
        hinweise=ergebnis.hinweise,
        belegzahl=belegzahl,
        auswertung=_auswertung(ergebnis, jahr, g, liste_bahncards(db)),
        entwuerfe=liste_entwuerfe(db),
        grunddaten_fehlen=g.dhf_beginn is None or g.km_familienheimfahrt is None or g.km_arbeitsweg is None,
    )


def _summen_je_aufenthalt(ergebnis: Ergebnis, aufenthalt_id: int) -> dict[str, Decimal]:
    summen: dict[str, Decimal] = {}
    for p in ergebnis.posten:
        if p.aufenthalt_id == aufenthalt_id:
            gruppe = _GRUPPE[p.art.value]
            summen[gruppe] = summen.get(gruppe, Decimal("0.00")) + p.betrag
    return summen


_GRUPPE = {
    "verpflegung_8h": "verpflegung",
    "verpflegung_24h": "verpflegung",
    "kuerzung": "verpflegung",
    "familienheimfahrt": "fahrten",
    "arbeitsweg": "fahrten",
    "unterkunft": "unterkunft",
    "weitere": "weitere",
    "erstattung": "erstattung",
}


# --- Grunddaten -------------------------------------------------------------------------------------


def _grunddaten_werte(g: Grunddaten) -> dict[str, str]:
    return {
        "dhf_beginn": g.dhf_beginn.isoformat() if g.dhf_beginn else "",
        "wohnort": g.wohnort,
        "arbeitsort": g.arbeitsort,
        "km_familienheimfahrt": "" if g.km_familienheimfahrt is None else str(g.km_familienheimfahrt),
        "km_arbeitsweg": "" if g.km_arbeitsweg is None else str(g.km_arbeitsweg),
        "fahrtkostenvariante": g.fahrtkostenvariante.value,
    }


def _grunddaten_seite(
    request: Request, werte: dict[str, str], fehler: str = "", status: int = 200
) -> HTMLResponse:
    dhf_ende = ""
    try:
        beginn = eingaben.datum(werte["dhf_beginn"], "Beginn")
        dhf_ende = eingaben.datum_de(dhf_verpflegungsende(beginn)) if beginn else ""
    except Ungueltig:
        pass
    return _seite(
        request, "grunddaten.html", "Grunddaten", status, werte=werte, fehler=fehler, dhf_ende=dhf_ende
    )


@router.get("/grunddaten")
def grunddaten_seite(request: Request, db: Db) -> HTMLResponse:
    return _grunddaten_seite(request, _grunddaten_werte(lade_grunddaten(db)))


@router.post("/grunddaten")
async def grunddaten_speichern(request: Request, db: Db) -> Response:
    form = await request.form()
    werte = {k: _feld(form, k) for k in _grunddaten_werte(Grunddaten())}
    try:
        variante = werte["fahrtkostenvariante"]
        if variante not in {v.value for v in Fahrtkostenvariante}:
            raise Ungueltig("Fahrtkosten: unbekannte Variante.")
        g = Grunddaten(
            dhf_beginn=eingaben.datum(werte["dhf_beginn"], "Beginn der doppelten Haushaltsführung"),
            wohnort=eingaben.text(werte["wohnort"], "Wohnort", 100),
            arbeitsort=eingaben.text(werte["arbeitsort"], "Arbeitsort", 100),
            km_familienheimfahrt=eingaben.ganzzahl(
                werte["km_familienheimfahrt"], "Entfernung Wohnung–Arbeitsort", 1
            ),
            km_arbeitsweg=eingaben.ganzzahl(werte["km_arbeitsweg"], "Entfernung Unterkunft–Büro", 0, 1000),
            fahrtkostenvariante=Fahrtkostenvariante(variante),
        )
    except Ungueltig as fehler:
        return _grunddaten_seite(request, werte, str(fehler), 400)
    speichere_grunddaten(db, g)
    return _weiter(request, "/")


# --- Aufenthalte ------------------------------------------------------------------------------------

_AUFENTHALT_FELDER = (
    "anreise",
    "abreise",
    "unterkunft",
    "notiz",
    "familienheimfahrt",
    "buerotage",
    "km_arbeitsweg",
    "gestellt_fruehstueck",
    "gestellt_mittag_abend",
    "erstattung",
    "vergleichspreis",
    "personen_hinweis",
)


def _aufenthalt_werte(a: Aufenthalt) -> dict[str, str]:
    return {
        "anreise": a.anreise.isoformat(timespec="minutes"),
        "abreise": a.abreise.isoformat(timespec="minutes"),
        "unterkunft": a.unterkunft_name,
        "notiz": a.notiz,
        "familienheimfahrt": "1" if a.familienheimfahrt else "",
        "buerotage": "" if a.buerotage is None else str(a.buerotage),
        "km_arbeitsweg": "" if a.km_arbeitsweg is None else str(a.km_arbeitsweg),
        "gestellt_fruehstueck": str(a.gestellt_fruehstueck),
        "gestellt_mittag_abend": str(a.gestellt_mittag_abend),
        "erstattung": eingaben.zahl_de(a.erstattung_arbeitgeber) if a.erstattung_arbeitgeber else "",
        "vergleichspreis": eingaben.zahl_de(a.vergleichspreis),
        "personen_hinweis": "1" if a.personen_hinweis else "",
    }


def _aufenthalt_aus_formular(
    werte: dict[str, str], aufenthalt_id: int, positionen: tuple[Belegposition, ...]
) -> Aufenthalt:
    a = Aufenthalt(
        id=aufenthalt_id,
        anreise=eingaben.zeitpunkt(werte["anreise"], "Anreise"),
        abreise=eingaben.zeitpunkt(werte["abreise"], "Abreise"),
        unterkunft_name=eingaben.text(werte["unterkunft"], "Unterkunft", 200),
        notiz=eingaben.text(werte["notiz"], "Notiz"),
        familienheimfahrt=werte["familienheimfahrt"] == "1",
        buerotage=eingaben.ganzzahl(werte["buerotage"], "Bürotage", 0, 366),
        km_arbeitsweg=eingaben.ganzzahl(werte["km_arbeitsweg"], "Entfernung Unterkunft–Büro", 0, 1000),
        gestellt_fruehstueck=eingaben.ganzzahl(werte["gestellt_fruehstueck"], "Gestellte Frühstücke", 0, 366)
        or 0,
        gestellt_mittag_abend=eingaben.ganzzahl(
            werte["gestellt_mittag_abend"], "Gestellte Mittag-/Abendessen", 0, 732
        )
        or 0,
        erstattung_arbeitgeber=eingaben.betrag(werte["erstattung"], "Erstattung", leer_erlaubt=True)
        or Decimal("0.00"),
        vergleichspreis=eingaben.betrag(werte["vergleichspreis"], "Vergleichspreis", leer_erlaubt=True),
        personen_hinweis=werte["personen_hinweis"] == "1",
        positionen=positionen,
    )
    if (a.abreise - a.anreise) > timedelta(days=60):
        raise Ungueltig("Ein Aufenthalt darf höchstens 60 Tage lang sein – bitte je Woche erfassen.")
    return a


def _vorschlag(alle: list[Aufenthalt], heute: datetime) -> dict[str, str]:
    """Neue Woche: wie die letzte, eine Woche später (typisch Di–Do); sonst leer mit üblichen Zeiten."""
    if alle:
        letzte = max(alle, key=lambda a: (a.anreise, a.id))
        werte = _aufenthalt_werte(
            replace(
                letzte, anreise=letzte.anreise + timedelta(days=7), abreise=letzte.abreise + timedelta(days=7)
            )
        )
        werte.update(notiz="", erstattung="", vergleichspreis=werte["vergleichspreis"], personen_hinweis="")
        return werte
    dienstag = heute.date() - timedelta(days=(heute.weekday() - 1) % 7)
    an = datetime.combine(dienstag, datetime.min.time()).replace(hour=7)
    return _aufenthalt_werte(Aufenthalt(id=0, anreise=an, abreise=an + timedelta(days=2, hours=10)))


def _aufenthalt_seite(
    request: Request,
    db: Db,
    werte: dict[str, str],
    aufenthalt: Aufenthalt | None,
    fehler: str = "",
    status: int = 200,
    *,
    entwurf: Beleg | None = None,
    zeilen: list[dict[str, str]] | None = None,
    rechnung_hinweise: list[str] | None = None,
    ausgelesen: Beleg | None = None,
) -> HTMLResponse:
    g = lade_grunddaten(db)
    posten: list[Any] = []
    hinweise: list[str] = []
    eigene_belege: list[Beleg] = []
    if aufenthalt is not None:
        ergebnis = berechne(liste_aufenthalte(db), g)
        posten = [p for p in ergebnis.posten if p.aufenthalt_id == aufenthalt.id]
        hinweise = ergebnis.hinweise.get(aufenthalt.id, [])
        eigene_belege = [b for b in liste_belege(db) if b.aufenthalt_id == aufenthalt.id]
    return _seite(
        request,
        "aufenthalt.html",
        "Aufenthalt" if aufenthalt else "Neuer Aufenthalt",
        status,
        werte=werte,
        aufenthalt=aufenthalt,
        fehler=fehler,
        grunddaten=g,
        posten=posten,
        hinweise=hinweise,
        belege=eigene_belege,
        positionsarten=POSITIONSART_TEXT,
        postenart_text=export.POSTENART_TEXT,
        summe=sum((p.betrag for p in posten), Decimal("0.00")),
        entwurf=entwurf,
        zeilen=zeilen or [],
        rechnung_hinweise=rechnung_hinweise or [],
        ausgelesen=ausgelesen,
    )


@router.get("/aufenthalte/neu")
def aufenthalt_neu(request: Request, db: Db) -> HTMLResponse:
    return _aufenthalt_seite(request, db, _vorschlag(liste_aufenthalte(db), request.app.state.uhr()), None)


async def _formular(request: Request) -> FormData:
    laenge = request.headers.get("content-length", "0")
    if laenge.isdigit() and int(laenge) > MAX_ANFRAGE:
        raise Ungueltig("Anfrage zu groß.")
    return await request.form()


@router.post("/aufenthalte")
async def aufenthalt_anlegen(request: Request, db: Db) -> Response:
    try:
        form = await _formular(request)
    except Ungueltig as fehler:
        return _aufenthalt_seite(request, db, _vorschlag([], request.app.state.uhr()), None, str(fehler), 413)
    werte = {k: _feld(form, k) for k in _AUFENTHALT_FELDER}
    entwurf = None
    zeilen = _zeilen_aus_formular(form)
    try:
        if _feld(form, "entwurf"):
            entwurf = lade_entwurf(db, eingaben.ganzzahl(_feld(form, "entwurf"), "Entwurf", 1, 10**9) or 0)
            if entwurf is None:
                raise Ungueltig("Die hochgeladene Rechnung gibt es nicht mehr.")
        a = _aufenthalt_aus_formular(werte, 0, ())
        positionen = _positionen_aus_zeilen(zeilen, a)
        with transaktion(db):
            neu = speichere_aufenthalt(db, a)
            for p in positionen:
                fuege_position_hinzu(db, neu, p)
            if entwurf is not None:
                entwurf_zuordnen(db, entwurf, neu)
    except (Ungueltig, EingabeFehler) as fehler:
        return _aufenthalt_seite(request, db, werte, None, str(fehler), 400, entwurf=entwurf, zeilen=zeilen)
    log.info("Aufenthalt %d angelegt (%d Positionen aus Rechnung)", neu, len(positionen))
    return _weiter(request, f"/aufenthalte/{neu}")


@router.get("/aufenthalte/{aufenthalt_id}")
def aufenthalt_anzeigen(request: Request, db: Db, aufenthalt_id: int) -> HTMLResponse:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    return _aufenthalt_seite(request, db, _aufenthalt_werte(a), a)


@router.post("/aufenthalte/{aufenthalt_id}")
async def aufenthalt_aendern(request: Request, db: Db, aufenthalt_id: int) -> Response:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    werte = {k: _feld(form, k) for k in _AUFENTHALT_FELDER}
    try:
        speichere_aufenthalt(db, _aufenthalt_aus_formular(werte, a.id, a.positionen))
    except (Ungueltig, EingabeFehler) as fehler:
        return _aufenthalt_seite(request, db, werte, a, str(fehler), 400)
    return _weiter(request, f"/aufenthalte/{a.id}")


@router.post("/aufenthalte/{aufenthalt_id}/loeschen")
async def aufenthalt_loeschen(request: Request, db: Db, aufenthalt_id: int) -> Response:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    if not _haken(form, "bestaetigt"):
        return _aufenthalt_seite(
            request, db, _aufenthalt_werte(a), a, "Zum Löschen bitte das Häkchen setzen.", 400
        )
    dateien = loesche_aufenthalt(db, a.id)
    belege.loesche_dateien(einstellungen(request).datenverzeichnis, dateien)
    log.info("Aufenthalt %d gelöscht (%d Belege)", a.id, len(dateien))
    return _weiter(request, f"/?jahr={a.anreise.year}")


@router.post("/aufenthalte/{aufenthalt_id}/positionen")
async def position_hinzufuegen(request: Request, db: Db, aufenthalt_id: int) -> Response:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    try:
        art_text = _feld(form, "art")
        if art_text not in {p.value for p in Positionsart}:
            raise Ungueltig("Bitte eine Art auswählen.")
        art = Positionsart(art_text)
        naechte = eingaben.ganzzahl(_feld(form, "naechte"), "Nächte", 0, 366) or 0
        if art == Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK and naechte == 0:
            naechte = (a.abreise.date() - a.anreise.date()).days
        fuege_position_hinzu(
            db, a.id, Belegposition(art, eingaben.pflichtbetrag(_feld(form, "betrag"), "Betrag"), naechte)
        )
    except Ungueltig as fehler:
        return _aufenthalt_seite(request, db, _aufenthalt_werte(a), a, str(fehler), 400)
    return _weiter(request, f"/aufenthalte/{a.id}#kosten")


@router.post("/aufenthalte/{aufenthalt_id}/positionen/{position_id}/loeschen")
def position_loeschen(request: Request, db: Db, aufenthalt_id: int, position_id: int) -> Response:
    loesche_position(db, aufenthalt_id, position_id)
    return _weiter(request, f"/aufenthalte/{aufenthalt_id}#kosten")


# --- Belege -----------------------------------------------------------------------------------------


def _speichere_belege(
    request: Request, db: Db, form: FormData, jahr: int, aufenthalt_id: int | None, bahncard_id: int | None
) -> int:
    dateien = [d for d in form.getlist("dateien") if isinstance(d, UploadFile) and d.filename]
    if not dateien:
        raise Ungueltig("Bitte mindestens eine Datei auswählen.")
    verzeichnis = einstellungen(request).datenverzeichnis
    jetzt: datetime = request.app.state.uhr()
    for datei in dateien:
        try:
            relativ, mime, groesse = belege.speichere(verzeichnis, jahr, datei.file)
        except belege.BelegAbgelehnt as fehler:
            raise Ungueltig(f"{datei.filename}: {fehler}") from None
        lege_beleg_an(
            db,
            Beleg(
                0,
                aufenthalt_id,
                bahncard_id,
                relativ,
                eingaben.text(datei.filename or "", "Dateiname", 255) or "beleg",
                mime,
                groesse,
                jetzt.isoformat(timespec="seconds"),
            ),
        )
    return len(dateien)


@router.post("/aufenthalte/{aufenthalt_id}/belege")
async def belege_hochladen(request: Request, db: Db, aufenthalt_id: int) -> Response:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    try:
        form = await _formular(request)
        try:
            _speichere_belege(request, db, form, a.anreise.year, a.id, None)
        finally:
            await form.close()  # Temp-Dateien der Uploads freigeben
    except Ungueltig as fehler:
        return _aufenthalt_seite(request, db, _aufenthalt_werte(a), a, str(fehler), 400)
    return _weiter(request, f"/aufenthalte/{a.id}#belege")


# Belege im Browser anzeigen, aber ohne Skripte (falls ein PDF/Bild etwas Aktives enthielte)
BELEG_CSP = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
_INLINE = {"application/pdf", "image/jpeg", "image/png", "image/webp"}


@router.get("/belege/{beleg_id}")
def beleg_anzeigen(request: Request, db: Db, beleg_id: int) -> Response:
    b = lade_beleg(db, beleg_id)
    if b is None:
        return _nicht_gefunden(request)
    datei = belege.pfad(einstellungen(request).datenverzeichnis, b.datei)
    if not datei.is_file():
        log.error("Belegdatei fehlt: %s", b.datei)
        return _seite(request, "fehler.html", "Beleg fehlt", 404, meldung="Die Datei zu diesem Beleg fehlt.")
    return FileResponse(
        datei,
        media_type=b.typ,
        filename=belege.sicherer_dateiname(b.originalname),
        content_disposition_type="inline" if b.typ in _INLINE else "attachment",
        headers={"Content-Security-Policy": BELEG_CSP},
    )


@router.post("/belege/{beleg_id}/loeschen")
def beleg_loeschen(request: Request, db: Db, beleg_id: int) -> Response:
    b = lade_beleg(db, beleg_id)
    if b is None:
        return _nicht_gefunden(request)
    loesche_beleg(db, b.id)
    belege.loesche_dateien(einstellungen(request).datenverzeichnis, [b.datei])
    ziel = f"/aufenthalte/{b.aufenthalt_id}#belege" if b.aufenthalt_id else "/bahncard"
    return _weiter(request, ziel)


# --- BahnCard ---------------------------------------------------------------------------------------


def _bahncard_seite(
    request: Request, db: Db, werte: dict[str, str], fehler: str = "", status: int = 200
) -> HTMLResponse:
    karten = liste_bahncards(db)
    alle = liste_aufenthalte(db)
    jahre = sorted({k.zahlungsdatum.year for k in karten} | {_aktuelles_jahr(request)})
    g = lade_grunddaten(db)
    ergebnis = berechne(alle, g)
    vergleiche = []
    for jahr in jahre:
        auswertung = _auswertung(ergebnis, jahr, g, karten)
        vergleiche.append((vergleiche_bahncard(alle, karten, jahr), auswertung))
    belege_je_karte: dict[int, list[Beleg]] = {}
    for b in liste_belege(db):
        if b.bahncard_id is not None:
            belege_je_karte.setdefault(b.bahncard_id, []).append(b)
    return _seite(
        request,
        "bahncard.html",
        "BahnCard",
        status,
        karten=karten,
        werte=werte,
        fehler=fehler,
        vergleiche=vergleiche,
        variante=g.fahrtkostenvariante.value,
        belege=belege_je_karte,
    )


_LEERE_KARTE = {"bezeichnung": "BahnCard 100", "zahlungsdatum": "", "preis": "", "versteuert": "1"}


@router.get("/bahncard")
def bahncard_seite(request: Request, db: Db) -> HTMLResponse:
    return _bahncard_seite(request, db, dict(_LEERE_KARTE))


@router.post("/bahncard")
async def bahncard_anlegen(request: Request, db: Db) -> Response:
    form = await _formular(request)
    werte = {k: _feld(form, k) for k in _LEERE_KARTE}
    try:
        datum = eingaben.datum(werte["zahlungsdatum"], "Zahlungsdatum")
        if datum is None:
            raise Ungueltig("Zahlungsdatum: bitte angeben.")
        lege_bahncard_an(
            db,
            BahnCard(
                zahlungsdatum=datum,
                preis=eingaben.pflichtbetrag(werte["preis"], "Preis"),
                versteuert=werte["versteuert"] == "1",
                bezeichnung=eingaben.text(werte["bezeichnung"], "Bezeichnung", 100),
            ),
        )
    except Ungueltig as fehler:
        return _bahncard_seite(request, db, werte, str(fehler), 400)
    return _weiter(request, "/bahncard")


@router.post("/bahncard/{bahncard_id}/loeschen")
async def bahncard_loeschen(request: Request, db: Db, bahncard_id: int) -> Response:
    form = await _formular(request)
    if not _haken(form, "bestaetigt"):
        return _bahncard_seite(request, db, dict(_LEERE_KARTE), "Zum Löschen bitte das Häkchen setzen.", 400)
    dateien = loesche_bahncard(db, bahncard_id)
    belege.loesche_dateien(einstellungen(request).datenverzeichnis, dateien)
    return _weiter(request, "/bahncard")


@router.post("/bahncard/{bahncard_id}/belege")
async def bahncard_belege(request: Request, db: Db, bahncard_id: int) -> Response:
    karte = next((k for k in liste_bahncards(db) if k.id == bahncard_id), None)
    if karte is None:
        return _nicht_gefunden(request)
    try:
        form = await _formular(request)
        try:
            _speichere_belege(request, db, form, karte.zahlungsdatum.year, None, karte.id)
        finally:
            await form.close()  # Temp-Dateien der Uploads freigeben
    except Ungueltig as fehler:
        return _bahncard_seite(request, db, dict(_LEERE_KARTE), str(fehler), 400)
    return _weiter(request, "/bahncard")


# --- Steuerjahr: WISO-Eingabehilfe, Aufstellung, Export ---------------------------------------------


def _jahresdaten(db: Db, jahr: int) -> export.Jahresdaten | str:
    g = lade_grunddaten(db)
    alle = liste_aufenthalte(db)
    karten = liste_bahncards(db)
    ergebnis = berechne(alle, g)
    auswertung = _auswertung(ergebnis, jahr, g, karten)
    if isinstance(auswertung, str):
        return auswertung
    return export.Jahresdaten(
        jahr=jahr,
        grunddaten=g,
        aufenthalte=[a for a in alle if jahr in (a.anreise.year, a.abreise.year)],
        ergebnis=ergebnis,
        auswertung=auswertung,
        bahncard=vergleiche_bahncard(alle, karten, jahr),
        belege=liste_belege(db),
        karten=karten,
    )


@router.get("/jahr/{jahr}")
def steuerjahr(request: Request, db: Db, jahr: int) -> HTMLResponse:
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    daten = _jahresdaten(db, jahr)
    if isinstance(daten, str):
        return _seite(request, "fehler.html", f"Steuerjahr {jahr}", 404, meldung=daten)
    return _seite(request, "jahr.html", f"Steuerjahr {jahr}", **export.vorlagenwerte(daten), export=False)


@router.get("/jahr/{jahr}/export.zip")
def steuerjahr_export(request: Request, db: Db, jahr: int) -> Response:
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    daten = _jahresdaten(db, jahr)
    if isinstance(daten, str):
        return _seite(request, "fehler.html", f"Steuerjahr {jahr}", 404, meldung=daten)
    inhalt = export.zip_archiv(daten, einstellungen(request).datenverzeichnis)
    return Response(
        inhalt,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="reisekosten-{jahr}.zip"'},
    )


# --- Hotelrechnung auslesen (Vorschlag, Nutzer bestätigt) --------------------------------------------

MAX_VORSCHLAGSZEILEN = 12


def _zeilen_aus_vorschlag(v: rechnung.Vorschlag) -> list[dict[str, str]]:
    return [
        {
            "ok": "1",
            "art": p.art.value,
            "betrag": eingaben.zahl_de(p.betrag),
            "naechte": str(p.naechte) if p.naechte else "",
            "text": p.text,
        }
        for p in v.positionen[:MAX_VORSCHLAGSZEILEN]
    ]


def _zeilen_aus_formular(form: FormData) -> list[dict[str, str]]:
    zeilen = []
    for i in range(MAX_VORSCHLAGSZEILEN):
        art = _feld(form, f"pos_art_{i}")
        if not art:
            continue
        zeilen.append(
            {
                "ok": "1" if _haken(form, f"pos_ok_{i}") else "",
                "art": art,
                "betrag": _feld(form, f"pos_betrag_{i}"),
                "naechte": _feld(form, f"pos_naechte_{i}"),
                "text": eingaben.text(_feld(form, f"pos_text_{i}"), "Text", 200)
                if len(_feld(form, f"pos_text_{i}")) <= 200
                else "",
            }
        )
    return zeilen


def _positionen_aus_zeilen(zeilen: list[dict[str, str]], a: Aufenthalt) -> list[Belegposition]:
    positionen = []
    for z in zeilen:
        if z["ok"] != "1":
            continue
        if z["art"] not in {p.value for p in Positionsart}:
            raise Ungueltig("Unbekannte Art einer Rechnungsposition.")
        art = Positionsart(z["art"])
        naechte = eingaben.ganzzahl(z["naechte"], "Nächte", 0, 366) or 0
        if art == Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK and naechte == 0:
            naechte = (a.abreise.date() - a.anreise.date()).days
        positionen.append(
            Belegposition(art, eingaben.pflichtbetrag(z["betrag"], POSITIONSART_TEXT[art]), naechte)
        )
    return positionen


def _lies(request: Request, b: Beleg) -> rechnung.Vorschlag:
    if b.typ != "application/pdf":
        v = rechnung.Vorschlag()
        v.hinweise.append("Fotos werden noch nicht ausgelesen – bitte die Werte von Hand eintragen.")
        return v
    datei = belege.pfad(einstellungen(request).datenverzeichnis, b.datei)
    return rechnung.lies_rechnung(rechnung.text_aus_pdf(datei.read_bytes()))


def _werte_aus_vorschlag(v: rechnung.Vorschlag, basis: dict[str, str]) -> dict[str, str]:
    """Rechnung kennt nur Tage: Uhrzeiten kommen aus dem üblichen Vorschlag (letzte Woche)."""
    werte = dict(basis)
    if v.anreise and v.abreise:
        werte["anreise"] = f"{v.anreise.isoformat()}T{basis['anreise'][11:16] or '07:00'}"
        werte["abreise"] = f"{v.abreise.isoformat()}T{basis['abreise'][11:16] or '18:00'}"
    if v.hotel:
        werte["unterkunft"] = v.hotel
    werte["personen_hinweis"] = "1" if v.personen and v.personen > 1 else ""
    return werte


@router.post("/rechnungen")
async def aus_rechnung(request: Request, db: Db) -> Response:
    try:
        form = await _formular(request)
        try:
            datei = form.get("datei")
            if not isinstance(datei, UploadFile) or not datei.filename:
                raise Ungueltig("Bitte eine Rechnung auswählen.")
            inhalt = datei.file.read(belege.MAX_GROESSE + 1)
            name = eingaben.text(datei.filename, "Dateiname", 255) or "rechnung"
        finally:
            await form.close()
        if len(inhalt) > belege.MAX_GROESSE:
            raise Ungueltig(f"Datei größer als {belege.MAX_GROESSE // (1024 * 1024)} MB.")
        typ = belege.erkenne_typ(inhalt[:16])
        v = rechnung.lies_rechnung(rechnung.text_aus_pdf(inhalt)) if typ and typ[0] == "pdf" else None
        jahr = v.anreise.year if v and v.anreise else _aktuelles_jahr(request)
        try:
            relativ, mime, groesse = belege.speichere(
                einstellungen(request).datenverzeichnis, jahr, io.BytesIO(inhalt)
            )
        except belege.BelegAbgelehnt as fehler:
            raise Ungueltig(f"{name}: {fehler}") from None
    except Ungueltig as fehler:
        werte = _vorschlag(liste_aufenthalte(db), request.app.state.uhr())
        return _aufenthalt_seite(request, db, werte, None, str(fehler), 400)
    jetzt: datetime = request.app.state.uhr()
    neu = lege_entwurf_an(
        db, Beleg(0, None, None, relativ, name, mime, groesse, jetzt.isoformat(timespec="seconds"))
    )
    log.info("Rechnung als Entwurf %d hochgeladen", neu)
    return _weiter(request, f"/entwuerfe/{neu}")


@router.get("/entwuerfe/{entwurf_id}")
def entwurf_anzeigen(request: Request, db: Db, entwurf_id: int) -> HTMLResponse:
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    v = _lies(request, e)
    werte = _werte_aus_vorschlag(v, _vorschlag(liste_aufenthalte(db), request.app.state.uhr()))
    hinweise = [*v.hinweise]
    if v.anreise:
        hinweise.append(
            "Uhrzeiten stehen nicht auf der Rechnung – aus der letzten Woche übernommen, bitte prüfen."
        )
    return _aufenthalt_seite(
        request, db, werte, None, entwurf=e, zeilen=_zeilen_aus_vorschlag(v), rechnung_hinweise=hinweise
    )


@router.post("/entwuerfe/{entwurf_id}/loeschen")
def entwurf_loeschen(request: Request, db: Db, entwurf_id: int) -> Response:
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    loesche_entwurf(db, e.id)
    belege.loesche_dateien(einstellungen(request).datenverzeichnis, [e.datei])
    return _weiter(request, "/")


@router.get("/belege/{beleg_id}/auslesen")
def beleg_auslesen(request: Request, db: Db, beleg_id: int) -> HTMLResponse:
    b = lade_beleg(db, beleg_id)
    a = lade_aufenthalt(db, b.aufenthalt_id) if b and b.aufenthalt_id else None
    if b is None or a is None:
        return _nicht_gefunden(request)
    v = _lies(request, b)
    hinweise = [*v.hinweise]
    if v.anreise and (v.anreise, v.abreise) != (a.anreise.date(), a.abreise.date()):
        hinweise.append(
            f"Rechnung gilt für {eingaben.datum_de(v.anreise)}–{eingaben.datum_de(v.abreise)}, "
            f"die Woche für {eingaben.datum_de(a.anreise)}–{eingaben.datum_de(a.abreise)} – richtige Woche?"
        )
    return _aufenthalt_seite(
        request,
        db,
        _aufenthalt_werte(a),
        a,
        zeilen=_zeilen_aus_vorschlag(v),
        rechnung_hinweise=hinweise,
        ausgelesen=b,
    )


@router.post("/aufenthalte/{aufenthalt_id}/positionen/mehrere")
async def positionen_uebernehmen(request: Request, db: Db, aufenthalt_id: int) -> Response:
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    zeilen = _zeilen_aus_formular(form)
    try:
        positionen = _positionen_aus_zeilen(zeilen, a)
        with transaktion(db):
            for p in positionen:
                fuege_position_hinzu(db, a.id, p)
    except Ungueltig as fehler:
        return _aufenthalt_seite(request, db, _aufenthalt_werte(a), a, str(fehler), 400, zeilen=zeilen)
    return _weiter(request, f"/aufenthalte/{a.id}#kosten")
