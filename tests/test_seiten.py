"""Fachliche Seiten über den Testclient: Anmeldepflicht, Eingaben, Belege, Steuerjahr, Export."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from reisekosten import belege, drive_routen, gmail_routen, pwa, routen, seiten, system_routen
from reisekosten.app import innere_app
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto
from tests.testdaten import GEMEINE_TEXTE

# Erfundene Belege (BL-02): nur Signaturen echter Formate, keine echten Inhalte
PDF = b"%PDF-1.4\n% erfundener Testbeleg\n%%EOF\n"
PNG = pwa.icon_png(16)

IBIS_WOCHE = {
    "anreise": "2026-09-21T07:30",
    "abreise": "2026-09-24T17:00",
    "unterkunft": "Hotel Test",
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


def _woche(c: TestClient, **anders: str) -> int:
    antwort = c.post("/aufenthalte", data=IBIS_WOCHE | anders)
    assert antwort.status_code == 303, antwort.text
    treffer = re.search(r"/aufenthalte/(\d+)$", antwort.headers["location"])
    assert treffer
    return int(treffer.group(1))


def _ibis(c: TestClient, nr: int) -> None:
    for art, betrag in (("uebernachtung", "166,95"), ("fruehstueck", "40,50"), ("city_tax", "6,00")):
        assert c.post(f"/aufenthalte/{nr}/positionen", data={"art": art, "betrag": betrag}).status_code == 303


# --- Anmeldepflicht ---------------------------------------------------------------------------------


def _fachrouten() -> list[tuple[str, str]]:
    return [
        (
            methode,
            r.path.replace("{aufenthalt_id}", "1")
            .replace("{position_id}", "1")
            .replace("{beleg_id}", "1")
            .replace("{bahncard_id}", "1")
            .replace("{jahr}", "2026")
            .replace("{entwurf_id}", "1")
            .replace("{datei_id}", "datei_id-123456")
            .replace("{montag}", "2026-09-28")
            .replace("{anhang_id}", "0123456789abcdef:1")
            .replace("{nachricht_id}", "0123456789abcdef")
            .replace("{kennung}", "0123456789abcdef")
            .replace("{monat}", "2026-10"),
        )
        for r in [
            *routen.router.routes,
            *drive_routen.router.routes,
            *system_routen.router.routes,
            *gmail_routen.router.routes,
        ]
        if isinstance(r, APIRoute)
        for methode in sorted(r.methods or ())
    ]


def test_alle_fachrouten_erfasst() -> None:
    assert len(_fachrouten()) == 62  # neue Route? Hier bewusst erhöhen.
    # Ohne Anmeldung erreichbar ist nur der Rückruf von Google (geschützt durch state und PKCE).
    assert [
        (sorted(r.methods or ()), r.path) for r in gmail_routen.oeffentlich.routes if isinstance(r, APIRoute)
    ] == [(["GET"], "/gmail/rueckruf")]


@pytest.mark.parametrize(("methode", "pfad"), _fachrouten())
def test_ohne_anmeldung_nur_weiterleitung(app: FastAPI, methode: str, pfad: str) -> None:
    antwort = client(app).request(methode, pfad, data={"x": "1"} if methode == "POST" else None)
    assert antwort.status_code == 303
    assert antwort.headers["location"] == "/reisekosten/anmelden"


def test_oeffentlich_nur_pwa_und_statisches(app: FastAPI) -> None:
    c = client(app)
    manifest = c.get("/manifest.webmanifest")
    assert manifest.json()["scope"] == "/reisekosten/"
    assert manifest.json()["start_url"] == "/reisekosten/"
    assert "/reisekosten/statisch/stil.css" in c.get("/sw.js").text
    assert c.get("/statisch/stil.css").status_code == 200
    assert c.get("/statisch/app.js").status_code == 200
    assert c.get("/statisch/../app.py").status_code == 404
    for groesse in (192, 512):
        png = c.get(f"/icon-{groesse}.png").content
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        assert int.from_bytes(png[16:20]) == groesse


# --- Grunddaten und Wochen --------------------------------------------------------------------------


def test_grunddaten_speichern_und_anzeigen(c: TestClient) -> None:
    assert "Grunddaten unvollständig" in c.get("/").text
    _grunddaten(c)
    seite = c.get("/grunddaten").text
    assert 'value="2026-09-15"' in seite
    assert "Verpflegung bis 14.12.2026" in seite
    assert "Grunddaten unvollständig" not in c.get("/").text


@pytest.mark.parametrize(
    "falsch",
    [
        {"km_familienheimfahrt": "-3"},
        {"dhf_beginn": "2026-02-30"},
        {"fahrtkostenvariante": "beides"},
        {"wohnort": "x" * 101},
    ],
)
def test_grunddaten_fehler_behalten_eingaben(c: TestClient, falsch: dict[str, str]) -> None:
    daten = {
        "dhf_beginn": "2026-09-15",
        "wohnort": "Wo'hn\"ort",
        "arbeitsort": "",
        "km_familienheimfahrt": "390",
        "km_arbeitsweg": "",
        "fahrtkostenvariante": "pauschalen",
    } | falsch
    antwort = c.post("/grunddaten", data=daten)
    assert antwort.status_code == 400
    assert 'role="alert"' in antwort.text
    assert 'value="Wo&#39;hn&#34;ort"' in antwort.text or len(daten["wohnort"]) > 100


def test_ibis_woche_ergebnis(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c)
    _ibis(c, nr)
    seite = c.get(f"/aufenthalte/{nr}").text
    assert "Mo 21.09.2026 – Do 24.09.2026" in seite
    assert seite.count("Verpflegung An-/Abreisetag") == 2
    assert "172,95 €" in seite  # Unterkunft ohne Frühstück, mit City Tax
    assert "148,20 €" in seite  # Familienheimfahrt 390 km
    jahr = c.get("/jahr/2026").text
    assert "84,00 €" in jahr
    assert "172,95 €" in jahr
    assert "Hotel Test" in c.get("/?jahr=2026").text


def test_neue_woche_schlaegt_folgewoche_vor(c: TestClient) -> None:
    _woche(c, unterkunft="Stammhotel")
    seite = c.get("/aufenthalte/neu").text
    assert 'value="2026-09-28T07:30"' in seite
    assert 'value="Stammhotel"' in seite


@pytest.mark.parametrize(
    ("falsch", "meldung"),
    [
        ({"abreise": "2026-09-21T23:00"}, "Abreise muss nach dem Anreisetag"),
        ({"abreise": "2026-09-20T23:00"}, "Abreise muss nach dem Anreisetag"),
        ({"anreise": ""}, "Anreise: bitte Datum und Uhrzeit"),
        ({"buerotage": "9"}, "Bürotage müssen zwischen"),
        ({"erstattung": "-5"}, "Erstattung: Betrag zwischen"),
        ({"abreise": "2026-12-24T10:00"}, "höchstens 60 Tage"),
    ],
)
def test_woche_ungueltig(c: TestClient, falsch: dict[str, str], meldung: str) -> None:
    antwort = c.post("/aufenthalte", data=IBIS_WOCHE | falsch)
    assert antwort.status_code == 400
    assert meldung in antwort.text
    assert "Noch keine Aufenthalte" in c.get("/?jahr=2026").text


def test_gemeine_texte_werden_maskiert(c: TestClient) -> None:
    for i, text in enumerate(GEMEINE_TEXTE):  # je Text eine eigene Woche (keine Überschneidung)
        an = datetime.fromisoformat("2026-09-21T07:30") + timedelta(weeks=i)
        zeiten = {"anreise": f"{an:%Y-%m-%dT%H:%M}", "abreise": f"{an + timedelta(days=3):%Y-%m-%dT%H:%M}"}
        nr = _woche(c, unterkunft=text[:150] + "<b>x</b>", notiz=text[:400], **zeiten)
        seite = c.get(f"/aufenthalte/{nr}").text
        assert "<b>x</b>" not in seite
        assert c.get("/jahr/2026").status_code == 200


def test_woche_aendern_und_loeschen(c: TestClient, tmp_path: Path) -> None:
    nr = _woche(c)
    assert c.post(f"/aufenthalte/{nr}", data=IBIS_WOCHE | {"unterkunft": "Anderes Hotel"}).status_code == 303
    assert "Anderes Hotel" in c.get(f"/aufenthalte/{nr}").text
    c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("r.pdf", PDF, "application/pdf")})
    datei = next((tmp_path / "belege").rglob("*.pdf"))
    assert c.post(f"/aufenthalte/{nr}/loeschen", data={}).status_code == 400  # ohne Häkchen
    assert c.post(f"/aufenthalte/{nr}/loeschen", data={"bestaetigt": "1"}).status_code == 303
    assert c.get(f"/aufenthalte/{nr}").status_code == 404
    assert not datei.exists()


def test_position_inkl_fruehstueck_naechte_automatisch(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c)
    c.post(f"/aufenthalte/{nr}/positionen", data={"art": "uebernachtung_inkl_fruehstueck", "betrag": "300"})
    assert "(3 Nächte)" in c.get(f"/aufenthalte/{nr}").text
    assert "283,20 €" in c.get(f"/aufenthalte/{nr}").text  # 300 − 3 × 5,60 (UK-02)
    assert c.post(f"/aufenthalte/{nr}/positionen", data={"art": "erfunden", "betrag": "1"}).status_code == 400


# --- Belege -----------------------------------------------------------------------------------------


def test_beleg_hochladen_und_abrufen(c: TestClient, tmp_path: Path) -> None:
    """UK-05: mehrere Belege je Aufenthalt."""
    nr = _woche(c)
    antwort = c.post(
        f"/aufenthalte/{nr}/belege",
        files=[
            ("dateien", ("Rechnung ibis'%_;.pdf", PDF, "application/pdf")),
            ("dateien", ("foto.png", PNG, "image/png")),
        ],
    )
    assert antwort.status_code == 303
    dateien = sorted(
        p.relative_to(tmp_path).as_posix() for p in (tmp_path / "belege").rglob("*") if p.is_file()
    )
    assert len(dateien) == 2
    assert all(re.fullmatch(r"belege/2026/[0-9a-f]{32}\.(pdf|png)", d) for d in dateien)
    assert all((tmp_path / d).stat().st_mode & 0o777 == 0o600 for d in dateien)
    beleg = c.get("/belege/1")
    assert beleg.content == PDF
    assert beleg.headers["content-type"] == "application/pdf"
    assert "sandbox" in beleg.headers["content-security-policy"]
    assert beleg.headers["content-disposition"].startswith("inline")
    # sprechender Name wie im ZIP (KW der Anreise, Zeitraum, Art, Unterkunft), nicht der Originalname
    assert beleg.headers["content-disposition"] == (
        'inline; filename="2026-KW39_2026-09-21_bis_09-24_Rechnung_Hotel-Test.pdf"'
    )
    assert "Rechnung_Hotel-Test_2.png" in c.get("/belege/2").headers["content-disposition"]


@pytest.mark.parametrize(
    "inhalt", [b"MZ\x90\x00 ausfuehrbar", b"<html><script>alert(1)</script>", b"", b"%PD"]
)
def test_beleg_falscher_typ_abgelehnt(c: TestClient, tmp_path: Path, inhalt: bytes) -> None:
    nr = _woche(c)
    antwort = c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("echt.pdf", inhalt, "application/pdf")})
    assert antwort.status_code == 400
    assert "Nur PDF, JPEG, PNG" in antwort.text
    assert not list((tmp_path / "belege").rglob("*.*")) if (tmp_path / "belege").exists() else True


def test_beleg_zu_gross_hinterlaesst_nichts(
    c: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(belege, "MAX_GROESSE", 1000)
    nr = _woche(c)
    antwort = c.post(
        f"/aufenthalte/{nr}/belege", files={"dateien": ("gross.pdf", PDF + b"x" * 5000, "application/pdf")}
    )
    assert antwort.status_code == 400
    assert "größer als" in antwort.text
    assert not [p for p in (tmp_path / "belege").rglob("*") if p.is_file()]


def test_beleg_ohne_datei(c: TestClient) -> None:
    nr = _woche(c)
    assert c.post(f"/aufenthalte/{nr}/belege", data={"x": "1"}).status_code == 400


def test_beleg_loeschen(c: TestClient, tmp_path: Path) -> None:
    nr = _woche(c)
    c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("r.pdf", PDF, "application/pdf")})
    datei = next((tmp_path / "belege").rglob("*.pdf"))
    assert c.post("/belege/1/loeschen").status_code == 303
    assert not datei.exists()
    assert c.get("/belege/1").status_code == 404


def test_belegpfad_nur_unter_belege(tmp_path: Path) -> None:
    with pytest.raises(belege.BelegAbgelehnt):
        belege.pfad(tmp_path, "../reisekosten.sqlite3")
    with pytest.raises(belege.BelegAbgelehnt):
        belege.pfad(tmp_path, "reisekosten.sqlite3")


def test_fehlende_belegdatei(c: TestClient, tmp_path: Path) -> None:
    nr = _woche(c)
    c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("r.pdf", PDF, "application/pdf")})
    next((tmp_path / "belege").rglob("*.pdf")).unlink()
    assert c.get("/belege/1").status_code == 404


# --- BahnCard ---------------------------------------------------------------------------------------


def test_bahncard_variante(c: TestClient) -> None:
    _grunddaten(c)
    _woche(c, vergleichspreis="250,00")
    karte = {
        "bezeichnung": "BahnCard 100",
        "zahlungsdatum": "2026-10-31",
        "preis": "4.899,00",
        "versteuert": "1",
    }
    assert c.post("/bahncard", data=karte).status_code == 303
    seite = c.get("/bahncard").text
    assert "4.899,00 €" in seite
    assert re.search(r'symbol warn"[^>]*>.*?</svg> 5,1 %', seite)  # 250 von 4.899 € (BC-03), deutsches Komma
    assert "5.1 %" not in seite
    pauschal = c.get("/jahr/2026").text
    assert "BahnCard statt Pauschalen" not in pauschal
    _grunddaten(c, fahrtkostenvariante="bahncard")
    mit_karte = c.get("/jahr/2026").text
    assert "BahnCard statt Pauschalen" in mit_karte
    assert "Tatsächliche Kosten öffentliche Verkehrsmittel" in mit_karte
    assert c.post("/bahncard", data=karte | {"preis": "abc"}).status_code == 400
    assert c.post("/bahncard/1/loeschen", data={"bestaetigt": "1"}).status_code == 303
    assert "Noch keine Karte" in c.get("/bahncard").text


# --- Steuerjahr und Export --------------------------------------------------------------------------


def test_export_zip(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c, unterkunft='=HYPERLINK("x")')
    _ibis(c, nr)
    c.post(f"/aufenthalte/{nr}/belege", files={"dateien": ("Rechnung.pdf", PDF, "application/pdf")})
    antwort = c.get("/jahr/2026/export.zip")
    assert antwort.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(antwort.content)) as z:
        namen = z.namelist()
        assert namen[:2] == ["aufstellung.html", "aufstellung.csv"]
        beleg = (
            "1_Doppelte-Haushaltsfuehrung/Unterkunft/2026-KW39_2026-09-21_bis_09-24_Rechnung_HYPERLINK-x.pdf"
        )
        assert namen[2:] == [beleg]
        assert z.read(beleg) == PDF
        html = z.read("aufstellung.html").decode()
        assert "<style>" in html and "/reisekosten/" not in html  # eigenständig
        assert f'href="{beleg}"' in html
        csv = z.read("aufstellung.csv").decode("utf-8-sig")
    assert "'=HYPERLINK" in csv  # keine Formel beim Öffnen
    wiso = c.get("/jahr/2026").text  # Feldnamen wie im WISO-Dialog „Familienheimfahrten und Telefonate“
    assert "Tatsächlich durchgeführte Heimfahrten" in wiso
    assert "Tatsächlich durchgeführte Telefonate mit der Familie" in wiso
    assert "Flug- und Fährkosten" in wiso
    zeilen = csv.splitlines()
    assert zeilen[-1].endswith(";407,43")  # 84 + 172,95 + 148,20 + 3 × 0,76
    betraege = [z.rsplit(";", 1)[1] for z in zeilen[1:-1]]
    assert sum(float(b.replace(",", ".")) for b in betraege) == pytest.approx(407.43)


def test_jahr_ohne_saetze(c: TestClient) -> None:
    seite = c.get("/jahr/2031")
    assert seite.status_code == 404
    assert "2031" in seite.text
    assert c.get("/jahr/1800").status_code == 404
    assert "2031" in c.get("/?jahr=2031").text


def test_aufstellung_druckbar(c: TestClient) -> None:
    seite = c.get("/jahr/2026").text
    assert "data-drucken" in seite
    assert "1. Doppelte Haushaltsführung" in seite
    assert "2. Wege zur Arbeit" in seite
    assert "3. Reisekosten" in seite


def test_seiten_ohne_inline_skripte(c: TestClient) -> None:
    """CSP verbietet Inline-Skripte/-Stile: keine <script> ohne src, keine style-Attribute."""
    _grunddaten(c)
    nr = _woche(c)
    for pfad in (
        "/",
        "/grunddaten",
        "/aufenthalte/neu",
        f"/aufenthalte/{nr}",
        "/bahncard",
        "/jahr/2026",
        "/anmelden",
    ):
        html = c.get(pfad).text
        assert "<script>" not in html
        assert " style=" not in html
        assert "<style" not in html


def test_innere_app_hat_statische_dateien(app: FastAPI) -> None:
    namen = {getattr(r, "name", "") for r in innere_app(app).routes}
    assert "statisch" in namen


def test_ueberschneidende_woche_wird_abgelehnt(c: TestClient) -> None:
    erste = _woche(c)
    antwort = c.post(
        "/aufenthalte", data=IBIS_WOCHE | {"anreise": "2026-09-23T07:00", "abreise": "2026-09-25T18:00"}
    )
    assert antwort.status_code == 400
    assert "überschneidet sich" in antwort.text and "Mo 21.09.2026" in antwort.text
    zweite = _woche(c, anreise="2026-09-24T17:00", abreise="2026-09-25T18:00")  # direkt danach: erlaubt
    antwort = c.post(f"/aufenthalte/{zweite}", data=IBIS_WOCHE | {"anreise": "2026-09-24T12:00"})
    assert antwort.status_code == 400  # auch beim Ändern
    assert c.post(f"/aufenthalte/{erste}", data=IBIS_WOCHE | {"unterkunft": "Neu"}).status_code == 303


def test_fehlende_wochen_bestaetigen(c: TestClient, app: FastAPI) -> None:
    from tests.hilfen import StellbareUhr

    innere_app(app).state.uhr = StellbareUhr(datetime.fromisoformat("2026-10-07T09:00+00:00"))
    _grunddaten(c)
    _woche(c)  # KW 39; fehlend: KW 38 (14.09.) und KW 40 (28.09.)
    start = c.get("/?jahr=2026").text
    assert "KW 38" in start and "KW 40" in start and "Stimmt so" in start
    assert "2 Kalenderwoche(n) ohne Aufenthalt" in c.get("/jahr/2026").text
    antwort = c.post("/wochen/2026-09-28/bestaetigen", data={"grund": "Urlaub <b>x</b>"})
    assert antwort.status_code == 303
    start = c.get("/?jahr=2026").text
    assert "KW 40" in start and "Urlaub &lt;b&gt;x&lt;/b&gt;" in start  # bestätigt, mit Grund
    assert "1 Kalenderwoche(n) ohne Aufenthalt" in c.get("/jahr/2026").text
    assert c.post("/wochen/2026-09-29/bestaetigen", data={"grund": ""}).status_code == 400  # kein Montag
    assert c.post("/wochen/kaputt/bestaetigen", data={"grund": ""}).status_code == 400
    assert c.post("/wochen/2026-09-28/zuruecknehmen").status_code == 303
    assert "2 Kalenderwoche(n) ohne Aufenthalt" in c.get("/jahr/2026").text


def test_vorhandene_ueberschneidung_wird_gewarnt(c: TestClient, tmp_path: Path) -> None:
    from reisekosten.datenbank import verbinde
    from reisekosten.speicher import lade_aufenthalt, speichere_aufenthalt

    nr = _woche(c)
    db = verbinde(tmp_path)  # Altbestand von vor der Prüfung: direkt in der Datenbank
    try:
        a = lade_aufenthalt(db, nr)
        assert a is not None
        speichere_aufenthalt(db, replace(a, id=0))
    finally:
        db.close()
    assert "überschneiden sich" in c.get("/?jahr=2026").text
    assert "überschneiden sich" in c.get("/jahr/2026").text


# --- Kostenübersicht (nur Gezahltes) -------------------------------------------------------------------


def test_kostenseite_wochen_monate_und_geplant(c: TestClient) -> None:
    nr = _woche(c, unterkunft="Hotel <\"Ä&%'_;>")
    _ibis(c, nr)  # 166,95 + 40,50 + 6,00 = 213,45 für 3 Nächte
    geplant = _woche(c, anreise="2026-12-22T07:30", abreise="2026-12-24T17:00")  # Uhr steht auf 14.12.2026
    assert (
        c.post(
            f"/aufenthalte/{geplant}/positionen", data={"art": "uebernachtung", "betrag": "150"}
        ).status_code
        == 303
    )

    seite = c.get("/kosten?jahr=2026")
    assert seite.status_code == 200
    text = seite.text
    assert "Hotel &lt;&#34;Ä&amp;%&#39;_;&gt;" in text
    assert "213,45 €" in text and "55,65 €" in text  # Zimmer je Nacht 166,95 / 3
    assert "71,15 €" in text  # alles je Nacht 213,45 / 3
    assert "September 2026" in text and "Dezember 2026" in text
    assert "geplant" in text.lower() and "150,00 €" in text
    assert "363,45 €" in text  # Jahr gesamt
    assert "Verpflegung" not in text  # keine Steuerwerte


def test_kostenseite_leer_und_ungueltiges_jahr(c: TestClient) -> None:
    assert "Noch keine Wochen" in c.get("/kosten?jahr=2026").text
    assert c.get("/kosten?jahr=1999").status_code == 404
    assert c.get("/kosten?jahr=abc").status_code == 422


# --- Planung über mehrere Monate (Uhr steht auf Mo 14.12.2026) --------------------------------------------


def test_planung_zeigt_status_und_urlaub_im_voraus(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c, anreise="2026-12-15T07:30", abreise="2026-12-17T17:00", unterkunft="Hotel <Plan>")
    assert (
        c.post(f"/aufenthalte/{nr}/positionen", data={"art": "uebernachtung", "betrag": "150"}).status_code
        == 303
    )
    _woche(c, anreise="2026-12-22T07:30", abreise="2026-12-24T17:00")

    antwort = c.post(
        "/wochen/2027-01-04/bestaetigen", data={"grund": "Urlaub <Ski>", "zurueck": "planung", "monate": "3"}
    )
    assert antwort.status_code == 303
    assert antwort.headers["location"] == "/reisekosten/planung?ansicht=liste&monate=3#w-2027-01-04"

    text = c.get("/planung?monate=3&ansicht=liste").text
    assert "Hotel &lt;Plan&gt;" in text and "150,00 €" in text
    assert "ohne Preis" in text
    assert "Urlaub &lt;Ski&gt;" in text
    assert 'id="w-2027-01-11"' in text and "/aufenthalte/neu?woche=2027-01-11" in text  # fehlt
    assert "Dezember 2026" in text and "Februar 2027" in text and "März 2027" not in text

    zurueck = c.post("/wochen/2027-01-04/zuruecknehmen", data={"zurueck": "planung", "monate": "3"})
    assert zurueck.headers["location"] == "/reisekosten/planung?ansicht=liste&monate=3#w-2027-01-04"
    assert "Urlaub &lt;Ski&gt;" not in c.get("/planung?monate=3&ansicht=liste").text


def test_planung_rueckweg_nur_erlaubte_werte(c: TestClient) -> None:
    for daten in ({"zurueck": "https://boese.example"}, {"zurueck": "planung", "monate": "7"}, {}):
        antwort = c.post("/wochen/2027-01-04/bestaetigen", data={"grund": "", **daten})
        ort = antwort.headers["location"]
        assert ort in (
            "/reisekosten/?jahr=2027#pruefung",
            "/reisekosten/planung?ansicht=liste&monate=6#w-2027-01-04",
        ), ort
    assert c.get("/planung?monate=7").status_code == 404
    assert c.get("/planung").status_code == 200


def test_neue_woche_aus_planung_vorbelegt(c: TestClient) -> None:
    _woche(c, anreise="2026-12-15T06:45", abreise="2026-12-17T18:10")
    seite = c.get("/aufenthalte/neu?woche=2027-01-11").text
    assert 'value="2027-01-12T06:45"' in seite and 'value="2027-01-14T18:10"' in seite  # Di–Do wie zuletzt
    assert c.get("/aufenthalte/neu?woche=2027-01-12").status_code == 400  # kein Montag
    assert c.get("/aufenthalte/neu?woche=abc").status_code == 400


def test_planung_kalenderansicht(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c, anreise="2026-12-15T07:30", abreise="2026-12-17T17:00", unterkunft="Hotel <Kal>")
    assert (
        c.post(f"/aufenthalte/{nr}/positionen", data={"art": "uebernachtung", "betrag": "150"}).status_code
        == 303
    )
    assert c.post("/wochen/2026-12-21/bestaetigen", data={"grund": "Urlaub"}).status_code == 303

    text = c.get("/planung").text  # Standard: Kalender
    assert 'class="kalender"' in text
    assert "Hotel &lt;Kal&gt;" in text and f"/aufenthalte/{nr}" in text
    assert "balken gebucht von-1 bis-3" in text  # Di–Do
    assert "style=" not in text  # CSP erlaubt keine Inline-Styles
    assert "Urlaub" in text
    assert "/planung?ansicht=liste&amp;monate=6#w-2026-11-30" in text  # fehlende Woche → Liste
    assert 'class="tag heute sp-0"' in text  # Mo 14.12.2026
    assert c.get("/planung?ansicht=liste").status_code == 200
    assert c.get("/planung?ansicht=karte").status_code == 404


def test_service_worker_version_folgt_den_statischen_dateien(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sonst behält die installierte App nach einem Update alte CSS/JS-Dateien (Cache-first)."""
    c = client(app)
    vorher = c.get("/sw.js").text
    assert vorher == c.get("/sw.js").text  # stabil, solange sich nichts ändert
    original = seiten.statische_datei
    monkeypatch.setattr(pwa, "statische_datei", lambda name: original(name) + "/* geändert */")
    pwa.statisch_version.cache_clear()
    nachher = c.get("/sw.js").text
    pwa.statisch_version.cache_clear()
    assert vorher != nachher


