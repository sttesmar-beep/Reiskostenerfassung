"""Formulareingaben prüfen und Werte deutsch anzeigen."""

from __future__ import annotations

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

MAX_BETRAG = Decimal("100000.00")
MAX_TEXT = 500


class Ungueltig(ValueError):
    """Eingabe abgelehnt; die Meldung wird dem Nutzer gezeigt."""


def text(wert: str, feld: str, max_laenge: int = MAX_TEXT) -> str:
    wert = wert.strip()
    if len(wert) > max_laenge:
        raise Ungueltig(f"{feld}: höchstens {max_laenge} Zeichen.")
    if any(ord(z) < 32 and z not in "\t\n\r" for z in wert):
        raise Ungueltig(f"{feld}: enthält Steuerzeichen.")
    return wert


def betrag(wert: str, feld: str, leer_erlaubt: bool = False) -> Decimal | None:
    """Akzeptiert 1234,56 · 1.234,56 · 1234.56 · „12 €“; nie negativ, höchstens 100.000 €."""
    roh = wert.replace("€", "").replace(" ", "").replace(" ", "").strip()
    if not roh:
        if leer_erlaubt:
            return None
        raise Ungueltig(f"{feld}: bitte einen Betrag eingeben.")
    if "," in roh:
        roh = roh.replace(".", "").replace(",", ".")
    try:
        zahl = Decimal(roh)
    except InvalidOperation:
        raise Ungueltig(f"{feld}: „{wert}“ ist kein Betrag.") from None
    if not zahl.is_finite() or zahl < 0 or zahl > MAX_BETRAG:
        raise Ungueltig(f"{feld}: Betrag zwischen 0 und {MAX_BETRAG} € angeben.")
    if zahl != zahl.quantize(Decimal("0.01")):
        raise Ungueltig(f"{feld}: höchstens zwei Nachkommastellen.")
    return zahl.quantize(Decimal("0.01"))


def pflichtbetrag(wert: str, feld: str) -> Decimal:
    zahl = betrag(wert, feld)
    if zahl is None:  # betrag() wirft bei leerer Pflichteingabe schon selbst
        raise Ungueltig(f"{feld}: bitte einen Betrag eingeben.")
    return zahl


def ganzzahl(wert: str, feld: str, minimum: int = 0, maximum: int = 10000) -> int | None:
    wert = wert.strip()
    if not wert:
        return None
    try:
        zahl = int(wert)
    except ValueError:
        raise Ungueltig(f"{feld}: „{wert}“ ist keine ganze Zahl.") from None
    if not minimum <= zahl <= maximum:
        raise Ungueltig(f"{feld}: Wert zwischen {minimum} und {maximum} angeben.")
    return zahl


def datum(wert: str, feld: str) -> date | None:
    wert = wert.strip()
    if not wert:
        return None
    try:
        tag = date.fromisoformat(wert)
    except ValueError:
        raise Ungueltig(f"{feld}: ungültiges Datum.") from None
    if not 2000 <= tag.year <= 2100:
        raise Ungueltig(f"{feld}: Jahr zwischen 2000 und 2100.")
    return tag


def zeitpunkt(wert: str, feld: str) -> datetime:
    """Datum und Uhrzeit aus <input type="datetime-local"> (Ortszeit, ohne Zeitzone)."""
    try:
        if "T" not in wert:
            raise ValueError("Uhrzeit fehlt")
        zeit = datetime.fromisoformat(wert.strip())
    except ValueError:
        raise Ungueltig(f"{feld}: bitte Datum und Uhrzeit angeben.") from None
    if zeit.tzinfo is not None or not 2000 <= zeit.year <= 2100:
        raise Ungueltig(f"{feld}: ungültiger Zeitpunkt.")
    return zeit.replace(second=0, microsecond=0)


# --- Anzeige ----------------------------------------------------------------------------------------


def euro(wert: Decimal | None) -> str:
    if wert is None:
        return ""
    text_ = f"{wert:,.2f}"  # 1,234.56
    return text_.replace(",", " ").replace(".", ",").replace(" ", ".") + " €"


def euro_ganz(wert: Decimal) -> str:
    """Kurzform für Beschriftungen (Diagramm): ganze Euro mit Tausenderpunkt, ohne Zeichen (1.488)."""
    return f"{wert.quantize(Decimal(1), rounding=ROUND_HALF_UP):,.0f}".replace(",", ".")  # kaufmännisch


def prozent_de(wert: Decimal) -> str:
    """Prozentwert mit einer Nachkommastelle und deutschem Komma (5,1 %)."""
    return f"{wert:.1f}".replace(".", ",") + " %"


def zahl_de(wert: Decimal | None) -> str:
    """Betrag ohne Einheit fürs Formular (1234,56)."""
    return "" if wert is None else f"{wert:.2f}".replace(".", ",")


def datum_de(wert: date | datetime | None) -> str:
    return "" if wert is None else f"{wert:%d.%m.%Y}"


def datum_kurz(wert: date | datetime) -> str:
    """Tag und Monat ohne Jahr (15.09.) – für Listen, deren Überschrift das Jahr schon nennt."""
    return f"{wert:%d.%m.}"


def zeit_de(wert: datetime) -> str:
    return f"{wert:%d.%m.%Y %H:%M}"


WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def wochentag(wert: date | datetime) -> str:
    return WOCHENTAGE[wert.weekday()]
