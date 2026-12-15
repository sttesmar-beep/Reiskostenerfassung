"""Drive-Anbindung mit nachgebautem Google (Testschlüssel, keine echten Zugangsdaten, BL-02)."""

from __future__ import annotations

import base64
import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient

from reisekosten import belege, drive
from reisekosten.app import innere_app
from reisekosten.drive import Drive, DriveDatei, DriveFehler
from reisekosten.einstellungen import lade_einstellungen
from tests import rechnungen
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto

ORDNER = "ordner_ID-1234567890"
SCHLUESSEL = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _schluesseldatei(pfad: Path, **aenderungen: object) -> Path:
    pem = SCHLUESSEL.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    daten = {
        "type": "service_account",
        "private_key_id": "test-kid",
        "private_key": pem,
        "client_email": "test@beispiel.iam.gserviceaccount.com",
        "token_uri": drive.TOKEN_URI,
    } | aenderungen
    datei = pfad / "schluessel.json"
    datei.write_text(json.dumps(daten), "utf-8")
    return datei


def _b64_decode(teil: str) -> bytes:
    return base64.urlsafe_b64decode(teil + "=" * (-len(teil) % 4))


@dataclass
class NachgebautesGoogle:
    """Antwortet wie Google: Token gegen gültiges JWT, Dateiliste in Seiten, Dateiinhalt."""

    seiten: list[list[dict[str, str]]] = field(default_factory=list)
    inhalte: dict[str, bytes] = field(default_factory=dict)
    anfragen: list[str] = field(default_factory=list)
    token_abrufe: int = 0
    fehler_status: int | None = None
    konto: str = "test@beispiel.iam.gserviceaccount.com"
    ordner: dict[str, str] = field(
        default_factory=lambda: {"name": "Rechnungen", "mimeType": "application/vnd.google-apps.folder"}
    )

    def __call__(self, anfrage: urllib.request.Request, max_bytes: int) -> bytes:
        url = anfrage.full_url
        self.anfragen.append(url)
        if self.fehler_status:
            raise drive._http_fehler(self.fehler_status)
        if url == drive.TOKEN_URI:
            return self._token(anfrage)
        assert anfrage.get_header("Authorization") == "Bearer token-123"
        teile = urllib.parse.urlsplit(url)
        parameter = dict(urllib.parse.parse_qsl(teile.query))
        if teile.path == "/drive/v3/files":
            nr = int(parameter.get("pageToken", "0"))
            antwort: dict[str, object] = {"files": self.seiten[nr] if self.seiten else []}
            if nr + 1 < len(self.seiten):
                antwort["nextPageToken"] = str(nr + 1)
            return json.dumps(antwort).encode()
        datei_id = teile.path.rsplit("/", 1)[1]
        if "alt" not in parameter:  # Angaben zum Ordner
            assert parameter["fields"] == "name,mimeType"
            return json.dumps(self.ordner).encode()
        assert parameter["alt"] == "media"
        inhalt = self.inhalte[datei_id]
        if len(inhalt) > max_bytes:
            raise DriveFehler("zu groß")
        return inhalt

    def _token(self, anfrage: urllib.request.Request) -> bytes:
        self.token_abrufe += 1
        assert isinstance(anfrage.data, bytes)
        formular = dict(urllib.parse.parse_qsl(anfrage.data.decode()))
        assert formular["grant_type"] == "urn:ietf:params:oauth:grant-type:jwt-bearer"
        kopf, inhalt, signatur = formular["assertion"].split(".")
        SCHLUESSEL.public_key().verify(  # wirft bei falscher Signatur
            _b64_decode(signatur), f"{kopf}.{inhalt}".encode(), padding.PKCS1v15(), hashes.SHA256()
        )
        assert json.loads(_b64_decode(kopf)) == {"alg": "RS256", "typ": "JWT", "kid": "test-kid"}
        claims = json.loads(_b64_decode(inhalt))
        assert claims["iss"] == self.konto
        assert claims["scope"] == "https://www.googleapis.com/auth/drive.readonly"  # nur lesen
        assert claims["aud"] == drive.TOKEN_URI
        assert claims["exp"] - claims["iat"] == 3600
        return json.dumps({"access_token": "token-123", "expires_in": 3600}).encode()