def test_planung_blaettern(c: TestClient) -> None:
    _grunddaten(c)  # Beginn 15.09.2026, Uhr 14.12.2026
    text = c.get("/planung?monate=3&ab=2027-06").text
    assert "Juni 2027" in text and "August 2027" in text and "Mai 2027" not in text
    assert "Jun 2027 – Aug 2027" in text
    assert 'href="/reisekosten/planung?ansicht=kalender&amp;monate=3&amp;ab=2027-03"' in text  # früher
    assert 'href="/reisekosten/planung?ansicht=kalender&amp;monate=3&amp;ab=2027-09"' in text  # später
    assert 'href="/reisekosten/planung?ansicht=kalender&amp;monate=3">Heute' in text
    assert (
        'data-frueher="/reisekosten/planung?ansicht=kalender&amp;monate=3&amp;ab=2027-03"' in text
    )  # Wischen
    assert "ansicht=liste&amp;monate=3&amp;ab=2027-06" in text  # Umschalten behält den Zeitraum

    # Grenzen: nicht vor dem Beginn der doppelten Haushaltsführung, höchstens 3 Jahre voraus
    frueh = c.get("/planung?monate=6&ab=2020-01").text
    assert "September 2026" in frueh and "August 2026" not in frueh
    assert 'aria-disabled="true">‹ früher' in frueh and 'data-frueher=""' in frueh
    spaet = c.get("/planung?monate=3&ab=2035-01").text
    assert "November 2029" in spaet and "Dezember 2029" not in spaet  # 36 Monate inkl. Dezember 2026

    for falsch in ("2027-13", "abc", "2027-1", "2027-06-01"):
        assert c.get(f"/planung?ab={falsch}").status_code == 400

    antwort = c.post(
        "/wochen/2027-06-07/bestaetigen",
        data={"grund": "x", "zurueck": "planung", "monate": "3", "ab": "2027-06"},
    )
    assert (
        antwort.headers["location"] == "/reisekosten/planung?ansicht=liste&monate=3&ab=2027-06#w-2027-06-07"
    )
    boese = c.post("/wochen/2027-06-14/bestaetigen", data={"zurueck": "planung", "ab": "//boese.example"})
    assert boese.headers["location"] == "/reisekosten/planung?ansicht=liste&monate=6#w-2027-06-14"


