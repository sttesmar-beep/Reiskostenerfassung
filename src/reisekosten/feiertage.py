"""Gesetzliche Feiertage (bundesweit + Hessen/Sachsen) für den Homeoffice-Vorschlag (HO-04).

Selbst berechnet (Osterformel nach Gauß/Lichtenberg), kein Paket. Nur für den Vorschlag: gezählt wird, was der
Nutzer je Monat bestätigt. Weitere Länder bei Bedarf hier ergänzen (mit Test).
"""

from __future__ import annotations

from datetime import date, timedelta

BUNDESLAENDER = {"HE": "Hessen", "SN": "Sachsen"}
STANDARD = "HE"  # Arbeitsort (Betriebssitz) – docs/entscheidungen.md


def ostersonntag(jahr: int) -> date:
    """Gregorianischer Ostersonntag (anonymer gregorianischer Algorithmus)."""
    a = jahr % 19
    b, c = divmod(jahr, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    monat, tag = divmod(h + ell - 7 * m + 114, 31)
    return date(jahr, monat, tag + 1)


def _buss_und_bettag(jahr: int) -> date:
    """Mittwoch vor dem 23. November."""
    tag = date(jahr, 11, 22)
    while tag.weekday() != 2:
        tag -= timedelta(days=1)
    return tag


def feiertage(jahr: int, land: str) -> dict[date, str]:
    if land not in BUNDESLAENDER:
        raise ValueError(f"Unbekanntes Bundesland: {land}")
    ostern = ostersonntag(jahr)
    tage = {
        date(jahr, 1, 1): "Neujahr",
        ostern - timedelta(days=2): "Karfreitag",
        ostern + timedelta(days=1): "Ostermontag",
        date(jahr, 5, 1): "Tag der Arbeit",
        ostern + timedelta(days=39): "Christi Himmelfahrt",
        ostern + timedelta(days=50): "Pfingstmontag",
        date(jahr, 10, 3): "Tag der Deutschen Einheit",
        date(jahr, 12, 25): "1. Weihnachtstag",
        date(jahr, 12, 26): "2. Weihnachtstag",
    }
    if land == "HE":
        tage[ostern + timedelta(days=60)] = "Fronleichnam"
    if land == "SN":
        tage[date(jahr, 10, 31)] = "Reformationstag"
        tage[_buss_und_bettag(jahr)] = "Buß- und Bettag"
    return dict(sorted(tage.items()))
