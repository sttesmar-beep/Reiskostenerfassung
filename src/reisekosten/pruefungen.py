"""Prüfungen über mehrere Wochen: Überschneidungen (sonst doppelt gezählte Tage und Heimfahrten) und
Kalenderwochen ohne erfassten Aufenthalt (vergessen? – der Nutzer bestätigt z. B. Urlaub).

Die Beträge rechnet weiterhin nur berechnung.py; hier wird nur geprüft und benannt.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import date, timedelta

from reisekosten.berechnung import Aufenthalt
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
