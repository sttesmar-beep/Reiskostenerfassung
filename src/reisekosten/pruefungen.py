"""Prüfungen über mehrere Wochen: Überschneidungen (sonst doppelt gezählte Tage und Heimfahrten) und
Kalenderwochen ohne erfassten Aufenthalt (vergessen? – der Nutzer bestätigt z. B. Urlaub).

Die Beträge rechnet weiterhin nur berechnung.py; hier wird nur geprüft und benannt.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

from reisekosten.berechnung import Aufenthalt, plus_monate, wochenkosten
from reisekosten.eingaben import datum_de, wochentag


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


# --- Planung über mehrere Monate ---------------------------------------------------------------------


class Wochenstatus(StrEnum):
    GEBUCHT = "gebucht"  # Woche angelegt, Hotelpreis bekannt
    OHNE_PREIS = "ohne_preis"  # Woche angelegt, noch keine Übernachtung eingetragen
    FREI = "frei"  # bestätigt ohne Aufenthalt (z. B. Urlaub)
    FEHLT = "fehlt"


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
                mit_preis = any(wochenkosten(a, heute).zimmer for a in treffer)
                status = Wochenstatus.GEBUCHT if mit_preis else Wochenstatus.OHNE_PREIS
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


def kalenderbalken(w: Planwoche, heute: date) -> list[Balken]:
    if not w.aufenthalte:
        text = (w.grund or "frei") if w.status == Wochenstatus.FREI else "fehlt"
        return [Balken(0, 6, w.status, text)]
    balken = []
    for a in w.aufenthalte:
        von = max((a.anreise.date() - w.montag).days, 0)
        bis = min((a.abreise.date() - w.montag).days, 6)
        art = Wochenstatus.GEBUCHT if wochenkosten(a, heute).zimmer else Wochenstatus.OHNE_PREIS
        balken.append(Balken(von, bis, art, a.unterkunft_name or "Aufenthalt", a))
    return balken
