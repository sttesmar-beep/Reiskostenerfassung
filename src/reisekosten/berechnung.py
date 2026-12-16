"""Berechnung der Werbungskosten – die einzige Stelle für alle Beträge.

Jede Regel trägt die ID aus docs/steuerregeln.md. Ergebnisse entstehen als einzelne, datierte Posten;
Übersichten, WISO-Eingabehilfe und Export summieren nur diese Posten (eine Quelle für alle Zahlen).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from reisekosten.steuersaetze import UnbekanntesSteuerjahr, saetze

NULL = Decimal("0.00")


class Postenart(StrEnum):
    VERPFLEGUNG_8H = "verpflegung_8h"
    VERPFLEGUNG_24H = "verpflegung_24h"
    KUERZUNG = "kuerzung"
    FAMILIENHEIMFAHRT = "familienheimfahrt"
    ARBEITSWEG = "arbeitsweg"
    UNTERKUNFT = "unterkunft"
    WEITERE = "weitere"
    ERSTATTUNG = "erstattung"
    HOMEOFFICE = "homeoffice"


class Positionsart(StrEnum):
    UEBERNACHTUNG = "uebernachtung"
    UEBERNACHTUNG_INKL_FRUEHSTUECK = "uebernachtung_inkl_fruehstueck"
    FRUEHSTUECK = "fruehstueck"
    CITY_TAX = "city_tax"
    SONSTIGES = "sonstiges"


POSITIONSART_TEXT = {
    Positionsart.UEBERNACHTUNG: "Übernachtung (ohne Frühstück)",
    Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK: "Übernachtung inkl. Frühstück (ohne Einzelbetrag)",
    Positionsart.FRUEHSTUECK: "Frühstück (nicht absetzbar)",
    Positionsart.CITY_TAX: "City Tax / Beherbergungsabgabe",
    Positionsart.SONSTIGES: "Sonstige Kosten (z. B. Parken)",
}


class Stand(StrEnum):
    """Gebucht = vorläufig (Buchungsbestätigung, Rechnung kommt noch): erscheint in Planung und Kosten, zählt
    aber nicht zur Steuer. Abgerechnet = Rechnung liegt vor oder ist bezahlt (docs/entscheidungen.md)."""

    GEBUCHT = "gebucht"
    ABGERECHNET = "abgerechnet"


class Fahrtkostenvariante(StrEnum):
    PAUSCHALEN = "pauschalen"
    BAHNCARD = "bahncard"


@dataclass(frozen=True)
class Grunddaten:
    dhf_beginn: date | None = None
    wohnort: str = ""
    arbeitsort: str = ""
    km_familienheimfahrt: int | None = None
    km_arbeitsweg: int | None = None
    fahrtkostenvariante: Fahrtkostenvariante = Fahrtkostenvariante.PAUSCHALEN
    bundesland: str = "HE"  # nur für Feiertage im Homeoffice-Vorschlag (HO-04)


@dataclass(frozen=True)
class Belegposition:
    art: Positionsart
    betrag: Decimal
    naechte: int = 0  # nur für "inkl. Frühstück"
    id: int = 0
    beleg_id: int | None = None  # aus welchem Beleg (Buchung oder Rechnung); None = von Hand


@dataclass(frozen=True)
class Aufenthalt:
    id: int
    anreise: datetime
    abreise: datetime
    familienheimfahrt: bool = True
    buerotage: int | None = None  # None = automatisch (alle Tage außer dem Anreisetag)
    km_arbeitsweg: int | None = None  # None = aus den Grunddaten
    gestellt_fruehstueck: int = 0
    gestellt_mittag_abend: int = 0
    erstattung_arbeitgeber: Decimal = NULL
    positionen: tuple[Belegposition, ...] = ()
    personen_hinweis: bool = False
    # Nur zur Anzeige/Prüfung, ohne Einfluss auf die Beträge:
    unterkunft_name: str = ""
    notiz: str = ""
    vergleichspreis: Decimal | None = None  # Flexpreis Hin- und Rückfahrt (BC-03)
    stand: Stand = Stand.ABGERECHNET
    storno_bis: datetime | None = None  # kostenlos stornierbar bis (nur Erinnerung)


@dataclass(frozen=True)
class BahnCard:
    zahlungsdatum: date
    preis: Decimal
    versteuert: bool
    id: int = 0
    bezeichnung: str = ""
    gueltig_ab: date | None = None
    gueltig_bis: date | None = None  # leer = ein Jahr ab gueltig_ab

    @property
    def gueltigkeit(self) -> tuple[date, date] | None:
        """Erster und letzter Gültigkeitstag; None, wenn „gültig ab“ nicht erfasst ist."""
        if self.gueltig_ab is None:
            return None
        bis = self.gueltig_bis or plus_monate(self.gueltig_ab, 12) - timedelta(days=1)
        return self.gueltig_ab, bis


@dataclass(frozen=True)
class Posten:
    aufenthalt_id: int
    datum: date
    art: Postenart
    betrag: Decimal
    menge: int = 1  # Tage, Fahrten oder Kilometer-Tage
    km: int = 0


@dataclass
class Ergebnis:
    posten: list[Posten] = field(default_factory=list)
    hinweise: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))


class EingabeFehler(ValueError):
    pass


def abgerechnet(aufenthalte: Iterable[Aufenthalt]) -> list[Aufenthalt]:
    """Die Wochen, die zur Steuer zählen – einzige Stelle, die das entscheidet (gebuchte sind vorläufig)."""
    return [a for a in aufenthalte if a.stand == Stand.ABGERECHNET]


def pruefe_aufenthalt(a: Aufenthalt) -> None:
    if a.abreise.date() <= a.anreise.date():
        raise EingabeFehler("Die Abreise muss nach dem Anreisetag liegen (mindestens eine Übernachtung).")
    if a.buerotage is not None and not 0 <= a.buerotage <= _tage(a):
        raise EingabeFehler(f"Bürotage müssen zwischen 0 und {_tage(a)} liegen.")
    for wert, name in (
        (a.gestellt_fruehstueck, "Frühstücke"),
        (a.gestellt_mittag_abend, "Mittag-/Abendessen"),
    ):
        if wert < 0:
            raise EingabeFehler(f"Gestellte {name} dürfen nicht negativ sein.")
    if a.erstattung_arbeitgeber < 0:
        raise EingabeFehler("Erstattung darf nicht negativ sein.")
    for p in a.positionen:
        if p.betrag < 0 or p.naechte < 0:
            raise EingabeFehler("Beträge und Nächte dürfen nicht negativ sein.")


def _tage(a: Aufenthalt) -> int:
    """Kalendertage des Aufenthalts inkl. An- und Abreisetag."""
    return (a.abreise.date() - a.anreise.date()).days + 1


def plus_monate(tag: date, monate: int) -> date:
    monat = tag.month - 1 + monate
    jahr = tag.year + monat // 12
    monat = monat % 12 + 1
    for t in range(tag.day, 0, -1):
        try:
            return date(jahr, monat, t)
        except ValueError:
            continue
    raise AssertionError("unerreichbar")


def dhf_verpflegungsende(beginn: date) -> date:
    """DHF-03: letzter Tag der Dreimonatsfrist (15.09. → 14.12.)."""
    return plus_monate(beginn, 3) - timedelta(days=1)


def _verpflegung(a: Aufenthalt, g: Grunddaten, ergebnis: Ergebnis) -> None:
    hinweise = ergebnis.hinweise[a.id]
    if g.dhf_beginn is None:
        hinweise.append(
            "Beginn der doppelten Haushaltsführung fehlt (Grunddaten) – keine Verpflegung berechnet."
        )
        return
    ende = dhf_verpflegungsende(g.dhf_beginn)
    brutto = NULL
    erster_tag: date | None = None
    tag = a.anreise.date()
    while tag <= a.abreise.date():
        if g.dhf_beginn <= tag <= ende:
            s = saetze(tag.year)
            if tag in (a.anreise.date(), a.abreise.date()):  # VP-01: An- und Abreisetag
                art, betrag = Postenart.VERPFLEGUNG_8H, s.verpflegung_8h
            else:  # VP-02: voller Kalendertag
                art, betrag = Postenart.VERPFLEGUNG_24H, s.verpflegung_24h
            ergebnis.posten.append(Posten(a.id, tag, art, betrag))
            brutto += betrag
            erster_tag = erster_tag or tag
        tag += timedelta(days=1)
    if erster_tag is None:
        hinweise.append(f"Keine Verpflegungspauschale: Dreimonatsfrist endete am {ende:%d.%m.%Y} (DHF-03).")
        return
    if a.abreise.date() > ende >= a.anreise.date():
        hinweise.append(f"Verpflegung nur bis {ende:%d.%m.%Y} (Ende der Dreimonatsfrist, DHF-03).")
    # VP-03/VP-04: Kürzung nur für vom Arbeitgeber gestellte Mahlzeiten; nie mehr als die Pauschalen
    s = saetze(erster_tag.year)
    kuerzung = (
        a.gestellt_fruehstueck * s.kuerzung_fruehstueck + a.gestellt_mittag_abend * s.kuerzung_mittag_abend
    )
    if kuerzung:
        ergebnis.posten.append(Posten(a.id, erster_tag, Postenart.KUERZUNG, -min(kuerzung, brutto)))


def _arbeitswege(a: Aufenthalt, g: Grunddaten, ergebnis: Ergebnis) -> None:
    km = a.km_arbeitsweg if a.km_arbeitsweg is not None else g.km_arbeitsweg
    if km is None:
        ergebnis.hinweise[a.id].append(
            "Entfernung Unterkunft–Büro fehlt (Grunddaten) – Arbeitswege nicht berechnet."
        )
        return
    # AW-01/AW-02: Bürotage ab dem Tag nach der Anreise (Anreisetag gehört zur Familienheimfahrt)
    tage = [a.anreise.date() + timedelta(days=i) for i in range(1, _tage(a))]
    anzahl = len(tage) if a.buerotage is None else a.buerotage
    if anzahl > len(tage):  # ausdrücklich auch der Anreisetag (z. B. erst ins Hotel, dann ins Büro)
        tage = [a.anreise.date(), *tage]
    for tag in tage[:anzahl]:
        ergebnis.posten.append(
            Posten(a.id, tag, Postenart.ARBEITSWEG, km * saetze(tag.year).entfernungspauschale_km, km=km)
        )


def _unterkunft(a: Aufenthalt, ergebnis: Ergebnis) -> None:
    s = saetze(a.anreise.year)
    unterkunft = NULL
    weitere = NULL
    for p in a.positionen:
        if p.art in (Positionsart.UEBERNACHTUNG, Positionsart.CITY_TAX):  # DHF-02, UK-03
            unterkunft += p.betrag
        elif p.art == Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK:  # UK-02
            unterkunft += max(NULL, p.betrag - p.naechte * s.kuerzung_fruehstueck)
        elif p.art == Positionsart.SONSTIGES:
            weitere += p.betrag
        # UK-01: Frühstück ist nicht absetzbar
    if unterkunft:
        ergebnis.posten.append(Posten(a.id, a.anreise.date(), Postenart.UNTERKUNFT, unterkunft))
    if weitere:
        ergebnis.posten.append(Posten(a.id, a.anreise.date(), Postenart.WEITERE, weitere))
    if a.personen_hinweis:
        ergebnis.hinweise[a.id].append(
            "Mehrere Personen auf der Rechnung: nur Kosten eines Einzelzimmers (UK-04)."
        )
    if not a.positionen:
        ergebnis.hinweise[a.id].append("Noch kein Hotelbeleg erfasst.")


def berechne(aufenthalte: list[Aufenthalt], g: Grunddaten) -> Ergebnis:
    ergebnis = Ergebnis()
    wochen: dict[tuple[int, int], int] = {}
    for a in sorted(aufenthalte, key=lambda x: (x.abreise, x.id)):
        pruefe_aufenthalt(a)
        try:
            _verpflegung(a, g, ergebnis)
            _arbeitswege(a, g, ergebnis)
            _unterkunft(a, ergebnis)
            if a.familienheimfahrt:  # DHF-04: eine Familienheimfahrt je Kalenderwoche der Rückfahrt
                woche = a.abreise.date().isocalendar()[:2]
                if woche in wochen:
                    ergebnis.hinweise[a.id].append(
                        "Familienheimfahrt nicht angesetzt: in dieser Woche schon eine gezählt (DHF-04)."
                    )
                elif g.km_familienheimfahrt is None:
                    ergebnis.hinweise[a.id].append("Entfernung Wohnung–Arbeitsort fehlt (Grunddaten).")
                else:
                    wochen[woche] = a.id
                    km = g.km_familienheimfahrt
                    tag = a.abreise.date()
                    ergebnis.posten.append(
                        Posten(
                            a.id,
                            tag,
                            Postenart.FAMILIENHEIMFAHRT,
                            km * saetze(tag.year).entfernungspauschale_km,
                            km=km,
                        )
                    )
            if a.erstattung_arbeitgeber:  # VP-05
                ergebnis.posten.append(
                    Posten(a.id, a.abreise.date(), Postenart.ERSTATTUNG, -a.erstattung_arbeitgeber)
                )
        except UnbekanntesSteuerjahr as fehler:
            ergebnis.posten = [p for p in ergebnis.posten if p.aufenthalt_id != a.id]
            ergebnis.hinweise[a.id].append(str(fehler))
    ergebnis.posten.sort(key=lambda p: (p.datum, p.aufenthalt_id, p.art.value))
    return ergebnis


@dataclass(frozen=True)
class Monatszeile:
    monat: int
    verpflegung: Decimal  # nach Kürzung
    fahrten: Decimal  # Familienheimfahrten + Arbeitswege (Pauschalen)
    unterkunft: Decimal  # nach Monatsgrenze DHF-02
    weitere: Decimal
    erstattungen: Decimal  # positiv, wird abgezogen
    homeoffice: Decimal = NULL  # HO-01, vor der Jahresgrenze HO-03

    @property
    def summe(self) -> Decimal:
        return (
            self.verpflegung
            + self.fahrten
            + self.unterkunft
            + self.weitere
            + self.homeoffice
            - self.erstattungen
        )


@dataclass(frozen=True)
class Jahresauswertung:
    jahr: int
    verpflegung_tage_8h: int
    verpflegung_tage_24h: int
    verpflegung_brutto: Decimal
    kuerzungen: Decimal
    verpflegung: Decimal
    familienheimfahrten: int
    familienheimfahrt_km: int
    familienheimfahrten_betrag: Decimal
    arbeitstage: int
    arbeitswege_betrag: Decimal
    unterkunft_je_monat: dict[int, Decimal]
    unterkunft_gekappt: dict[int, Decimal]
    unterkunft: Decimal
    weitere: Decimal
    erstattungen: Decimal
    bahncard_kosten: Decimal
    fahrtkosten_pauschal: Decimal
    fahrtkosten_angesetzt: Decimal
    gesamt: Decimal
    hinweise: tuple[str, ...]
    monate: tuple[Monatszeile, ...] = ()
    homeoffice_daten: tuple[date, ...] = ()  # gezählte Tage (HO-01, HO-02)
    homeoffice_betrag: Decimal = NULL  # nach Jahresgrenze (HO-03)

    @property
    def homeoffice_tage(self) -> int:
        return len(self.homeoffice_daten)


def _summe(posten: list[Posten], *arten: Postenart) -> Decimal:
    return sum((p.betrag for p in posten if p.art in arten), NULL)


def tage_in_wochen(aufenthalte: Iterable[Aufenthalt]) -> set[date]:
    """HO-02: An-, Abreise- und Bürotage aller erfassten Wochen (auch gebuchte) – dort kein Homeoffice."""
    tage: set[date] = set()
    for a in aufenthalte:
        tag = a.anreise.date()
        while tag <= a.abreise.date():
            tage.add(tag)
            tag += timedelta(days=1)
    return tage


def _homeoffice_posten(
    jahr: int, tage: Iterable[date], aufenthalte: Iterable[Aufenthalt]
) -> tuple[list[Posten], list[str]]:
    """HO-01/HO-02: je bestätigtem Homeoffice-Tag die Tagespauschale, außer an Tagen in einer Woche."""
    s = saetze(jahr)
    belegt = tage_in_wochen(aufenthalte)
    posten, hinweise = [], []
    for tag in sorted({t for t in tage if t.year == jahr}):
        if tag in belegt:
            hinweise.append(
                f"Homeoffice {tag:%d.%m.%Y}: Tag liegt in einer erfassten Woche (Fahrt oder Büro) – "
                "nicht gezählt (HO-02). Unter „Homeoffice“ korrigieren."
            )
        else:
            posten.append(Posten(0, tag, Postenart.HOMEOFFICE, s.homeoffice_tag))
    return posten, hinweise


def werte_jahr_aus(
    ergebnis: Ergebnis,
    jahr: int,
    g: Grunddaten,
    bahncards: tuple[BahnCard, ...] = (),
    homeoffice: Iterable[date] = (),
    aufenthalte: Iterable[Aufenthalt] = (),
) -> Jahresauswertung:
    """homeoffice: bestätigte Homeoffice-Tage; aufenthalte: alle Wochen (auch gebuchte) für HO-02."""
    s = saetze(jahr)
    posten = [p for p in ergebnis.posten if p.datum.year == jahr]
    ho_posten, ho_hinweise = _homeoffice_posten(jahr, homeoffice, aufenthalte)
    posten += ho_posten
    je_monat: dict[int, Decimal] = defaultdict(lambda: NULL)
    for p in posten:
        if p.art == Postenart.UNTERKUNFT:
            je_monat[p.datum.month] += p.betrag
    gekappt = {m: min(b, s.unterkunft_max_monat) for m, b in sorted(je_monat.items())}  # DHF-02
    hinweise = [
        f"Unterkunft {m:02d}/{jahr}: {je_monat[m]:.2f} € "
        f"auf {s.unterkunft_max_monat:.2f} € begrenzt (DHF-02)."
        for m in gekappt
        if je_monat[m] > gekappt[m]
    ]
    fhf = [p for p in posten if p.art == Postenart.FAMILIENHEIMFAHRT]
    fahrt_pauschal = _summe(posten, Postenart.FAMILIENHEIMFAHRT, Postenart.ARBEITSWEG)
    bahncard = sum((b.preis for b in bahncards if b.zahlungsdatum.year == jahr and b.versteuert), NULL)
    # BC-01/BC-02/DHF-05: Kartenpreis nur statt (nie zusätzlich zu) den Pauschalen, wenn höher und so gewählt
    if g.fahrtkostenvariante == Fahrtkostenvariante.BAHNCARD:
        fahrt_angesetzt = max(fahrt_pauschal, bahncard)
        hinweise.append("Fahrtkosten nach BahnCard-Variante (BC-01, DHF-05: mit Steuerberater bestätigen).")
    else:
        fahrt_angesetzt = fahrt_pauschal
    verpflegung_brutto = _summe(posten, Postenart.VERPFLEGUNG_8H, Postenart.VERPFLEGUNG_24H)
    kuerzungen = -_summe(posten, Postenart.KUERZUNG)
    verpflegung = verpflegung_brutto - kuerzungen
    unterkunft = sum(gekappt.values(), NULL)
    weitere = _summe(posten, Postenart.WEITERE)
    erstattungen = -_summe(posten, Postenart.ERSTATTUNG)
    homeoffice_vor_grenze = _summe(posten, Postenart.HOMEOFFICE)
    homeoffice_betrag = min(homeoffice_vor_grenze, s.homeoffice_max_jahr)  # HO-03
    hinweise += ho_hinweise
    if homeoffice_betrag < homeoffice_vor_grenze:
        hinweise.append(
            f"Homeoffice: {homeoffice_vor_grenze:.2f} € auf {s.homeoffice_max_jahr:.2f} € "
            "im Jahr begrenzt (HO-03)."
        )
    gesamt = max(
        NULL, verpflegung + fahrt_angesetzt + unterkunft + weitere + homeoffice_betrag - erstattungen
    )
    return Jahresauswertung(
        jahr=jahr,
        verpflegung_tage_8h=sum(1 for p in posten if p.art == Postenart.VERPFLEGUNG_8H),
        verpflegung_tage_24h=sum(1 for p in posten if p.art == Postenart.VERPFLEGUNG_24H),
        verpflegung_brutto=verpflegung_brutto,
        kuerzungen=kuerzungen,
        verpflegung=verpflegung,
        familienheimfahrten=len(fhf),
        familienheimfahrt_km=fhf[0].km if fhf else 0,
        familienheimfahrten_betrag=_summe(posten, Postenart.FAMILIENHEIMFAHRT),
        arbeitstage=sum(1 for p in posten if p.art == Postenart.ARBEITSWEG),
        arbeitswege_betrag=_summe(posten, Postenart.ARBEITSWEG),
        unterkunft_je_monat=dict(sorted(je_monat.items())),
        unterkunft_gekappt=gekappt,
        unterkunft=unterkunft,
        weitere=weitere,
        erstattungen=erstattungen,
        bahncard_kosten=bahncard,
        fahrtkosten_pauschal=fahrt_pauschal,
        fahrtkosten_angesetzt=fahrt_angesetzt,
        gesamt=gesamt,
        hinweise=tuple(hinweise),
        monate=_monate(posten, gekappt),
        homeoffice_daten=tuple(p.datum for p in ho_posten),
        homeoffice_betrag=homeoffice_betrag,
    )


def _monate(posten: list[Posten], unterkunft_gekappt: dict[int, Decimal]) -> tuple[Monatszeile, ...]:
    zeilen = []
    for monat in sorted({p.datum.month for p in posten}):
        im_monat = [p for p in posten if p.datum.month == monat]
        zeilen.append(
            Monatszeile(
                monat=monat,
                verpflegung=_summe(
                    im_monat, Postenart.VERPFLEGUNG_8H, Postenart.VERPFLEGUNG_24H, Postenart.KUERZUNG
                ),
                fahrten=_summe(im_monat, Postenart.FAMILIENHEIMFAHRT, Postenart.ARBEITSWEG),
                unterkunft=unterkunft_gekappt.get(monat, NULL),
                weitere=_summe(im_monat, Postenart.WEITERE),
                erstattungen=-_summe(im_monat, Postenart.ERSTATTUNG),
                homeoffice=_summe(im_monat, Postenart.HOMEOFFICE),
            )
        )
    return tuple(zeilen)


@dataclass(frozen=True)
class _Amortisation:
    """Summe der erfassten Vergleichspreise (Flexpreis hin + zurück) gegen den Kartenpreis."""

    kartenpreis: Decimal
    vergleichspreise: Decimal
    fahrten_mit_preis: int
    fahrten_ohne_preis: int

    @property
    def amortisiert(self) -> bool:
        return self.kartenpreis > 0 and self.vergleichspreise >= self.kartenpreis

    @property
    def anteil_prozent(self) -> Decimal:
        if not self.kartenpreis:
            return NULL
        return (self.vergleichspreise * 100 / self.kartenpreis).quantize(Decimal("0.1"))


def _amortisation_werte(wochen: list[Aufenthalt]) -> tuple[Decimal, int, int]:
    mit = [a.vergleichspreis for a in wochen if a.vergleichspreis is not None]
    return sum(mit, NULL), len(mit), len(wochen) - len(mit)


@dataclass(frozen=True)
class BahnCardVergleich(_Amortisation):
    """BC-03: Amortisation im Kalenderjahr – Vergleichspreise der Wochen mit Abreise im Jahr gegen die im
    Jahr bezahlten Karten."""

    jahr: int


def vergleiche_bahncard(
    aufenthalte: list[Aufenthalt], bahncards: tuple[BahnCard, ...], jahr: int
) -> BahnCardVergleich:
    summe, mit, ohne = _amortisation_werte([a for a in abgerechnet(aufenthalte) if a.abreise.year == jahr])
    return BahnCardVergleich(
        jahr=jahr,
        kartenpreis=sum((b.preis for b in bahncards if b.zahlungsdatum.year == jahr), NULL),
        vergleichspreise=summe,
        fahrten_mit_preis=mit,
        fahrten_ohne_preis=ohne,
    )


@dataclass(frozen=True)
class KartenAmortisation(_Amortisation):
    """BC-04 ⚠️: Amortisation über die Gültigkeit einer Karte (Wochen mit Abreise im Gültigkeitszeitraum),
    nur zur Anzeige neben BC-03 – angesetzt wird die Karte unverändert im Zahlungsjahr."""

    karte: BahnCard
    von: date
    bis: date


def amortisation_ueber_gueltigkeit(
    aufenthalte: list[Aufenthalt], karte: BahnCard
) -> KartenAmortisation | None:
    zeitraum = karte.gueltigkeit
    if zeitraum is None:
        return None
    von, bis = zeitraum
    summe, mit, ohne = _amortisation_werte(
        [a for a in abgerechnet(aufenthalte) if von <= a.abreise.date() <= bis]
    )
    return KartenAmortisation(
        karte=karte,
        von=von,
        bis=bis,
        kartenpreis=karte.preis,
        vergleichspreise=summe,
        fahrten_mit_preis=mit,
        fahrten_ohne_preis=ohne,
    )


# --- Kostenübersicht: was tatsächlich bezahlt wurde (keine Steuerregel, keine Kürzungen) -------------


def _je_nacht(betrag: Decimal, naechte: int) -> Decimal | None:
    if naechte <= 0 or not betrag:
        return None
    return (betrag / naechte).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Wochenkosten:
    aufenthalt: Aufenthalt
    geplant: bool  # Stand „gebucht“: Rechnung kommt noch, noch nicht (endgültig) bezahlt
    zimmer: Decimal  # Übernachtung, auch „inkl. Frühstück“ voll (so wurde es bezahlt)
    fruehstueck: Decimal
    city_tax: Decimal
    sonstiges: Decimal
    erstattung: Decimal

    @property
    def naechte(self) -> int:
        return (self.aufenthalt.abreise.date() - self.aufenthalt.anreise.date()).days

    @property
    def summe(self) -> Decimal:
        return self.zimmer + self.fruehstueck + self.city_tax + self.sonstiges - self.erstattung

    @property
    def zimmer_je_nacht(self) -> Decimal | None:
        return _je_nacht(self.zimmer, self.naechte)

    @property
    def alles_je_nacht(self) -> Decimal | None:
        return _je_nacht(self.summe, self.naechte) if self.zimmer else None


@dataclass(frozen=True)
class Kostensumme:
    """Summe über mehrere Wochen (Monat oder Jahr). Durchschnitte nur über Wochen mit Hotelrechnung."""

    wochen: int
    naechte: int
    summe: Decimal
    geplant: Decimal
    zimmer_je_nacht: Decimal | None
    alles_je_nacht: Decimal | None
    monat: date | None = None  # erster Tag des Monats; None = ganzes Jahr

    @property
    def bisher(self) -> Decimal:
        return self.summe - self.geplant


@dataclass(frozen=True)
class Kostenuebersicht:
    wochen: tuple[Wochenkosten, ...]
    monate: tuple[Kostensumme, ...]
    jahr: Kostensumme


def wochenkosten(a: Aufenthalt) -> Wochenkosten:
    betraege = dict.fromkeys(Positionsart, NULL)
    for p in a.positionen:
        betraege[p.art] += p.betrag
    return Wochenkosten(
        aufenthalt=a,
        geplant=a.stand == Stand.GEBUCHT,
        zimmer=betraege[Positionsart.UEBERNACHTUNG] + betraege[Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK],
        fruehstueck=betraege[Positionsart.FRUEHSTUECK],
        city_tax=betraege[Positionsart.CITY_TAX],
        sonstiges=betraege[Positionsart.SONSTIGES],
        erstattung=a.erstattung_arbeitgeber,
    )


def _kostensumme(wochen: list[Wochenkosten], monat: date | None = None) -> Kostensumme:
    mit_zimmer = [w for w in wochen if w.zimmer]
    naechte_mit_zimmer = sum(w.naechte for w in mit_zimmer)
    return Kostensumme(
        wochen=len(wochen),
        naechte=sum(w.naechte for w in wochen),
        summe=sum((w.summe for w in wochen), NULL),
        geplant=sum((w.summe for w in wochen if w.geplant), NULL),
        zimmer_je_nacht=_je_nacht(sum((w.zimmer for w in mit_zimmer), NULL), naechte_mit_zimmer),
        alles_je_nacht=_je_nacht(sum((w.summe for w in mit_zimmer), NULL), naechte_mit_zimmer),
        monat=monat,
    )


def kostenuebersicht(aufenthalte: list[Aufenthalt], jahr: int) -> Kostenuebersicht:
    """Gezahlte Kosten je Woche und Monat; eine Woche zählt zum Monat ihrer Anreise."""
    wochen = [
        wochenkosten(a)
        for a in sorted(aufenthalte, key=lambda x: (x.anreise, x.id))
        if a.anreise.year == jahr
    ]
    je_monat: dict[date, list[Wochenkosten]] = defaultdict(list)
    for w in wochen:
        je_monat[w.aufenthalt.anreise.date().replace(day=1)].append(w)
    return Kostenuebersicht(
        wochen=tuple(wochen),
        monate=tuple(_kostensumme(ws, monat) for monat, ws in sorted(je_monat.items())),
        jahr=_kostensumme(wochen),
    )