def _datei(nr: int, name: str, mime: str = "application/pdf") -> dict[str, str]:
    return {
        "id": f"datei_{nr:02d}-abcdefgh",
        "name": name,
        "mimeType": mime,
        "size": "1234",
        "modifiedTime": "2026-11-05T08:00:00.000Z",
    }


@dataclass
class Uhr:
    jetzt: float = 1_800_000_000.0

    def __call__(self) -> float:
        return self.jetzt


def test_anmeldung_signiert_und_token_wird_wiederverwendet(tmp_path: Path) -> None:
    google, uhr = NachgebautesGoogle(seiten=[[_datei(1, "a.pdf")]]), Uhr()
    d = Drive(_schluesseldatei(tmp_path), ORDNER, transport=google, uhr=uhr)
    assert d.konto == "test@beispiel.iam.gserviceaccount.com"
    d.dateien()
    d.dateien()
    assert google.token_abrufe == 1
    uhr.jetzt += 3600 - 30  # kurz vor Ablauf: neues Token
    d.dateien()
    assert google.token_abrufe == 2


def test_dateiliste_seiten_filter_sortierung(tmp_path: Path) -> None:
    google = NachgebautesGoogle(
        seiten=[
            [_datei(1, "Zimmer.pdf"), _datei(2, "Tabelle", "application/vnd.google-apps.spreadsheet")],
            [
                _datei(3, "foto.jpg", "image/jpeg"),
                _datei(4, "Unterordner", "application/vnd.google-apps.folder"),
                {**_datei(5, "böse.pdf"), "id": "x' or 1=1"},
                _datei(6, "ärger.PDF"),
            ],
        ]
    )
    d = Drive(_schluesseldatei(tmp_path), ORDNER, transport=google)
    namen = [x.name for x in d.dateien()]
    assert namen == ["foto.jpg", "Zimmer.pdf", "ärger.PDF"]  # casefold-Sortierung, Umlaut hinten
    liste = [u for u in google.anfragen if "/drive/v3/files?" in u]
    assert len(liste) == 2
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(liste[0]).query))["q"]
    assert q == f"'{ORDNER}' in parents and trashed = false"


def test_lade_mit_groessengrenze(tmp_path: Path) -> None:
    google = NachgebautesGoogle(inhalte={"datei_01-abcdefgh": b"%PDF-1.4 x", "datei_02-abcdefgh": b"x" * 10})
    d = Drive(_schluesseldatei(tmp_path), ORDNER, transport=google)
    assert d.lade("datei_01-abcdefgh") == b"%PDF-1.4 x"
    with pytest.raises(DriveFehler):
        d.lade("../../etc/passwd")
    assert not any("passwd" in u for u in google.anfragen)


@pytest.mark.parametrize(
    "aenderung",
    [
        {"type": "authorized_user"},
        {"token_uri": "https://angreifer.example/token"},
        {"private_key": "kein schlüssel"},
    ],
)
def test_falsche_schluesseldatei(tmp_path: Path, aenderung: dict[str, object]) -> None:
    with pytest.raises(DriveFehler):
        Drive(_schluesseldatei(tmp_path, **aenderung), ORDNER)


def test_fehlende_oder_kaputte_schluesseldatei_und_ordner_id(tmp_path: Path) -> None:
    with pytest.raises(DriveFehler, match="fehlt"):
        Drive(tmp_path / "gibt-es-nicht.json", ORDNER)
    (tmp_path / "kaputt.json").write_text("{kein json", "utf-8")
    with pytest.raises(DriveFehler, match="kein gültiges JSON"):
        Drive(tmp_path / "kaputt.json", ORDNER)
    with pytest.raises(DriveFehler, match="Ordner-ID"):
        Drive(_schluesseldatei(tmp_path), "x' or name contains '")


@pytest.mark.parametrize(
    ("status", "text"),
    [(401, "Schlüssel"), (403, "geteilt"), (404, "geteilt"), (429, "zu viele"), (500, "500")],
)
def test_fehlermeldungen_ohne_geheimnisse(tmp_path: Path, status: int, text: str) -> None:
    google = NachgebautesGoogle(fehler_status=status)
    with pytest.raises(DriveFehler, match=text) as fehler:
        Drive(_schluesseldatei(tmp_path), ORDNER, transport=google).dateien()
    assert "PRIVATE KEY" not in str(fehler.value)