def test_bahncard_gueltigkeit(c: TestClient) -> None:  # BC-04
    _grunddaten(c)
    _woche(c, vergleichspreis="250,00")
    karte = {
        "bezeichnung": "BahnCard 100",
        "zahlungsdatum": "2026-10-31",
        "preis": "4.899,00",
        "versteuert": "1",
    }
    assert c.post("/bahncard", data=karte | {"gueltig_ab": "2026-09-15"}).status_code == 303
    seite = c.get("/bahncard").text
    assert "15.09.2026 – 14.09.2027" in seite
    assert "Amortisation über die Gültigkeit" in seite
    # ohne „gültig ab“: Hinweis, nachträglich setzen
    assert c.post("/bahncard", data=karte).status_code == 303
    assert "Gültigkeit nicht erfasst" in c.get("/bahncard").text
    assert (
        c.post("/bahncard/2/gueltigkeit", data={"gueltig_ab": "2026-10-01", "gueltig_bis": ""}).status_code
        == 303
    )
    seite = c.get("/bahncard").text
    assert "01.10.2026 – 30.09.2027" in seite and "Gültigkeit nicht erfasst" not in seite
    # Fehler: bis vor ab, unbekannte Karte, kaputtes Datum
    falsch = {"gueltig_ab": "2026-10-01", "gueltig_bis": "2026-09-30"}
    antwort = c.post("/bahncard/2/gueltigkeit", data=falsch)
    assert antwort.status_code == 400 and "vor" in antwort.text
    assert c.post("/bahncard/99/gueltigkeit", data={"gueltig_ab": "2026-10-01"}).status_code == 404
    assert c.post("/bahncard/2/gueltigkeit", data={"gueltig_ab": "31.02.2026"}).status_code == 400
    assert (
        c.post(
            "/bahncard", data=karte | {"gueltig_ab": "2026-09-15", "gueltig_bis": "2026-01-01"}
        ).status_code
        == 400
    )


