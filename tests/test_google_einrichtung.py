"""Drive unter „System“: Ordner einstellen, Verbindung testen, Schlüssel hochladen/entfernen.

Mit nachgebautem Google und Testschlüssel – keine echten Zugangsdaten (BL-02).
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten import drive
from reisekosten.app import erstelle_app, innere_app
from reisekosten.datenbank import verbinde
from reisekosten.drive import Drive, DriveFehler
from reisekosten.einstellungen import lade_einstellungen
from reisekosten.speicher import lade_einstellung
from tests.hilfen import PASSWORT, StellbareUhr, anmelden, client, mit_konto
from tests.test_drive import ORDNER, NachgebautesGoogle, _datei, _schluesseldatei

KONTO = "test@beispiel.iam.gserviceaccount.com"


# --- Modul ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "erwartet"),
    [
        (f"https://drive.google.com/drive/folders/{ORDNER}", ORDNER),
        (f"https://drive.google.com/drive/u/0/folders/{ORDNER}?usp=sharing", ORDNER),
        (f"https://drive.google.com/open?id={ORDNER}", ORDNER),
        (f"  {ORDNER} ", ORDNER),
        (f"https://boese.example/drive/folders/{ORDNER}", None),
        (f"http://drive.google.com/drive/folders/{ORDNER}", None),
        ("https://drive.google.com/drive/my-drive", None),
        ("x' or name contains '", None),
        ("", None),
    ],
)
def test_ordner_aus_link(text: str, erwartet: str | None) -> None:
    assert drive.ordner_aus_link(text) == erwartet


@pytest.mark.parametrize(
    "aenderung",
    [
        {"client_email": "jemand@gmail.com"},
        {"client_email": None},
        {"client_email": "a b@x.iam.gserviceaccount.com"},
    ],
)
def test_schluessel_nur_fuer_dienstkonten(tmp_path: Path, aenderung: dict[str, object]) -> None:
    with pytest.raises(DriveFehler, match="Dienstkonto"):
        drive.lies_schluessel(_schluesseldatei(tmp_path, **aenderung).read_bytes())


def test_ordner_pruefen(tmp_path: Path) -> None:
    google = NachgebautesGoogle()
    assert Drive(_schluesseldatei(tmp_path), ORDNER, transport=google).ordner() == "Rechnungen"
    google.ordner = {"name": "x.pdf", "mimeType": "application/pdf"}
    with pytest.raises(DriveFehler, match="nicht zu einem Ordner"):
        Drive(_schluesseldatei(tmp_path), ORDNER, transport=google).ordner()


def test_ohne_ordner_nur_anmeldung(tmp_path: Path) -> None:
    google = NachgebautesGoogle()
    d = Drive(_schluesseldatei(tmp_path).read_bytes(), "", transport=google)
    d.anmeldung_testen()
    assert google.token_abrufe == 1
    with pytest.raises(DriveFehler, match="Kein Drive-Ordner"):
        d.dateien()


# --- Seiten --------------------------------------------------------------------------------------


def _app(tmp_path: Path, geheim: bool = True, **umgebung: str) -> FastAPI:
    daten = tmp_path / "daten"
    daten.mkdir()
    mit_konto(daten)
    env = {"REISEKOSTEN_DATENVERZEICHNIS": str(daten)} | umgebung
    if geheim:
        (tmp_path / "geheim").mkdir(mode=0o700)
        env["REISEKOSTEN_GEHEIM"] = str(tmp_path / "geheim")
    app = erstelle_app(lade_einstellungen(env))
    innen = innere_app(app)
    innen.state.uhr = StellbareUhr()
    innen.state.drive_transport = NachgebautesGoogle(
        seiten=[[_datei(1, "a.pdf"), _datei(2, "b.png", "image/png")]]
    )
    return app


def _client(app: FastAPI) -> TestClient:
    c = client(app)
    assert anmelden(c) == 303
    return c


def _google(c: TestClient) -> NachgebautesGoogle:
    g = innere_app(c.app).state.drive_transport  # type: ignore[arg-type]
    assert isinstance(g, NachgebautesGoogle)
    return g


def _hochladen(
    c: TestClient, inhalt: bytes, passwort: str = PASSWORT, ziel: str = "/system/drive/schluessel"
) -> httpx.Response:
    antwort: httpx.Response = c.post(
        ziel, data={"passwort": passwort}, files={"datei": ("schluessel.json", inhalt, "application/json")}
    )
    return antwort


@pytest.fixture
def schluessel(tmp_path: Path) -> bytes:
    ordner = tmp_path / "vorlage"
    ordner.mkdir()
    return _schluesseldatei(ordner).read_bytes()


def test_ohne_einrichtung(tmp_path: Path) -> None:
    c = _client(_app(tmp_path))
    seite = c.get("/system").text
    assert "keiner hinterlegt" in seite and "keiner eingestellt" in seite
    assert "disabled>Verbindung testen" in seite
    assert "System → Google Drive" in c.get("/drive").text


def test_schluessel_hochladen_pruefen_speichern(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path))
    antwort = _hochladen(c, schluessel)
    assert antwort.status_code == 303
    assert antwort.headers["location"] == "/reisekosten/system?meldung=schluessel#drive"
    datei = tmp_path / "geheim" / "drive.json"
    assert datei.read_bytes() == schluessel
    assert oct(datei.stat().st_mode)[-3:] == "600"
    assert _google(c).token_abrufe == 1  # vor dem Speichern bei Google angemeldet
    seite = c.get(antwort.headers["location"].removeprefix("/reisekosten")).text
    assert "Anmeldung bei Google erfolgreich" in seite
    assert KONTO in seite and "test-kid…" in seite and "in der App hinterlegt" in seite
    assert "PRIVATE KEY" not in seite and "private_key" not in seite


def test_schluessel_falsches_passwort(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path))
    antwort = _hochladen(c, schluessel, passwort="falsch")
    assert antwort.status_code == 400 and "Passwort falsch" in antwort.text
    assert not (tmp_path / "geheim" / "drive.json").exists()
    assert _google(c).token_abrufe == 0
    db = verbinde(tmp_path / "daten")
    try:
        assert db.execute("SELECT fehlversuche FROM benutzer").fetchone()[0] == 1  # zählt zur Sperre
    finally:
        db.close()


@pytest.mark.parametrize(
    ("inhalt", "text"),
    [
        (b"{kein json", "kein gültiges JSON"),
        (b"", "auswählen"),
        (b"x" * (drive.MAX_SCHLUESSEL + 1), "zu groß"),
        (json.dumps({"type": "authorized_user"}).encode(), "kein Dienstkonto-Schlüssel"),
    ],
)
def test_kaputter_schluessel_aendert_nichts(
    tmp_path: Path, schluessel: bytes, inhalt: bytes, text: str
) -> None:
    c = _client(_app(tmp_path))
    assert _hochladen(c, schluessel).status_code == 303
    antwort = _hochladen(c, inhalt)
    assert antwort.status_code == 400 and text in antwort.text
    assert (tmp_path / "geheim" / "drive.json").read_bytes() == schluessel  # alter Schlüssel bleibt


def test_google_lehnt_schluessel_ab(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path))
    _google(c).fehler_status = 401
    antwort = _hochladen(c, schluessel)
    assert antwort.status_code == 400 and "Schlüssel nicht gespeichert" in antwort.text
    assert not (tmp_path / "geheim" / "drive.json").exists()


def test_ohne_ablage(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path, geheim=False))
    assert "Keine Ablage für Schlüssel" in c.get("/system").text
    antwort = _hochladen(c, schluessel)
    assert antwort.status_code == 500 and "REISEKOSTEN_GEHEIM" in antwort.text


def test_schluessel_entfernen(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path))
    _hochladen(c, schluessel)
    falsch = c.post("/system/drive/schluessel/entfernen", data={"passwort": "falsch"})
    assert falsch.status_code == 400 and (tmp_path / "geheim" / "drive.json").exists()
    antwort = c.post("/system/drive/schluessel/entfernen", data={"passwort": PASSWORT})
    assert antwort.status_code == 303
    assert not (tmp_path / "geheim" / "drive.json").exists()
    assert "keiner hinterlegt" in c.get("/system").text


def test_ordner_einstellen_testen_und_drive_nutzen(tmp_path: Path, schluessel: bytes) -> None:
    c = _client(_app(tmp_path))
    _hochladen(c, schluessel)
    assert c.post("/system/drive/ordner", data={"ordner": "https://boese.example/x"}).status_code == 400
    link = f"https://drive.google.com/drive/folders/{ORDNER}?usp=sharing"
    assert c.post("/system/drive/ordner", data={"ordner": link}).status_code == 303
    db = verbinde(tmp_path / "daten")
    try:
        assert lade_einstellung(db, "drive_ordner") == ORDNER
    finally:
        db.close()
    test = c.post("/system/drive/testen")
    assert test.status_code == 200
    assert "Verbindung in Ordnung: Ordner „Rechnungen“, 2 Rechnungsdatei(en)" in test.text
    assert "Neu im Ordner (2)" in c.get("/drive").text


def test_app_einstellung_vor_server_und_zuruecksetzen(tmp_path: Path, schluessel: bytes) -> None:
    server_ordner = "server_ordner-12345"
    c = _client(_app(tmp_path, REISEKOSTEN_DRIVE_ORDNER=server_ordner))
    assert "vom Server" in c.get("/system").text
    c.post("/system/drive/ordner", data={"ordner": ORDNER})
    assert f">{ORDNER}</a>" in c.get("/system").text
    c.post("/system/drive/ordner", data={"zuruecksetzen": "1"})
    seite = c.get("/system").text
    assert f">{server_ordner}</a>" in seite and "vom Server" in seite


def test_neuer_schluessel_ersetzt_verbindung(tmp_path: Path, schluessel: bytes) -> None:
    """Nach dem Ersetzen wird nicht mehr das alte (zwischengespeicherte) Dienstkonto benutzt."""
    c = _client(_app(tmp_path))
    _hochladen(c, schluessel)
    c.post("/system/drive/ordner", data={"ordner": ORDNER})
    c.get("/drive")
    alt = innere_app(c.app).state.drive_zwischenspeicher[1]  # type: ignore[arg-type]
    ordner = tmp_path / "zweiter"
    ordner.mkdir()
    zweiter = _schluesseldatei(ordner, client_email="zwei@beispiel.iam.gserviceaccount.com").read_bytes()
    _google(c).konto = "zwei@beispiel.iam.gserviceaccount.com"
    assert _hochladen(c, zweiter).status_code == 303
    assert "zwei@beispiel.iam.gserviceaccount.com" in c.get("/system").text
    c.get("/drive")
    neu = innere_app(c.app).state.drive_zwischenspeicher[1]  # type: ignore[arg-type]
    assert neu is not alt and neu.konto == "zwei@beispiel.iam.gserviceaccount.com"


def test_server_schluessel_wird_angezeigt_aber_nicht_entfernbar(tmp_path: Path) -> None:
    vorlage = tmp_path / "server"
    vorlage.mkdir()
    pfad = _schluesseldatei(vorlage)
    c = _client(_app(tmp_path, geheim=False, REISEKOSTEN_DRIVE_SCHLUESSEL=str(pfad)))
    seite = c.get("/system").text
    assert KONTO in seite and "vom Server" in seite
    assert "/system/drive/schluessel/entfernen" not in seite
