"""Homeoffice-Pauschale: HO-01 bis HO-04, Feiertage, Speicher und Seiten (erfundene Daten)."""

from __future__ import annotations

import re
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reisekosten.berechnung import Aufenthalt, Grunddaten, Stand, berechne, werte_jahr_aus
from reisekosten.feiertage import feiertage, ostersonntag
from reisekosten.homeoffice import offene_monate, vorschlag
from reisekosten.steuersaetze import saetze
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto

G = Grunddaten(dhf_beginn=date(2026, 9, 15), km_familienheimfahrt=390, km_arbeitsweg=2)


def woche(an: str, ab: str, nr: int = 1, stand: Stand = Stand.ABGERECHNET) -> Aufenthalt:
    return Aufenthalt(nr, datetime.fromisoformat(an), datetime.fromisoformat(ab), stand=stand)


def werktage(von: date, bis: date) -> list[date]:
    return [
        von + timedelta(days=i)
        for i in range((bis - von).days + 1)
        if (von + timedelta(days=i)).weekday() < 5
    ]


# --- Sätze und Rechnung --------------------------------------------------------------------------------


def test_saetze_2026_und_2027() -> None:  # HO-01, HO-03
    for jahr in (2026, 2027):
        assert saetze(jahr).homeoffice_tag == D("6.00")
        assert saetze(jahr).homeoffice_max_jahr == D("1260.00")


def test_tagespauschale_je_tag_und_im_gesamt() -> None:  # HO-01
    a = woche("2026-11-03T07:00", "2026-11-05T18:00")
    ohne = werte_jahr_aus(berechne([a], G), 2026, G, (), (), [a])
    tage = [date(2026, 11, 2), date(2026, 11, 6), date(2027, 1, 4)]  # 2027 zählt nicht in 2026
    mit = werte_jahr_aus(berechne([a], G), 2026, G, (), tage, [a])
    assert mit.homeoffice_tage == 2 and mit.homeoffice_daten == (date(2026, 11, 2), date(2026, 11, 6))
    assert mit.homeoffice_betrag == D("12.00")
    assert mit.gesamt - ohne.gesamt == D("12.00")
    november = next(m for m in mit.monate if m.monat == 11)
    assert november.homeoffice == D("12.00")
    assert sum((m.summe for m in mit.monate), D(0)) == mit.gesamt  # Monate = Jahr (keine Grenze erreicht)


def test_tag_in_einer_woche_zaehlt_nicht() -> None:  # HO-02
    abgerechnet = woche("2026-11-03T07:00", "2026-11-05T18:00", 1)
    gebucht = woche("2026-11-10T07:00", "2026-11-12T18:00", 2, Stand.GEBUCHT)
    tage = [date(2026, 11, 3), date(2026, 11, 5), date(2026, 11, 11), date(2026, 11, 13)]
    j = werte_jahr_aus(berechne([abgerechnet], G), 2026, G, (), tage, [abgerechnet, gebucht])
    assert j.homeoffice_daten == (date(2026, 11, 13),)  # An-/Abreisetag und gebuchte Woche ausgeschlossen
    assert sum("(HO-02)" in h for h in j.hinweise) == 3


def test_jahresgrenze() -> None:  # HO-03
    tage = werktage(date(2026, 1, 1), date(2026, 12, 31))[:215]
    j = werte_jahr_aus(berechne([], G), 2026, G, (), tage, [])
    assert j.homeoffice_tage == 215
    assert j.homeoffice_betrag == D("1260.00")  # nicht 1.290 €
    assert j.gesamt == D("1260.00")
    assert any("(HO-03)" in h for h in j.hinweise)
    genau = werte_jahr_aus(berechne([], G), 2026, G, (), tage[:210], [])
    assert genau.homeoffice_betrag == D("1260.00") and not any("(HO-03)" in h for h in genau.hinweise)


# --- Feiertage und Vorschlag (HO-04) ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("jahr", "ostern"), [(2024, date(2024, 3, 31)), (2025, date(2025, 4, 20)), (2026, date(2026, 4, 5)),
                         (2027, date(2027, 3, 28)), (2038, date(2038, 4, 25))],
)  # fmt: skip
def test_ostersonntag(jahr: int, ostern: date) -> None:
    assert ostersonntag(jahr) == ostern


