"""Fachliche Seiten: Grunddaten, Aufenthalte, Belege, BahnCard, Steuerjahr (WISO-Eingabehilfe, Export).

Alle Routen hier verlangen eine Anmeldung (Router-Abhängigkeit). Beträge kommen ausschließlich aus
reisekosten.berechnung; diese Schicht zeigt nur an und speichert Eingaben.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.datastructures import FormData, UploadFile

from reisekosten import (
    belege,
    belegnamen,
    eingaben,
    export,
    feiertage,
    gmail_routen,
    google_zugang,
    homeoffice,
    pruefungen,
    rechnung,
    steuerberater,
)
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
    Stand,
    abgerechnet,
    amortisation_ueber_gueltigkeit,
    berechne,
    dhf_verpflegungsende,
    kostenuebersicht,
    plus_monate,
    tage_in_wochen,
    vergleiche_bahncard,
    werte_jahr_aus,
    wochenkosten,
)
from reisekosten.diagramm import monatsdiagramm
from reisekosten.eingaben import Ungueltig
from reisekosten.seiten import rendere
from reisekosten.speicher import (
    Beleg,
    bestaetige_homeoffice_monat,
    bestaetige_woche,
    bestaetigte_wochen,
    entwurf_zuordnen,
    fuege_position_hinzu,
    gmail_zu_entwurf,
    homeoffice_monate,
    homeoffice_tage,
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
    loesche_positionen_von,
    nimm_bestaetigung_zurueck,
    nimm_homeoffice_monat_zurueck,
    setze_bahncard_gueltigkeit,
    setze_stand,
    speichere_aufenthalt,
    speichere_grunddaten,
    transaktion,
)
from reisekosten.steuersaetze import UnbekanntesSteuerjahr, saetze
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


def _heute(request: Request) -> date:
    jetzt: datetime = request.app.state.uhr()
    return jetzt.date()


def _aktuelles_jahr(request: Request) -> int:
    jetzt: datetime = request.app.state.uhr()
    return jetzt.year


def _nicht_gefunden(request: Request) -> HTMLResponse:
    return _seite(request, "fehler.html", "Nicht gefunden", 404, meldung="Diesen Eintrag gibt es nicht.")


# --- Übersicht --------------------------------------------------------------------------------------


def _auswertung(
    db: Db, ergebnis: Ergebnis, jahr: int, g: Grunddaten, karten: tuple[BahnCard, ...], alle: list[Aufenthalt]
) -> Jahresauswertung | str:
    """alle: sämtliche Wochen (auch gebuchte), damit dort kein Homeoffice-Tag zählt (HO-02)."""
    try:
        return werte_jahr_aus(ergebnis, jahr, g, karten, homeoffice_tage(db), alle)
    except UnbekanntesSteuerjahr as fehler:
        return str(fehler)


@router.get("/")
def uebersicht(request: Request, db: Db, benutzer: Angemeldet, jahr: int | None = None) -> HTMLResponse:
    jahr = jahr or _aktuelles_jahr(request)
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    g = lade_grunddaten(db)
    alle = liste_aufenthalte(db)
    heute = _heute(request)
    ergebnis = berechne(alle, g)  # je Woche, auch gebuchte (vorläufig)
    karten = liste_bahncards(db)
    auswertung = _auswertung(db, berechne(abgerechnet(alle), g), jahr, g, karten, alle)
    im_jahr = [a for a in alle if jahr in (a.anreise.year, a.abreise.year)]
    jahre = sorted(
        {_aktuelles_jahr(request), jahr} | {a.abreise.year for a in alle} | {a.anreise.year for a in alle}
    )
    bestaetigt = bestaetigte_wochen(db)
    fehlend = pruefungen.fehlende_wochen(alle, g.dhf_beginn, jahr, heute, bestaetigt)
    weitere = pruefungen.weitere_hinweise(
        alle, g, karten, jahr, heute, None if isinstance(auswertung, str) else auswertung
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
        auswertung=auswertung,
        diagramm=None if isinstance(auswertung, str) else monatsdiagramm(auswertung.monate),
        offen=_offen(db, alle, heute)["anzahl"],
        weitere_hinweise=[
            *(h for h in weitere if not h.startswith("Grunddaten")),
            *_homeoffice_hinweise(db, g, jahr, heute),
        ],
        stornofristen=pruefungen.stornofristen(alle, heute),
        ueberschneidungen=[
            (a, b) for a, b in pruefungen.ueberschneidungen(alle) if a in im_jahr or b in im_jahr
        ],
        fehlende_wochen=[(mo, pruefungen.woche_text(mo)) for mo in fehlend],
        bestaetigte_wochen=[
            (mo, pruefungen.woche_text(mo), grund)
            for mo, grund in bestaetigt.items()
            if mo.isocalendar().year == jahr
        ],
        grunddaten_luecken=pruefungen.grunddaten_luecken(g),
    )


# --- Eingang: alles, was noch zu erledigen ist ----------------------------------------------------------

EINGANG_STORNO_TAGE = 14


def _offen(db: Db, alle: list[Aufenthalt], heute: date) -> dict[str, Any]:
    entwuerfe = liste_entwuerfe(db)
    offene = pruefungen.offene_buchungen(alle, heute)
    fristen = [
        (a, tage)
        for a in sorted(alle, key=lambda x: (x.storno_bis or x.anreise, x.id))
        if (tage := pruefungen.storno_tage(a, heute)) is not None and tage <= EINGANG_STORNO_TAGE
    ]
    return {
        "buchungen": [e for e in entwuerfe if e.buchung],
        "rechnungen": [e for e in entwuerfe if not e.buchung],
        "offene_buchungen": offene,
        "fristen": fristen,
        "anzahl": len(entwuerfe) + len(offene) + len(fristen),
    }


@router.get("/eingang")
def eingang(request: Request, db: Db) -> HTMLResponse:
    """Offene Buchungen und Rechnungen (Entwürfe), gebuchte Wochen ohne Rechnung, nahe Stornofristen und die
    Quellen (Gmail, Drive, Hochladen) – nur lokale Daten, keine Anfrage an Google."""
    alle = liste_aufenthalte(db)
    heute = _heute(request)
    g = lade_grunddaten(db)
    fehlend = pruefungen.fehlende_wochen(
        alle, g.dhf_beginn, heute.isocalendar().year, heute, bestaetigte_wochen(db)
    )
    return _seite(
        request,
        "eingang.html",
        "Eingang",
        **_offen(db, alle, heute),
        fehlende=len(fehlend),
        jahr=heute.isocalendar().year,
        drive=google_zugang.drive_status(request, db),
        gmail=google_zugang.gmail_status(request, db),
        storno_bald=pruefungen.STORNO_BALD_TAGE,
    )


@router.get("/kosten")
def kosten(request: Request, db: Db, jahr: int | None = None) -> HTMLResponse:
    """Was tatsächlich bezahlt wurde (Hotelrechnungen), nach Wochen und Monaten – keine Steuerwerte."""
    jahr = jahr or _aktuelles_jahr(request)
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    alle = liste_aufenthalte(db)
    jahre = sorted({_aktuelles_jahr(request), jahr} | {a.anreise.year for a in alle})
    return _seite(
        request,
        "kosten.html",
        "Kosten",
        jahr=jahr,
        jahre=jahre,
        k=kostenuebersicht(alle, jahr),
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


# --- Wochen ohne Aufenthalt bestätigen ---------------------------------------------------------------


def _montag(wert: str) -> date:
    try:
        tag = date.fromisoformat(wert)
    except ValueError:
        raise Ungueltig("Ungültiges Datum.") from None
    if tag.weekday() != 0:
        raise Ungueltig("Eine Woche wird über ihren Montag angegeben.")
    return tag


@router.post("/wochen/{montag}/bestaetigen")
async def woche_bestaetigen(request: Request, db: Db, montag: str) -> Response:
    form = await request.form()
    try:
        mo = _montag(montag)
        grund = eingaben.text(_feld(form, "grund"), "Grund", 200)
    except Ungueltig as fehler:
        return _seite(request, "fehler.html", "Woche bestätigen", 400, meldung=str(fehler))
    finally:
        await form.close()
    jetzt: datetime = request.app.state.uhr()
    bestaetige_woche(db, mo, grund, jetzt.isoformat(timespec="seconds"))
    return _weiter(request, _rueckweg(form, mo))


@router.post("/wochen/bestaetigen")
async def wochen_bestaetigen(request: Request, db: Db) -> Response:
    """Mehrere Wochen ohne Aufenthalt auf einmal bestätigen (z. B. drei Wochen Urlaub)."""
    form = await request.form()
    await form.close()
    try:
        von, bis = _montag(_feld(form, "von")), _montag(_feld(form, "bis"))
        grund = eingaben.text(_feld(form, "grund"), "Grund", 200)
        try:
            montage = pruefungen.zu_bestaetigen(liste_aufenthalte(db), von, bis, bestaetigte_wochen(db))
        except ValueError as fehler:
            raise Ungueltig(str(fehler)) from None
    except Ungueltig as fehler:
        return _seite(request, "fehler.html", "Wochen bestätigen", 400, meldung=str(fehler))
    jetzt: datetime = request.app.state.uhr()
    with transaktion(db):
        for mo in montage:
            bestaetige_woche(db, mo, grund, jetzt.isoformat(timespec="seconds"))
    log.info("%d Wochen ohne Aufenthalt bestätigt", len(montage))
    return _weiter(request, f"/?jahr={von.isocalendar().year}#pruefung")


@router.post("/wochen/{montag}/zuruecknehmen")
async def woche_zuruecknehmen(request: Request, db: Db, montag: str) -> Response:
    form = await request.form()
    await form.close()
    try:
        mo = _montag(montag)
    except Ungueltig as fehler:
        return _seite(request, "fehler.html", "Woche bestätigen", 400, meldung=str(fehler))
    nimm_bestaetigung_zurueck(db, mo)
    return _weiter(request, _rueckweg(form, mo))


PLANUNG_MONATE = (3, 6, 12)
PLANUNG_VORAUS_MONATE = 36
_MONAT = re.compile(r"(\d{4})-(\d{2})")


def _monat(wert: str) -> date:
    """„2027-06“ → 01.06.2027; sonst Ungueltig."""
    treffer = _MONAT.fullmatch(wert)
    if not treffer or not 1 <= int(treffer.group(2)) <= 12 or not 2000 <= int(treffer.group(1)) <= 2100:
        raise Ungueltig("Monat bitte als JJJJ-MM angeben.")
    return date(int(treffer.group(1)), int(treffer.group(2)), 1)


def _planung_url(ansicht: str, monate: int, ab: date | None) -> str:
    return f"/planung?ansicht={ansicht}&monate={monate}" + (f"&ab={ab:%Y-%m}" if ab else "")


def _rueckweg(form: FormData, mo: date) -> str:
    """Zurück zur aufrufenden Seite – nur feste Ziele, nie eine Adresse aus dem Formular."""
    if _feld(form, "zurueck") == "planung":
        monate = _feld(form, "monate")
        anzahl = int(monate) if monate.isdigit() and int(monate) in PLANUNG_MONATE else 6
        try:
            ab: date | None = _monat(_feld(form, "ab"))
        except Ungueltig:
            ab = None
        return f"{_planung_url('liste', anzahl, ab)}#w-{mo.isoformat()}"
    return f"/?jahr={mo.isocalendar().year}#pruefung"


@router.get("/planung")
def planung_seite(
    request: Request, db: Db, monate: int = 6, ansicht: str = "kalender", ab: str | None = None
) -> HTMLResponse:
    """Wochen von `monate` Monaten ab `ab` (JJJJ-MM, Standard: laufender Monat): gebucht, ohne Preis,
    frei (Urlaub) oder fehlt – als Kalender oder Liste; blättern um den gewählten Zeitraum."""
    if monate not in PLANUNG_MONATE or ansicht not in ("kalender", "liste"):
        return _nicht_gefunden(request)
    heute = _heute(request)
    dieser_monat = heute.replace(day=1)
    try:
        start = _monat(ab) if ab is not None else dieser_monat
    except Ungueltig as fehler:
        return _seite(request, "fehler.html", "Planung", 400, meldung=str(fehler))
    beginn = lade_grunddaten(db).dhf_beginn
    fruehestens = beginn.replace(day=1) if beginn else date(2000, 1, 1)
    spaetestens = plus_monate(dieser_monat, PLANUNG_VORAUS_MONATE - monate)
    start = max(fruehestens, min(start, spaetestens))
    wochen = pruefungen.planung(liste_aufenthalte(db), bestaetigte_wochen(db), beginn, heute, monate, start)
    eigenes_ab = None if start == dieser_monat else start
    frueher = max(plus_monate(start, -monate), fruehestens) if start > fruehestens else None
    spaeter = min(plus_monate(start, monate), spaetestens) if start < spaetestens else None
    je_monat: dict[date, list[pruefungen.Planwoche]] = {}
    for w in wochen:
        je_monat.setdefault(w.monat, []).append(w)
    anzahl = {s: sum(1 for w in wochen if w.status == s) for s in pruefungen.Wochenstatus}
    return _seite(
        request,
        "planung.html",
        "Planung",
        monate=monate,
        auswahl=PLANUNG_MONATE,
        je_monat=sorted(je_monat.items()),
        anzahl=anzahl,
        diese_woche=pruefungen.montag(heute),
        heute=heute,
        ansicht=ansicht,
        ab=eigenes_ab,
        zeitraum=(start, plus_monate(start, monate - 1)),
        url=lambda ansicht_, monate_, ab_=eigenes_ab: pfad(request, _planung_url(ansicht_, monate_, ab_)),
        frueher=frueher and pfad(request, _planung_url(ansicht, monate, frueher)),
        spaeter=spaeter and pfad(request, _planung_url(ansicht, monate, spaeter)),
        heute_url=pfad(request, _planung_url(ansicht, monate, None)),
        balken={w.montag: pruefungen.kalenderbalken(w) for w in wochen},
        kosten={a.id: wochenkosten(a).summe for w in wochen for a in w.aufenthalte},
        storno={a.id: pruefungen.storno_tage(a, heute) for w in wochen for a in w.aufenthalte},
        storno_bald=pruefungen.STORNO_BALD_TAGE,
    )


# --- Grunddaten -------------------------------------------------------------------------------------


def _grunddaten_werte(g: Grunddaten) -> dict[str, str]:
    return {
        "dhf_beginn": g.dhf_beginn.isoformat() if g.dhf_beginn else "",
        "wohnort": g.wohnort,
        "arbeitsort": g.arbeitsort,
        "km_familienheimfahrt": "" if g.km_familienheimfahrt is None else str(g.km_familienheimfahrt),
        "km_arbeitsweg": "" if g.km_arbeitsweg is None else str(g.km_arbeitsweg),
        "fahrtkostenvariante": g.fahrtkostenvariante.value,
        "bundesland": g.bundesland,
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
        request, "grunddaten.html", "Grunddaten", status, werte=werte, fehler=fehler, dhf_ende=dhf_ende,
        bundeslaender=feiertage.BUNDESLAENDER,
    )  # fmt: skip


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
        werte["bundesland"] = werte["bundesland"] or feiertage.STANDARD
        if werte["bundesland"] not in feiertage.BUNDESLAENDER:
            raise Ungueltig("Bundesland für Feiertage: bitte aus der Liste wählen.")
        g = Grunddaten(
            dhf_beginn=eingaben.datum(werte["dhf_beginn"], "Beginn der doppelten Haushaltsführung"),
            wohnort=eingaben.text(werte["wohnort"], "Wohnort", 100),
            arbeitsort=eingaben.text(werte["arbeitsort"], "Arbeitsort", 100),
            km_familienheimfahrt=eingaben.ganzzahl(
                werte["km_familienheimfahrt"], "Entfernung Wohnung–Arbeitsort", 1
            ),
            km_arbeitsweg=eingaben.ganzzahl(werte["km_arbeitsweg"], "Entfernung Unterkunft–Büro", 0, 1000),
            fahrtkostenvariante=Fahrtkostenvariante(variante),
            bundesland=werte["bundesland"],
        )
    except Ungueltig as fehler:
        return _grunddaten_seite(request, werte, str(fehler), 400)
    speichere_grunddaten(db, g)
    return _weiter(request, "/")


# --- Homeoffice (HO-01 bis HO-04): Vorschlag je Monat, Nutzer bestätigt ------------------------------------

_MONAT = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")


def _ho_monat(text: str) -> tuple[int, int] | None:
    treffer = _MONAT.fullmatch(text)
    if not treffer or not 2000 <= int(treffer.group(1)) <= 2100:
        return None
    return int(treffer.group(1)), int(treffer.group(2))


def _monat_text(monat: str) -> str:
    return f"{monat[5:]}/{monat[:4]}"


def _homeoffice_hinweise(db: Db, g: Grunddaten, jahr: int, heute: date) -> list[str]:
    offen = homeoffice.offene_monate(g.dhf_beginn, jahr, heute, homeoffice_monate(db))
    if not offen:
        return []
    return [
        f"Homeoffice-Tage noch nicht bestätigt: {', '.join(_monat_text(m) for m in offen)} – unter "
        "„Homeoffice“ prüfen und bestätigen; sie zählen erst danach."
    ]


def _nachbarmonat(jahr: int, monat: int, schritt: int) -> str:
    j, m = divmod(jahr * 12 + monat - 1 + schritt, 12)
    return f"{j}-{m + 1:02d}"


def _homeoffice_seite(
    request: Request, db: Db, jahr: int, monat: int, fehler: str = "", status: int = 200
) -> HTMLResponse:
    heute = _heute(request)
    g = lade_grunddaten(db)
    alle = liste_aufenthalte(db)
    schluessel = f"{jahr}-{monat:02d}"
    bestaetigt = homeoffice_monate(db)
    tage = homeoffice.vorschlag(jahr, monat, alle, g.dhf_beginn, g.bundesland, bestaetigte_wochen(db))
    if schluessel in bestaetigt:
        gewaehlt = {t for t in homeoffice_tage(db) if t.strftime("%Y-%m") == schluessel}
    else:
        gewaehlt = {t.datum for t in tage if t.vorschlag and t.datum <= heute}
    offen = set(homeoffice.offene_monate(g.dhf_beginn, jahr, heute, bestaetigt))
    gezaehlt = {t for t in homeoffice_tage(db) if t.year == jahr}
    monate = [
        (
            f"{jahr}-{m:02d}",
            m,
            "bestaetigt"
            if f"{jahr}-{m:02d}" in bestaetigt
            else "offen"
            if f"{jahr}-{m:02d}" in offen
            else "",
            sum(1 for t in gezaehlt if t.month == m),
        )
        for m in range(1, 13)
    ]
    auswertung = _auswertung(db, berechne(abgerechnet(alle), g), jahr, g, liste_bahncards(db), alle)
    try:
        satz = saetze(jahr)
    except UnbekanntesSteuerjahr:
        satz = None
    return _seite(
        request, "homeoffice.html", "Homeoffice", status, jahr=jahr, monat=monat, schluessel=schluessel,
        tage=tage, gewaehlt=gewaehlt, ist_bestaetigt=schluessel in bestaetigt, heute=heute,
        bestaetigt_am=date.fromisoformat(bestaetigt[schluessel][:10]) if schluessel in bestaetigt else None,
        monate=monate, auswertung=auswertung, satz=satz,
        frueher=_nachbarmonat(jahr, monat, -1), spaeter=_nachbarmonat(jahr, monat, 1),
        laeuft_noch=date(jahr, monat, 1) <= heute < homeoffice.monatstage(jahr, monat)[-1],
        zukunft=date(jahr, monat, 1) > heute, fehler=fehler, grunddaten=g,
        bundesland=feiertage.BUNDESLAENDER.get(g.bundesland, g.bundesland),
    )  # fmt: skip


@router.get("/homeoffice")
def homeoffice_ansicht(request: Request, db: Db, monat: str = "") -> HTMLResponse:
    heute = _heute(request)
    if not monat:  # zuerst der älteste offene Monat, sonst der laufende
        g = lade_grunddaten(db)
        bestaetigt = homeoffice_monate(db)
        offen = [
            m
            for j in (heute.year - 1, heute.year)
            for m in homeoffice.offene_monate(g.dhf_beginn, j, heute, bestaetigt)
        ]
        monat = offen[0] if offen else f"{heute:%Y-%m}"
    gewaehlt = _ho_monat(monat)
    if gewaehlt is None:
        return _nicht_gefunden(request)
    return _homeoffice_seite(request, db, *gewaehlt)


@router.post("/homeoffice/{monat}")
async def homeoffice_bestaetigen(request: Request, db: Db, monat: str) -> Response:
    form = await request.form()
    await form.close()
    gewaehlt = _ho_monat(monat)
    if gewaehlt is None:
        return _nicht_gefunden(request)
    jahr, m = gewaehlt
    heute = _heute(request)
    try:
        if date(jahr, m, 1) > heute:
            raise Ungueltig("Dieser Monat hat noch nicht begonnen.")
        in_wochen = tage_in_wochen(liste_aufenthalte(db))
        beginn = lade_grunddaten(db).dhf_beginn
        tage = []
        for text in form.getlist("tag"):
            tag = eingaben.datum(text if isinstance(text, str) else "", "Tag")
            if tag is None or tag.strftime("%Y-%m") != monat:
                raise Ungueltig("Tag gehört nicht zu diesem Monat.")
            if tag > heute:
                raise Ungueltig(f"{eingaben.datum_de(tag)} liegt in der Zukunft.")
            if beginn is None or tag < beginn:
                raise Ungueltig(
                    f"{eingaben.datum_de(tag)} liegt vor dem Beginn der doppelten Haushaltsführung "
                    "(Vorarbeitgeber wird nicht berücksichtigt)."
                )
            if tag in in_wochen:
                raise Ungueltig(
                    f"{eingaben.datum_de(tag)} liegt in einer erfassten Woche (Fahrt oder Büro) – "
                    "dort zählt kein Homeoffice (HO-02)."
                )
            tage.append(tag)
    except Ungueltig as fehler:
        return _homeoffice_seite(request, db, jahr, m, str(fehler), 400)
    jetzt: datetime = request.app.state.uhr()
    bestaetige_homeoffice_monat(db, monat, tage, jetzt.isoformat(timespec="seconds"))
    log.info("Homeoffice %s bestätigt: %d Tage", monat, len(set(tage)))
    return _weiter(request, f"/homeoffice?monat={monat}")


@router.post("/homeoffice/{monat}/zuruecknehmen")
async def homeoffice_zuruecknehmen(request: Request, db: Db, monat: str) -> Response:
    form = await request.form()
    await form.close()
    if _ho_monat(monat) is None:
        return _nicht_gefunden(request)
    nimm_homeoffice_monat_zurueck(db, monat)
    log.info("Homeoffice %s: Bestätigung zurückgenommen", monat)
    return _weiter(request, f"/homeoffice?monat={monat}")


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
    "stand",
    "storno_bis",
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
        "stand": a.stand.value,
        "storno_bis": a.storno_bis.isoformat(timespec="minutes") if a.storno_bis else "",
    }


def _stand_nach_datum(werte: dict[str, str], heute: date) -> str:
    """Vorschlag: in der Zukunft ist eine Woche gebucht, sonst abgerechnet (der Nutzer kann umstellen)."""
    try:
        kuenftig = date.fromisoformat(werte["anreise"][:10]) > heute
    except (KeyError, ValueError):
        kuenftig = False
    return (Stand.GEBUCHT if kuenftig else Stand.ABGERECHNET).value


def _tage_aus(werte: dict[str, str]) -> tuple[date, date] | None:
    try:
        return date.fromisoformat(werte["anreise"][:10]), date.fromisoformat(werte["abreise"][:10])
    except (KeyError, ValueError):
        return None


def _pruefe_ueberschneidung(db: Db, a: Aufenthalt) -> None:
    if andere := pruefungen.ueberschneidung(a, liste_aufenthalte(db)):
        raise EingabeFehler(
            f"Diese Woche überschneidet sich mit der Woche {pruefungen.zeitraum_text(andere)}"
            f"{f' ({andere.unterkunft_name})' if andere.unterkunft_name else ''} – Tage und Heimfahrt würden "
            "doppelt zählen. Bitte die Zeiten prüfen; eine zweite Rechnung derselben Woche dort hinzufügen."
        )


def _aufenthalt_aus_formular(
    werte: dict[str, str], aufenthalt_id: int, positionen: tuple[Belegposition, ...], heute: date
) -> Aufenthalt:
    stand = werte["stand"] or _stand_nach_datum(werte, heute)
    if stand not in {s.value for s in Stand}:
        raise Ungueltig("Stand: bitte „gebucht“ oder „abgerechnet“ wählen.")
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
        stand=Stand(stand),
        storno_bis=eingaben.zeitpunkt(werte["storno_bis"], "Stornofrist") if werte["storno_bis"] else None,
    )
    if (a.abreise - a.anreise) > timedelta(days=MAX_TAGE):
        raise Ungueltig(f"Ein Aufenthalt darf höchstens {MAX_TAGE} Tage lang sein – bitte je Woche erfassen.")
    return a


MAX_TAGE = 60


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
    else:
        dienstag = heute.date() - timedelta(days=(heute.weekday() - 1) % 7)
        an = datetime.combine(dienstag, datetime.min.time()).replace(hour=7)
        werte = _aufenthalt_werte(Aufenthalt(id=0, anreise=an, abreise=an + timedelta(days=2, hours=10)))
    werte.update(storno_bis="", stand=_stand_nach_datum(werte, heute.date()))
    return werte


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
    von_bis: tuple[date, date] | None = None,
    buchung: bool = False,
    gmail_zurueck: str = "",
    ansicht: str = "",
) -> HTMLResponse:
    g = lade_grunddaten(db)
    zielwochen: list[tuple[Aufenthalt, str]] = []
    zielwoche = 0
    buchungsbelege: dict[int, list[Beleg]] = {}
    if entwurf is not None:
        alle = liste_aufenthalte(db)
        zielwochen, zielwoche = _zielwochen(alle, von_bis)
        gebucht = {a.id for a in alle if a.stand == Stand.GEBUCHT}
        for b in liste_belege(db):
            if b.aufenthalt_id in gebucht:
                buchungsbelege.setdefault(b.aufenthalt_id, [])
                if b.buchung:
                    buchungsbelege[b.aufenthalt_id].append(b)
    posten: list[Any] = []
    hinweise: list[str] = []
    eigene_belege: list[Beleg] = []
    storno_tage = None
    if aufenthalt is not None:
        ergebnis = berechne(liste_aufenthalte(db), g)
        posten = [p for p in ergebnis.posten if p.aufenthalt_id == aufenthalt.id]
        hinweise = ergebnis.hinweise.get(aufenthalt.id, [])
        eigene_belege = [b for b in liste_belege(db) if b.aufenthalt_id == aufenthalt.id]
        storno_tage = pruefungen.storno_tage(aufenthalt, _heute(request))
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
        zielwochen=zielwochen,
        zielwoche=zielwoche,
        buchung=buchung,
        buchungsbelege=buchungsbelege,
        storno_tage=storno_tage,
        gmail_zurueck=gmail_zurueck,
        ansicht=ansicht,
        staende={
            Stand.GEBUCHT.value: "Gebucht – Rechnung kommt noch",
            Stand.ABGERECHNET.value: "Abgerechnet – Rechnung liegt vor",
        },
    )


MAX_ZIELWOCHEN = 60


def _zielwochen(
    alle: list[Aufenthalt], von_bis: tuple[date, date] | None
) -> tuple[list[tuple[Aufenthalt, str]], int]:
    """Wochen zur Auswahl (neueste zuerst) und die, deren Tage zur Rechnung passen (0 = keine)."""
    wochen = sorted(alle, key=lambda a: (a.anreise, a.id), reverse=True)[:MAX_ZIELWOCHEN]
    passend = 0
    if von_bis is not None:
        von, bis = von_bis
        treffer = [a for a in wochen if a.anreise.date() <= bis and von <= a.abreise.date()]
        passend = treffer[-1].id if treffer else 0
    return [(a, pruefungen.zeitraum_text(a)) for a in wochen], passend


@router.get("/aufenthalte/neu")
def aufenthalt_neu(request: Request, db: Db, woche: str | None = None) -> HTMLResponse:
    """Neue Woche; mit `woche` (Montag, aus der Planung) wie die letzte, aber in dieser Kalenderwoche."""
    alle = liste_aufenthalte(db)
    jetzt: datetime = request.app.state.uhr()
    if woche is None:
        return _aufenthalt_seite(request, db, _vorschlag(alle, jetzt), None)
    try:
        mo = _montag(woche)
    except Ungueltig as fehler:
        return _seite(request, "fehler.html", "Neue Woche", 400, meldung=str(fehler))
    werte = _vorschlag(alle, jetzt)
    an, ab = datetime.fromisoformat(werte["anreise"]), datetime.fromisoformat(werte["abreise"])
    verschiebung = mo - pruefungen.montag(an.date())
    werte["anreise"] = (an + verschiebung).isoformat(timespec="minutes")
    werte["abreise"] = (ab + verschiebung).isoformat(timespec="minutes")
    werte["stand"] = _stand_nach_datum(werte, jetzt.date())
    return _aufenthalt_seite(request, db, werte, None)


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
    buchung = False
    try:
        if _feld(form, "entwurf"):
            entwurf = lade_entwurf(db, eingaben.ganzzahl(_feld(form, "entwurf"), "Entwurf", 1, 10**9) or 0)
            if entwurf is None:
                raise Ungueltig("Die hochgeladene Datei gibt es nicht mehr.")
            buchung = _ist_buchung(form, entwurf)
        a = _aufenthalt_aus_formular(werte, 0, (), _heute(request))
        _pruefe_ueberschneidung(db, a)
        positionen = _positionen_aus_zeilen(zeilen, a)
        with transaktion(db):
            neu = speichere_aufenthalt(db, a)
            beleg_id = entwurf_zuordnen(db, entwurf, neu, buchung) if entwurf is not None else None
            for p in positionen:
                fuege_position_hinzu(db, neu, replace(p, beleg_id=beleg_id))
    except (Ungueltig, EingabeFehler) as fehler:
        return _aufenthalt_seite(
            request,
            db,
            werte,
            None,
            str(fehler),
            400,
            entwurf=entwurf,
            zeilen=zeilen,
            von_bis=_tage_aus(werte),
            buchung=buchung,
        )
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
        geaendert = _aufenthalt_aus_formular(werte, a.id, a.positionen, _heute(request))
        _pruefe_ueberschneidung(db, geaendert)
        speichere_aufenthalt(db, geaendert)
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


@router.post("/aufenthalte/{aufenthalt_id}/abgerechnet")
def aufenthalt_abgerechnet(request: Request, db: Db, aufenthalt_id: int) -> Response:
    """Ist bezahlt (z. B. Vorauszahlung, Buchungsbestätigung gilt als Beleg): zählt ab jetzt zur Steuer."""
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    setze_stand(db, a.id, Stand.ABGERECHNET)
    log.info("Aufenthalt %d als abgerechnet übernommen", a.id)
    return _weiter(request, f"/aufenthalte/{a.id}")


@router.post("/aufenthalte/{aufenthalt_id}/storniert")
async def aufenthalt_storniert(request: Request, db: Db, aufenthalt_id: int) -> Response:
    """Buchung storniert: die gebuchte Woche samt Buchungsbestätigung entfällt (abgerechnete nie)."""
    a = lade_aufenthalt(db, aufenthalt_id)
    if a is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    if a.stand != Stand.GEBUCHT:
        fehler = "Nur gebuchte Wochen lassen sich stornieren – abgerechnete bei Bedarf löschen."
    elif not _haken(form, "bestaetigt"):
        fehler = "Zum Stornieren bitte das Häkchen setzen."
    else:
        dateien = loesche_aufenthalt(db, a.id)
        belege.loesche_dateien(einstellungen(request).datenverzeichnis, dateien)
        log.info("Aufenthalt %d storniert (%d Belege)", a.id, len(dateien))
        return _weiter(
            request, f"/planung?ansicht=liste&ab={a.anreise:%Y-%m}#w-{pruefungen.montag(a.anreise.date())}"
        )
    return _aufenthalt_seite(request, db, _aufenthalt_werte(a), a, fehler, 400)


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


def _download_name(db: Db, b: Beleg) -> str:
    """Derselbe sprechende Name wie im ZIP (ohne Ordner); ohne Woche/Karte der bereinigte Originalname."""
    if b.aufenthalt_id is not None:
        a = lade_aufenthalt(db, b.aufenthalt_id)
        gruppe = [x for x in liste_belege(db) if x.aufenthalt_id == b.aufenthalt_id]
        namen = belegnamen.belegnamen(gruppe, [a] if a else [], [])
    else:
        gruppe = [x for x in liste_belege(db) if x.bahncard_id == b.bahncard_id]
        namen = belegnamen.belegnamen(gruppe, [], liste_bahncards(db))
    if b.id in namen:
        return belegnamen.dateiname(namen[b.id])
    return belege.sicherer_dateiname(b.originalname)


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
        filename=_download_name(db, b),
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
    ergebnis = berechne(abgerechnet(alle), g)
    vergleiche = []
    for jahr in jahre:
        auswertung = _auswertung(db, ergebnis, jahr, g, karten, alle)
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
        gueltigkeit={k.id: amortisation_ueber_gueltigkeit(alle, k) for k in karten},
        werte=werte,
        fehler=fehler,
        vergleiche=vergleiche,
        variante=g.fahrtkostenvariante.value,
        belege=belege_je_karte,
    )


_LEERE_KARTE = {
    "bezeichnung": "BahnCard 100",
    "zahlungsdatum": "",
    "preis": "",
    "versteuert": "1",
    "gueltig_ab": "",
    "gueltig_bis": "",
}


def _gueltigkeit(werte: dict[str, str]) -> tuple[date | None, date | None]:
    """BC-04: „gültig ab“ optional; „gültig bis“ leer = ein Jahr, sonst nicht vor „gültig ab“."""
    ab = eingaben.datum(werte.get("gueltig_ab", ""), "Gültig ab")
    bis = eingaben.datum(werte.get("gueltig_bis", ""), "Gültig bis")
    if bis is not None and ab is None:
        raise Ungueltig("Gültig bis: bitte auch „gültig ab“ angeben.")
    if ab is not None and bis is not None and bis < ab:
        raise Ungueltig("Gültig bis: liegt vor „gültig ab“.")
    return ab, bis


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
        ab, bis = _gueltigkeit(werte)
        lege_bahncard_an(
            db,
            BahnCard(
                zahlungsdatum=datum,
                preis=eingaben.pflichtbetrag(werte["preis"], "Preis"),
                versteuert=werte["versteuert"] == "1",
                bezeichnung=eingaben.text(werte["bezeichnung"], "Bezeichnung", 100),
                gueltig_ab=ab,
                gueltig_bis=bis,
            ),
        )
    except Ungueltig as fehler:
        return _bahncard_seite(request, db, werte, str(fehler), 400)
    return _weiter(request, "/bahncard")


@router.post("/bahncard/{bahncard_id}/gueltigkeit")
async def bahncard_gueltigkeit(request: Request, db: Db, bahncard_id: int) -> Response:
    form = await _formular(request)
    werte = {k: _feld(form, k) for k in ("gueltig_ab", "gueltig_bis")}
    try:
        ab, bis = _gueltigkeit(werte)
        if ab is None:
            raise Ungueltig("Gültig ab: bitte angeben.")
    except Ungueltig as fehler:
        if not any(k.id == bahncard_id for k in liste_bahncards(db)):
            return _nicht_gefunden(request)
        return _bahncard_seite(request, db, dict(_LEERE_KARTE), str(fehler), 400)
    if not setze_bahncard_gueltigkeit(db, bahncard_id, ab, bis):
        return _nicht_gefunden(request)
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


def _jahresdaten(db: Db, jahr: int, heute: date) -> export.Jahresdaten | str:
    g = lade_grunddaten(db)
    alle = liste_aufenthalte(db)
    karten = liste_bahncards(db)
    ergebnis = berechne(abgerechnet(alle), g)  # gebuchte Wochen zählen erst mit Rechnung
    auswertung = _auswertung(db, ergebnis, jahr, g, karten, alle)
    if isinstance(auswertung, str):
        return auswertung
    return export.Jahresdaten(
        jahr=jahr,
        grunddaten=g,
        aufenthalte=[a for a in abgerechnet(alle) if jahr in (a.anreise.year, a.abreise.year)],
        ergebnis=ergebnis,
        auswertung=auswertung,
        bahncard=vergleiche_bahncard(alle, karten, jahr),
        belege=liste_belege(db),
        karten=karten,
        gueltigkeit={k.id: amortisation_ueber_gueltigkeit(alle, k) for k in karten},
        pruefhinweise=(
            *pruefungen.hinweise_fuer_jahr(alle, g.dhf_beginn, jahr, heute, bestaetigte_wochen(db)),
            *pruefungen.weitere_hinweise(alle, g, karten, jahr, heute, auswertung),
            *_homeoffice_hinweise(db, g, jahr, heute),
        ),
    )


@router.get("/jahr/{jahr}")
def steuerjahr(request: Request, db: Db, jahr: int) -> HTMLResponse:
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    daten = _jahresdaten(db, jahr, _heute(request))
    if isinstance(daten, str):
        return _seite(request, "fehler.html", f"Steuerjahr {jahr}", 404, meldung=daten)
    return _seite(request, "jahr.html", f"Steuerjahr {jahr}", **export.vorlagenwerte(daten), export=False)


@router.get("/jahr/{jahr}/steuerberater")
def steuerjahr_fragen(request: Request, db: Db, jahr: int) -> HTMLResponse:
    """Fragen an den Steuerberater zu den offenen Regeln (⚠️), mit den Zahlen des Jahres; druckbar."""
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    daten = _jahresdaten(db, jahr, _heute(request))
    if isinstance(daten, str):
        return _seite(request, "fehler.html", f"Steuerjahr {jahr}", 404, meldung=daten)
    return _seite(
        request, "steuerberater.html", f"Fragen an den Steuerberater {jahr}", jahr=jahr,
        fragen=steuerberater.fragen(daten), gesamt=daten.auswertung.gesamt,
        luecken=pruefungen.grunddaten_luecken(daten.grunddaten),
    )  # fmt: skip


@router.get("/jahr/{jahr}/export.zip")
def steuerjahr_export(request: Request, db: Db, jahr: int) -> Response:
    if not 2000 <= jahr <= 2100:
        return _nicht_gefunden(request)
    daten = _jahresdaten(db, jahr, _heute(request))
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
    datei = belege.pfad(einstellungen(request).datenverzeichnis, b.datei)
    return rechnung.lies_datei(datei.read_bytes(), b.typ)


def _werte_aus_vorschlag(v: rechnung.Vorschlag, basis: dict[str, str]) -> dict[str, str]:
    """Rechnung kennt nur Tage: Uhrzeiten kommen aus dem üblichen Vorschlag (letzte Woche)."""
    werte = dict(basis)
    if v.anreise and v.abreise:
        werte["anreise"] = f"{v.anreise.isoformat()}T{basis['anreise'][11:16] or '07:00'}"
        werte["abreise"] = f"{v.abreise.isoformat()}T{basis['abreise'][11:16] or '18:00'}"
    if v.hotel:
        werte["unterkunft"] = v.hotel
    werte["personen_hinweis"] = "1" if v.personen and v.personen > 1 else ""
    if v.notiz:
        werte["notiz"] = v.notiz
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
        # Texterkennung dauert Sekunden: nicht im Ereignis-Thread des Servers
        v = await run_in_threadpool(rechnung.lies_datei, inhalt, typ[1]) if typ else None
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
    buchung = bool(v and v.buchung)
    neu = lege_entwurf_an(
        db, Beleg(0, None, None, relativ, name, mime, groesse, jetzt.isoformat(timespec="seconds"), buchung)
    )
    log.info("%s als Entwurf %d hochgeladen", "Buchung" if buchung else "Rechnung", neu)
    return _weiter(request, f"/entwuerfe/{neu}")


@router.get("/entwuerfe/{entwurf_id}")
def entwurf_anzeigen(request: Request, db: Db, entwurf_id: int) -> HTMLResponse:
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    return _entwurf_seite(request, db, e)


def _entwurf_seite(
    request: Request,
    db: Db,
    e: Beleg,
    fehler: str = "",
    zeilen: list[dict[str, str]] | None = None,
    werte: dict[str, str] | None = None,
) -> HTMLResponse:
    v = _lies(request, e)
    buchung = e.buchung or v.buchung
    if werte is None:
        werte = _werte_aus_vorschlag(v, _vorschlag(liste_aufenthalte(db), request.app.state.uhr()))
        # Buchung: vorläufig bis zur Rechnung; eine Rechnung ist immer abgerechnet
        werte["stand"] = (Stand.GEBUCHT if buchung else Stand.ABGERECHNET).value
        werte["storno_bis"] = v.storno_bis.isoformat(timespec="minutes") if v.storno_bis else ""
    hinweise = [*_doppelte(request, db, e), *v.hinweise]
    # aus Gmail übernommen: zurück zur Gmail-Seite mit denselben Filtern
    ansicht = gmail_routen.ansicht_sauber(str(request.query_params.get("ansicht", ""))[:1000])
    aus_gmail = gmail_zu_entwurf(db, e.id) is not None
    if v.anreise:
        hinweise.append(
            f"Uhrzeiten stehen nicht auf der {'Buchung' if buchung else 'Rechnung'} – aus der letzten Woche "
            "übernommen, bitte prüfen (Abfahrt und Ankunft zu Hause)."
        )
    return _aufenthalt_seite(
        request,
        db,
        werte,
        None,
        fehler,
        400 if fehler else 200,
        entwurf=e,
        zeilen=_zeilen_aus_vorschlag(v) if zeilen is None else zeilen,
        rechnung_hinweise=hinweise,
        von_bis=(v.anreise, v.abreise) if v.anreise and v.abreise else None,
        buchung=buchung,
        gmail_zurueck=gmail_routen.gmail_adresse(request, ansicht) if aus_gmail else "",
        ansicht=ansicht if aus_gmail else "",
    )


def _doppelte(request: Request, db: Db, e: Beleg) -> list[str]:
    """Hinweise, wenn dieselbe Datei schon als Beleg oder Entwurf vorliegt (gleich große Dateien hashen)."""
    verzeichnis = einstellungen(request).datenverzeichnis
    andere = [
        b for b in [*liste_belege(db), *liste_entwuerfe(db)] if b.groesse == e.groesse and b.datei != e.datei
    ]
    if not andere:
        return []
    try:
        eigene = belege.pruefsumme(verzeichnis, e.datei)
        gleich = [b for b in andere if belege.pruefsumme(verzeichnis, b.datei) == eigene]
    except OSError:
        log.warning("Prüfsumme für Entwurf %d nicht möglich", e.id)
        return []
    wochen = {a.id: a for a in liste_aufenthalte(db)}
    hinweise = []
    for b in gleich:
        if b.aufenthalt_id in wochen:
            ort = f"liegt schon als Beleg bei der Woche {pruefungen.zeitraum_text(wochen[b.aufenthalt_id])}"
        elif b.bahncard_id is not None:
            ort = "liegt schon als Beleg bei einer BahnCard"
        else:
            ort = f"wurde schon hochgeladen: „{b.originalname}“ (noch ohne Woche)"
        hinweise.append(f"Diese Datei {ort} – doppelt? Dann unten verwerfen, sonst trotzdem verwenden.")
    return hinweise


def _ist_buchung(form: FormData, entwurf: Beleg) -> bool:
    """Wie die Entwurfsseite die Datei zeigt (Feld „art“, erkennt auch Booking.com-Texte); sonst Entwurf."""
    art = _feld(form, "art")
    return art == "buchung" if art in ("buchung", "rechnung") else entwurf.buchung


def _zielwoche(db: Db, form: FormData) -> Aufenthalt:
    nr = eingaben.ganzzahl(_feld(form, "ziel_woche"), "Woche", 1, 10**9)
    ziel = lade_aufenthalt(db, nr) if nr else None
    if ziel is None:
        raise Ungueltig("Bitte eine vorhandene Woche auswählen.")
    return ziel


def _erweitert(db: Db, ziel: Aufenthalt, werte: dict[str, str]) -> Aufenthalt | None:
    """Woche auf Abfahrt/Ankunft des Formulars ausdehnen (zweite Buchung, weitere Nacht); None = passt."""
    an = eingaben.zeitpunkt(werte["anreise"], "Abfahrt")
    ab = eingaben.zeitpunkt(werte["abreise"], "Ankunft")
    neu = replace(ziel, anreise=min(ziel.anreise, an), abreise=max(ziel.abreise, ab))
    if (neu.anreise, neu.abreise) == (ziel.anreise, ziel.abreise):
        return None
    if (neu.abreise - neu.anreise) > timedelta(days=MAX_TAGE):
        raise Ungueltig(
            "Die Buchung liegt zu weit von dieser Woche entfernt – bitte als eigene Woche anlegen."
        )
    _pruefe_ueberschneidung(db, neu)
    return neu


@router.post("/entwuerfe/{entwurf_id}/zu-woche")
async def entwurf_zu_woche(request: Request, db: Db, entwurf_id: int) -> Response:
    """Zu einer vorhandenen Woche: Extra-Rechnung (z. B. nur City Tax) oder zweite Buchung (weitere Nacht,
    auf Wunsch wird die Woche auf Abfahrt/Ankunft der Buchung erweitert). Positionen und Beleg dort
    ablegen."""
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    zeilen = _zeilen_aus_formular(form)
    werte = {k: _feld(form, k) for k in _AUFENTHALT_FELDER}
    buchung = _ist_buchung(form, e)
    try:
        ziel = _zielwoche(db, form)
        erweitert = _erweitert(db, ziel, werte) if _haken(form, "erweitern") else None
        positionen = _positionen_aus_zeilen(zeilen, erweitert or ziel)
        with transaktion(db):
            if erweitert is not None:
                speichere_aufenthalt(db, erweitert)
            beleg_id = entwurf_zuordnen(db, e, ziel.id, buchung)
            for p in positionen:
                fuege_position_hinzu(db, ziel.id, replace(p, beleg_id=beleg_id))
    except (Ungueltig, EingabeFehler) as fehler:
        return _entwurf_seite(request, db, e, str(fehler), zeilen, werte)
    log.info("Entwurf %d zu Aufenthalt %d hinzugefügt (%d Positionen)", e.id, ziel.id, len(positionen))
    return _weiter(request, f"/aufenthalte/{ziel.id}")


@router.post("/entwuerfe/{entwurf_id}/ersetzt-buchung")
async def entwurf_ersetzt_buchung(request: Request, db: Db, entwurf_id: int) -> Response:
    """Die Hotelrechnung ersetzt die vorläufigen Beträge einer Buchung: deren Positionen entfallen, die
    Buchungsbestätigung bleibt als Nachweis. Sind keine Buchungsbeträge mehr übrig, ist die Woche
    abgerechnet."""
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    form = await _formular(request)
    zeilen = _zeilen_aus_formular(form)
    werte = {k: _feld(form, k) for k in _AUFENTHALT_FELDER}
    try:
        ziel = _zielwoche(db, form)
        if ziel.stand != Stand.GEBUCHT:
            raise Ungueltig(
                "Diese Woche hat keine Buchung mehr zu ersetzen – „zu dieser Woche hinzufügen“ nutzen."
            )
        buchungen = {b.id: b for b in liste_belege(db) if b.aufenthalt_id == ziel.id and b.buchung}
        auswahl = _feld(form, "ersetzt") or (str(min(buchungen)) if buchungen else "alle")
        if auswahl == "alle":
            ersetzt: int | None = None
        else:
            ersetzt = eingaben.ganzzahl(auswahl, "Buchung", 1, 10**9)
            if ersetzt not in buchungen:
                raise Ungueltig("Diese Buchungsbestätigung gehört nicht zur Woche.")
        positionen = _positionen_aus_zeilen(zeilen, ziel)
        with transaktion(db):
            entfernt = loesche_positionen_von(db, ziel.id, ersetzt)
            beleg_id = entwurf_zuordnen(db, e, ziel.id, False)
            for p in positionen:
                fuege_position_hinzu(db, ziel.id, replace(p, beleg_id=beleg_id))
            rest = lade_aufenthalt(db, ziel.id)
            if rest is not None and not any(p.beleg_id in buchungen for p in rest.positionen):
                setze_stand(db, ziel.id, Stand.ABGERECHNET)
    except (Ungueltig, EingabeFehler) as fehler:
        return _entwurf_seite(request, db, e, str(fehler), zeilen, werte)
    log.info(
        "Rechnung %d ersetzt Buchung in Aufenthalt %d (%d → %d Positionen)",
        e.id,
        ziel.id,
        entfernt,
        len(positionen),
    )
    return _weiter(request, f"/aufenthalte/{ziel.id}")


@router.post("/entwuerfe/{entwurf_id}/loeschen")
async def entwurf_loeschen(request: Request, db: Db, entwurf_id: int) -> Response:
    """Verwerfen. Stammt der Entwurf aus Gmail, ist die Mail danach wieder neu (zurück zur Gmail-Seite)."""
    form = await request.form()
    ansicht = str(form.get("ansicht", ""))[:1000]
    await form.close()
    e = lade_entwurf(db, entwurf_id)
    if e is None:
        return _nicht_gefunden(request)
    kennung = gmail_zu_entwurf(db, e.id)
    if kennung is not None:
        gmail_routen.setze_zurueck(request, db, kennung)  # löscht Entwurf und Datei mit
        return RedirectResponse(gmail_routen.gmail_adresse(request, ansicht), status_code=303)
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