def test_nur_https(tmp_path: Path) -> None:
    with pytest.raises(DriveFehler, match="HTTPS"):
        drive._https_transport(urllib.request.Request("http://www.googleapis.com/x"), 10)


def test_unerwartete_antwort(tmp_path: Path) -> None:
    d = Drive(_schluesseldatei(tmp_path), ORDNER, transport=lambda _a, _m: b"<html>")
    with pytest.raises(DriveFehler, match="Unerwartete"):
        d.dateien()


def test_einstellungen_aus_umgebung() -> None:
    e = lade_einstellungen(
        {"REISEKOSTEN_DRIVE_SCHLUESSEL": "/geheim/drive.json", "REISEKOSTEN_DRIVE_ORDNER": " abc "}
    )
    assert (e.drive_schluessel, e.drive_ordner) == (Path("/geheim/drive.json"), "abc")
    leer = lade_einstellungen({})
    assert (leer.drive_schluessel, leer.drive_ordner) == (None, "")


# --- Seiten --------------------------------------------------------------------------------------


@dataclass
class OrdnerNachbau:
    """Ersetzt Drive in der App (Schnittstelle DriveQuelle)."""

    dateien_liste: list[DriveDatei]
    inhalte: dict[str, bytes]
    konto: str = "test@beispiel.iam.gserviceaccount.com"
    kaputt: set[str] = field(default_factory=set)
    offline: bool = False

    def dateien(self) -> list[DriveDatei]:
        if self.offline:
            raise DriveFehler("Google Drive ist gerade nicht erreichbar – bitte später erneut versuchen.")
        return list(self.dateien_liste)

    def lade(self, datei_id: str) -> bytes:
        if datei_id in self.kaputt:
            raise DriveFehler("kaputt")
        return self.inhalte[datei_id]


GEMEIN = "<script>alert('x')</script> Hotel \"Zur Post\" 100% _; Ü.pdf"


def _ordner() -> OrdnerNachbau:
    pdf = rechnungen.pdf_mit_text(rechnungen.DESIGN.splitlines())
    dateien = [
        DriveDatei("id_design-0001", "Bliss.pdf", "application/pdf", len(pdf), "2026-11-05T08:00:00Z"),
        DriveDatei("id_gemein-0002", GEMEIN, "application/pdf", len(pdf), "2026-11-06T08:00:00Z"),
        DriveDatei("id_foto-00003", "foto.png", "image/png", 100, "2025-12-30T08:00:00Z"),
        DriveDatei("id_kaputt-0004", "kaputt.pdf", "application/pdf", 10, "2026-11-07T08:00:00Z"),
    ]
    from reisekosten.pwa import icon_png

    inhalte = {
        "id_design-0001": pdf,
        "id_gemein-0002": pdf,
        "id_foto-00003": icon_png(16),
        "id_kaputt-0004": b"MZ keine Rechnung",
    }
    return OrdnerNachbau(dateien, inhalte)


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    mit_konto(tmp_path)
    app = erzeuge_app(tmp_path)
    innere_app(app).state.drive = _ordner()
    testclient = client(app)
    assert anmelden(testclient) == 303
    return testclient


def _ordner_der_app(c: TestClient) -> OrdnerNachbau:
    o = innere_app(c.app).state.drive  # type: ignore[arg-type]
    assert isinstance(o, OrdnerNachbau)
    return o


def _uebernehmen(c: TestClient, *ids: str) -> str:
    antwort = c.post("/drive/uebernehmen", data={"datei": list(ids)})
    assert antwort.status_code == 303
    ort: str = antwort.headers["location"]
    return ort.removeprefix("/reisekosten")


