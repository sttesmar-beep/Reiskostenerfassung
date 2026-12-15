"""Buchung und Rechnung: gebuchte Wochen sind vorläufig (Planung, Kosten), zählen erst abgerechnet zur Steuer.

Uhr der Test-App: Mo 14.12.2026. Die Booking.com-Bestätigung (tests/rechnungen.BOOKING, erfunden) gilt für
Di 09.03.2027 – Do 11.03.2027, kostenlos stornierbar bis 07.03.2027 23:59.
"""

from __future__ import annotations

import io
import re
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten import textpdf
from reisekosten.datenbank import SCHEMA_VERSIONEN, verbinde
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto
from tests.rechnungen import BOOKING

WOCHE = {
    "anreise": "2026-09-22T07:30",
    "abreise": "2026-09-24T17:00",
    "unterkunft": "Hotel <Test> & 'Söhne'",
    "familienheimfahrt": "1",
    "gestellt_fruehstueck": "0",
    "gestellt_mittag_abend": "0",
}


@pytest.fixture
def app(tmp_path: Path) -> FastAPI:
    mit_konto(tmp_path)
    return erzeuge_app(tmp_path)


@pytest.fixture
def c(app: FastAPI) -> TestClient:
    testclient = client(app)
    assert anmelden(testclient) == 303
    return testclient


def _grunddaten(c: TestClient, **anders: str) -> None:
    daten = {
        "dhf_beginn": "2026-09-15",
        "wohnort": "Wohnort",
        "arbeitsort": "Arbeitsort",
        "km_familienheimfahrt": "390",
        "km_arbeitsweg": "2",
        "fahrtkostenvariante": "pauschalen",
    } | anders
    assert c.post("/grunddaten", data=daten).status_code == 303


def _nr(antwort: object, muster: str = r"/aufenthalte/(\d+)") -> int:
    location = antwort.headers["location"]  # type: ignore[attr-defined]
    treffer = re.search(muster, location)
    assert treffer, location
    return int(treffer.group(1))


def _woche(c: TestClient, **anders: str) -> int:
    antwort = c.post("/aufenthalte", data=WOCHE | anders)
    assert antwort.status_code == 303, antwort.text
    return _nr(antwort)


def _position(c: TestClient, nr: int, art: str, betrag: str) -> None:
    assert c.post(f"/aufenthalte/{nr}/positionen", data={"art": art, "betrag": betrag}).status_code == 303


def _hochladen(c: TestClient, inhalt: bytes, name: str) -> int:
    antwort = c.post("/rechnungen", files={"datei": (name, io.BytesIO(inhalt), "application/pdf")})
    assert antwort.status_code == 303, antwort.text
    return _nr(antwort, r"/entwuerfe/(\d+)")


def _booking_pdf(text: str = BOOKING) -> bytes:
    return textpdf.pdf_aus_text("Mail aus Gmail", text)


def _rechnung_pdf(anreise: str = "09.03.2027", abreise: str = "11.03.2027", betrag: str = "236,00") -> bytes:
    """Erfundene Hotelrechnung im Format, das der allgemeine Leser kennt."""
    text = (
        "Hotel Beispielhof\nRechnung\n"
        f"Rechnungsnummer: 4711 Anreise: {anreise}\n"
        f"Reservierungnummer: 1/1 Abreise: {abreise}\n"
        "Bezeichnung Menge Einzelpreis EUR Gesamtpreis EUR\n"
        f"Übernachtung 2 118,00 {betrag}\n"
        "City Tax 2 2,00 4,00\n"
    )
    return textpdf.pdf_aus_text("Rechnung", text)


def _formular_aus_entwurf(seite: str) -> dict[str, str]:
    """Liest die vorbelegten Felder des Entwurfsformulars (wie der Browser sie abschicken würde)."""
    werte: dict[str, str] = {}
    for name, wert in re.findall(r'<input[^>]*name="([^"]+)"[^>]*value="([^"]*)"', seite):
        if 'type="checkbox"' in seite.split(f'name="{name}"')[0][-200:] or name.startswith("pos_ok_"):
            continue
        werte.setdefault(name, wert.replace("&#39;", "'").replace("&amp;", "&").replace("&#34;", '"'))
    for name in re.findall(r'<input type="checkbox" name="([^"]+)" value="1"[^>]* checked', seite):
        werte[name] = "1"
    for name, inhalt in re.findall(r'<textarea name="([^"]+)"[^>]*>([^<]*)</textarea>', seite):
        werte[name] = inhalt
    for name, wert in re.findall(
        r'<select name="([^"]+)"[^>]*>(?:(?!</select>).)*?<option value="([^"]*)" selected', seite, re.S
    ):
        werte[name] = wert
    return werte


