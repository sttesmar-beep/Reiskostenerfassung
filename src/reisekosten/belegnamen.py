"""Sprechende Dateinamen für Belege (ZIP und Einzel-Download), geordnet nach den WISO-Abschnitten.

Schema: <Ordner>/<JJJJ>-KW<nn>_<Zeitraum>_<Art>[_<Unterkunft>][_<Betrag>EUR]<.endung>
Die Kalenderwoche ist die ISO-Woche des Anreisetags (bei der BahnCard: des Zahlungstags) samt ISO-Jahr.
Beträge stammen aus den erfassten Positionen des jeweiligen Belegs, hier wird nur summiert und formatiert.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path

from reisekosten.berechnung import Aufenthalt, BahnCard, Positionsart
from reisekosten.eingaben import euro
from reisekosten.speicher import Beleg

ORDNER_UNTERKUNFT = "1_Doppelte-Haushaltsfuehrung/Unterkunft"
ORDNER_SONSTIGES = "1_Doppelte-Haushaltsfuehrung/Sonstige-Kosten"
ORDNER_BAHNCARD = "BahnCard"
ORDNER_BUCHUNG = "Nur-Nachweis_Buchungsbestaetigungen"

_UMLAUTE = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def namensteil(text: str, laenge: int = 30) -> str:
    """Nur ASCII-Buchstaben, Ziffern und Bindestriche; Umlaute umschrieben, höchstens `laenge` Zeichen."""
    ascii_ = unicodedata.normalize("NFKD", text.translate(_UMLAUTE)).encode("ascii", "ignore").decode()
    teil = re.sub(r"[^A-Za-z0-9]+", "-", ascii_).strip("-")
    return teil[:laenge].rstrip("-")


def _kw(tag: date) -> str:
    jahr, woche, _ = tag.isocalendar()
    return f"{jahr}-KW{woche:02d}"


def _betrag(wert: Decimal) -> str:
    return euro(wert).removesuffix(" €") + "EUR"


def _art(b: Beleg, a: Aufenthalt) -> tuple[str, str]:
    """(Ordner, Art) eines Belegs zu einer Woche, aus den Positionen, die aus diesem Beleg stammen."""
    if b.buchung:
        return ORDNER_BUCHUNG, "Buchung"
    arten = {p.art for p in a.positionen if p.beleg_id == b.id}
    if arten & {Positionsart.UEBERNACHTUNG, Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK}:
        return ORDNER_UNTERKUNFT, "Unterkunft"
    if arten == {Positionsart.CITY_TAX}:
        return ORDNER_UNTERKUNFT, "City-Tax"
    if arten == {Positionsart.FRUEHSTUECK}:
        return ORDNER_UNTERKUNFT, "Fruehstueck"
    if arten == {Positionsart.SONSTIGES}:
        return ORDNER_SONSTIGES, "Sonstiges"
    return ORDNER_UNTERKUNFT, "Rechnung"


def _stamm_woche(b: Beleg, a: Aufenthalt) -> tuple[str, str]:
    an, ab = a.anreise.date(), a.abreise.date()
    zeitraum = f"{an:%Y-%m-%d}_bis_{ab:%m-%d}" if an.year == ab.year else f"{an:%Y-%m-%d}_bis_{ab:%Y-%m-%d}"
    ordner, art = _art(b, a)
    teile = [_kw(an), zeitraum, art]
    if hotel := namensteil(a.unterkunft_name):
        teile.append(hotel)
    if not b.buchung:
        positionen = [p.betrag for p in a.positionen if p.beleg_id == b.id]
        if positionen:
            teile.append(_betrag(sum(positionen, Decimal(0))))
    return ordner, "_".join(teile)


def _stamm_karte(k: BahnCard) -> tuple[str, str]:
    art = namensteil(k.bezeichnung) or "BahnCard-100"
    return ORDNER_BAHNCARD, f"{_kw(k.zahlungsdatum)}_{k.zahlungsdatum:%Y-%m-%d}_{art}_{_betrag(k.preis)}"


def belegnamen(
    belege: Iterable[Beleg], aufenthalte: Iterable[Aufenthalt], karten: Iterable[BahnCard]
) -> dict[int, str]:
    """Pfad je Beleg-ID („Ordner/Datei.endung“). Gleiche Namen bekommen „_2“, „_3“ (Reihenfolge: Beleg-ID).

    Gleiche Namen kommen nur innerhalb derselben Woche bzw. Karte vor; der Zusatz hängt deshalb nur von den
    Belegen dieser Woche ab – der Einzel-Download braucht nur sie, um denselben Namen zu bilden.
    """
    nach_woche = {a.id: a for a in aufenthalte}
    nach_karte = {k.id: k for k in karten}
    namen: dict[int, str] = {}
    vergeben: dict[str, int] = {}
    for b in sorted(belege, key=lambda b: b.id):
        if b.aufenthalt_id in nach_woche:
            ordner, stamm = _stamm_woche(b, nach_woche[b.aufenthalt_id])
        elif b.bahncard_id in nach_karte:
            ordner, stamm = _stamm_karte(nach_karte[b.bahncard_id])
        else:
            continue
        schluessel = f"{ordner}/{stamm}".lower()
        vergeben[schluessel] = vergeben.get(schluessel, 0) + 1
        if vergeben[schluessel] > 1:
            stamm += f"_{vergeben[schluessel]}"
        namen[b.id] = f"{ordner}/{stamm}{Path(b.datei).suffix.lower()}"
    return namen


def dateiname(pfad: str) -> str:
    """Nur der Dateiname ohne Ordner (für den Einzel-Download)."""
    return pfad.rsplit("/", 1)[-1]