def test_feiertage_hessen_und_sachsen() -> None:
    he, sn = feiertage(2027, "HE"), feiertage(2027, "SN")
    assert he[date(2027, 5, 27)] == "Fronleichnam" and date(2027, 5, 27) not in sn
    assert sn[date(2027, 11, 17)] == "Buß- und Bettag" and date(2027, 11, 17) not in he
    assert sn[date(2027, 10, 31)] == "Reformationstag"
    assert len(he) == 10 and len(sn) == 11
    assert feiertage(2026, "SN")[date(2026, 11, 18)] == "Buß- und Bettag"
    with pytest.raises(ValueError, match="Bundesland"):
        feiertage(2027, "BY'; --")


def test_vorschlag_september_2026() -> None:  # HO-04
    a = woche("2026-09-22T07:00", "2026-09-24T18:00")
    tage = {t.datum: t for t in vorschlag(2026, 9, [a], G.dhf_beginn, "HE", set())}
    assert len(tage) == 30
    vorgeschlagen = sorted(d for d, t in tage.items() if t.vorschlag)
    assert vorgeschlagen == [date(2026, 9, d) for d in (15, 16, 17, 18, 21, 25, 28, 29, 30)]
    assert tage[date(2026, 9, 14)].grund == "vor Beginn" and tage[date(2026, 9, 14)].gesperrt
    assert tage[date(2026, 9, 19)].grund == "Wochenende"
    assert tage[date(2026, 9, 23)].grund == "Fahrt/Büro" and tage[date(2026, 9, 23)].gesperrt
    assert not tage[date(2026, 9, 19)].gesperrt  # Wochenende wählbar (z. B. Arbeit am Samstag)


def test_vorschlag_feiertag_urlaub_und_land() -> None:
    urlaub = {date(2027, 5, 10)}  # Montag einer als „ohne Aufenthalt“ bestätigten Woche
    he = {t.datum: t for t in vorschlag(2027, 5, [], G.dhf_beginn, "HE", urlaub)}
    sn = {t.datum: t for t in vorschlag(2027, 5, [], G.dhf_beginn, "SN", urlaub)}
    assert he[date(2027, 5, 27)].grund == "Feiertag: Fronleichnam" and sn[date(2027, 5, 27)].vorschlag
    assert he[date(2027, 5, 6)].grund == "Feiertag: Christi Himmelfahrt"
    assert all(not he[date(2027, 5, d)].vorschlag for d in range(10, 15))  # Urlaubswoche Mo–Fr
    assert "Urlaub" in he[date(2027, 5, 12)].grund
    assert he[date(2027, 5, 17)].grund == "Feiertag: Pfingstmontag"  # Ostern 28.03. + 50


def test_vorschlag_ohne_beginn_und_jahreswechsel() -> None:
    assert not any(t.vorschlag for t in vorschlag(2026, 12, [], None, "HE", set()))
    # Woche über den Jahreswechsel: Fahrt Di 29.12.2026 – Mo 04.01.2027 blockiert Tage in beiden Monaten
    a = woche("2026-12-29T07:00", "2027-01-04T18:00")
    januar = {t.datum: t for t in vorschlag(2027, 1, [a], G.dhf_beginn, "HE", set())}
    assert januar[date(2027, 1, 1)].grund == "Fahrt/Büro"  # in der Woche: gesperrt, Vorrang vor Feiertag
    assert vorschlag(2027, 1, [], G.dhf_beginn, "HE", set())[0].grund == "Feiertag: Neujahr"
    assert januar[date(2027, 1, 4)].grund.startswith("Fahrt")
    assert januar[date(2027, 1, 5)].vorschlag


def test_offene_monate() -> None:
    heute = date(2026, 12, 14)
    assert offene_monate(G.dhf_beginn, 2026, heute, set()) == ["2026-09", "2026-10", "2026-11"]
    assert offene_monate(G.dhf_beginn, 2026, heute, {"2026-10"}) == ["2026-09", "2026-11"]
    assert offene_monate(G.dhf_beginn, 2026, date(2026, 11, 30), set()) == ["2026-09", "2026-10"]
    assert offene_monate(None, 2026, heute, set()) == []
    assert offene_monate(G.dhf_beginn, 2027, heute, set()) == []


# --- Datenbank ------------------------------------------------------------------------------------------


