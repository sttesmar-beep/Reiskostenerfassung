"""Berechnung nach docs/steuerregeln.md – Regel-IDs stehen in den Testnamen bzw. Kommentaren."""

from datetime import date, datetime, timedelta
from decimal import Decimal as D
from typing import Any

import pytest

from reisekosten.berechnung import (
    Aufenthalt,
    BahnCard,
    Belegposition,
    EingabeFehler,
    Fahrtkostenvariante,
    Grunddaten,
    Jahresauswertung,
    Positionsart,
    Postenart,
    amortisation_ueber_gueltigkeit,
    berechne,
    dhf_verpflegungsende,
    plus_monate,
    vergleiche_bahncard,
    werte_jahr_aus,
)
from tests.testdaten import zufall

G = Grunddaten(dhf_beginn=date(2026, 9, 15), km_familienheimfahrt=390, km_arbeitsweg=2)

# Nachbau der ibis-Rechnung 21.–24.09.2026 (Muster vom Auftraggeber)
IBIS = (
    Belegposition(Positionsart.UEBERNACHTUNG, D("166.95")),
    Belegposition(Positionsart.FRUEHSTUECK, D("40.50")),
    Belegposition(Positionsart.CITY_TAX, D("6.00")),
)


def aufenthalt(anreise: str, abreise: str, nr: int = 1, **weitere: Any) -> Aufenthalt:
    an, ab = datetime.fromisoformat(anreise), datetime.fromisoformat(abreise)
    return Aufenthalt(id=nr, anreise=an, abreise=ab, **weitere)


def jahr(
    *aufenthalte: Aufenthalt, g: Grunddaten = G, bahncards: tuple[BahnCard, ...] = ()
) -> Jahresauswertung:
    return werte_jahr_aus(berechne(list(aufenthalte), g), 2026, g, bahncards)


def test_septemberwoche_wie_ibis_rechnung() -> None:
    a = aufenthalt("2026-09-21T07:30", "2026-09-24T17:00", positionen=IBIS)
    j = jahr(a)
    assert j.verpflegung == D("84.00")  # VP-01 2×14 + VP-02 2×28
    assert (j.verpflegung_tage_8h, j.verpflegung_tage_24h) == (2, 2)
    assert j.unterkunft == D("172.95")  # UK-01: Frühstück 40,50 € nicht enthalten, City Tax (UK-03) enthalten
    assert j.familienheimfahrten == 1
    assert j.familienheimfahrten_betrag == D("148.20")  # DHF-04: 390 km × 0,38 €
    assert j.arbeitstage == 3  # AW-02: Di, Mi, Do (nicht der Anreisetag)
    assert j.arbeitswege_betrag == D("2.28")  # AW-01: 3 × 2 km × 0,38 €
    assert j.gesamt == D("84.00") + D("172.95") + D("148.20") + D("2.28")


def test_typische_woche_di_bis_do() -> None:
    j = jahr(
        aufenthalt(
            "2026-11-03T06:00",
            "2026-11-05T18:00",
            positionen=(Belegposition(Positionsart.UEBERNACHTUNG, D("90.12")),),
        )
    )
    assert j.verpflegung == D("56.00")  # 14 + 28 + 14
    assert j.arbeitstage == 2
    assert j.unterkunft == D("90.12")


def test_dreimonatsfrist_endet_am_14_dezember() -> None:  # DHF-03
    assert dhf_verpflegungsende(date(2026, 9, 15)) == date(2026, 12, 14)
    e = berechne([aufenthalt("2026-12-13T08:00", "2026-12-15T18:00")], G)
    assert sum(p.betrag for p in e.posten if p.art.startswith("verpflegung")) == D("42.00")
    assert any("14.12.2026" in h for h in e.hinweise[1])


def test_nach_der_frist_keine_verpflegung_aber_alles_andere() -> None:
    j = jahr(
        aufenthalt(
            "2026-12-15T08:00",
            "2026-12-17T18:00",
            positionen=(Belegposition(Positionsart.UEBERNACHTUNG, D("100")),),
        )
    )
    assert j.verpflegung == 0
    assert j.unterkunft == D("100")
    assert j.familienheimfahrten == 1
    assert j.arbeitstage == 2


@pytest.mark.parametrize(
    ("beginn", "monate", "erwartet"),
    [
        (date(2026, 1, 31), 1, date(2026, 2, 28)),
        (date(2028, 1, 31), 1, date(2028, 2, 29)),
        (date(2026, 11, 30), 3, date(2027, 2, 28)),
        (date(2026, 9, 15), 3, date(2026, 12, 15)),
    ],
)
def test_plus_monate(beginn: date, monate: int, erwartet: date) -> None:
    assert plus_monate(beginn, monate) == erwartet


