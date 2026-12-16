"""Steuerjahr aufbereiten: WISO-Eingabehilfe (3 Abschnitte), Aufstellung, CSV und ZIP mit Belegen.

Alle Beträge stammen aus reisekosten.berechnung; hier wird nur gruppiert und formatiert.
"""

from __future__ import annotations

import csv
import io
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

from reisekosten import belege as belegdateien
from reisekosten.belegnamen import belegnamen
from reisekosten.berechnung import (
    POSITIONSART_TEXT,
    Aufenthalt,
    BahnCard,
    BahnCardVergleich,
    Ergebnis,
    Fahrtkostenvariante,
    Grunddaten,
    Jahresauswertung,
    KartenAmortisation,
    Postenart,
)
from reisekosten.eingaben import datum_de, euro
from reisekosten.seiten import rendere, statische_datei
from reisekosten.speicher import Beleg
from reisekosten.steuersaetze import saetze

POSTENART_TEXT = {
    Postenart.VERPFLEGUNG_8H: "Verpflegung An-/Abreisetag (VP-01)",
    Postenart.VERPFLEGUNG_24H: "Verpflegung voller Tag (VP-02)",
    Postenart.KUERZUNG: "Kürzung gestellte Mahlzeiten (VP-03)",
    Postenart.FAMILIENHEIMFAHRT: "Familienheimfahrt (DHF-04)",
    Postenart.ARBEITSWEG: "Weg Unterkunft–Büro (AW-01)",
    Postenart.UNTERKUNFT: "Unterkunft (DHF-02)",
    Postenart.WEITERE: "Sonstige Kosten",
    Postenart.ERSTATTUNG: "Erstattung Arbeitgeber (VP-05)",
    Postenart.HOMEOFFICE: "Homeoffice-Tag (HO-01)",
}

# Regeln, die mit Steuerberater/Lohnsteuerhilfeverein zu bestätigen sind (docs/steuerregeln.md, Status ⚠️)
OFFENE_REGELN = {
    "DHF-05": "Tatsächliche Kosten öffentlicher Verkehrsmittel statt Pauschale",
    "UK-02": "Rechnung inkl. Frühstück ohne Einzelbetrag: Kürzung 5,60 € je Nacht",
    "UK-03": "City Tax gehört zu den Unterkunftskosten",
    "UK-04": "Zimmer für mehrere Personen: nur Einzelzimmerkosten",
    "AW-02": "Bürotage ab dem Tag nach der Anreise",
    "BC-01": "Gestellte, voll versteuerte BahnCard 100 als eigener Aufwand",
    "BC-04": "Amortisation der BahnCard über die Gültigkeit statt im Kalenderjahr",
}


