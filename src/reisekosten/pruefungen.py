"""Prüfungen über mehrere Wochen: Überschneidungen (sonst doppelt gezählte Tage und Heimfahrten) und
Kalenderwochen ohne erfassten Aufenthalt (vergessen? – der Nutzer bestätigt z. B. Urlaub).

Die Beträge rechnet weiterhin nur berechnung.py; hier wird nur geprüft und benannt.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from reisekosten.berechnung import (
    Aufenthalt,
    BahnCard,
    Fahrtkostenvariante,
    Grunddaten,
    Jahresauswertung,
    Stand,
    plus_monate,
    wochenkosten,
)
from reisekosten.eingaben import datum_de, euro, wochentag, zeit_de

STORNO_BALD_TAGE = 7  # Stornofrist ab so vielen Tagen vorher hervorheben
MAX_BESTAETIGEN_WOCHEN = 60


def zeitraum_text(a: Aufenthalt) -> str:
    return f"{wochentag(a.anreise)} {datum_de(a.anreise)} – {wochentag(a.abreise)} {datum_de(a.abreise)}"


def _ueberschneiden(a: Aufenthalt, b: Aufenthalt) -> bool:
    # Direkt aneinander (Ankunft zu Hause = nächste Abfahrt) ist erlaubt
    return a.anreise < b.abreise and b.anreise < a.abreise


def ueberschneidung(neu: Aufenthalt, vorhandene: Iterable[Aufenthalt]) -> Aufenthalt | None:
    """Erste vorhandene Woche (nach Anreise), die sich mit `neu` überschneidet; die eigene zählt nicht."""
    for b in sorted(vorhandene, key=lambda x: (x.anreise, x.id)):
        if b.id != neu.id and _ueberschneiden(neu, b):
            return b
    return None


def ueberschneidungen(aufenthalte: Iterable[Aufenthalt]) -> list[tuple[Aufenthalt, Aufenthalt]]:
    """Alle Paare, die sich überschneiden – je Paar die früher beginnende Woche zuerst."""
    sortiert = sorted(aufenthalte, key=lambda x: (x.anreise, x.id))
    paare = []
    for i, a in enumerate(sortiert):
        for b in sortiert[i + 1 :]:
            if b.anreise >= a.abreise:
                break
            paare.append((a, b))
    return paare


def montag(tag: date) -> date:
    return tag - timedelta(days=tag.weekday())


def woche_text(mo: date) -> str:
    return f"KW {mo.isocalendar().week} ({datum_de(mo)}–{datum_de(mo + timedelta(days=6))})"


def _belegte_wochen(aufenthalte: Iterable[Aufenthalt]) -> set[date]:
    belegt: set[date] = set()
    for a in aufenthalte:
        mo = montag(a.anreise.date())
        while mo <= a.abreise.date():
            belegt.add(mo)
            mo += timedelta(days=7)
    return belegt


def fehlende_wochen(
    aufenthalte: Iterable[Aufenthalt],
    beginn: date | None,
    jahr: int,
    heute: date,
    bestaetigt: Collection[date],
) -> list[date]:
    """Montage der abgeschlossenen Kalenderwochen (ISO-Jahr = jahr) ab Beginn der doppelten Haushaltsführung,
    in denen kein Aufenthalt liegt und die nicht als „stimmt so“ bestätigt sind."""
    if beginn is None:
        return []
    belegt = _belegte_wochen(aufenthalte)
    ergebnis = []
    mo, laufend = montag(beginn), montag(heute)
    while mo < laufend:
        if mo.isocalendar().year == jahr and mo not in belegt and mo not in bestaetigt:
            ergebnis.append(mo)
        mo += timedelta(days=7)
    return ergebnis


def hinweise_fuer_jahr(
    aufenthalte: list[Aufenthalt],
    beginn: date | None,
    jahr: int,
    heute: date,
    bestaetigt: Collection[date],
) -> list[str]:
    hinweise = [
        f"Die Wochen {zeitraum_text(a)} und {zeitraum_text(b)} überschneiden sich – Tage und Heimfahrt "
        "zählen doppelt. Bitte eine davon korrigieren."
        for a, b in ueberschneidungen(aufenthalte)
        if jahr in (a.anreise.year, a.abreise.year, b.anreise.year, b.abreise.year)
    ]
    if fehlend := fehlende_wochen(aufenthalte, beginn, jahr, heute, bestaetigt):
        liste = ", ".join(woche_text(mo) for mo in fehlend[:8]) + (" …" if len(fehlend) > 8 else "")
        hinweise.append(
            f"{len(fehlend)} Kalenderwoche(n) ohne Aufenthalt: {liste} – vergessen? In der Übersicht "
            "nachtragen oder mit „Stimmt so“ bestätigen (z. B. Urlaub)."
        )
    return hinweise


def zu_bestaetigen(
    aufenthalte: Iterable[Aufenthalt], von: date, bis: date, bestaetigt: Collection[date]
) -> list[date]:
    """Montage von `von` bis `bis` (einschließlich) ohne Aufenthalt und noch nicht bestätigt."""
    if von.weekday() or bis.weekday():
        raise ValueError("Wochen werden über ihren Montag angegeben.")
    if bis < von:
        raise ValueError("„Bis“ liegt vor „von“.")
    if (bis - von).days // 7 + 1 > MAX_BESTAETIGEN_WOCHEN:
        raise ValueError(f"Höchstens {MAX_BESTAETIGEN_WOCHEN} Wochen auf einmal.")
    belegt = _belegte_wochen(aufenthalte)
    return [
        von + timedelta(days=7 * i)
        for i in range((bis - von).days // 7 + 1)
        if von + timedelta(days=7 * i) not in belegt and von + timedelta(days=7 * i) not in bestaetigt
    ]


# --- Buchungen, Grunddaten, BahnCard ------------------------------------------------------------------


def _ort(a: Aufenthalt) -> str:
    return f"{zeitraum_text(a)}{f' ({a.unterkunft_name})' if a.unterkunft_name else ''}"


def offene_buchungen(aufenthalte: Iterable[Aufenthalt], heute: date) -> list[Aufenthalt]:
    """Gebuchte Wochen, die schon vorbei sind: die Rechnung fehlt."""
    return [a for a in aufenthalte if a.stand == Stand.GEBUCHT and a.abreise.date() < heute]


def storno_tage(a: Aufenthalt, heute: date) -> int | None:
    """Tage bis zum Ende der kostenlosen Stornierung; None ohne Frist, abgerechnet oder Frist vorbei."""
    if a.stand != Stand.GEBUCHT or a.storno_bis is None or a.storno_bis.date() < heute:
        return None
    return (a.storno_bis.date() - heute).days


def stornofristen(aufenthalte: Iterable[Aufenthalt], heute: date, tage: int = STORNO_BALD_TAGE) -> list[str]:
    hinweise = []
    for a in sorted(aufenthalte, key=lambda x: (x.storno_bis or x.anreise, x.id)):
        rest = storno_tage(a, heute)
        if rest is not None and rest <= tage and a.storno_bis is not None:
            wann = "heute" if rest == 0 else f"noch {rest} Tag{'e' if rest > 1 else ''}"
            hinweise.append(
                f"Stornofrist {_ort(a)}: kostenlos stornierbar bis {zeit_de(a.storno_bis)} ({wann})."
            )
    return hinweise


GRUNDDATEN_FELDER = (
    ("dhf_beginn", "Beginn der doppelten Haushaltsführung"),
    ("wohnort", "Ort des eigenen Hausstands"),
    ("arbeitsort", "Beschäftigungsort"),
    ("km_familienheimfahrt", "Entfernung Wohnung–Beschäftigungsort"),
    ("km_arbeitsweg", "Entfernung Unterkunft–Büro"),
)


def grunddaten_luecken(g: Grunddaten) -> list[str]:
    return [text for feld, text in GRUNDDATEN_FELDER if getattr(g, feld) in (None, "")]


def bahncard_hinweise(
    aufenthalte: Iterable[Aufenthalt],
    karten: Iterable[BahnCard],
    g: Grunddaten,
    jahr: int,
    auswertung: Jahresauswertung | None,
) -> list[str]:
    """BahnCard 100: fehlt sie (gilt ein Jahr, Zahlung im Vorjahr reicht) oder wäre die Variante höher?"""
    if not any(jahr in (a.anreise.year, a.abreise.year) for a in aufenthalte):
        return []
    if not any(k.zahlungsdatum.year in (jahr - 1, jahr) for k in karten):
        return [
            f"Keine BahnCard mit Zahlung in {jahr - 1} oder {jahr} erfasst – die gestellte und voll "
            "versteuerte BahnCard 100 kann als eigener Aufwand zählen (BC-01 ⚠️). Unter „BahnCard“ erfassen."
        ]
    if (
        auswertung is not None
        and g.fahrtkostenvariante == Fahrtkostenvariante.PAUSCHALEN
        and auswertung.bahncard_kosten > auswertung.fahrtkosten_pauschal
    ):
        return [
            f"Kartenpreis {euro(auswertung.bahncard_kosten)} ist höher als die Pauschalen für Fahrten "
            f"({euro(auswertung.fahrtkosten_pauschal)}) – in den Grunddaten die BahnCard-Variante prüfen "
            "(BC-02, mit Steuerberater klären)."
        ]
    return []


def weitere_hinweise(
    aufenthalte: list[Aufenthalt],
    g: Grunddaten,
    karten: Iterable[BahnCard],
    jahr: int,
    heute: date,
    auswertung: Jahresauswertung | None,
) -> list[str]:
    """Grunddaten, gebuchte Wochen ohne Rechnung und BahnCard – für Übersicht und Steuerjahr."""
    hinweise = []
    if luecken := grunddaten_luecken(g):
        hinweise.append(f"Grunddaten unvollständig: {', '.join(luecken)} – in WISO Pflichtangaben.")
    im_jahr = [a for a in aufenthalte if jahr in (a.anreise.year, a.abreise.year)]
    hinweise += [
        f"Die Woche {_ort(a)} ist nur gebucht – die Rechnung fehlt, sie zählt noch nicht zur Steuer. "
        "Rechnung übernehmen oder in der Woche „Ist bezahlt“ bestätigen."
        for a in offene_buchungen(im_jahr, heute)
    ]
    if kuenftig := [a for a in im_jahr if a.stand == Stand.GEBUCHT and a.abreise.date() >= heute]:
        hinweise.append(
            f"{len(kuenftig)} Woche(n) nur gebucht (noch nicht vorbei) – sie zählen erst mit der Rechnung."
        )
    return hinweise + bahncard_hinweise(aufenthalte, karten, g, jahr, auswertung)


# --- Planung über mehrere Monate ---------------------------------------------------------------------


class Wochenstatus(StrEnum):
    GEBUCHT = "gebucht"  # Buchung liegt vor, Rechnung kommt noch (vorläufig)
    ABGERECHNET = "abgerechnet"  # Rechnung liegt vor, Hotelpreis bekannt
    OHNE_PREIS = "ohne_preis"  # abgerechnet, aber noch keine Übernachtung eingetragen
    FREI = "frei"  # bestätigt ohne Aufenthalt (z. B. Urlaub)
    FEHLT = "fehlt"


def aufenthaltsstatus(a: Aufenthalt) -> Wochenstatus:
    if a.stand == Stand.GEBUCHT:
        return Wochenstatus.GEBUCHT
    return Wochenstatus.ABGERECHNET if wochenkosten(a).zimmer else Wochenstatus.OHNE_PREIS


# Mehrere Wochen in einer Kalenderwoche: was noch zu tun ist, bestimmt die Farbe
_VORRANG = (Wochenstatus.OHNE_PREIS, Wochenstatus.GEBUCHT, Wochenstatus.ABGERECHNET)


@dataclass(frozen=True)
class Planwoche:
    montag: date
    monat: date  # erster Tag des Monats, in dem der Donnerstag der Woche liegt (wie bei der KW)
    status: Wochenstatus
    aufenthalte: tuple[Aufenthalt, ...] = ()
    grund: str = ""

    @property
    def sonntag(self) -> date:
        return self.montag + timedelta(days=6)

    @property
    def tage(self) -> list[date]:
        return [self.montag + timedelta(days=i) for i in range(7)]


def _woche_von(a: Aufenthalt, mo: date) -> bool:
    return a.anreise.date() <= mo + timedelta(days=6) and a.abreise.date() >= mo


def planung(
    aufenthalte: Iterable[Aufenthalt],
    bestaetigt: Mapping[date, str],
    beginn: date | None,
    heute: date,
    monate: int,
    ab: date | None = None,
) -> list[Planwoche]:
    """Kalenderwochen von `monate` Monaten ab dem Monat `ab` (Standard: der laufende) mit ihrem Status;
    Wochen vor Beginn der doppelten Haushaltsführung fehlen."""
    von = (ab or heute).replace(day=1)
    bis = plus_monate(von, monate)
    sortiert = sorted(aufenthalte, key=lambda x: (x.anreise, x.id))
    mo = montag(von)
    if beginn is not None:
        mo = max(mo, montag(beginn))
    ergebnis = []
    while (donnerstag := mo + timedelta(days=3)) < bis:
        if donnerstag >= von:
            treffer = tuple(a for a in sortiert if _woche_von(a, mo))
            if treffer:
                arten = {aufenthaltsstatus(a) for a in treffer}
                status = next(s for s in _VORRANG if s in arten)
            else:
                status = Wochenstatus.FREI if mo in bestaetigt else Wochenstatus.FEHLT
            grund = bestaetigt.get(mo, "") if status == Wochenstatus.FREI else ""
            ergebnis.append(Planwoche(mo, donnerstag.replace(day=1), status, treffer, grund))
        mo += timedelta(days=7)
    return ergebnis


@dataclass(frozen=True)
class Balken:
    """Ein Balken in der Kalenderansicht: Spalten 0 (Montag) bis 6 (Sonntag), beide einschließlich."""

    von: int
    bis: int
    art: Wochenstatus
    text: str
    aufenthalt: Aufenthalt | None = None


def kalenderbalken(w: Planwoche) -> list[Balken]:
    if not w.aufenthalte:
        text = (w.grund or "frei") if w.status == Wochenstatus.FREI else "fehlt"
        return [Balken(0, 6, w.status, text)]
    balken = []
    for a in w.aufenthalte:
        von = max((a.anreise.date() - w.montag).days, 0)
        bis = min((a.abreise.date() - w.montag).days, 6)
        balken.append(Balken(von, bis, aufenthaltsstatus(a), a.unterkunft_name or "Aufenthalt", a))
    return balken
