"""Hotelrechnung auslesen: Text aus dem PDF holen und daraus einen Vorschlag machen.

Der Vorschlag wird nie ungefragt gespeichert – der Nutzer prüft und bestätigt (Steuerbeträge).
Das Auslesen arbeitet auf reinem Text; eine spätere Texterkennung für Fotos kann denselben Leser nutzen.
Einordnung der Positionen nach docs/steuerregeln.md: Frühstück nicht absetzbar (UK-01),
„inkl. Frühstück“ (UK-02), City Tax zur Unterkunft (UK-03), mehrere Personen (UK-04).
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from reisekosten.berechnung import Positionsart

log = logging.getLogger(__name__)

MAX_SEITEN = 10
MAX_ZEILEN_VORAUS = 3  # Bei manchen Hotels steht der Betrag einige Zeilen unter der Beschreibung

_BETRAG = re.compile(r"(?<![\d,.])(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2})(?![\d])")
_DATUM = r"(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})?"
_DATUM_VOLL = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
_ZEITRAUM = re.compile(rf"(?<!\d){_DATUM}\s*(?:-|–|bis)\s*{_DATUM}")
_NACH_STICHWORT = r"\b\D{0,20}?(\d{1,2}\.\d{1,2}\.\d{2,4})"
_ANREISE = re.compile(r"\b(?:anreise|ankunft|arrival|check-?in)" + _NACH_STICHWORT, re.I)
_ABREISE = re.compile(r"\b(?:abreise|abfahrt|departure|check-?out)" + _NACH_STICHWORT, re.I)
_PERSONEN = re.compile(r"\b(?:personen|pers\.|erwachsene|adults|anzahl gäste)\s*:?\s*(\d{1,2})\b", re.I)
_GESAMT = re.compile(r"^\s*(?:gesamt|gesamtbetrag|rechnungsbetrag|total|summe gesamt|endbetrag)\b", re.I)
_PRO_NACHT = re.compile(r"/\s*nacht|pro nacht|per night|/\s*night", re.I)

# Summen, Steueraufstellung und Zahlungen: nie eine Kostenposition
_IGNORIEREN = re.compile(
    r"^\s*(?:zwischen)?summe|^\s*gesamt|^\s*total\b|^\s*balance|^\s*saldo|netto|brutto|"
    r"^\s*mwst\s*%|^\s*vat\s*\d|vat breakdown|bezahlt|zahlung|payment|anzahlung|"
    r"kreditkarte|mastercard|visa|girocard|ec-karte",
    re.I,
)
# Reihenfolge zählt: spezifische Muster zuerst
_ARTEN: tuple[tuple[re.Pattern[str], Positionsart], ...] = (
    (
        re.compile(
            r"city\s*-?tax|citytax|beherbergungs|übernachtungssteuer|kulturförder|tourismusabgabe|"
            r"kurtaxe|bettensteuer",
            re.I,
        ),
        Positionsart.CITY_TAX,
    ),
    (
        re.compile(
            r"(?:übernachtung|zimmer|logis|room|nächte|nacht).*(?:inkl\.?|incl\.?|inklusive|mit)\s*"
            r"(?:frühstück|breakfast)",
            re.I,
        ),
        Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK,
    ),
    (re.compile(r"frühstück|breakfast", re.I), Positionsart.FRUEHSTUECK),
    (
        re.compile(r"übernachtung|logis|zimmer|\broom\b|accommodation|\bnächte\b|\bnights?\b", re.I),
        Positionsart.UEBERNACHTUNG,
    ),
    (re.compile(r"parken|parkplatz|parkhaus|garage|parking", re.I), Positionsart.SONSTIGES),
)
# Privat, nicht absetzbar – nur als Hinweis gezeigt
_PRIVAT = re.compile(r"minibar|\bbar\b|restaurant|getränk|telefon|pay-?tv|wellness|spa\b|wäsche", re.I)
_HOTEL = re.compile(
    r"\b(hotel|ibis|bliss|motel|hostel|pension|gasthof|apart|novotel|mercure|premier inn|b&b|nh |"
    r"holiday inn|leonardo|adina|moxy|hampton|hilton|marriott|meininger|a&o|intercity|steigenberger|"
    r"maritim|radisson|best western|achat|h\+|prizeotel|super 8)",
    re.I,
)
_HOTEL_NICHT = re.compile(r"thank|danke|choosing|willkommen|welcome|www\.|@|str\.|straße|strasse|iban", re.I)


@dataclass(frozen=True)
class Position:
    art: Positionsart
    betrag: Decimal
    naechte: int = 0
    text: str = ""  # Zeile der Rechnung zur Kontrolle


@dataclass
class Vorschlag:
    hotel: str = ""
    anreise: date | None = None
    abreise: date | None = None
    personen: int | None = None
    gesamt: Decimal | None = None
    positionen: list[Position] = field(default_factory=list)
    hinweise: list[str] = field(default_factory=list)

    @property
    def naechte(self) -> int | None:
        if self.anreise and self.abreise and self.abreise > self.anreise:
            return (self.abreise - self.anreise).days
        return None

    @property
    def summe(self) -> Decimal:
        return sum((p.betrag for p in self.positionen), Decimal("0.00"))

    @property
    def leer(self) -> bool:
        return not (self.positionen or self.anreise or self.abreise or self.hotel)


def text_aus_pdf(inhalt: bytes) -> str:
    """Text aller Seiten (höchstens MAX_SEITEN); leer, wenn das PDF keinen Text hat oder kaputt ist."""
    from pypdf import PdfReader  # erst hier laden: nur beim Auslesen gebraucht

    try:
        leser = PdfReader(io.BytesIO(inhalt))
        if leser.is_encrypted:
            return ""
        seiten = leser.pages[:MAX_SEITEN]
        return "\n".join(seite.extract_text() or "" for seite in seiten)
    except Exception:  # pypdf wirft je nach Defekt sehr verschiedene Fehler
        log.warning("PDF konnte nicht gelesen werden", exc_info=True)
        return ""


def _betrag(text: str) -> Decimal | None:
    """Letzter Betrag einer Zeile im deutschen Format (1.234,56); Datumsangaben zählen nicht."""
    ohne_datum = _ZEITRAUM.sub(" ", _DATUM_VOLL.sub(" ", text))
    treffer = _BETRAG.findall(ohne_datum)
    if not treffer:
        return None
    return Decimal(treffer[-1].replace(".", "").replace(",", "."))


def _datum(tag: str, monat: str, jahr: str | None, ersatzjahr: int | None) -> date | None:
    try:
        j = int(jahr) if jahr else ersatzjahr
        if j is None:
            return None
        return date(j + 2000 if j < 100 else j, int(monat), int(tag))
    except ValueError:
        return None


def _datum_text(text: str) -> date | None:
    t = _DATUM_VOLL.search(text)
    return _datum(t.group(1), t.group(2), t.group(3), None) if t else None


def _art(zeile: str) -> Positionsart | None:
    for muster, art in _ARTEN:
        if muster.search(zeile):
            return art
    return None


def _hat_stichwort(zeile: str) -> bool:
    return bool(_IGNORIEREN.search(zeile)) or _art(zeile) is not None


def _zeitraum(text: str) -> tuple[date, date] | None:
    for t in _ZEITRAUM.finditer(text):
        bis = _datum(t.group(4), t.group(5), t.group(6), None)
        if bis is None:
            continue
        von = _datum(t.group(1), t.group(2), t.group(3), bis.year)
        if von is not None and von > bis and not t.group(3):
            von = _datum(t.group(1), t.group(2), None, bis.year - 1)  # 28.12. - 02.01.2027
        if von is not None and von < bis and (bis - von).days <= 60:
            return von, bis
    return None


def lies_rechnung(text: str) -> Vorschlag:
    v = Vorschlag()
    zeilen = [z.strip() for z in text.splitlines() if z.strip()]
    if not zeilen:
        v.hinweise.append("Kein Text in der Rechnung gefunden (gescanntes Bild?) – bitte von Hand ausfüllen.")
        return v

    if (an := _ANREISE.search(text)) and (ab := _ABREISE.search(text)):
        v.anreise, v.abreise = _datum_text(an.group(1)), _datum_text(ab.group(1))
    if not v.anreise or not v.abreise or v.abreise <= v.anreise:
        v.anreise = v.abreise = None
        if zeitraum := _zeitraum(text):
            v.anreise, v.abreise = zeitraum

    hotelzeilen = (z for z in zeilen if _HOTEL.search(z) and not _HOTEL_NICHT.search(z) and len(z) <= 80)
    v.hotel = next(hotelzeilen, "")
    if p := _PERSONEN.search(text):
        v.personen = int(p.group(1))
    for z in zeilen:
        if _GESAMT.search(z) and (b := _betrag(z)) is not None:
            v.gesamt = b
            break

    privat: list[str] = []
    for i, zeile in enumerate(zeilen):
        if _IGNORIEREN.search(zeile):
            continue
        art = _art(zeile)
        if art is None:
            if _PRIVAT.search(zeile) and _betrag(zeile):
                privat.append(zeile[:60])
            continue
        betrag = None if _PRO_NACHT.search(zeile) else _betrag(zeile)
        quelle = zeile
        # Betrag steht manchmal in den folgenden Zeilen (ohne eigenes Stichwort)
        for folge in zeilen[i + 1 : i + 1 + MAX_ZEILEN_VORAUS]:
            if betrag is not None or _hat_stichwort(folge):
                break
            if not _PRO_NACHT.search(folge):
                betrag = _betrag(folge)
                quelle = f"{zeile} … {folge}"
        if betrag is None or betrag == 0:
            continue
        naechte = 0
        if art == Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK:
            naechte = v.naechte or 0
        v.positionen.append(Position(art, betrag, naechte, quelle[:120]))

    v.positionen = _zusammenfassen(v.positionen)
    if not v.positionen:
        v.hinweise.append("Keine Kostenpositionen erkannt – bitte von Hand erfassen.")
    if v.gesamt is not None and v.positionen and v.summe != v.gesamt:
        differenz = v.gesamt - v.summe
        v.hinweise.append(
            f"Erkannte Positionen ergeben {v.summe:.2f} €, Rechnungsbetrag {v.gesamt:.2f} € "
            f"(Differenz {differenz:.2f} €) – bitte prüfen.".replace(".", ",")
        )
    if v.personen and v.personen > 1:
        v.hinweise.append(f"Rechnung für {v.personen} Personen – nur Einzelzimmerkosten ansetzen (UK-04).")
    if privat:
        v.hinweise.append("Nicht übernommen (privat): " + "; ".join(privat[:5]))
    if not (v.anreise and v.abreise):
        v.hinweise.append("An- und Abreisedatum nicht erkannt.")
    return v


def _zusammenfassen(positionen: list[Position]) -> list[Position]:
    """Je Art eine Position (Summe der Nächte/Tage), Reihenfolge wie in POSITIONSART_TEXT."""
    summen: dict[Positionsart, Position] = {}
    anzahl: dict[Positionsart, int] = {}
    for p in positionen:
        alt = summen.get(p.art)
        anzahl[p.art] = anzahl.get(p.art, 0) + 1
        if alt is None:
            summen[p.art] = p
        else:
            summen[p.art] = Position(p.art, alt.betrag + p.betrag, max(alt.naechte, p.naechte), alt.text)
    return [
        replace(summen[a], text=f"{anzahl[a]} Zeilen zusammengezählt, z. B.: {summen[a].text}")
        if anzahl[a] > 1
        else summen[a]
        for a in Positionsart
        if a in summen
    ]
