"""Fragen an den Steuerberater: je offene Regel (Status ⚠️ in docs/steuerregeln.md) eine konkrete Frage mit den
Zahlen des Steuerjahres und der Auswirkung, falls anders entschieden wird.

Alle Beträge kommen aus der Berechnung (berechnung.py) bzw. der Satz-Tabelle; hier wird nichts neu gerechnet,
außer den ausdrücklich als Schätzung bezeichneten „Was wäre, wenn“-Werten (Satz × Anzahl).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from reisekosten.berechnung import Fahrtkostenvariante, Positionsart, Postenart
from reisekosten.eingaben import datum_de, euro, prozent_de
from reisekosten.export import Jahresdaten
from reisekosten.steuersaetze import saetze

NULL = Decimal("0.00")


@dataclass(frozen=True)
class Vorlage:
    regeln: tuple[str, ...]
    titel: str


# Reihenfolge = Bedeutung (größte mögliche Auswirkung zuerst); deckt alle OFFENE_REGELN ab (Test)
VORLAGEN = (
    Vorlage(("BC-01", "DHF-05"), "BahnCard 100 als eigener Aufwand und als tatsächliche Fahrtkosten"),
    Vorlage(("BC-04",), "BahnCard: Amortisation im Kalenderjahr oder über die Gültigkeit?"),
    Vorlage(("AW-02",), "Bürotage: Zählt der Anreisetag als Arbeitstag am Beschäftigungsort?"),
    Vorlage(("UK-03",), "City Tax / Beherbergungsabgabe"),
    Vorlage(("UK-02",), "Hotelrechnung „inkl. Frühstück“ ohne Einzelbetrag"),
    Vorlage(("UK-04",), "Zimmer für mehrere Personen"),
)


@dataclass(frozen=True)
class Frage:
    regeln: tuple[str, ...]
    titel: str
    frage: str
    app: str  # so rechnet die App derzeit
    zahlen: tuple[tuple[str, str], ...]  # (Bezeichnung, Wert)
    auswirkung: str
    nachweise: tuple[str, ...] = ()
    betroffen: bool = True  # kommt im Jahr vor
    link: tuple[str, str] | None = None  # (Pfad in der App, Text) – wo die Angaben gepflegt werden


def _bahncard(d: Jahresdaten, v: Vorlage) -> Frage:
    j, g = d.auswertung, d.grunddaten
    karten = [k for k in d.karten if k.zahlungsdatum.year == d.jahr]
    if not karten:
        return Frage(
            v.regeln, v.titel, "", "", (), f"Keine BahnCard mit Zahlung in {d.jahr} erfasst.", betroffen=False
        )
    zahlen = [
        (f"{k.bezeichnung or 'BahnCard'} (gezahlt {datum_de(k.zahlungsdatum)}"
         f"{', versteuert' if k.versteuert else ', nicht als versteuert erfasst'})", euro(k.preis))
        for k in karten
    ]  # fmt: skip
    prozent = prozent_de(d.bahncard.anteil_prozent)
    zahlen += [
        (f"Familienheimfahrten: {j.familienheimfahrten} × {j.familienheimfahrt_km} km (Pauschale)",
         euro(j.familienheimfahrten_betrag)),
        (f"Wege Unterkunft–Büro: {j.arbeitstage} Tage (Pauschale)", euro(j.arbeitswege_betrag)),
        ("Pauschalen zusammen", euro(j.fahrtkosten_pauschal)),
        (f"Vergleichspreise erfasst ({d.bahncard.fahrten_mit_preis} Fahrten, BC-03)",
         f"{euro(d.bahncard.vergleichspreise)} = {prozent} des Kartenpreises"),
    ]  # fmt: skip
    mehr = j.bahncard_kosten - j.fahrtkosten_pauschal
    erste = d.gueltigkeit.get(karten[0].id)
    bis = f" (bis {datum_de(erste.bis)})" if erste else ""
    gewaehlt = g.fahrtkostenvariante == Fahrtkostenvariante.BAHNCARD
    return Frage(
        v.regeln,
        v.titel,
        "Der Arbeitgeber hat die BahnCard 100 gestellt; laut Lohnabrechnung wurde der Preis als "
        "steuerpflichtiger "
        "Fahrtkostenzuschuss voll versteuert und zugleich vom Netto wieder abgezogen. Darf ich den "
        "Kartenpreis "
        "als eigenen Aufwand ansetzen – und zwar als tatsächliche Kosten öffentlicher Verkehrsmittel für die "
        "Familienheimfahrten (und die Wege Unterkunft–Büro) statt der Entfernungspauschale (§ 9 Abs. 2 "
        "EStG)? "
        "Ganz, obwohl die Karte auch privat genutzt wird (FG Nürnberg 2017: voll, wenn sie sich beruflich "
        "amortisiert), oder nur anteilig? Und in welches WISO-Feld? "
        f"Die Karte gilt über den Jahreswechsel hinaus{bis}: Darf ich sie trotzdem vollständig im "
        "Zahlungsjahr ansetzen (§ 11 EStG) und im Folgejahr für die Fahrten wieder die Pauschalen – bzw. "
        "die Folgekarte, wenn sie höher ist als die Pauschalen?",
        f"Angesetzt sind derzeit die {'BahnCard (gewählt unter Grunddaten)' if gewaehlt else 'Pauschalen'}; "
        "beides zusammen setzt die App nie an (BC-02).",
        tuple(zahlen),
        f"Wenn ja: {euro(max(mehr, NULL))} mehr Werbungskosten als mit den Pauschalen."
        if mehr > 0
        else "Keine: die Pauschalen sind höher als der Kartenpreis.",
        (
            "Lohnabrechnung des Zahlungsmonats: Lohnart „Fahrtkostenzuschuss steuerpflichtig“ und "
            "Nettoabzug in gleicher Höhe",
            "Rechnung/Bestätigung der BahnCard 100",
            "Aufstellung der Fahrten mit Vergleichspreisen (Seite „BahnCard“)",
        ),
    )


def _bahncard_gueltigkeit(d: Jahresdaten, v: Vorlage) -> Frage:
    karten = [k for k in d.karten if k.zahlungsdatum.year == d.jahr]
    if not karten:
        return Frage(
            v.regeln, v.titel, "", "", (), f"Keine BahnCard mit Zahlung in {d.jahr} erfasst.", betroffen=False
        )
    jahr = d.bahncard
    zahlen = [
        (f"Kalenderjahr {d.jahr}: {jahr.fahrten_mit_preis} Fahrten mit Vergleichspreis (BC-03)",
         f"{euro(jahr.vergleichspreise)} = {prozent_de(jahr.anteil_prozent)}"),
    ]  # fmt: skip
    gueltig = [d.gueltigkeit.get(k.id) for k in karten]
    for k, a in zip(karten, gueltig, strict=True):
        name = k.bezeichnung or "BahnCard"
        if a is None:
            zahlen.append((name, "Gültigkeit der Karte nicht erfasst"))
        else:
            zahlen.append(
                (f"{name}: gültig {datum_de(a.von)} – {datum_de(a.bis)}, {a.fahrten_mit_preis} Fahrten mit "
                 "Vergleichspreis",
                 f"{euro(a.vergleichspreise)} = {prozent_de(a.anteil_prozent)}")
            )  # fmt: skip
    erfasst = [a for a in gueltig if a is not None]
    if not erfasst:
        auswirkung = "Erst „gültig ab“ der Karte erfassen, dann zeigt die App beide Betrachtungen."
    elif all(a.amortisiert for a in erfasst) and not jahr.amortisiert:
        auswirkung = (
            "Über die Gültigkeit amortisiert, im Kalenderjahr nicht: Die Antwort entscheidet, ob die private "
            "Mitnutzung unschädlich ist (voller Abzug) oder nur ein Anteil angesetzt werden darf."
        )
    elif jahr.amortisiert:
        auswirkung = "Schon im Kalenderjahr amortisiert – die Frage dient nur der Absicherung."
    else:
        auswirkung = (
            "In beiden Betrachtungen (noch) nicht amortisiert: Vergleichspreise aller Wochen erfassen; "
            "sonst droht nur ein anteiliger Abzug der Karte."
        )
    return Frage(
        v.regeln,
        v.titel,
        "Die Karte gilt nicht im Kalenderjahr, sondern ein Jahr ab dem ersten Geltungstag. Ist für die "
        "Amortisation (FG Nürnberg 2017) das Kalenderjahr der Zahlung maßgeblich oder die Gültigkeitsdauer "
        "(bzw. eine Prognose beim Erwerb)? Die Fahrten nach dem Jahreswechsel liegen im Folgejahr, die Karte "
        "ist aber schon im Zahlungsjahr angesetzt.",
        "Angesetzt wird die Karte im Zahlungsjahr; die Amortisation prüft die App im Kalenderjahr "
        "(BC-03) und zeigt die Gültigkeit nur zum Vergleich (BC-04).",
        tuple(zahlen),
        auswirkung,
        (
            "BahnCard-Bestätigung mit Geltungszeitraum",
            "Aufstellung der Fahrten mit Vergleichspreisen (Seite „BahnCard“)",
        ),
        link=("/bahncard", "Gültigkeit und Vergleichspreise auf der Seite „BahnCard“ pflegen"),
    )


def _buerotage(d: Jahresdaten, v: Vorlage) -> Frage:
    j, g = d.auswertung, d.grunddaten
    automatisch = [a for a in d.aufenthalte if a.anreise.year == d.jahr and a.buerotage is None]
    km = g.km_arbeitsweg or 0
    plus = len(automatisch) * km * saetze(d.jahr).entfernungspauschale_km
    return Frage(
        v.regeln,
        v.titel,
        "Am Anreisetag fahre ich von zu Hause direkt ins Büro und abends in die Unterkunft; am Abreisetag "
        "von der "
        "Unterkunft ins Büro und abends nach Hause. Die App zählt als Arbeitstage mit Weg Unterkunft–Büro "
        "die "
        "Tage nach dem Anreisetag bis einschließlich Abreisetag (der Anreisetag gilt als Teil der "
        "Familienheimfahrt). Ist das richtig, oder zählt der Anreisetag zusätzlich?",
        "Bürotage automatisch ab dem Tag nach der Anreise; je Woche von Hand änderbar.",
        (
            ("Arbeitstage mit Weg Unterkunft–Büro", str(j.arbeitstage)),
            ("Entfernung Unterkunft–Büro", f"{km} km"),
            ("Angesetzt (Entfernungspauschale)", euro(j.arbeitswege_betrag)),
            ("Wochen mit automatischen Bürotagen", str(len(automatisch))),
        ),
        f"Wenn der Anreisetag zusätzlich zählt: etwa {euro(plus)} mehr (je Woche ein Tag × {km} km × "
        f"{euro(saetze(d.jahr).entfernungspauschale_km)}).",
    )


def _positionen(d: Jahresdaten, art: Positionsart) -> list[tuple[str, Decimal, int]]:
    """(Woche, Betrag, Nächte) der Positionen dieser Art in Wochen mit Anreise im Jahr."""
    return [
        (f"{datum_de(a.anreise)}–{datum_de(a.abreise)}", p.betrag, p.naechte)
        for a in sorted(d.aufenthalte, key=lambda a: (a.anreise, a.id))
        if a.anreise.year == d.jahr
        for p in a.positionen
        if p.art == art
    ]


def _city_tax(d: Jahresdaten, v: Vorlage) -> Frage:
    zeilen = _positionen(d, Positionsart.CITY_TAX)
    summe = sum((b for _, b, _ in zeilen), NULL)
    gekappt = any(d.auswertung.unterkunft_je_monat[m] > b for m, b in d.auswertung.unterkunft_gekappt.items())
    return Frage(
        v.regeln,
        v.titel,
        "Gehört die City Tax / Beherbergungsabgabe zu den Unterkunftskosten der doppelten Haushaltsführung "
        "(mit der Grenze von 1.000 € im Monat) oder ist sie anders zu behandeln?",
        "City Tax zählt zur Unterkunft (Monatsgrenze 1.000 €).",
        (("City Tax im Jahr", euro(summe)), ("Wochen mit City Tax", str(len(zeilen)))),
        "Wenn nicht absetzbar: "
        + euro(summe)
        + " weniger."
        + (" Achtung: In mindestens einem Monat greift die 1.000-€-Grenze." if gekappt else ""),
        betroffen=bool(zeilen),
    )


def _fruehstueck(d: Jahresdaten, v: Vorlage) -> Frage:
    zeilen = _positionen(d, Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK)
    naechte = sum(n for _, _, n in zeilen)
    satz = saetze(d.jahr).kuerzung_fruehstueck
    kuerzung = naechte * satz
    return Frage(
        v.regeln,
        v.titel,
        "Wenn die Hotelrechnung „inkl. Frühstück“ ausweist, aber keinen Einzelbetrag: Ist die Kürzung der "
        f"Übernachtungskosten um 20 % der 24-Stunden-Pauschale ({euro(satz)} je Nacht) richtig?",
        f"Übernachtung abzüglich {euro(satz)} je Nacht.",
        (
            ("Rechnungen „inkl. Frühstück“", str(len(zeilen))),
            ("Nächte", f"{naechte} {'Nacht' if naechte == 1 else 'Nächte'}"),
            ("Kürzung zusammen", euro(kuerzung)),
        ),
        f"Wenn keine Kürzung nötig ist: {euro(kuerzung)} mehr; mit dem tatsächlichen Frühstückspreis "
        "kann es auch weniger sein.",
        betroffen=bool(zeilen),
    )


def _mehrere_personen(d: Jahresdaten, v: Vorlage) -> Frage:
    unterkunft = {p.aufenthalt_id: p.betrag for p in d.ergebnis.posten if p.art == Postenart.UNTERKUNFT}
    wochen = [a for a in d.aufenthalte if a.anreise.year == d.jahr and a.personen_hinweis]
    zahlen = tuple(
        (
            f"{datum_de(a.anreise)}–{datum_de(a.abreise)} · {a.unterkunft_name}",
            euro(unterkunft.get(a.id, NULL)),
        )
        for a in sorted(wochen, key=lambda a: (a.anreise, a.id))
    )
    return Frage(
        v.regeln,
        v.titel,
        "Für diese Wochen weist die Rechnung mehrere Personen aus (private Mitreise). Absetzbar sind nur die "
        "Kosten eines Einzelzimmers: Wie ist der Einzelzimmerpreis nachzuweisen (Preisauskunft des Hotels, "
        "Hälfte des Doppelzimmers)?",
        "Angesetzt sind die eingetragenen Beträge; die App kürzt nicht selbst, sie weist nur darauf hin.",
        zahlen,
        "Beträge ggf. auf den Einzelzimmerpreis kürzen.",
        betroffen=bool(wochen),
    )


_BAUER = {
    "BC-01": _bahncard,
    "BC-04": _bahncard_gueltigkeit,
    "AW-02": _buerotage,
    "UK-03": _city_tax,
    "UK-02": _fruehstueck,
    "UK-04": _mehrere_personen,
}


def fragen(d: Jahresdaten) -> list[Frage]:
    return [_BAUER[v.regeln[0]](d, v) for v in VORLAGEN]