def test_ohne_grunddaten_hinweise_statt_beträge() -> None:
    e = berechne([aufenthalt("2026-10-06T08:00", "2026-10-08T18:00")], Grunddaten())
    assert e.posten == []
    texte = " ".join(e.hinweise[1])
    for teil in (
        "Beginn der doppelten Haushaltsführung fehlt",
        "Unterkunft–Büro fehlt",
        "Wohnung–Arbeitsort fehlt",
    ):
        assert teil in texte


def test_nur_eine_familienheimfahrt_je_woche() -> None:  # DHF-04, DHF-06
    a = aufenthalt("2026-10-05T08:00", "2026-10-06T18:00", nr=1)
    b = aufenthalt("2026-10-07T08:00", "2026-10-09T18:00", nr=2)
    c = aufenthalt("2026-10-13T08:00", "2026-10-15T18:00", nr=3)
    e = berechne([b, c, a], G)
    fahrten = [p.aufenthalt_id for p in e.posten if p.art == Postenart.FAMILIENHEIMFAHRT]
    assert fahrten == [1, 3]
    assert any("schon eine gezählt" in h for h in e.hinweise[2])


def test_familienheimfahrt_abwaehlbar() -> None:
    assert (
        jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", familienheimfahrt=False)).familienheimfahrten
        == 0
    )


def test_kuerzung_fuer_gestellte_mahlzeiten_gedeckelt() -> None:  # VP-03/VP-04
    j = jahr(
        aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", gestellt_fruehstueck=2, gestellt_mittag_abend=1)
    )
    assert j.kuerzungen == D("22.40")  # 2 × 5,60 + 11,20
    assert j.verpflegung == D("33.60")
    j = jahr(aufenthalt("2026-10-06T08:00", "2026-10-07T18:00", gestellt_mittag_abend=9))
    assert j.verpflegung == 0  # VP-07: nie negativ


def test_rechnung_inkl_fruehstueck_ohne_einzelbetrag() -> None:  # UK-02
    pos = (Belegposition(Positionsart.UEBERNACHTUNG_INKL_FRUEHSTUECK, D("150.00"), naechte=2),)
    assert jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", positionen=pos)).unterkunft == D("138.80")


def test_sonstige_kosten_getrennt() -> None:
    pos = (Belegposition(Positionsart.SONSTIGES, D("12.50")),)
    j = jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", positionen=pos))
    assert (j.unterkunft, j.weitere) == (D(0), D("12.50"))


def test_unterkunft_monatsgrenze() -> None:  # DHF-02
    teuer = (Belegposition(Positionsart.UEBERNACHTUNG, D("600.00")),)
    j = jahr(
        aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", nr=1, positionen=teuer),
        aufenthalt("2026-10-13T08:00", "2026-10-15T18:00", nr=2, positionen=teuer),
        aufenthalt("2026-11-03T08:00", "2026-11-05T18:00", nr=3, positionen=teuer),
    )
    assert j.unterkunft_je_monat == {10: D("1200.00"), 11: D("600.00")}
    assert j.unterkunft == D("1600.00")
    assert any("10/2026" in h for h in j.hinweise)


def test_genau_an_der_monatsgrenze_keine_kappung() -> None:
    pos = (Belegposition(Positionsart.UEBERNACHTUNG, D("1000.00")),)
    j = jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", positionen=pos))
    assert j.unterkunft == D("1000.00")
    assert j.hinweise == ()


def test_erstattung_wird_abgezogen() -> None:  # VP-05
    j = jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", erstattung_arbeitgeber=D("50.00")))
    assert j.erstattungen == D("50.00")
    assert j.gesamt == j.verpflegung + j.fahrtkosten_angesetzt - D("50.00")


