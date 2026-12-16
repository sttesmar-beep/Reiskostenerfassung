"""Homeoffice-Tage: Vorschlag je Monat (HO-04) und noch nicht bestätigte Monate.

Hier wird nichts berechnet (Beträge: berechnung.py, HO-01 bis HO-03). Der Vorschlag ist nur eine Hilfe:
gezählt werden ausschließlich die Tage, die der Nutzer für einen Monat bestätigt hat.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from reisekosten.berechnung import Aufenthalt, tage_in_wochen
from reisekosten.feiertage import feiertage


@dataclass(frozen=True)
class Tag:
    datum: date
    vorschlag: bool  # Homeoffice vorgeschlagen
    grund: str  # warum nicht vorgeschlagen ("" = vorgeschlagen), kurz für die Anzeige
    gesperrt: bool = False  # nicht wählbar: Tag einer erfassten Woche (HO-02) oder vor Beginn


def monatstage(jahr: int, monat: int) -> list[date]:
    tag = date(jahr, monat, 1)
    tage = []
    while tag.month == monat:
        tage.append(tag)
        tag += timedelta(days=1)
    return tage


def montag(tag: date) -> date:
    return tag - timedelta(days=tag.weekday())


def vorschlag(
    jahr: int,
    monat: int,
    aufenthalte: Iterable[Aufenthalt],
    beginn: date | None,
    bundesland: str,
    ohne_aufenthalt: Collection[date],
) -> list[Tag]:
    """HO-04: jeder Werktag (Mo–Fr) ab Beginn der doppelten Haushaltsführung, der kein Tag einer erfassten
    Woche ist, nicht in einer als „ohne Aufenthalt“ bestätigten Woche (z. B. Urlaub) liegt und kein Feiertag
    ist. ohne_aufenthalt: Montage der bestätigten Wochen."""
    in_wochen = tage_in_wochen(aufenthalte)
    frei = feiertage(jahr, bundesland)
    ergebnis = []
    for tag in monatstage(jahr, monat):
        gesperrt = beginn is None or tag < beginn or tag in in_wochen
        if beginn is None or tag < beginn:
            grund = "vor Beginn"
        elif tag in in_wochen:
            grund = "Fahrt/Büro"
        elif tag.weekday() >= 5:
            grund = "Wochenende"
        elif tag in frei:
            grund = f"Feiertag: {frei[tag]}"
        elif montag(tag) in ohne_aufenthalt:
            grund = "Urlaub/ohne Aufenthalt"
        else:
            grund = ""
        ergebnis.append(Tag(tag, not grund, grund, gesperrt))
    return ergebnis


def offene_monate(beginn: date | None, jahr: int, heute: date, bestaetigt: Collection[str]) -> list[str]:
    """Abgeschlossene Monate des Jahres ab Beginn der doppelten Haushaltsführung, deren Homeoffice-Tage noch
    nicht bestätigt sind ("JJJJ-MM")."""
    if beginn is None:
        return []
    ergebnis = []
    for monat in range(1, 13):
        letzter = monatstage(jahr, monat)[-1]
        if letzter >= heute:
            break
        if letzter >= beginn and f"{jahr}-{monat:02d}" not in bestaetigt:
            ergebnis.append(f"{jahr}-{monat:02d}")
    return ergebnis
