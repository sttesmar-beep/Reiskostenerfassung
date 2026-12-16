"""Monatsdiagramm der Übersicht: gestapelte Säulen als Inline-SVG (keine Bibliothek, kein Skript, CSP).

Hier wird nur Geometrie berechnet; die Beträge kommen unverändert aus berechnung.Monatszeile (eine Stelle für
Geschäftsregeln). Farben stehen als Klassen im Stylesheet (hell und dunkel), nicht hier.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from reisekosten.berechnung import Monatszeile

BREITE = 640
HOEHE = 240
_LINKS = 74  # Platz für die Achsenbeschriftung (auf dem Handy größer gesetzt)
_RECHTS = 8
_OBEN = 22  # Platz für die Summe über der Säule
_UNTEN = 26  # Platz für den Monatsnamen
_LUECKE = 2  # Fläche zwischen gestapelten Teilen

# Reihenfolge von unten nach oben = Reihenfolge der Legende
ARTEN: tuple[tuple[str, str], ...] = (
    ("verpflegung", "Verpflegung"),
    ("fahrten", "Fahrten"),
    ("unterkunft", "Unterkunft"),
    ("weitere", "Sonstiges"),
    ("homeoffice", "Homeoffice"),
)


@dataclass(frozen=True)
class Teil:
    art: str
    text: str
    betrag: Decimal
    y: float
    hoehe: float


@dataclass(frozen=True)
class Saeule:
    monat: int
    x: float
    breite: float
    teile: tuple[Teil, ...]
    summe: Decimal
    oben: float  # y-Wert der Säulenoberkante (für die Summe)

    @property
    def mitte(self) -> float:
        return self.x + self.breite / 2


@dataclass(frozen=True)
class Linie:
    y: float
    wert: Decimal


@dataclass(frozen=True)
class Diagramm:
    saeulen: tuple[Saeule, ...]
    linien: tuple[Linie, ...]
    breite: int = BREITE
    hoehe: int = HOEHE
    links: int = _LINKS
    rechts: int = BREITE - _RECHTS
    grundlinie: float = HOEHE - _UNTEN
    mit_erstattung: bool = False


def _schritt(hoechstwert: Decimal) -> Decimal:
    """Runde Teilung für 3–5 Hilfslinien: 1, 2, 2,5 oder 5 mal Zehnerpotenz."""
    roh = hoechstwert / 4
    potenz = Decimal(1)
    while potenz * 10 <= roh:
        potenz *= 10
    for faktor in (Decimal(1), Decimal(2), Decimal("2.5"), Decimal(5), Decimal(10)):
        if potenz * faktor >= roh:
            return potenz * faktor
    return potenz * 10  # pragma: no cover  (Schleife endet spätestens bei 10)


def monatsdiagramm(monate: Sequence[Monatszeile]) -> Diagramm | None:
    """Säulen je Monat mit Daten; None, wenn es nichts darzustellen gibt (keine positiven Beträge)."""
    hoehen = [sum((max(getattr(m, art), Decimal(0)) for art, _ in ARTEN), Decimal(0)) for m in monate]
    if not monate or max(hoehen) <= 0:
        return None
    schritt = _schritt(max(hoehen))
    oberkante = schritt * ((max(hoehen) / schritt).to_integral_value(rounding="ROUND_CEILING"))
    flaeche = HOEHE - _OBEN - _UNTEN
    grund = HOEHE - _UNTEN

    def y_von(wert: Decimal) -> float:
        return grund - float(wert / oberkante) * flaeche

    platz = (BREITE - _RECHTS - _LINKS) / len(monate)
    breite = min(44.0, platz * 0.62)
    saeulen = []
    for i, m in enumerate(monate):
        teile: list[Teil] = []
        stand = Decimal(0)
        for art, text in ARTEN:
            betrag = getattr(m, art)
            if betrag <= 0:
                continue
            unten, oben = y_von(stand), y_von(stand + betrag)
            stand += betrag
            # Lücke nur zwischen Teilen, nicht an der Grundlinie; sehr kleine Teile bleiben sichtbar
            hoehe = max(unten - oben - (_LUECKE if teile else 0), 1.0)
            teile.append(
                Teil(art, text, betrag, round(unten - (_LUECKE if teile else 0) - hoehe, 2), round(hoehe, 2))
            )
        saeulen.append(
            Saeule(
                monat=m.monat,
                x=round(_LINKS + platz * i + (platz - breite) / 2, 2),
                breite=round(breite, 2),
                teile=tuple(teile),
                summe=m.summe,
                oben=round(y_von(stand), 2),
            )
        )
    linien = []
    wert = Decimal(0)
    while wert <= oberkante:
        linien.append(Linie(round(y_von(wert), 2), wert))
        wert += schritt
    return Diagramm(
        saeulen=tuple(saeulen),
        linien=tuple(linien),
        mit_erstattung=any(m.erstattungen > 0 for m in monate),
    )