# --- Oberfläche: Menü-Markierung, kurzes Datum, Dunkelmodus ----------------------------------------------


def _aktiver_menuepunkt(seite: str) -> list[str]:
    return re.findall(r'aria-current="page">(?:(?!</a>).)*?<span>([^<]+)</span>', seite, re.S)


def test_menue_markiert_die_richtige_seite(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c)
    assert _aktiver_menuepunkt(c.get(f"/aufenthalte/{nr}").text) == ["Übersicht"]  # bestehende Woche
    assert _aktiver_menuepunkt(c.get("/aufenthalte/neu").text) == ["Neue Woche"]
    assert _aktiver_menuepunkt(c.get("/").text) == ["Übersicht"]
    assert _aktiver_menuepunkt(c.get("/bahncard").text) == ["BahnCard"]


def test_wochentabelle_kurzes_datum(c: TestClient) -> None:
    _grunddaten(c)
    nr = _woche(c)
    seite = c.get("/?jahr=2026").text
    zelle = re.search(rf'<td class="zeitraum"><a href="/reisekosten/aufenthalte/{nr}">([^<]+)</a>', seite)
    assert zelle, "Zeitraum-Zelle fehlt"
    assert re.fullmatch(
        r"(Mo|Di|Mi|Do|Fr|Sa|So) \d\d\.\d\d\. – (Mo|Di|Mi|Do|Fr|Sa|So) \d\d\.\d\d\.", zelle.group(1)
    )