def test_migration_10_und_speicher(tmp_path: Path) -> None:
    from reisekosten.datenbank import SCHEMA_VERSIONEN, migriere, verbinde
    from reisekosten.speicher import (
        bestaetige_homeoffice_monat,
        homeoffice_monate,
        homeoffice_tage,
        lade_grunddaten,
        nimm_homeoffice_monat_zurueck,
    )

    db = verbinde(tmp_path)
    for nummer, skript in enumerate(SCHEMA_VERSIONEN[:9], start=1):
        db.executescript(f"BEGIN; {skript} PRAGMA user_version = {nummer}; COMMIT;")
    db.execute("INSERT INTO grunddaten (id, wohnort) VALUES (1, ?)", ("Ort ' \" % _ ;",))
    assert migriere(db) == 10
    assert lade_grunddaten(db).bundesland == "HE"  # vorhandene Daten: Standard Arbeitsort
    bestaetige_homeoffice_monat(
        db, "2026-11", [date(2026, 11, 2), date(2026, 11, 2), date(2026, 11, 6)], "z1"
    )
    bestaetige_homeoffice_monat(db, "2026-11", [date(2026, 11, 9)], "z2")  # ersetzt, nicht ergänzt
    bestaetige_homeoffice_monat(db, "2026-10", [], "z3")  # bestätigt mit 0 Tagen
    assert homeoffice_tage(db) == [date(2026, 11, 9)]
    assert homeoffice_monate(db) == {"2026-10": "z3", "2026-11": "z2"}
    with pytest.raises(ValueError, match="außerhalb"):
        bestaetige_homeoffice_monat(db, "2026-11", [date(2026, 12, 1)], "z4")
    with pytest.raises(sqlite3.IntegrityError):  # Datenbank prüft selbst
        db.execute("INSERT INTO homeoffice_tag (tag, monat) VALUES ('2026-12-01', '2026-11')")
    assert homeoffice_tage(db) == [date(2026, 11, 9)]  # alles oder nichts
    nimm_homeoffice_monat_zurueck(db, "2026-11")
    assert homeoffice_tage(db) == [] and set(homeoffice_monate(db)) == {"2026-10"}
    db.close()


# --- Seiten -------------------------------------------------------------------------------------------


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    mit_konto(tmp_path)
    testclient = client(erzeuge_app(tmp_path))  # Uhr: Mo 14.12.2026
    assert anmelden(testclient) == 303
    daten = {"dhf_beginn": "2026-09-15", "wohnort": "W", "arbeitsort": "A", "km_familienheimfahrt": "390",
             "km_arbeitsweg": "2", "fahrtkostenvariante": "pauschalen"}  # fmt: skip
    assert testclient.post("/grunddaten", data=daten).status_code == 303
    woche_ = {"anreise": "2026-09-22T07:00", "abreise": "2026-09-24T18:00", "unterkunft": "Hotel",
              "familienheimfahrt": "1", "gestellt_fruehstueck": "0"}  # fmt: skip
    assert testclient.post("/aufenthalte", data=woche_).status_code == 303
    return testclient


def _angehakt(seite: str) -> list[str]:
    return re.findall(r'name="tag" value="([\d-]+)" checked', seite)


def test_seite_startet_beim_aeltesten_offenen_monat(c: TestClient) -> None:
    seite = c.get("/homeoffice").text
    assert "September 2026</h2>" in seite and "Noch nicht bestätigt" in seite
    assert _angehakt(seite) == [f"2026-09-{d:02d}" for d in (15, 16, 17, 18, 21, 25, 28, 29, 30)]
    assert 'value="2026-09-23" disabled' in seite  # Bürotag gesperrt
    assert 'value="2026-09-14" disabled' in seite  # vor Beginn gesperrt
    assert 'value="2026-09-19">' in seite  # Samstag wählbar, nicht vorgeschlagen
    assert "Homeoffice-Tage noch nicht bestätigt: 09/2026, 10/2026, 11/2026" in c.get("/?jahr=2026").text


