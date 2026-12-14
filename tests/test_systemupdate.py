"""Update aus der App: Anfrage ablegen, Status und verfügbare Version lesen, Seite und Fortschritt."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten import systemupdate
from reisekosten.app import innere_app
from reisekosten.einstellungen import lade_einstellungen
from tests.hilfen import PASSWORT, anmelden, client, erzeuge_app, mit_konto
from tests.testdaten import GEMEINE_TEXTE

NEU = "b" * 40
ALT = "a" * 40
JETZT = datetime(2026, 12, 14, 9, 0).astimezone()


@pytest.fixture
def steuerung(tmp_path: Path) -> Path:
    ordner = tmp_path / "steuerung"
    (ordner / "anfrage").mkdir(parents=True)
    (ordner / "status").mkdir()
    return ordner


def _status(steuerung: Path, **felder: str) -> None:
    (steuerung / "status" / "update-status.txt").write_text("".join(f"{k}={v}\n" for k, v in felder.items()))


# --- Modul -----------------------------------------------------------------------------------------


def test_einstellungen_version_und_steuerung() -> None:
    e = lade_einstellungen({"REISEKOSTEN_STEUERUNG": "/steuerung", "REISEKOSTEN_VERSION": NEU})
    assert e.steuerung == Path("/steuerung") and e.version == NEU
    leer = lade_einstellungen({})
    assert leer.steuerung is None and leer.version == ""


def test_status_lesen(steuerung: Path) -> None:
    _status(steuerung, zustand="laeuft", schritt="3", schritte="6", text="Prüfung", beginn=JETZT.isoformat())
    (steuerung / "status" / "update-lauf.log").write_text("".join(f"Zeile {i}\n" for i in range(50)))
    s = systemupdate.lies_status(steuerung, JETZT)
    assert (s.zustand, s.schritt, s.schritte, s.text) == ("laeuft", 3, 6, "Prüfung")
    assert s.laeuft and not s.veraltet
    assert s.protokoll[0] == "Zeile 20" and s.protokoll[-1] == "Zeile 49"  # nur die letzten 30


def test_status_ohne_dateien_und_mit_unsinn(steuerung: Path) -> None:
    assert systemupdate.lies_status(steuerung, JETZT).zustand == "keiner"
    _status(steuerung, zustand="boese", schritt="99", schritte="x", neu="kein-hash", alt="<script>")
    s = systemupdate.lies_status(steuerung, JETZT)
    assert (s.zustand, s.schritt, s.schritte, s.neu, s.alt) == ("keiner", 6, 6, "", "")
    (steuerung / "status" / "update-status.txt").write_bytes(b"\xff\xfe zustand=laeuft\n" + b"x" * 200_000)
    assert systemupdate.lies_status(steuerung, JETZT).zustand in ("keiner", "laeuft")  # kein Absturz


def test_haengendes_update_wird_erkannt(steuerung: Path) -> None:
    _status(steuerung, zustand="laeuft", schritt="2", beginn=(JETZT - timedelta(hours=2)).isoformat())
    assert systemupdate.lies_status(steuerung, JETZT).veraltet


def test_anfrage_ablegen_und_als_angefordert_erkennen(steuerung: Path) -> None:
    _status(steuerung, zustand="erfolgreich", schritt="6")
    systemupdate.fordere_an(steuerung, "update")
    datei = steuerung / "anfrage" / "update"
    assert datei.exists() and oct(datei.stat().st_mode)[-3:] == "600"
    s = systemupdate.lies_status(steuerung, JETZT)
    assert s.zustand == "angefordert" and s.laeuft
    systemupdate.fordere_an(steuerung, "update")  # doppelt: kein Fehler


def test_anfrage_folgt_keinem_link(steuerung: Path, tmp_path: Path) -> None:
    fremd = tmp_path / "fremd.txt"
    fremd.write_text("bleibt")
    (steuerung / "anfrage" / "pruefen").symlink_to(fremd)
    with pytest.raises(systemupdate.SteuerungFehler):
        systemupdate.fordere_an(steuerung, "pruefen")
    assert fremd.read_text() == "bleibt"


def test_anfrage_ohne_schreibrecht(steuerung: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root darf trotz fehlender Rechte schreiben")
    (steuerung / "anfrage").chmod(0o500)
    try:
        with pytest.raises(systemupdate.SteuerungFehler):
            systemupdate.fordere_an(steuerung, "update")
    finally:
        (steuerung / "anfrage").chmod(0o700)


def test_verfuegbar_nur_wenn_neuer_als_laufende_version(steuerung: Path) -> None:
    assert systemupdate.lies_verfuegbar(steuerung, ALT) is None
    datei = steuerung / "status" / "verfuegbar.txt"
    datei.write_text(f"geprueft=2026-12-14T03:00:00+01:00\nlaufend={ALT}\nneu={NEU}\naenderung=bbbbbbb Neu\n")
    v = systemupdate.lies_verfuegbar(steuerung, ALT)
    assert v is not None and v.neu_verfuegbar and v.aenderungen == ("bbbbbbb Neu",)
    v2 = systemupdate.lies_verfuegbar(steuerung, NEU)  # App läuft schon mit dem neuen Stand
    assert v2 is not None and not v2.neu_verfuegbar


# --- Seiten -----------------------------------------------------------------------------------------


def _app(tmp_path: Path, steuerung: Path | None, version: str = ALT) -> FastAPI:
    mit_konto(tmp_path)
    app = erzeuge_app(tmp_path)
    e = innere_app(app).state.einstellungen
    innere_app(app).state.einstellungen = type(e)(
        **{**e.__dict__, "steuerung": steuerung, "version": version}
    )
    return app


@pytest.fixture
def c(tmp_path: Path, steuerung: Path) -> TestClient:
    testclient = client(_app(tmp_path, steuerung))
    assert anmelden(testclient) == 303
    return testclient


def test_seite_ohne_einrichtung(tmp_path: Path) -> None:
    c = client(_app(tmp_path, None))
    assert anmelden(c) == 303
    assert "nicht eingerichtet" in c.get("/system").text
    assert c.post("/system/update", data={"passwort": PASSWORT}).status_code == 400
    assert c.post("/system/pruefen").status_code == 400


def test_update_nur_mit_richtigem_passwort(c: TestClient, steuerung: Path) -> None:
    antwort = c.post("/system/update", data={"passwort": "falsch-falsch-falsch"})
    assert antwort.status_code == 400 and "Passwort" in antwort.text
    assert not (steuerung / "anfrage" / "update").exists()

    antwort = c.post("/system/update", data={"passwort": PASSWORT})
    assert antwort.status_code == 303 and antwort.headers["location"] == "/reisekosten/system#fortschritt"
    assert (steuerung / "anfrage" / "update").exists()
    seite = c.get("/system").text
    assert "angefordert" in seite.lower() and "data-update-status" in seite

    nochmal = c.post("/system/update", data={"passwort": PASSWORT})
    assert nochmal.status_code == 409  # läuft schon


def test_falsches_passwort_zaehlt_als_fehlversuch(c: TestClient, steuerung: Path) -> None:
    for _ in range(5):
        c.post("/system/update", data={"passwort": "falsch-falsch-falsch"})
    gesperrt = c.post("/system/update", data={"passwort": PASSWORT})
    assert gesperrt.status_code == 400 and "gesperrt" in gesperrt.text
    assert not (steuerung / "anfrage" / "update").exists()


def test_fortschritt_als_json(c: TestClient, steuerung: Path) -> None:
    _status(steuerung, zustand="laeuft", schritt="5", schritte="6", text="Neue Version starten", neu=NEU)
    (steuerung / "status" / "update-lauf.log").write_text("Tests im Container bestanden\n")
    daten = c.get("/system/status").json()
    assert daten["zustand"] == "laeuft" and daten["schritt"] == 5 and daten["schritte"] == 6
    assert daten["protokoll"] == ["Tests im Container bestanden"]
    assert daten["version"] == ALT[:7]


def test_verfuegbar_mit_gemeinen_texten_und_pruefen(c: TestClient, steuerung: Path) -> None:
    texte = [*GEMEINE_TEXTE, "<script>alert(1)</script>"]
    zeilen = "".join(f"aenderung=bbbbbbb {t}\n" for t in texte)
    (steuerung / "status" / "verfuegbar.txt").write_text(f"laufend={ALT}\nneu={NEU}\n{zeilen}")
    seite = c.get("/system").text
    assert "Update verfügbar" in seite
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in seite and "<script>alert" not in seite
    assert "Hotel &#34;Zur Post&#34;" in seite
    antwort = c.post("/system/pruefen")
    assert antwort.status_code == 303
    assert (steuerung / "anfrage" / "pruefen").exists()


def test_status_ohne_anmeldung_nicht_lesbar(tmp_path: Path, steuerung: Path) -> None:
    c = client(_app(tmp_path, steuerung))
    assert c.get("/system/status").status_code == 303