def _dunkel_block() -> str:
    from importlib.resources import files

    css = files("reisekosten").joinpath("statisch", "stil.css").read_text("utf-8")
    start = css.index("@media screen {\n  /* Nur Bildschirm")
    return css[start : css.index("\n}\n", start)]


def test_dunkelmodus_nur_in_der_app() -> None:
    """Alle Dunkel-Regeln hängen an :root[data-thema="dunkel"] und body.app (nie Export)."""
    selektoren = re.findall(r"\n  ([^{}@/]+?)\s*\{", _dunkel_block())
    assert len(selektoren) >= 30
    teile = [t.strip() for s in selektoren for t in re.split(r",(?![^()]*\))", s)]  # Kommas in :is() bleiben
    assert not any(":root" in t[1:] for t in teile), "Präfix doppelt oder innerhalb von :is()"
    falsch = [t for t in teile if not t.startswith(':root[data-thema="dunkel"] body.app')]
    assert falsch == []
    from reisekosten.seiten import rendere

    seite = rendere("fehler.html", titel="x", meldung="x", basis="/r", aktiv="fehler.html")
    assert '<meta name="color-scheme" content="light dark">' in seite  # ohne Skript: Gerät entscheidet
    assert 'media="(prefers-color-scheme: dark)"' in seite  # eigene Statusleistenfarbe
    kopf = seite[: seite.index("</head>")]
    assert '<script src="/r/statisch/thema.js"></script>' in kopf  # nicht „defer“: vor dem Zeichnen
    assert kopf.index("thema.js") < kopf.index("app.js")
    export = rendere("fehler.html", titel="x", meldung="x", basis="/r", export=True, stil="")
    assert "thema.js" not in export and 'class="app"' not in export


