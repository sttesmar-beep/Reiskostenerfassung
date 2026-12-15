"""Hotelrechnung auslesen: Text aus dem PDF holen und daraus einen Vorschlag machen.

Der Vorschlag wird nie ungefragt gespeichert – der Nutzer prüft und bestätigt (Steuerbeträge).
Das Auslesen arbeitet auf reinem Text: aus dem PDF (pypdf) oder, bei Fotos und Scans, aus der
Texterkennung (texterkennung.py).
Einordnung der Positionen nach docs/steuerregeln.md: Frühstück nicht absetzbar (UK-01),
„inkl. Frühstück“ (UK-02), City Tax zur Unterkunft (UK-03), mehrere Personen (UK-04).
Buchungsbestätigungen von Booking.com (Mailtext) haben einen eigenen Aufbau und einen eigenen Leser.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time
from decimal import Decimal

from reisekosten.berechnung import Positionsart

log = logging.getLogger(__name__)

MAX_SEITEN = 30  # Text-PDFs: Auslesen ist billig (keine Texterkennung)
MIN_ZEICHEN = 20  # weniger Text im PDF: wahrscheinlich ein Scan → Texterkennung
MAX_ZEILEN_VORAUS = 3  # Bei manchen Hotels steht der Betrag einige Zeilen unter der Beschreibung
MAX_ZWISCHENZEILEN = 10  # davon unabhängig: Zwischenzeilen nur mit Preis pro Nacht

_BETRAG_MUSTER = r"(?<![\d,.])(-?\d{1,3}(?:\.\d{3})*,\d{2}|-?\d+,\d{2})(?![\d])"
_BETRAG = re.compile(_BETRAG_MUSTER)
_DATUM = r"(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})?"
_DATUM_VOLL = re.compile(r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
_ZEITRAUM = re.compile(rf"(?<!\d){_DATUM}\s*(?:-|–|bis)\s*{_DATUM}")
# Zwei volle Daten nur durch Leerzeichen oder ein Pfeilsymbol getrennt (Spalten „von“ und „bis“);
# Symbolschriften legen Pfeile oft in den Unicode-Privatbereich (U+E000–U+F8FF)
_ZEITRAUM_LEER = re.compile(
    r"(?<!\d)(\d{1,2})\.(\d{1,2})\.(\d{4})[ \t\u2192\u25b6\u25ba\ue000-\uf8ff]+"
    r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)"
)
_NACH_STICHWORT = r"\b\D{0,20}?(\d{1,2}\.\d{1,2}\.\d{2,4})"
_ANREISE = re.compile(r"\b(?:anreise|ankunft|arrival|check-?in)" + _NACH_STICHWORT, re.I)
_ABREISE = re.compile(r"\b(?:abreise|abfahrt|departure|check-?out)" + _NACH_STICHWORT, re.I)
_PERSONEN = re.compile(r"\b(?:personen|pers\.|erwachsene|adults|anzahl gäste)\s*:?\s*(\d{1,2})\b", re.I)
_GESAMT = re.compile(
    r"^\s*(?:gesamt|total)\b|\b(?:gesamtbetrag|gesamtsumme|rechnungsbetrag|summe gesamt|endbetrag|"
    r"saldo leistungen)\b",
    re.I,
)
_PRO_NACHT = re.compile(r"/\s*nacht|pro nacht|per night|/\s*night", re.I)
# „à 60,75 € pro Nacht“: nur dieser Teil zählt nicht, ein Gesamtpreis daneben schon
_PRO_NACHT_BETRAG = re.compile(
    rf"(?:\b(?:à|a|zu)\s*|@\s*)?€?\s*{_BETRAG_MUSTER}\s*(?:€|eur)?\s*"
    r"(?:/\s*nacht|pro nacht|per night|/\s*night)",
    re.I,
)
_SUMME_UEBERNACHTUNG = re.compile(r"\bsumme\s*(?:der\s*)?(?:übernachtung|arrangement|logis)", re.I)

# Summen, Steueraufstellung und Zahlungen: nie eine Kostenposition
_IGNORIEREN = re.compile(
    r"\b(?:zwischen|gesamt)?summe|^\s*gesamt|\bgesamtbetrag|^\s*total\b|^\s*balance|^\s*saldo|netto|brutto|"
    r"^\s*mwst\s*%|^\s*vat\s*\d|vat breakdown|bezahlt|zahlung|payment|anzahlung|"
    r"kreditkarte|mastercard|visa|girocard|ec-karte",
    re.I,
)
# Reihenfolge zählt: spezifische Muster zuerst
_ARTEN: tuple[tuple[re.Pattern[str], Positionsart], ...] = (
    (
        re.compile(
            r"city\s*-?tax|citytax|beherbergungs|übernachtungssteuer|kulturförder|tourismus(?:abgabe|beitrag)|tourism\s*fee|"
            r"kurtaxe|bettensteuer|übernachtungsgebühr|übernachtungsabgabe",
            re.I,
        ),
        Positionsart.CITY_TAX,
    ),
    (
        re.compile(r"(?:ohne|without|exkl\.?|excl\.?)\s*(?:frühstück|breakfast)", re.I),
        Positionsart.UEBERNACHTUNG,
    ),
    (
        re.compile(
            r"(?:inkl\.?|incl\.?|inklusive|including|mit|with)\s*(?:frühstück|breakfast)",
            re.I,
        ),
        Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK,
    ),
    (re.compile(r"frühstück|breakfast", re.I), Positionsart.FRUEHSTUECK),
    (
        re.compile(
            r"übernachtung|logis|zimmer|\broom\b|accommodation|\bnächte\b|\bnights?\b|arrangement|\bstay\b",
            re.I,
        ),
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
_HOTEL_NICHT = re.compile(
    r"thank|danke|choosing|willkommen|welcome|www\.|@|str\.|str,?\s+\d|straße|strasse|iban", re.I
)
# „Im Paketpreis enthaltene Logis …“: Aufschlüsselung eines Betrags, keine eigene Position
_ENTHALTEN = re.compile(r"\benthalten", re.I)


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
    notiz: str = ""  # Vorschlag für die Notiz der Woche (z. B. Buchungsnummer, Stornofrist)
    buchung: bool = False  # Buchungsbestätigung (vorläufig), keine Rechnung
    storno_bis: datetime | None = None  # kostenlos stornierbar bis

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


def _pdf_lesen(inhalt: bytes) -> tuple[str, int]:
    """Text der ersten MAX_SEITEN Seiten und die Seitenzahl; ("", 0), wenn das PDF verschlüsselt oder
    kaputt ist. Der Text ist leer, wenn das PDF keinen Text hat (Scan)."""
    from pypdf import PdfReader  # erst hier laden: nur beim Auslesen gebraucht

    try:
        leser = PdfReader(io.BytesIO(inhalt))
        if leser.is_encrypted:
            return "", 0
        seiten = leser.pages
        return "\n".join(seite.extract_text() or "" for seite in seiten[:MAX_SEITEN]), len(seiten)
    except Exception:  # pypdf wirft je nach Defekt sehr verschiedene Fehler
        log.warning("PDF konnte nicht gelesen werden", exc_info=True)
        return "", 0


def text_aus_pdf(inhalt: bytes) -> str:
    """Text aller Seiten (höchstens MAX_SEITEN); leer, wenn das PDF keinen Text hat oder kaputt ist."""
    return _pdf_lesen(inhalt)[0]


def _seitenhinweis(seiten: int, gelesen: int) -> str | None:
    if seiten <= gelesen:
        return None
    return (
        f"Das PDF hat {seiten} Seiten – ausgelesen wurden nur die ersten {gelesen}. "
        "Beträge und Daten auf den übrigen Seiten bitte selbst prüfen."
    )


def lies_datei(inhalt: bytes, mime: str) -> Vorschlag:
    """Vorschlag aus einer hochgeladenen Rechnung: PDF-Text, sonst Texterkennung (Foto, Scan)."""
    from reisekosten import texterkennung

    seiten = 0
    if mime == "application/pdf":
        text, seiten = _pdf_lesen(inhalt)
        if len("".join(text.split())) >= MIN_ZEICHEN:
            v = lies_rechnung(text)
            if hinweis := _seitenhinweis(seiten, MAX_SEITEN):
                v.hinweise.append(hinweis)
            return v
    elif mime not in texterkennung.BILDENDUNGEN:
        v = Vorschlag()
        v.hinweise.append(
            "Dieses Dateiformat (z. B. HEIC) kann nicht ausgelesen werden – bitte als JPEG "
            "fotografieren oder die Werte von Hand eintragen."
        )
        return v
    if not texterkennung.verfuegbar():
        v = Vorschlag()
        v.hinweise.append(
            "Kein lesbarer Text und keine Texterkennung auf diesem Server – bitte von Hand ausfüllen."
        )
        return v
    v = lies_rechnung(texterkennung.text_erkennen(inhalt, mime), texterkennung=True)
    if not v.leer:
        v.hinweise.insert(0, "Per Texterkennung gelesen – Beträge und Daten besonders sorgfältig prüfen.")
    if hinweis := _seitenhinweis(seiten, texterkennung.MAX_SEITEN):
        v.hinweise.append(hinweis)
    return v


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


def _zeilenbetrag(zeile: str) -> Decimal | None:
    """Betrag einer Positionszeile ohne Preise pro Nacht; None, wenn unklar ist, welcher gemeint ist."""
    rest = _PRO_NACHT_BETRAG.sub(" ", zeile)
    if _PRO_NACHT.search(rest):  # „Preis pro Nacht: 45,06 €“ – Betrag nicht eindeutig
        return None
    return _betrag(rest)


def _nur_preis_pro_nacht(zeile: str) -> bool:
    return bool(_PRO_NACHT.search(zeile)) and _zeilenbetrag(zeile) is None


def _art(zeile: str) -> Positionsart | None:
    for muster, art in _ARTEN:
        if muster.search(zeile):
            return art
    return None


def _hat_stichwort(zeile: str) -> bool:
    return bool(_IGNORIEREN.search(zeile)) or _art(zeile) is not None


def _zeitraeume(text: str) -> list[tuple[date, date]]:
    """Alle plausiblen Zeiträume (höchstens 60 Tage) in der Reihenfolge des Textes."""
    treffer = sorted([*_ZEITRAUM.finditer(text), *_ZEITRAUM_LEER.finditer(text)], key=lambda t: t.start())
    ergebnis = []
    for t in treffer:
        bis = _datum(t.group(4), t.group(5), t.group(6), None)
        if bis is None:
            continue
        von = _datum(t.group(1), t.group(2), t.group(3), bis.year)
        if von is not None and von > bis and not t.group(3):
            von = _datum(t.group(1), t.group(2), None, bis.year - 1)  # 28.12. - 02.01.2027
        if von is not None and von < bis and (bis - von).days <= 60:
            ergebnis.append((von, bis))
    return ergebnis


def _zeitraum(text: str) -> tuple[date, date] | None:
    """Erster Zeitraum, verlängert um anschließende Teilzeiträume (Tarif je Abschnitt)."""
    alle = _zeitraeume(text)
    if not alle:
        return None
    von, bis = alle[0]
    geaendert = True
    while geaendert:
        geaendert = False
        for a, b in alle:
            if a <= bis and b >= von and (a < von or b > bis):
                von, bis, geaendert = min(von, a), max(bis, b), True
    return von, bis


def lies_rechnung(text: str, *, texterkennung: bool = False) -> Vorschlag:
    if _ist_booking(text):
        return _lies_booking(text)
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

    hotelzeilen = (
        z
        for z in zeilen
        if _HOTEL.search(z) and not _HOTEL.fullmatch(z) and not _HOTEL_NICHT.search(z) and len(z) <= 80
    )
    v.hotel = next(hotelzeilen, "")
    if p := _PERSONEN.search(text):
        v.personen = int(p.group(1))
    for z in zeilen:
        if _GESAMT.search(z) and (b := _betrag(z)) is not None:
            v.gesamt = b
            break

    privat: list[str] = []
    paket: list[str] = []
    for i, zeile in enumerate(zeilen):
        if _ENTHALTEN.search(zeile) and _betrag(zeile) is not None:  # nicht „… sind enthalten:“
            for z in zeilen[i : i + 1 + MAX_ZEILEN_VORAUS]:
                if (z is zeile or not _hat_stichwort(z)) and _betrag(z) is not None and z not in paket:
                    paket.append(z)
            continue
        if _IGNORIEREN.search(zeile) or zeile in paket:
            continue
        art = _art(zeile)
        if art is None:
            if _PRIVAT.search(zeile) and _betrag(zeile):
                privat.append(zeile[:60])
            continue
        betrag = _zeilenbetrag(zeile)
        quelle = zeile
        # Betrag steht manchmal in den folgenden Zeilen (ohne eigenes Stichwort)
        gezaehlt = 0
        for folge in zeilen[i + 1 : i + 1 + MAX_ZWISCHENZEILEN]:
            if betrag is not None or gezaehlt >= MAX_ZEILEN_VORAUS:
                break
            if _nur_preis_pro_nacht(folge):
                continue
            if _hat_stichwort(folge):
                break
            gezaehlt += 1
            betrag = _zeilenbetrag(folge)
            quelle = f"{zeile} … {folge}"
        if betrag is None or betrag == 0:
            continue
        naechte = 0
        if art == Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK:
            naechte = v.naechte or 0
        v.positionen.append(Position(art, betrag, naechte, quelle[:120]))

    v.positionen = _zusammenfassen(v.positionen)
    _ersatz_uebernachtung(v, zeilen)
    if texterkennung:
        _ziffer_aus_nachbarspalte(v)
    if not v.positionen:
        v.hinweise.append("Keine Kostenpositionen erkannt – bitte von Hand erfassen.")
    if v.gesamt is not None and v.positionen and v.summe != v.gesamt:
        differenz = v.gesamt - v.summe
        v.hinweise.append(
            f"Erkannte Positionen ergeben {_de(v.summe)} €, Rechnungsbetrag {_de(v.gesamt)} € "
            f"(Differenz {_de(differenz)} €) – bitte prüfen."
        )
    if v.personen and v.personen > 1:
        v.hinweise.append(f"Rechnung für {v.personen} Personen – nur Einzelzimmerkosten ansetzen (UK-04).")
    if paket:
        v.hinweise.append(
            "Paketpreis aufgeschlüsselt: "
            + "; ".join(z[:60] for z in paket[:4])
            + " – nur die Übernachtung zählt "
            "zur Unterkunft, Frühstück und Sonstiges ggf. herausrechnen (UK-02)."
        )
    if privat:
        v.hinweise.append("Nicht übernommen (privat): " + "; ".join(privat[:5]))
    if not (v.anreise and v.abreise):
        v.hinweise.append("An- und Abreisedatum nicht erkannt.")
    return v


def _de(betrag: Decimal) -> str:
    return f"{betrag:.2f}".replace(".", ",")


def _ziffer_aus_nachbarspalte(v: Vorschlag) -> None:
    """Texterkennung: „7 90,12“ (MwSt-Spalte, Betrag) wird oft zu „790,12“ verschmolzen.

    Passen die Positionen nicht zum Rechnungsbetrag und ergibt eine Position ohne ihre führenden Ziffern
    genau den fehlenden Betrag, wird sie verkleinert – nur einmal, nie vergrößert, immer mit Hinweis.
    """
    if v.gesamt is None or v.gesamt <= 0 or v.summe == v.gesamt:
        return
    for i, p in enumerate(v.positionen):
        soll = v.gesamt - (v.summe - p.betrag)
        if 0 < soll < p.betrag and f"{p.betrag:.2f}".endswith(f"{soll:.2f}"):
            v.positionen[i] = replace(p, betrag=soll)
            v.hinweise.append(
                f"{_de(p.betrag)} vermutlich falsch gelesen (Ziffer aus der Nachbarspalte?) – {_de(soll)} "
                "passend zum Rechnungsbetrag übernommen, bitte prüfen."
            )
            return


def _ersatz_uebernachtung(v: Vorschlag, zeilen: list[str]) -> None:
    """Keine Übernachtung erkannt: Zwischensumme der Übernachtungen, sonst der Gesamtbetrag (mit Hinweis)."""
    zimmer = {Positionsart.UEBERNACHTUNG, Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK}
    if any(p.art in zimmer for p in v.positionen):
        return
    for z in zeilen:
        if _SUMME_UEBERNACHTUNG.search(z) and (b := _zeilenbetrag(z)) and b > 0:
            v.positionen.insert(0, Position(Positionsart.UEBERNACHTUNG, b, 0, z[:120]))
            return
    if not v.positionen and v.gesamt is not None and v.gesamt > 0:
        v.positionen.append(Position(Positionsart.UEBERNACHTUNG, v.gesamt, 0, "Gesamtbetrag der Rechnung"))
        v.hinweise.append(
            "Nur der Gesamtbetrag wurde erkannt und als Übernachtung vorgeschlagen – "
            "bitte aufteilen (Frühstück, City Tax)."
        )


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


# --- Buchungsbestätigung von Booking.com ---------------------------------------------------------
_MONATE = {
    name: nr
    for nr, namen in enumerate(
        (
            ("januar", "jan"),
            ("februar", "feb"),
            ("märz", "maerz", "mär", "mrz"),
            ("april", "apr"),
            ("mai",),
            ("juni", "jun"),
            ("juli", "jul"),
            ("august", "aug"),
            ("september", "sep", "sept"),
            ("oktober", "okt"),
            ("november", "nov"),
            ("dezember", "dez"),
        ),
        start=1,
    )
    for name in namen
}
_DATUM_WORT = r"(\d{1,2})\.\s*([A-Za-zäÄ]{3,9})\.?\s+(\d{4})"
_B_ANREISE = re.compile(r"\banreise\s+(?:[A-Za-z]+\.?,\s*)?" + _DATUM_WORT, re.I)
_B_ABREISE = re.compile(r"\babreise\s+(?:[A-Za-z]+\.?,\s*)?" + _DATUM_WORT, re.I)
_B_HOTEL = re.compile(r"die unterkunft\s+(.+?)\s+erwartet sie", re.I | re.S)
_B_NUMMER = re.compile(r"bestätigungsnummer:?\s*(\d[\d.]{5,20}\d)", re.I)
_B_STORNO = re.compile(r"bis um (\d{1,2}:\d{2}) uhr am " + _DATUM_WORT + r".{0,40}?kostenfrei", re.I | re.S)
_B_PERSONEN = re.compile(r"gebucht für\s+(\d{1,2})\s+erwachsene", re.I)
_B_EURO = re.compile(
    r"^(?:€\s*(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)|"
    r"(\d{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:,\d{2})?)\s*€)$"
)
_B_INKL_FRUEHSTUECK = re.compile(
    r"frühstück\s+(?:ist\s+)?(?:im preis\s+)?(?:inbegriffen|inklusive|enthalten)", re.I
)
_B_FRUEHSTUECK_EXTRA = re.compile(r"frühstück kostet", re.I)


def _ist_booking(text: str) -> bool:
    return "booking.com" in text.casefold() and "buchungsinformationen" in text.casefold()


def _datum_wort(tag: str, monat: str, jahr: str) -> date | None:
    nr = _MONATE.get(monat.casefold())
    return _datum(tag, str(nr), jahr, None) if nr else None


def _euro(zeile: str) -> Decimal | None:
    t = _B_EURO.match(zeile.strip())
    if not t:
        return None
    zahl = t.group(1) or t.group(2)
    return Decimal(zahl.replace(".", "").replace(",", ".")).quantize(Decimal("0.01"))


def _preisangaben(zeilen: list[str]) -> list[tuple[str, Decimal]]:
    """Paare (Bezeichnung, Betrag) aus dem Block „Preisangaben“ bis „Gesamtpreis“ (einschließlich)."""
    try:
        start = next(i for i, z in enumerate(zeilen) if z.casefold() == "preisangaben")
    except StopIteration:
        return []
    paare: list[tuple[str, Decimal]] = []
    bezeichnung = ""
    for z in zeilen[start + 1 : start + 40]:
        if set(z) <= {"_", "-", " "}:
            continue
        betrag = _euro(z)
        if betrag is None:
            if z.casefold().startswith("zahlungsinformationen"):
                break
            bezeichnung = z
            continue
        if bezeichnung:
            paare.append((bezeichnung, betrag))
            if bezeichnung.casefold().startswith("gesamtpreis"):
                break
            bezeichnung = ""
    return paare


def _lies_booking(text: str) -> Vorschlag:
    v = Vorschlag(buchung=True)
    zeilen = [z.strip() for z in text.splitlines() if z.strip()]
    if h := _B_HOTEL.search(text):
        v.hotel = " ".join(h.group(1).split())[:100]
    an, ab = _B_ANREISE.search(text), _B_ABREISE.search(text)
    if an and ab:
        v.anreise, v.abreise = _datum_wort(*an.groups()), _datum_wort(*ab.groups())
        if not v.anreise or not v.abreise or v.abreise <= v.anreise:
            v.anreise = v.abreise = None
    if p := _B_PERSONEN.search(text):
        v.personen = int(p.group(1))
    inkl = bool(_B_INKL_FRUEHSTUECK.search(text))

    zimmer: list[tuple[str, Decimal]] = []
    mwst = city = Decimal("0.00")
    for bezeichnung, betrag in _preisangaben(zeilen):
        klein = bezeichnung.casefold()
        if klein.startswith("gesamtpreis"):
            v.gesamt = betrag
        elif "mehrwertsteuer" in klein or klein.startswith("mwst"):
            mwst += betrag
        elif _art(bezeichnung) == Positionsart.CITY_TAX:
            city += betrag
        else:
            zimmer.append((bezeichnung, betrag))
    uebernachtung = sum((b for _, b in zimmer), Decimal("0.00"))
    # Mehrwertsteuer wird mal zusätzlich, mal „inbegriffen“ ausgewiesen: der Gesamtpreis entscheidet
    if mwst and v.gesamt is not None and uebernachtung + mwst + city == v.gesamt:
        uebernachtung += mwst
    if uebernachtung:
        art = Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK if inkl else Positionsart.UEBERNACHTUNG
        naechte = (v.naechte or 0) if inkl else 0
        text_zeile = " + ".join(f"{b} {_de(x)} €" for b, x in zimmer)
        v.positionen.append(Position(art, uebernachtung, naechte, f"Booking.com: {text_zeile}"[:120]))
    if city:
        v.positionen.append(
            Position(Positionsart.CITY_TAX, city, 0, f"Booking.com: Übernachtungssteuer {_de(city)} €")
        )

    teile = ["Booking.com"]
    if n := _B_NUMMER.search(text):
        teile[0] = f"Booking.com {n.group(1)}"
    if s := _B_STORNO.search(text):
        frist = _datum_wort(s.group(2), s.group(3), s.group(4))
        if frist:
            teile.append(f"kostenlos stornierbar bis {frist:%d.%m.%Y} {s.group(1)}")
            stunde, minute = (int(x) for x in s.group(1).split(":"))
            if stunde < 24 and minute < 60:
                v.storno_bis = datetime.combine(frist, time(stunde, minute))
    v.notiz = " – ".join(teile)

    v.hinweise.append(
        "Buchungsbestätigung, keine Rechnung: Beträge sind vorläufig. Kommt die Hotelrechnung, ersetzt sie "
        "die Beträge dieser Buchung."
    )
    if _B_FRUEHSTUECK_EXTRA.search(text) and not inkl:
        v.hinweise.append("Frühstück nicht im Preis enthalten.")
    if city:
        v.hinweise.append(f"Übernachtungssteuer {_de(city)} € wird vor Ort bezahlt – Quittung aufheben.")
    if not v.positionen:
        v.hinweise.append("Keine Kostenpositionen erkannt – bitte von Hand erfassen.")
    elif v.gesamt is not None and v.summe != v.gesamt:
        v.hinweise.append(
            f"Erkannte Positionen ergeben {_de(v.summe)} €, Gesamtpreis {_de(v.gesamt)} € – bitte prüfen."
        )
    if v.personen and v.personen > 1:
        v.hinweise.append(f"Buchung für {v.personen} Personen – nur Einzelzimmerkosten ansetzen (UK-04).")
    if not (v.anreise and v.abreise):
        v.hinweise.append("An- und Abreisedatum nicht erkannt.")
    return v