def _db(tmp_path: Path) -> sqlite3.Connection:
    return verbinde(tmp_path)


# --- Stand: gebucht oder abgerechnet ---------------------------------------------------------------------


def test_stand_standard_nach_datum(c: TestClient) -> None:
    vergangen = _woche(c)
    kuenftig = _woche(c, anreise="2027-01-12T07:30", abreise="2027-01-14T17:00")
    assert 'value="abgerechnet" selected' in c.get(f"/aufenthalte/{vergangen}").text
    assert 'value="gebucht" selected' in c.get(f"/aufenthalte/{kuenftig}").text
    # Neue Woche in der Zukunft: Formular schlägt „gebucht“ vor
    assert 'value="gebucht" selected' in c.get("/aufenthalte/neu?woche=2027-01-18").text


def test_gebuchte_woche_zaehlt_nicht_zur_steuer(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c, stand="gebucht")
    _position(c, nr, "uebernachtung", "200,00")
    jahr = c.get("/jahr/2026").text
    assert "Werbungskosten gesamt" in jahr
    assert "200,00 €" not in jahr
    assert "nur gebucht" in jahr  # Hinweis: Rechnung fehlt
    start = c.get("/?jahr=2026").text
    assert "vorläufig" in start  # Woche erscheint, aber gekennzeichnet
    assert "nur gebucht" in start
    woche = c.get(f"/aufenthalte/{nr}").text
    assert "zählt erst" in woche

    # Ist bezahlt: als abgerechnet übernehmen → zählt
    assert c.post(f"/aufenthalte/{nr}/abgerechnet").status_code == 303
    jahr = c.get("/jahr/2026").text
    assert "200,00 €" in jahr
    assert "nur gebucht" not in jahr


def test_kosten_geplant_heisst_gebucht(c: TestClient) -> None:
    # Vergangene Woche ohne Rechnung, aber gebucht: noch nicht bezahlt
    nr = _woche(c, stand="gebucht")
    _position(c, nr, "uebernachtung", "100,00")
    abgerechnet = _woche(c, anreise="2026-09-29T07:30", abreise="2026-10-01T17:00", stand="abgerechnet")
    _position(c, abgerechnet, "uebernachtung", "80,00")
    seite = c.get("/kosten?jahr=2026").text
    karten = re.findall(r'<div class="wert">([^<]+)</div>', seite)
    assert karten[:3] == ["180,00 €", "80,00 €", "100,00 €"]  # gesamt, bisher bezahlt, gebucht


def test_ungueltiger_stand_abgelehnt(c: TestClient) -> None:
    antwort = c.post("/aufenthalte", data=WOCHE | {"stand": "storniert"})
    assert antwort.status_code == 400
    assert "Stand" in antwort.text


# --- Buchungsbestätigung als Entwurf ----------------------------------------------------------------------


def test_buchung_wortlaut_stand_und_stornofrist(c: TestClient, tmp_path: Path) -> None:
    entwurf = _hochladen(c, _booking_pdf(), "Mail Buchung.pdf")
    seite = c.get(f"/entwuerfe/{entwurf}").text
    assert "Aus der Buchungsbestätigung" in seite
    assert "Buchung anlegen" in seite
    assert "Kosten laut Buchung (vorläufig)" in seite
    assert "Buchungsbestätigung verwerfen" in seite
    assert "Rechnung" not in re.sub(
        r"(Hotelrechnung|Rechnung kommt|Rechnung liegt|keine Rechnung)", "", seite
    )
    werte = _formular_aus_entwurf(seite)
    assert werte["stand"] == "gebucht"
    assert werte["storno_bis"] == "2027-03-07T23:59"

    nr = _nr(c.post("/aufenthalte", data=werte))
    db = _db(tmp_path)
    zeile = db.execute("SELECT stand, storno_bis FROM aufenthalt WHERE id = ?", (nr,)).fetchone()
    assert (zeile["stand"], zeile["storno_bis"]) == ("gebucht", "2027-03-07T23:59")
    beleg = db.execute("SELECT id, buchung FROM beleg WHERE aufenthalt_id = ?", (nr,)).fetchone()
    assert beleg["buchung"] == 1
    # Positionen merken sich ihren Beleg (damit die Rechnung genau sie ersetzen kann)
    assert {z["beleg_id"] for z in db.execute("SELECT beleg_id FROM belegposition")} == {beleg["id"]}
    db.close()

    woche = c.get(f"/aufenthalte/{nr}").text
    assert "Buchungsbestätigung" in woche
    assert "07.03.2027 23:59" in woche