def test_buerotage_von_hand() -> None:
    a = aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", buerotage=3)  # inkl. Anreisetag
    assert jahr(a).arbeitstage == 3
    assert jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", buerotage=0)).arbeitstage == 0
    with pytest.raises(EingabeFehler):
        berechne([aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", buerotage=4)], G)


def test_eigene_entfernung_fuer_ein_hotel() -> None:
    assert jahr(aufenthalt("2026-10-06T08:00", "2026-10-08T18:00", km_arbeitsweg=5)).arbeitswege_betrag == D(
        "3.80"
    )


@pytest.mark.parametrize(
    "falsch",
    [
        {"abreise": datetime.fromisoformat("2026-10-06T23:59")},  # gleicher Tag
        {"abreise": datetime.fromisoformat("2026-10-05T08:00")},  # vor der Anreise
        {"gestellt_fruehstueck": -1},
        {"erstattung_arbeitgeber": D("-1")},
        {"positionen": (Belegposition(Positionsart.UEBERNACHTUNG, D("-0.01")),)},
    ],
)
def test_ungueltige_eingaben(falsch: dict[str, object]) -> None:
    basis = {
        "id": 1,
        "anreise": datetime.fromisoformat("2026-10-06T08:00"),
        "abreise": datetime.fromisoformat("2026-10-08T18:00"),
    }
    with pytest.raises(EingabeFehler):
        berechne([Aufenthalt(**(basis | falsch))], G)  # type: ignore[arg-type]


def test_jahreswechsel_ohne_saetze_fuer_2028() -> None:
    e = berechne([aufenthalt("2027-12-28T08:00", "2028-01-02T18:00")], G)
    assert e.posten == []
    assert any("2028" in h for h in e.hinweise[1])


def test_saetze_2027_unveraendert() -> None:  # VP-01..03, DHF-02, DHF-04, AW-01, DR-01 (Stand 12/2026)
    from dataclasses import replace

    from reisekosten.steuersaetze import saetze

    assert saetze(2027) == replace(saetze(2026), jahr=2027)


def test_woche_2027_wird_berechnet() -> None:  # DHF-02/DHF-04/AW-01 mit Sätzen 2027
    e = berechne([aufenthalt("2027-03-09T07:00", "2027-03-11T18:00")], G)
    assert e.posten
    assert not any("Steuersätze" in h for h in e.hinweise.get(1, []))
    assert sum(p.betrag for p in e.posten if p.art == Postenart.FAMILIENHEIMFAHRT) == D("148.20")


def test_bahncard_variante() -> None:  # BC-01/BC-02/DHF-05
    karte = (BahnCard(date(2026, 10, 15), D("4899.00"), versteuert=True),)
    a = aufenthalt("2026-10-06T08:00", "2026-10-08T18:00")
    pauschal = jahr(a, bahncards=karte)
    assert pauschal.fahrtkosten_angesetzt == pauschal.fahrtkosten_pauschal
    assert pauschal.bahncard_kosten == D("4899.00")
    g = Grunddaten(**{**G.__dict__, "fahrtkostenvariante": Fahrtkostenvariante.BAHNCARD})
    karte_gewaehlt = jahr(a, g=g, bahncards=karte)
    assert karte_gewaehlt.fahrtkosten_angesetzt == D("4899.00")  # statt, nicht zusätzlich
    assert karte_gewaehlt.gesamt == karte_gewaehlt.verpflegung + D("4899.00")
    unversteuert = (BahnCard(date(2026, 10, 15), D("4899.00"), versteuert=False),)
    assert jahr(a, g=g, bahncards=unversteuert).fahrtkosten_angesetzt == pauschal.fahrtkosten_pauschal


def test_gegenrechnung_mit_zufaelligen_wochen() -> None:
    """Gesamtsumme = Summe aller Posten des Jahres (ohne Kappung) – deterministisch mit festem Startwert."""
    rng = zufall()
    aufenthalte = []
    start = date(2026, 9, 15)
    for nr in range(1, 30):
        an = start + timedelta(days=rng.randint(0, 100))
        naechte = rng.randint(1, 4)
        aufenthalte.append(
            Aufenthalt(
                id=nr,
                anreise=datetime.fromisoformat(f"{an.isoformat()}T{rng.randint(0, 23):02d}:00"),
                abreise=datetime.combine(an + timedelta(days=naechte), datetime.min.time()),
                gestellt_fruehstueck=rng.randint(0, 2),
                positionen=(Belegposition(Positionsart.UEBERNACHTUNG, D(rng.randint(0, 30000)) / 100),),
            )
        )
    g = Grunddaten(dhf_beginn=start, km_familienheimfahrt=390, km_arbeitsweg=2)
    e = berechne(aufenthalte, g)
    j = werte_jahr_aus(e, 2026, g)
    posten_2026 = sum((p.betrag for p in e.posten if p.datum.year == 2026), D(0))
    gekappt = sum(j.unterkunft_je_monat.values(), D(0)) - j.unterkunft
    assert j.gesamt == posten_2026 - gekappt
    assert berechne(list(reversed(aufenthalte)), g).posten == e.posten  # Reihenfolge egal


def test_monatszeilen_ergeben_jahressumme() -> None:
    teuer = (Belegposition(Positionsart.UEBERNACHTUNG, D("700.00")),)
    j = jahr(
        aufenthalt("2026-09-29T08:00", "2026-10-01T18:00", nr=1, positionen=teuer),
        aufenthalt(
            "2026-10-06T08:00", "2026-10-08T18:00", nr=2, positionen=teuer, erstattung_arbeitgeber=D("5")
        ),
        aufenthalt("2026-10-13T08:00", "2026-10-15T18:00", nr=3, positionen=teuer),
        aufenthalt("2026-12-15T08:00", "2026-12-17T18:00", nr=4),
    )
    assert [m.monat for m in j.monate] == [9, 10, 12]
    assert j.monate[0].unterkunft == D("700.00")  # Anreise 29.09. → September (DHF-07)
    assert j.monate[1].unterkunft == D("1000.00")  # Oktober 1.400 € → gekappt
    assert sum((m.summe for m in j.monate), D(0)) == j.gesamt


def test_mehrere_personen_nur_hinweis() -> None:  # UK-04 ⚠️: Betrag bleibt, Nutzer korrigiert die Position
    pos = (Belegposition(Positionsart.UEBERNACHTUNG, D("90.12")),)
    e = berechne(
        [aufenthalt("2026-11-03T08:00", "2026-11-05T18:00", positionen=pos, personen_hinweis=True)], G
    )
    assert any("UK-04" in h for h in e.hinweise[1])
    assert sum(p.betrag for p in e.posten if p.art == Postenart.UNTERKUNFT) == D("90.12")


def test_bahncard_amortisation_ueber_gueltigkeit() -> None:  # BC-04 ⚠️ (Anzeige zusätzlich zu BC-03)
    from reisekosten.berechnung import Stand

    karte = BahnCard(date(2026, 10, 31), D("1000.00"), versteuert=True, gueltig_ab=date(2026, 9, 15))
    assert karte.gueltigkeit == (date(2026, 9, 15), date(2027, 9, 14))  # leer = ein Jahr
    wochen = [
        aufenthalt("2026-09-08T07:00", "2026-09-10T18:00", 1, vergleichspreis=D("900")),  # vor Gültigkeit
        aufenthalt("2026-09-15T07:00", "2026-09-17T18:00", 2, vergleichspreis=D("300")),  # erster Tag
        aufenthalt("2027-03-09T07:00", "2027-03-11T18:00", 3, vergleichspreis=D("400")),  # Folgejahr
        aufenthalt("2027-09-14T07:00", "2027-09-14T18:00", 4),  # letzter Tag, ohne Preis
        aufenthalt("2027-09-14T07:00", "2027-09-16T18:00", 5, vergleichspreis=D("900")),  # Rückfahrt danach
        aufenthalt("2027-06-08T07:00", "2027-06-10T18:00", 6, vergleichspreis=D("900"), stand=Stand.GEBUCHT),
    ]
    a = amortisation_ueber_gueltigkeit(wochen, karte)
    assert a is not None
    assert (a.von, a.bis, a.kartenpreis) == (date(2026, 9, 15), date(2027, 9, 14), D("1000.00"))
    assert (a.vergleichspreise, a.fahrten_mit_preis, a.fahrten_ohne_preis) == (D("700"), 2, 1)
    assert (a.anteil_prozent, a.amortisiert) == (D("70.0"), False)
    # Kalenderjahr 2026 (BC-03) sieht nur die Woche im September
    assert vergleiche_bahncard(wochen, (karte,), 2026).vergleichspreise == D("1200")
    # ohne „gültig ab“ keine Rechnung; „gültig bis“ von Hand (z. B. gekündigtes Abo)
    assert amortisation_ueber_gueltigkeit(wochen, BahnCard(date(2026, 10, 31), D("1000"), True)) is None
    kurz = BahnCard(
        date(2026, 10, 31), D("600"), True, gueltig_ab=date(2026, 9, 1), gueltig_bis=date(2026, 12, 31)
    )
    b = amortisation_ueber_gueltigkeit(wochen, kurz)
    assert b is not None and (b.vergleichspreise, b.amortisiert) == (D("1200"), True)
    # 29. Februar: ein Jahr später gibt es den Tag nicht
    schalt = BahnCard(date(2028, 3, 1), D("1"), True, gueltig_ab=date(2028, 2, 29))
    assert schalt.gueltigkeit == (date(2028, 2, 29), date(2029, 2, 27))