@dataclass(frozen=True)
class Jahresdaten:
    jahr: int
    grunddaten: Grunddaten
    aufenthalte: list[Aufenthalt]
    ergebnis: Ergebnis
    auswertung: Jahresauswertung
    bahncard: BahnCardVergleich
    belege: list[Beleg]
    karten: tuple[BahnCard, ...]
    pruefhinweise: tuple[str, ...] = ()  # Überschneidungen, fehlende Wochen (pruefungen.py)
    # BC-04: je Karte (id) die Amortisation über ihre Gültigkeit, None = Gültigkeit nicht erfasst
    gueltigkeit: dict[int, KartenAmortisation | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Feld:
    bezeichnung: str
    wert: str
    hinweis: str = ""


@dataclass(frozen=True)
class Abschnitt:
    titel: str
    wo: str  # Fundstelle in WISO (sinngemäß)
    felder: tuple[Feld, ...]


def _zahl(wert: int) -> str:
    return str(wert)


def wiso_abschnitte(d: Jahresdaten) -> tuple[Abschnitt, ...]:
    j, g = d.auswertung, d.grunddaten
    dhf = [
        Feld("Beginn der doppelten Haushaltsführung", datum_de(g.dhf_beginn)),
        Feld("Ort des eigenen Hausstands", g.wohnort),
        Feld("Beschäftigungsort (erste Tätigkeitsstätte)", g.arbeitsort),
        Feld(
            "Erste Hinfahrt / letzte Rückfahrt",
            "–",
            "Nicht berechnet (keine Regel in docs/steuerregeln.md); mit BahnCard ohne Zusatzkosten.",
        ),
        Feld(
            "Familienheimfahrten und Telefonate: Tatsächlich durchgeführte Heimfahrten",
            _zahl(j.familienheimfahrten),
            "höchstens eine je Woche (DHF-06); nur abgerechnete Wochen",
        ),
        Feld(
            "Familienheimfahrten und Telefonate: Tatsächlich durchgeführte Telefonate mit der Familie",
            "0",
            "nicht erfasst (nur statt einer Heimfahrt in Wochen ohne Heimfahrt)",
        ),
        Feld(
            "Entfernungspauschale – Heimfahrten zur Familie bei Nutzung öffentlicher Verkehrsmittel: "
            "Entfernung (km)",
            _zahl(j.familienheimfahrt_km) if j.familienheimfahrten else "",
            "im Dialog hinter dem Pfeil",
        ),
        Feld("Kontrolle: Familienheimfahrten", euro(j.familienheimfahrten_betrag), "WISO rechnet selbst"),
        Feld(
            "Familienheimfahrten – Flug- und Fährkosten und Kosten für entgeltliche Sammelbeförderungen",
            euro(Decimal(0)),
        ),
        Feld(
            "Kosten der Unterkunft am Beschäftigungsort",
            euro(j.unterkunft),
            "nach Monatsgrenze 1.000 € (DHF-02)",
        ),
        Feld("Verpflegung: Tage mit mehr als 8 Std. / An- und Abreisetage", _zahl(j.verpflegung_tage_8h)),
        Feld("Verpflegung: Tage mit 24 Std. Abwesenheit", _zahl(j.verpflegung_tage_24h)),
        Feld("Kürzung wegen gestellter Mahlzeiten", euro(j.kuerzungen)),
        Feld("Kontrolle: Verpflegungsmehraufwand", euro(j.verpflegung), "nur erste 3 Monate (DHF-03)"),
        Feld("Sonstige Kosten (z. B. Parken)", euro(j.weitere)),
        Feld("Steuerfreie Erstattungen des Arbeitgebers", euro(j.erstattungen)),
    ]
    if g.fahrtkostenvariante == Fahrtkostenvariante.BAHNCARD:
        dhf.append(
            Feld(
                "Tatsächliche Kosten öffentliche Verkehrsmittel (statt Pauschalen)",
                euro(j.fahrtkosten_angesetzt),
                "⚠️ BC-01/DHF-05: mit Steuerberater klären, wo und ob der Kartenpreis eingetragen wird",
            )
        )
    arbeitswege: dict[int, int] = {}
    for p in d.ergebnis.posten:
        if p.art == Postenart.ARBEITSWEG and p.datum.year == d.jahr:
            arbeitswege[p.km] = arbeitswege.get(p.km, 0) + 1
    wege = [Feld("Erste Tätigkeitsstätte", g.arbeitsort)]
    for km, tage in sorted(arbeitswege.items()):
        wege += [
            Feld("Arbeitstage (Wege ab Unterkunft am Beschäftigungsort)", _zahl(tage)),
            Feld("Einfache Entfernung (km)", _zahl(km)),
        ]
    wege += [
        Feld("Verkehrsmittel", "öffentliche Verkehrsmittel / zu Fuß", "BahnCard 100"),
        Feld("Kontrolle: Wege zur Arbeit", euro(j.arbeitswege_betrag), "WISO rechnet selbst"),
    ]
    reisen = (Feld("Dienstreisen (Reisekosten)", "keine erfasst", "Derzeit keine Dienstreisen"),)
    homeoffice = (
        Feld("Tagespauschale: Anzahl Tage (Homeoffice)", _zahl(j.homeoffice_tage), "nur bestätigte Monate"),
        Feld(
            "Kontrolle: Homeoffice-Pauschale",
            euro(j.homeoffice_betrag),
            f"{euro(saetze(d.jahr).homeoffice_tag)} je Tag, "
            f"höchstens {euro(saetze(d.jahr).homeoffice_max_jahr)} (HO-03)",
        ),
    )
    return (
        Abschnitt(
            "1. Doppelte Haushaltsführung",
            "Arbeitnehmer → Werbungskosten → Doppelte Haushaltsführung",
            tuple(dhf),
        ),
        Abschnitt(
            "2. Wege zur Arbeit",
            "Arbeitnehmer → Werbungskosten → Wege zur Arbeit (Fahrten zur ersten Tätigkeitsstätte)",
            tuple(wege),
        ),
        Abschnitt("3. Reisekosten", "Arbeitnehmer → Werbungskosten → Reisekosten", reisen),
        Abschnitt(
            "4. Homeoffice",
            "Arbeitnehmer → Werbungskosten → Arbeitszimmer / Homeoffice → Tagespauschale",
            homeoffice,
        ),
    )


def _belege_des_jahres(d: Jahresdaten) -> list[Beleg]:
    ids = {a.id for a in d.aufenthalte}
    karten = {k.id for k in d.karten if k.zahlungsdatum.year == d.jahr}
    return [b for b in d.belege if b.aufenthalt_id in ids or b.bahncard_id in karten]


def _zip_namen(d: Jahresdaten) -> dict[int, str]:
    """Sprechende Pfade im ZIP, nach WISO-Abschnitten geordnet (reisekosten.belegnamen)."""
    return belegnamen(_belege_des_jahres(d), d.aufenthalte, d.karten)


def vorlagenwerte(d: Jahresdaten) -> dict[str, Any]:
    belege = _belege_des_jahres(d)
    hinweise = [*d.pruefhinweise, *d.auswertung.hinweise]
    for a in d.aufenthalte:
        hinweise += [
            f"{datum_de(a.anreise)}–{datum_de(a.abreise)}: {h}" for h in d.ergebnis.hinweise.get(a.id, [])
        ]
    return {
        "jahr": d.jahr,
        "j": d.auswertung,
        "g": d.grunddaten,
        "abschnitte": wiso_abschnitte(d),
        "aufenthalte": d.aufenthalte,
        "posten": {
            a.id: [p for p in d.ergebnis.posten if p.aufenthalt_id == a.id and p.datum.year == d.jahr]
            for a in d.aufenthalte
        },
        "postenart_text": POSTENART_TEXT,
        "positionsart_text": POSITIONSART_TEXT,
        "belege": {a.id: [b for b in belege if b.aufenthalt_id == a.id] for a in d.aufenthalte},
        "belegnamen": _zip_namen(d),
        "kartenbelege": [b for b in belege if b.bahncard_id is not None],
        "bahncard": d.bahncard,
        "karten": [k for k in d.karten if k.zahlungsdatum.year == d.jahr],
        "hinweise": hinweise,
        "offene_regeln": OFFENE_REGELN,
    }


def _csv_text(text: str) -> str:
    """Schutz vor Formeln beim Öffnen in Tabellenprogrammen."""
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _de(wert: Decimal) -> str:
    return f"{wert:.2f}".replace(".", ",")


def posten_csv(d: Jahresdaten) -> str:
    puffer = io.StringIO()
    w = csv.writer(puffer, delimiter=";", lineterminator="\r\n")
    w.writerow(["Datum", "Aufenthalt", "Anreise", "Abreise", "Unterkunft", "Art", "km", "Betrag"])
    nach_id = {a.id: a for a in d.aufenthalte}
    for p in d.ergebnis.posten:
        if p.datum.year != d.jahr or p.aufenthalt_id not in nach_id:
            continue
        a = nach_id[p.aufenthalt_id]
        w.writerow(
            [
                datum_de(p.datum),
                a.id,
                f"{a.anreise:%d.%m.%Y %H:%M}",
                f"{a.abreise:%d.%m.%Y %H:%M}",
                _csv_text(a.unterkunft_name),
                POSTENART_TEXT[p.art],
                p.km or "",
                _de(p.betrag),
            ]
        )
    j = d.auswertung
    for m, b in j.unterkunft_je_monat.items():
        if b > j.unterkunft_gekappt[m]:
            w.writerow(
                [
                    "",
                    "",
                    "",
                    "",
                    "",
                    f"Kappung Unterkunft {m:02d}/{d.jahr} (DHF-02)",
                    "",
                    _de(j.unterkunft_gekappt[m] - b),
                ]
            )
    satz = saetze(d.jahr).homeoffice_tag
    for tag in j.homeoffice_daten:
        w.writerow([datum_de(tag), "", "", "", "", POSTENART_TEXT[Postenart.HOMEOFFICE], "", _de(satz)])
    if (ho_vor_grenze := satz * j.homeoffice_tage) > j.homeoffice_betrag:
        w.writerow(
            [
                "",
                "",
                "",
                "",
                "",
                "Jahresgrenze Homeoffice (HO-03)",
                "",
                _de(j.homeoffice_betrag - ho_vor_grenze),
            ]
        )
    if j.fahrtkosten_angesetzt != j.fahrtkosten_pauschal:
        w.writerow(
            [
                "",
                "",
                "",
                "",
                "",
                "BahnCard statt Pauschalen (BC-02)",
                "",
                _de(j.fahrtkosten_angesetzt - j.fahrtkosten_pauschal),
            ]
        )
    w.writerow(["", "", "", "", "", "Summe Werbungskosten", "", _de(j.gesamt)])
    return "﻿" + puffer.getvalue()  # BOM: Excel erkennt UTF-8 (Umlaute)


def aufstellung_html(d: Jahresdaten) -> str:
    """Eigenständige Datei für das ZIP (Stil eingebettet, Belege als relative Links)."""
    return rendere(
        "jahr.html",
        titel=f"Steuerjahr {d.jahr}",
        basis="",
        aktiv="",
        export=True,
        stil=statische_datei("stil.css"),
        **vorlagenwerte(d),
    )


def zip_archiv(d: Jahresdaten, datenverzeichnis: Path) -> bytes:
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("aufstellung.html", aufstellung_html(d))
        z.writestr("aufstellung.csv", posten_csv(d))
        namen = _zip_namen(d)
        for b in sorted(_belege_des_jahres(d), key=lambda b: namen[b.id]):
            datei = belegdateien.pfad(datenverzeichnis, b.datei)
            if datei.is_file():
                z.write(datei, namen[b.id])
            else:
                z.writestr(namen[b.id] + ".FEHLT.txt", "Die Belegdatei fehlt im Datenverzeichnis.")
    return puffer.getvalue()