def test_druck_immer_hell() -> None:
    """Dunkel gilt nur am Bildschirm (@media screen); der letzte Druck-Block setzt zusätzlich hell."""
    from importlib.resources import files

    css = files("reisekosten").joinpath("statisch", "stil.css").read_text("utf-8")
    assert "prefers-color-scheme: dark" not in css  # Gerät auswerten macht thema.js, nicht das Stylesheet
    assert css.count('[data-thema="dunkel"]') == _dunkel_block().count('[data-thema="dunkel"]')
    letzter_druck = css.rindex("@media print")
    block = css[letzter_druck:]
    assert "background: #fff" in block and "color-scheme: light" in block


def test_handy_menue_vier_hauptpunkte_und_mehr(c: TestClient) -> None:
    seite = c.get("/bahncard").text
    nav = seite[seite.index('<nav class="haupt"') : seite.index("</nav>")]
    breit = re.findall(r'<li class="nur-breit"><a [^>]*>.*?<span>([^<]+)</span>', nav, re.S)
    assert breit == ["Kosten", "Homeoffice", "BahnCard", "Grunddaten", "System"]
    mehr = nav[nav.index('<li class="mehr">') :]
    assert re.findall(r"<span>([^<]+)</span></a>", mehr) == breit  # dieselben Punkte unter „Mehr“
    assert '<summary class="aktiv">' in mehr  # BahnCard liegt unter „Mehr“
    assert mehr.count('class="aktiv"') == 2 and "aria-current" not in mehr  # nur einmal aria-current
    start = c.get("/").text
    assert "<summary>" in start and '<summary class="aktiv">' not in start
    assert "viewport-fit=cover" in start  # Leiste unten respektiert den Home-Balken