def test_rechnung_ersetzt_buchung(c: TestClient, tmp_path: Path) -> None:
    entwurf = _hochladen(c, _booking_pdf(), "Mail Buchung.pdf")
    nr = _nr(c.post("/aufenthalte", data=_formular_aus_entwurf(c.get(f"/entwuerfe/{entwurf}").text)))
    _position(c, nr, "sonstiges", "3,00")  # von Hand, ohne Beleg: bleibt

    rechnung = _hochladen(c, _rechnung_pdf(), "Rechnung Hotel.pdf")
    seite = c.get(f"/entwuerfe/{rechnung}").text
    assert "Buchung durch Rechnung ersetzen" in seite
    assert "Woche mit Rechnung anlegen" in seite  # weiterhin möglich
    werte = _formular_aus_entwurf(seite)
    assert werte["ziel_woche"] == str(nr)
    antwort = c.post(f"/entwuerfe/{rechnung}/ersetzt-buchung", data=werte)
    assert antwort.status_code == 303, antwort.text

    db = _db(tmp_path)
    zeile = db.execute("SELECT stand, storno_bis FROM aufenthalt WHERE id = ?", (nr,)).fetchone()
    assert (zeile["stand"], zeile["storno_bis"]) == ("abgerechnet", None)  # Frist ohne Bedeutung
    positionen = sorted(
        (z["art"], z["betrag"])
        for z in db.execute("SELECT art, betrag FROM belegposition WHERE aufenthalt_id = ?", (nr,))
    )
    assert positionen == [("city_tax", "4.00"), ("sonstiges", "3.00"), ("uebernachtung", "236.00")]
    belege = sorted((z["buchung"], z["originalname"]) for z in db.execute("SELECT * FROM beleg"))
    assert belege == [(0, "Rechnung Hotel.pdf"), (1, "Mail Buchung.pdf")]  # Buchung bleibt als Nachweis
    assert db.execute("SELECT COUNT(*) FROM entwurf").fetchone()[0] == 0
    db.close()


def test_ersetzen_nur_mit_passender_woche(c: TestClient) -> None:
    nr = _woche(c)
    rechnung = _hochladen(c, _rechnung_pdf(), "Rechnung Hotel.pdf")
    antwort = c.post(
        f"/entwuerfe/{rechnung}/ersetzt-buchung", data={"ziel_woche": str(nr), "ersetzt": "alle"}
    )
    assert antwort.status_code == 400
    assert "keine Buchung" in antwort.text
    antwort = c.post(f"/entwuerfe/{rechnung}/ersetzt-buchung", data={"ziel_woche": "999"})
    assert antwort.status_code == 400


def test_zweite_buchung_verlaengert_die_woche(c: TestClient, tmp_path: Path) -> None:
    # Erste Nacht Di–Mi, zweite Nacht Mi–Do in einem anderen Hotel: eine Woche Di–Do
    erste = _woche(c, anreise="2027-03-09T07:30", abreise="2027-03-10T17:00", stand="gebucht")
    _position(c, erste, "uebernachtung", "60,00")
    zweite = BOOKING.replace("9. März 2027", "10. März 2027").replace("11. März 2027", "11. März 2027")
    entwurf = _hochladen(c, _booking_pdf(zweite), "Mail Buchung 2.pdf")
    seite = c.get(f"/entwuerfe/{entwurf}").text
    werte = _formular_aus_entwurf(seite)
    assert werte["ziel_woche"] == str(erste)
    assert werte.get("erweitern") == "1"  # bei Buchungen vorausgewählt
    antwort = c.post(f"/entwuerfe/{entwurf}/zu-woche", data=werte)
    assert antwort.status_code == 303, antwort.text
    db = _db(tmp_path)
    zeile = db.execute("SELECT anreise, abreise FROM aufenthalt WHERE id = ?", (erste,)).fetchone()
    assert (zeile["anreise"], zeile["abreise"][:10]) == ("2027-03-09T07:30", "2027-03-11")
    assert db.execute("SELECT COUNT(*) FROM aufenthalt").fetchone()[0] == 1
    db.close()


def test_erweitern_nicht_in_andere_woche(c: TestClient) -> None:
    erste = _woche(c, anreise="2027-03-09T07:30", abreise="2027-03-10T17:00", stand="gebucht")
    _woche(c, anreise="2027-03-11T07:30", abreise="2027-03-12T17:00", stand="gebucht")
    entwurf = _hochladen(c, _booking_pdf(), "Mail Buchung.pdf")  # 09.–11.03.
    werte = _formular_aus_entwurf(c.get(f"/entwuerfe/{entwurf}").text)
    werte |= {"ziel_woche": str(erste), "erweitern": "1", "abreise": "2027-03-11T18:00"}
    antwort = c.post(f"/entwuerfe/{entwurf}/zu-woche", data=werte)
    assert antwort.status_code == 400
    assert "überschneidet" in antwort.text


