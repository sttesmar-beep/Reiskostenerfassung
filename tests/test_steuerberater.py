"""Fragen an den Steuerberater: je offene Regel (⚠️) eine Frage mit den Zahlen des Jahres.

Zahlen kommen aus der Berechnung (eine Stelle); gebuchte Wochen zählen nicht (erst mit Rechnung).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reisekosten import export, steuerberater
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    mit_konto(tmp_path)
    testclient = client(erzeuge_app(tmp_path))
    assert anmelden(testclient) == 303
    return testclient


def _woche(c: TestClient, anreise: str, abreise: str, *positionen: dict[str, str], **anders: str) -> int:
    daten = {
        "anreise": anreise, "abreise": abreise, "unterkunft": "Hotel \"Zur Post\" & Söhne",
        "familienheimfahrt": "1", "gestellt_fruehstueck": "0", "gestellt_mittag_abend": "0",
    } | anders  # fmt: skip
    antwort = c.post("/aufenthalte", data=daten)
    assert antwort.status_code == 303, antwort.text
    nr = int(re.findall(r"\d+$", antwort.headers["location"])[0])
    for p in positionen:
        assert c.post(f"/aufenthalte/{nr}/positionen", data=p).status_code == 303
    return nr


def _bestand(c: TestClient) -> None:
    grunddaten = {
        "dhf_beginn": "2026-09-15", "wohnort": "Wohnort", "arbeitsort": "Arbeitsort",
        "km_familienheimfahrt": "390", "km_arbeitsweg": "2", "fahrtkostenvariante": "pauschalen",
    }  # fmt: skip
    assert c.post("/grunddaten", data=grunddaten).status_code == 303
    _woche(c, "2026-09-22T07:00", "2026-09-24T18:00",
           {"art": "uebernachtung", "betrag": "200,00"}, {"art": "city_tax", "betrag": "6,00"})  # fmt: skip
    _woche(c, "2026-10-06T07:00", "2026-10-08T18:00",
           {"art": "uebernachtung_inkl_fruehstueck", "betrag": "300,00", "naechte": "2"},
           personen_hinweis="1")  # fmt: skip
    _woche(c, "2026-10-13T07:00", "2026-10-15T18:00", {"art": "uebernachtung", "betrag": "180,00"},
           buerotage="3")  # fmt: skip
    # nur gebucht (Zukunft): zählt nicht
    _woche(c, "2026-12-15T07:00", "2026-12-17T18:00", {"art": "city_tax", "betrag": "50,00"}, stand="gebucht")
    karte = {"bezeichnung": "BahnCard 100 – Lohnabrechnung 10/2026", "zahlungsdatum": "2026-10-15",
             "preis": "4.899,00", "versteuert": "1"}  # fmt: skip
    assert c.post("/bahncard", data=karte).status_code == 303


def _abschnitt(seite: str, regel: str) -> str:
    start = seite.index(f'id="{regel}"')
    ende = seite.find("</section>", start)
    return seite[start:ende]


def test_jede_offene_regel_hat_eine_frage() -> None:
    abgedeckt = [r for f in steuerberater.VORLAGEN for r in f.regeln]
    assert sorted(abgedeckt) == sorted(export.OFFENE_REGELN)  # jede genau einmal


def test_fragen_mit_zahlen(c: TestClient) -> None:  # BC-01, DHF-05, AW-02, UK-02, UK-03, UK-04
    _bestand(c)
    seite = c.get("/jahr/2026/steuerberater")
    assert seite.status_code == 200
    text = seite.text
    bahn = _abschnitt(text, "BC-01")
    # Fahrten: 3 Familienheimfahrten × 390 km × 0,38 € = 444,60 €; 7 Bürotage × 2 km × 0,38 € = 5,32 €
    for wert in (
        "4.899,00 €",
        "444,60 €",
        "5,32 €",
        "449,92 €",
        "4.449,08 €",
        "BahnCard 100 – Lohnabrechnung 10/2026",
    ):
        assert wert in bahn, wert
    assert "Fahrtkostenzuschuss" in bahn and "Netto" in bahn  # Nachweis: Lohnabrechnung
    assert "DHF-05" in bahn
    # AW-02: 7 Bürotage; zwei Wochen automatisch → je ein Bürotag mehr wären 2 × 2 km × 0,38 € = 1,52 €
    buero = _abschnitt(text, "AW-02")
    assert ">7<" in buero and "1,52 €" in buero
    assert "6,00 €" in _abschnitt(text, "UK-03")  # gebuchte Woche (50 €) zählt nicht
    assert "50,00" not in text
    assert "2 Nächte" in _abschnitt(text, "UK-02") and "11,20 €" in _abschnitt(text, "UK-02")
    mehrere = _abschnitt(text, "UK-04")
    assert "288,80 €" in mehrere and "06.10.2026" in mehrere  # 300 − 2 × 5,60
    assert "Hotel &#34;Zur Post&#34; &amp; Söhne" in mehrere  # escaped
    assert "data-drucken" in text
    assert 'href="/reisekosten/jahr/2026/steuerberater"' in c.get("/jahr/2026").text


def test_jahr_ohne_daten(c: TestClient) -> None:
    seite = c.get("/jahr/2027/steuerberater").text
    assert "Keine BahnCard" in _abschnitt(seite, "BC-01")
    assert "Kommt 2027 nicht vor" in _abschnitt(seite, "UK-02")
    assert "Kommt 2027 nicht vor" in _abschnitt(seite, "UK-04")


def test_ungueltiges_jahr(c: TestClient) -> None:
    assert c.get("/jahr/1999/steuerberater").status_code == 404
    assert c.get("/jahr/2025/steuerberater").status_code == 404  # keine Steuersätze


def test_hinweis_bei_unvollstaendigen_grunddaten(c: TestClient) -> None:
    _woche(c, "2026-09-22T07:00", "2026-09-24T18:00", {"art": "uebernachtung", "betrag": "200,00"})
    seite = c.get("/jahr/2026/steuerberater").text
    assert 'role="alert"' in seite and "Grunddaten unvollständig" in seite
    assert "Entfernung" in seite[seite.index("Grunddaten unvollständig") :][:300]


def test_prozent_mit_komma(c: TestClient) -> None:
    _bestand(c)
    bahn = _abschnitt(c.get("/jahr/2026/steuerberater").text, "BC-01")
    assert "0,0 % des Kartenpreises" in bahn


def test_bahncard_wechsel_und_gueltigkeit(c: TestClient) -> None:  # BC-01, DHF-05, BC-04
    _bestand(c)
    _woche(c, "2027-03-09T07:00", "2027-03-11T18:00", vergleichspreis="250,00", stand="abgerechnet")
    text = c.get("/jahr/2026/steuerberater").text
    bahn = _abschnitt(text, "BC-01")
    assert "§ 11 EStG" in bahn and "Folgejahr" in bahn  # Wechsel Karte → Pauschalen
    gueltig = _abschnitt(text, "BC-04")
    assert "Gültigkeit der Karte nicht erfasst" in gueltig
    assert 'href="/reisekosten/bahncard"' in gueltig
    assert c.post("/bahncard/1/gueltigkeit", data={"gueltig_ab": "2026-09-15"}).status_code == 303
    gueltig = _abschnitt(c.get("/jahr/2026/steuerberater").text, "BC-04")
    assert "15.09.2026 – 14.09.2027" in gueltig
    assert "0,00 € = 0,0 %" in gueltig  # Kalenderjahr 2026: keine Vergleichspreise
    assert "250,00 € = 5,1 %" in gueltig  # über die Gültigkeit: Woche im März 2027 zählt mit
    assert "Kommt" not in gueltig and "nicht erfasst" not in gueltig
    assert "Keine BahnCard mit Zahlung in 2027" in _abschnitt(c.get("/jahr/2027/steuerberater").text, "BC-04")