def test_bestaetigen_zaehlt_in_wiso_und_uebersicht(c: TestClient) -> None:
    vorher = c.get("/jahr/2026").text
    tage = ["2026-09-15", "2026-09-16", "2026-09-29"]
    antwort = c.post("/homeoffice/2026-09", data={"tag": tage})
    assert antwort.status_code == 303 and antwort.headers["location"].endswith("/homeoffice?monat=2026-09")
    seite = c.get("/homeoffice?monat=2026-09").text
    assert "Bestätigt: <strong>3 Tage</strong>" in seite and _angehakt(seite) == tage
    jahr = c.get("/jahr/2026").text
    assert re.search(r"Tagespauschale: Anzahl Tage \(Homeoffice\).*?<dd>3</dd>", jahr, re.S)
    assert re.search(r"Kontrolle: Homeoffice-Pauschale.*?<dd>18,00 €</dd>", jahr, re.S)
    assert "<dd>0</dd>" in vorher  # vorher 0 Tage
    assert "Homeoffice-Tage noch nicht bestätigt: 10/2026, 11/2026" in c.get("/?jahr=2026").text
    csv = c.get("/jahr/2026/export.zip")
    assert csv.status_code == 200
    # Zurücknehmen: zählt nicht mehr
    assert c.post("/homeoffice/2026-09/zuruecknehmen").status_code == 303
    assert re.search(
        r"Tagespauschale: Anzahl Tage \(Homeoffice\).*?<dd>0</dd>", c.get("/jahr/2026").text, re.S
    )


def test_csv_enthaelt_homeoffice_tage(c: TestClient) -> None:
    import io
    import zipfile

    assert c.post("/homeoffice/2026-10", data={"tag": ["2026-10-05", "2026-10-30"]}).status_code == 303
    with zipfile.ZipFile(io.BytesIO(c.get("/jahr/2026/export.zip").content)) as z:
        csv = z.read("aufstellung.csv").decode("utf-8-sig")
    assert csv.count("Homeoffice-Tag (HO-01)") == 2 and "05.10.2026" in csv
    zeilen = [z.split(";") for z in csv.strip().splitlines()[1:]]
    summe = sum(D(z[7].replace(",", ".")) for z in zeilen[:-1])
    assert f"{summe:.2f}".replace(".", ",") == zeilen[-1][7]  # Zeilen ergeben die Summe


@pytest.mark.parametrize(
    ("tage", "meldung"),
    [
        (["2026-10-05"], "gehört nicht zu diesem Monat"),
        (["2026-09-31"], "ungültiges Datum"),
        (["'; DROP TABLE homeoffice_tag; --"], "ungültiges Datum"),
        (["2026-09-23"], "erfassten Woche"),
        (["2026-09-14"], "vor dem Beginn"),
    ],
)
def test_bestaetigen_gemeine_eingaben(c: TestClient, tage: list[str], meldung: str) -> None:
    antwort = c.post("/homeoffice/2026-09", data={"tag": ["2026-09-15", *tage]})
    assert antwort.status_code == 400 and meldung in antwort.text
    assert "Noch nicht bestätigt" in c.get("/homeoffice?monat=2026-09").text  # nichts gespeichert


def test_zukunft_und_unbekannte_monate(c: TestClient) -> None:
    antwort = c.post("/homeoffice/2027-01", data={"tag": ["2027-01-04"]})
    assert antwort.status_code == 400 and "noch nicht begonnen" in antwort.text
    antwort = c.post("/homeoffice/2026-12", data={"tag": ["2026-12-15"]})  # morgen
    assert antwort.status_code == 400 and "Zukunft" in antwort.text
    assert c.post("/homeoffice/2026-12", data={"tag": ["2026-12-14"]}).status_code == 303  # heute geht
    for monat in ("2026-13", "26-09", "2026-9", "abc", "1999-12"):
        assert c.get(f"/homeoffice?monat={monat}").status_code == 404
        assert c.post(f"/homeoffice/{monat}").status_code == 404


def test_grunddaten_bundesland(c: TestClient) -> None:
    daten = {"dhf_beginn": "2026-09-15", "fahrtkostenvariante": "pauschalen", "bundesland": "SN"}
    assert c.post("/grunddaten", data=daten).status_code == 303
    assert '<option value="SN" selected>Sachsen</option>' in c.get("/grunddaten").text
    assert "Feiertage in Sachsen" in c.get("/homeoffice?monat=2026-11").text
    antwort = c.post("/grunddaten", data=daten | {"bundesland": "BY"})
    assert antwort.status_code == 400 and "Bundesland" in antwort.text