# --- Stornieren -----------------------------------------------------------------------------------------


def test_stornieren_nur_gebuchte_woche(c: TestClient, tmp_path: Path) -> None:
    abgerechnet = _woche(c)
    assert c.post(f"/aufenthalte/{abgerechnet}/storniert", data={"bestaetigt": "1"}).status_code == 400
    entwurf = _hochladen(c, _booking_pdf(), "Mail Buchung.pdf")
    nr = _nr(c.post("/aufenthalte", data=_formular_aus_entwurf(c.get(f"/entwuerfe/{entwurf}").text)))
    assert "Storniert" in c.get(f"/aufenthalte/{nr}").text
    assert c.post(f"/aufenthalte/{nr}/storniert", data={}).status_code == 400  # ohne Häkchen
    antwort = c.post(f"/aufenthalte/{nr}/storniert", data={"bestaetigt": "1"})
    assert antwort.status_code == 303
    assert "/planung" in antwort.headers["location"]
    db = _db(tmp_path)
    assert db.execute("SELECT COUNT(*) FROM aufenthalt WHERE id = ?", (nr,)).fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM beleg").fetchone()[0] == 0
    db.close()
    assert not list((tmp_path / "belege").rglob("*.pdf"))


def test_planung_zeigt_stornofrist(c: TestClient) -> None:
    _grunddaten(c)
    _woche(
        c,
        anreise="2026-12-22T07:30",
        abreise="2026-12-23T17:00",
        stand="gebucht",
        storno_bis="2026-12-18T18:00",
        unterkunft="Hotel Frist",
    )
    seite = c.get("/planung?ansicht=liste&monate=3").text
    assert "Storno bis 18.12.2026 18:00" in seite
    assert "noch 4 Tage" in seite
    assert 'class="storno bald"' in seite
    start = c.get("/?jahr=2026").text
    assert "Stornofrist" in start


def test_planung_unterscheidet_gebucht_und_abgerechnet(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c, anreise="2026-12-08T07:30", abreise="2026-12-10T17:00", stand="abgerechnet")
    _position(c, nr, "uebernachtung", "100")
    _woche(c, anreise="2026-12-15T07:30", abreise="2026-12-17T17:00", stand="gebucht")
    seite = c.get("/planung?ansicht=liste&monate=3").text
    assert "abgerechnet: 1" in seite
    assert "gebucht: 1" in seite


# --- Prüfungen: Grunddaten, BahnCard, Wochenbereich ------------------------------------------------------


def test_grunddaten_unvollstaendig_wird_gemeldet(c: TestClient) -> None:
    _grunddaten(c, wohnort="", arbeitsort="")
    _woche(c)
    for seite in (c.get("/?jahr=2026").text, c.get("/jahr/2026").text):
        assert "Grunddaten unvollständig" in seite
        assert "Ort des eigenen Hausstands" in seite and "Beschäftigungsort" in seite
    _grunddaten(c)
    assert "Grunddaten unvollständig" not in c.get("/jahr/2026").text


def test_bahncard_fehlt_oder_variante_pruefen(c: TestClient) -> None:
    _grunddaten(c)
    _woche(c)
    assert "Keine BahnCard" in c.get("/jahr/2026").text
    karte = {
        "bezeichnung": "BahnCard 100",
        "zahlungsdatum": "2026-10-31",
        "preis": "4.899,00",
        "versteuert": "1",
    }
    assert c.post("/bahncard", data=karte).status_code == 303
    jahr = c.get("/jahr/2026").text
    assert "Keine BahnCard" not in jahr
    assert "Kartenpreis 4.899,00 € ist höher" in jahr  # Variante Pauschalen gewählt
    _grunddaten(c, fahrtkostenvariante="bahncard")
    assert "ist höher" not in c.get("/jahr/2026").text
    assert "Keine BahnCard" not in c.get("/jahr/2027").text  # Karte vom Oktober gilt ins Folgejahr