def test_wochen_als_karten_mit_beschriftung(c: TestClient) -> None:
    _grunddaten(c)
    _woche(c)
    seite = c.get("/?jahr=2026").text
    tabelle = seite[seite.index('<table class="wochen">') :]
    tabelle = tabelle[: tabelle.index("</table>")]
    kopf = re.findall(r"<th[^>]*>([^<]+)</th>", tabelle)
    zeile = tabelle[tabelle.index("<tbody>") :]
    zeile = zeile[: zeile.index("</tr>")]
    assert zeile.count("<td") == len(kopf) == 7
    beschriftungen = re.findall(r'<td class="zahl" data-label="([^"]+)"', zeile)
    assert beschriftungen == kopf[2:6]  # Karten zeigen dieselben Spaltennamen
    assert (
        '<td class="zeitraum">' in zeile and '<td class="ort">' in zeile and '<td class="hinweise">' in zeile
    )


def test_monatsdiagramm_auf_der_uebersicht(c: TestClient) -> None:
    assert "<figure" not in c.get("/?jahr=2026").text  # ohne Wochen kein Diagramm
    _grunddaten(c)
    _woche(c)
    seite = c.get("/?jahr=2026").text
    figur = seite[seite.index('<figure class="diagramm">') : seite.index("</figure>")]
    assert 'role="img"' in figur and "<title id=" in figur
    assert re.search(
        r'<rect class="teil verpflegung"[^>]*><title>September: Verpflegung [\d.,]+ €</title>', figur
    )
    assert "style=" not in figur  # CSP: keine Inline-Stile
    assert "Sep</text>" in figur
    # Summe über der Säule = Summenspalte der Monatstabelle (eine Rechenstelle)
    summe = re.search(r'<text class="summe"[^>]*>([^<]+)</text>', figur)
    assert summe
    monate = seite[seite.index("<h2>Monate</h2>") :]
    tabelle = re.search(r'<td>September</td>.*?<td class="zahl">([\d.,]+) €</td></tr>', monate)
    assert tabelle
    from reisekosten.eingaben import euro_ganz

    assert summe.group(1) == euro_ganz(Decimal(tabelle.group(1).replace(".", "").replace(",", ".")))


def test_darstellung_umschalter(c: TestClient) -> None:
    from importlib.resources import files

    seite = c.get("/system").text
    werte = re.findall(r'<input type="radio" name="thema" value="([a-z]+)"', seite)
    assert werte == ["auto", "hell", "dunkel"]
    js = files("reisekosten").joinpath("statisch", "thema.js").read_text("utf-8")
    assert 'const WAHLEN = ["auto", "hell", "dunkel"];' in js
    assert "wurzel.dataset.thema" in js and "innerHTML" not in js and "eval(" not in js
    assert c.get("/statisch/thema.js").status_code == 200
    sw = c.get("/sw.js").text
    assert "/reisekosten/statisch/thema.js" in sw  # offline verfügbar