def test_nicht_eingerichtet(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    testclient = client(erzeuge_app(tmp_path))
    anmelden(testclient)
    seite = testclient.get("/drive")
    assert seite.status_code == 200
    assert "nicht eingerichtet" in seite.text


def test_liste_und_uebernehmen(c: TestClient, tmp_path: Path) -> None:
    seite = c.get("/drive").text
    assert "Neu im Ordner (4)" in seite
    assert "<script>alert" not in seite and "&lt;script&gt;" in seite  # Name maskiert
    ziel = _uebernehmen(c, "id_design-0001", "id_gemein-0002", "id_foto-00003", "id_kaputt-0004")
    assert ziel == "/drive?uebernommen=3&fehlgeschlagen=1"
    seite = c.get(ziel).text
    assert "3 Rechnung(en) übernommen" in seite and "1 Datei(en) konnten nicht" in seite
    assert "Neu im Ordner (1)" in seite and "Bereits übernommen (3)" in seite
    start = c.get("/eingang").text  # offene Entwürfe stehen im Eingang
    assert "Neue Rechnungen (3)" in start and "Bliss.pdf" in start
    # Ablage nach Jahr der Anreise (PDF-Text), Foto nach Änderungsjahr in Drive
    assert len(list((tmp_path / "belege" / "2026").iterdir())) == 2
    assert len(list((tmp_path / "belege" / "2025").iterdir())) == 1
    entwurf = re.search(r'href="/reisekosten/entwuerfe/(\d+)">Bliss.pdf', start)
    assert entwurf
    assert 'value="2026-11-03T' in c.get(f"/entwuerfe/{entwurf.group(1)}").text


def test_kein_doppelter_import(c: TestClient, tmp_path: Path) -> None:
    _uebernehmen(c, "id_design-0001")
    assert _uebernehmen(c, "id_design-0001", "id_design-0001") == "/drive?uebernommen=0&fehlgeschlagen=0"
    assert c.get("/eingang").text.count(">Bliss.pdf<") == 1
    assert len(list((tmp_path / "belege").rglob("*.pdf"))) == 1


def test_nur_dateien_aus_dem_ordner(c: TestClient) -> None:
    assert _uebernehmen(c, "fremde_datei-123456") == "/drive?uebernommen=0&fehlgeschlagen=1"
    assert "Hochgeladene Rechnungen" not in c.get("/").text


def test_ignorieren_und_wieder_anbieten(c: TestClient) -> None:
    antwort = c.post("/drive/id_gemein-0002/ignorieren", data={"name": GEMEIN})
    assert antwort.status_code == 303
    seite = c.get("/drive").text
    assert "Neu im Ordner (3)" in seite and "Ignoriert (1)" in seite
    assert c.post("/drive/id_gemein-0002/ignorieren", data={"name": "x"}).status_code == 303  # doppelt: egal
    assert c.post("/drive/id_gemein-0002/wieder").status_code == 303
    assert "Neu im Ordner (4)" in c.get("/drive").text
    assert c.post("/drive/x' or 1=1/ignorieren", data={"name": "x"}).status_code in (303, 404)
    assert "Ignoriert" not in c.get("/drive").text


def test_drive_nicht_erreichbar(c: TestClient) -> None:
    _ordner_der_app(c).offline = True
    seite = c.get("/drive")
    assert seite.status_code == 502
    assert "nicht erreichbar" in seite.text
    assert c.post("/drive/uebernehmen", data={"datei": ["id_design-0001"]}).status_code == 502


def test_hoechstens_20_auf_einmal(c: TestClient) -> None:
    o = _ordner_der_app(c)
    pdf = o.inhalte["id_design-0001"]
    o.dateien_liste = [
        DriveDatei(f"id_viele-{i:04d}", f"r{i:02d}.pdf", "application/pdf", 1, "2026-11-01T00:00:00Z")
        for i in range(25)
    ]
    o.inhalte = {d.id: pdf for d in o.dateien_liste}
    ids = [d.id for d in o.dateien_liste]
    assert _uebernehmen(c, *ids) == "/drive?uebernommen=20&fehlgeschlagen=5"
    assert "Neu im Ordner (5)" in c.get("/drive").text


def test_belegdatei_zu_gross(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(belege, "MAX_GROESSE", 100)
    assert _uebernehmen(c, "id_design-0001") == "/drive?uebernommen=0&fehlgeschlagen=1"