def test_wochenbereich_auf_einmal_bestaetigen(c: TestClient, tmp_path: Path) -> None:
    _grunddaten(c)
    _woche(c, anreise="2026-10-13T07:30", abreise="2026-10-15T17:00")  # KW 42 belegt
    seite = c.get("/?jahr=2026").text
    assert "<details" in seite and "Kalenderwochen ohne Aufenthalt" in seite
    antwort = c.post(
        "/wochen/bestaetigen", data={"von": "2026-10-05", "bis": "2026-10-26", "grund": "Urlaub <a>"}
    )
    assert antwort.status_code == 303
    db = _db(tmp_path)
    montage = [z["montag"] for z in db.execute("SELECT montag FROM woche_bestaetigt ORDER BY montag")]
    db.close()
    assert montage == ["2026-10-05", "2026-10-19", "2026-10-26"]  # KW 42 hat einen Aufenthalt
    for falsch in (
        {"von": "2026-10-06", "bis": "2026-10-26"},  # kein Montag
        {"von": "2026-10-26", "bis": "2026-10-05"},  # verkehrt herum
        {"von": "2026-01-05", "bis": "2027-06-28"},  # zu lang
    ):
        assert c.post("/wochen/bestaetigen", data=falsch | {"grund": ""}).status_code == 400


# --- Eingang ------------------------------------------------------------------------------------------


def test_eingang_sammelt_offenes(c: TestClient) -> None:
    _grunddaten(c)
    _hochladen(c, _booking_pdf(), "Mail Buchung.pdf")
    _hochladen(c, _rechnung_pdf(), "Rechnung <x>.pdf")
    _woche(c, stand="gebucht")  # vorbei, Rechnung fehlt
    _woche(
        c,
        anreise="2026-12-22T07:30",
        abreise="2026-12-23T17:00",
        stand="gebucht",
        storno_bis="2026-12-18T18:00",
    )
    seite = c.get("/eingang").text
    assert "Mail Buchung.pdf" in seite and "Rechnung &lt;x&gt;.pdf" in seite
    assert "Rechnung fehlt" in seite
    assert "Storno bis 18.12.2026 18:00" in seite
    assert "/gmail" in seite and "/drive" in seite
    # Hauptmenü: Eingang statt Drive und Gmail
    menue = re.search(r'<nav class="haupt".*?</nav>', seite, re.S)
    assert menue
    assert ">Eingang<" in menue.group(0)
    assert ">Drive<" not in menue.group(0) and ">Gmail<" not in menue.group(0)
    assert "Eingang" in c.get("/").text


def test_eingang_leer(c: TestClient) -> None:
    assert "Nichts offen" in c.get("/eingang").text


# --- Datenübernahme (Schema 7) ----------------------------------------------------------------------------


def test_migration_setzt_kuenftige_wochen_auf_gebucht(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "reisekosten.sqlite3")
    for nummer, skript in enumerate(SCHEMA_VERSIONEN[:6], start=1):
        db.executescript(f"BEGIN; {skript} PRAGMA user_version = {nummer}; COMMIT;")
    db.executescript(
        "INSERT INTO aufenthalt (id, anreise, abreise, notiz) VALUES"
        " (1, '2020-01-07T07:00', '2020-01-09T18:00', ''),"
        " (2, '2099-02-23T07:00', '2099-02-24T18:00',"
        "  'Booking.com 123 – kostenlos stornierbar bis 20.02.2099 23:59'),"
        " (3, '2099-03-03T07:00', '2099-03-04T18:00', 'stornierbar bis 99.99.2099 xx');"
        "INSERT INTO beleg (aufenthalt_id, datei, originalname, typ, groesse, hochgeladen) VALUES"
        " (2, 'belege/2099/a.pdf', 'Mail 2026-12-01 Buchung.pdf', 'application/pdf', 1, 'x'),"
        " (1, 'belege/2020/b.pdf', 'Mail 2020-01-01 Rechnung.pdf', 'application/pdf', 1, 'x');"
        "INSERT INTO belegposition (aufenthalt_id, art, betrag) VALUES (2, 'uebernachtung', '57.51');"
    )
    db.close()
    mit_konto(tmp_path)  # migriert auf die neueste Version
    db = _db(tmp_path)
    zeilen = {z["id"]: (z["stand"], z["storno_bis"]) for z in db.execute("SELECT * FROM aufenthalt")}
    assert zeilen == {
        1: ("abgerechnet", None),
        2: ("gebucht", "2099-02-20T23:59"),
        3: ("gebucht", None),  # kaputte Frist wird nicht übernommen
    }
    assert {z["aufenthalt_id"]: z["buchung"] for z in db.execute("SELECT * FROM beleg")} == {2: 1, 1: 0}
    beleg2 = db.execute("SELECT id FROM beleg WHERE aufenthalt_id = 2").fetchone()["id"]
    assert db.execute("SELECT beleg_id FROM belegposition").fetchone()["beleg_id"] == beleg2
    db.close()
