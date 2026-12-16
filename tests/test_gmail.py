"""Gmail per OAuth: Client prüfen, verbinden (state + PKCE), suchen, Anhänge übernehmen, trennen.

Mit nachgebautem Google – keine echten Zugangsdaten, keine echten E-Mails (BL-02).
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten import belege, gmail, rechnung, system_routen
from reisekosten.app import erstelle_app, innere_app
from reisekosten.datenbank import verbinde
from reisekosten.einstellungen import lade_einstellungen
from reisekosten.gmail import Gmail, GmailFehler, NeuVerbinden, OAuthClient, Verbindung
from reisekosten.speicher import lade_einstellung, liste_gmail
from tests import rechnungen
from tests.hilfen import PASSWORT, StellbareUhr, anmelden, client, mit_konto

CLIENT_ID = "123456789012-abcdefghijklmnop.apps.googleusercontent.com"
CLIENT = {
    "web": {
        "client_id": CLIENT_ID,
        "project_id": "test-projekt",
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
        "client_secret": "GOCSPX-test_geheimnis-123",
        "redirect_uris": ["https://testserver/reisekosten/gmail/rueckruf"],
    }
}
PDF = rechnungen.pdf_mit_text(rechnungen.DESIGN.splitlines())
BOOKING_MAIL = (
    rechnungen.BOOKING + "\nBuchung verwalten: https://secure.booking.example/manage?token=geheim123\n"
)
HTML_MAIL = (
    "<html><head><style>p{color:red}</style><title>x</title></head><body><table><tr><td>Anreise</td>"
    "<td>9.&nbsp;März</td></tr></table><p>Hotel &amp; Söhne</p><script>alert(1)</script>"
    "<a href='https://x.example/?t=1'>Link</a> www.beispiel.example/abc</body></html>"
)
DAUER = "dauer-1"  # Dauer-Token im Nachbau (kein echtes Geheimnis)
GEMEIN = "<script>alert('x')</script> Buchung \"Zur Post\" 100% _; Ü"


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def _teil(teil: str, name: str, mime: str, **body: object) -> dict[str, object]:
    return {"partId": teil, "filename": name, "mimeType": mime, "body": body}


def _nachrichten() -> dict[str, dict[str, object]]:
    return {
        "0000aaaa1111bbbb": {
            "id": "0000aaaa1111bbbb",
            "internalDate": "1762329600000",  # 2025-11-05
            "payload": {
                "partId": "",
                "mimeType": "multipart/mixed",
                "headers": [
                    {"name": "Subject", "value": f"Ihre Buchung\r\n{GEMEIN}"},
                    {"name": "From", "value": "Hotel <info@hotel.example>"},
                ],
                "parts": [
                    _teil("0", "", "text/plain", size=10, data=_b64(b"Hallo")),
                    {
                        "partId": "1",
                        "mimeType": "multipart/alternative",
                        "parts": [
                            _teil(
                                "1.0", "Rechnung.pdf", "application/pdf", size=len(PDF), attachmentId="att-1"
                            )
                        ],
                    },
                    _teil("2", "logo.gif", "image/gif", size=10, attachmentId="att-gif"),
                    _teil(
                        "3", f"{GEMEIN}.pdf", "application/octet-stream", size=len(PDF), attachmentId="att-3"
                    ),
                ],
            },
        },
        "0000cccc2222dddd": {
            "id": "0000cccc2222dddd",
            "internalDate": "1765000000000",
            "payload": {
                "partId": "",
                "mimeType": "multipart/mixed",
                "headers": [{"name": "Subject", "value": "klein"}],
                "parts": [_teil("1", "foto.png", "image/png", size=8, data=_b64(b"MZ kein Bild"))],
            },
        },
        "0000eeee3333ffff": {  # Buchungsbestätigung ohne Anhang: Text- und HTML-Teil
            "id": "0000eeee3333ffff",
            "internalDate": "1765000000000",
            "payload": {
                "partId": "",
                "mimeType": "multipart/alternative",
                "headers": [{"name": "Subject", "value": "🛄 Danke! Ihre Buchung ist bestätigt"}],
                "parts": [
                    _teil("0", "", "text/plain", size=1, data=_b64(BOOKING_MAIL.encode())),
                    _teil("1", "", "text/html", size=1, data=_b64(b"<p>nur HTML</p>")),
                ],
            },
        },
        "0000ffff4444aaaa": {  # nur HTML, Text in einem großen Teil (attachmentId)
            "id": "0000ffff4444aaaa",
            "internalDate": "1765000000000",
            "payload": {
                "partId": "",
                "mimeType": "text/html",
                "headers": [{"name": "Subject", "value": "Reservierung"}],
                "body": {"size": 1, "attachmentId": "att-html"},
            },
        },
    }


@dataclass
class NachgebautesGmail:
    """Antwortet wie Google (Token, Profil, Suche, Nachrichten, Anhänge, Widerruf) – als (Status, Inhalt)."""

    nachrichten: dict[str, dict[str, object]] = field(default_factory=_nachrichten)
    anhaenge: dict[str, bytes] = field(
        default_factory=lambda: {"att-1": PDF, "att-3": PDF, "att-html": HTML_MAIL.encode()}
    )
    gesperrt: bool = False  # Dauer-Token widerrufen
    ohne_refresh: bool = False
    bereich: str = gmail.BEREICH
    anfragen: list[str] = field(default_factory=list)
    token_abrufe: int = 0
    widerrufen: list[str] = field(default_factory=list)
    challenge: str = ""
    rueckruf: str = "https://testserver/reisekosten/gmail/rueckruf"
    weitere_seite: str = ""  # nextPageToken der ersten Seite (leer: nur eine Seite)
    suchen: list[dict[str, str]] = field(default_factory=list)

    def __call__(self, anfrage: urllib.request.Request, max_bytes: int) -> tuple[int, bytes]:
        url = anfrage.full_url
        self.anfragen.append(url)
        if url == gmail.TOKEN_URI:
            return self._token(anfrage)
        if url == gmail.REVOKE_URI:
            assert isinstance(anfrage.data, bytes)
            self.widerrufen.append(dict(urllib.parse.parse_qsl(anfrage.data.decode()))["token"])
            return 200, b"{}"
        assert anfrage.get_header("Authorization") == "Bearer zugang-1"
        teile = urllib.parse.urlsplit(url)
        assert url.startswith(gmail.API)
        pfad = teile.path.removeprefix("/gmail/v1/users/me")
        parameter = dict(urllib.parse.parse_qsl(teile.query))
        if pfad == "/profile":
            return 200, json.dumps({"emailAddress": "ich@example.org"}).encode()
        if pfad == "/messages":
            assert parameter["maxResults"] == "25"
            self.suchen.append(parameter)
            if parameter.get("pageToken"):  # zweite Seite: nur die letzte Nachricht
                assert parameter["pageToken"] == self.weitere_seite
                return 200, json.dumps({"messages": [{"id": list(self.nachrichten)[-1]}]}).encode()
            ids = [{"id": i} for i in self.nachrichten] + [{"id": "../boese"}]
            antwort: dict[str, object] = {"messages": ids}
            if self.weitere_seite:
                antwort["nextPageToken"] = self.weitere_seite
            return 200, json.dumps(antwort).encode()
        if m := re.fullmatch(r"/messages/(\w+)/attachments/([\w-]+)", pfad):
            if m.group(2) not in self.anhaenge:
                return 404, b"{}"
            return 200, json.dumps({"data": _b64(self.anhaenge[m.group(2)])}).encode()
        if m := re.fullmatch(r"/messages/(\w+)", pfad):
            assert parameter["format"] == "full"
            if m.group(1) not in self.nachrichten:
                return 404, b"{}"
            return 200, json.dumps(self.nachrichten[m.group(1)]).encode()
        raise AssertionError(url)

    def _token(self, anfrage: urllib.request.Request) -> tuple[int, bytes]:
        assert isinstance(anfrage.data, bytes)
        f = dict(urllib.parse.parse_qsl(anfrage.data.decode()))
        assert (f["client_id"], f["client_secret"]) == (CLIENT_ID, "GOCSPX-test_geheimnis-123")
        self.token_abrufe += 1
        if f["grant_type"] == "authorization_code":
            if f["code"] != "code-1":
                return 400, json.dumps({"error": "invalid_grant"}).encode()
            assert f["redirect_uri"] == self.rueckruf
            if self.challenge:  # PKCE: Prüfwert passt zum Wert aus der Anmeldeadresse
                assert _b64(hashlib.sha256(f["code_verifier"].encode()).digest()) == self.challenge
            antwort: dict[str, object] = {
                "access_token": "zugang-1",
                "expires_in": 3599,
                "scope": self.bereich,
            }
            if not self.ohne_refresh:
                antwort["refresh_token"] = DAUER
            return 200, json.dumps(antwort).encode()
        assert f["grant_type"] == "refresh_token" and f["refresh_token"] == DAUER
        if self.gesperrt:
            return 400, json.dumps(
                {"error": "invalid_grant", "error_description": "Token has been expired"}
            ).encode()
        return 200, json.dumps({"access_token": "zugang-1", "expires_in": 3599}).encode()


def rechnungen_text(pfad: Path) -> str:
    return rechnung.text_aus_pdf(pfad.read_bytes())


def _gmail(google: NachgebautesGmail) -> Gmail:
    return Gmail(
        OAuthClient(CLIENT_ID, "GOCSPX-test_geheimnis-123"),
        Verbindung("ich@example.org", "", "dauer-1"),
        google,
    )


# --- Modul ---------------------------------------------------------------------------------------


def test_client_pruefen() -> None:
    c = gmail.lies_client(json.dumps(CLIENT).encode())
    assert c.client_id == CLIENT_ID
    assert "GOCSPX" not in repr(c)  # Geheimnis nie in Ausgaben


@pytest.mark.parametrize(
    ("daten", "text"),
    [
        ({"installed": CLIENT["web"]}, "Desktop"),
        ({"type": "service_account"}, "kein OAuth-Client"),
        ({"web": CLIENT["web"] | {"client_id": "x.apps.example.com"}}, "Client-ID"),
        ({"web": CLIENT["web"] | {"client_secret": ""}}, "Client-Geheimnis"),
        ({"web": CLIENT["web"] | {"token_uri": "https://boese.example/token"}}, "Anmeldeadressen"),
        ({"web": CLIENT["web"] | {"auth_uri": "https://boese.example/auth"}}, "Anmeldeadressen"),
    ],
)
def test_client_falsch(daten: dict[str, object], text: str) -> None:
    with pytest.raises(GmailFehler, match=text):
        gmail.lies_client(json.dumps(daten).encode())
    with pytest.raises(GmailFehler, match="JSON"):
        gmail.lies_client(b"\xff kein json")


def test_anmeldeadresse_mit_pkce() -> None:
    state, verifier, challenge = gmail.neue_anmeldung()
    assert challenge == _b64(hashlib.sha256(verifier.encode()).digest())
    assert len({state, gmail.neue_anmeldung()[0]}) == 2  # zufällig
    adresse = gmail.anmeldeadresse(OAuthClient(CLIENT_ID, "s"), "https://x/rueckruf", state, challenge)
    assert adresse.startswith("https://accounts.google.com/o/oauth2/auth?")
    p = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(adresse).query))
    assert p == {
        "client_id": CLIENT_ID,
        "redirect_uri": "https://x/rueckruf",
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/gmail.readonly",  # nur lesen
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }


def test_code_tauschen() -> None:
    client = OAuthClient(CLIENT_ID, "GOCSPX-test_geheimnis-123")
    rueckruf = "https://testserver/reisekosten/gmail/rueckruf"
    assert gmail.tausche_code(client, "code-1", rueckruf, "v", NachgebautesGmail()) == "dauer-1"
    with pytest.raises(GmailFehler, match="invalid_grant"):
        gmail.tausche_code(client, "falsch", rueckruf, "v", NachgebautesGmail())
    with pytest.raises(GmailFehler, match="Dauer-Token"):
        gmail.tausche_code(client, "code-1", rueckruf, "v", NachgebautesGmail(ohne_refresh=True))
    with pytest.raises(GmailFehler, match="nicht erlaubt"):
        gmail.tausche_code(client, "code-1", rueckruf, "v", NachgebautesGmail(bereich="openid email"))


def test_suche_findet_anhaenge_in_verschachtelten_teilen() -> None:
    google = NachgebautesGmail()
    g = _gmail(google)
    nachrichten = g.suche("has:attachment")
    assert [n.id for n in nachrichten] == [
        "0000aaaa1111bbbb",
        "0000cccc2222dddd",
        "0000eeee3333ffff",  # auch ohne Anhang (Buchungsbestätigung)
        "0000ffff4444aaaa",
    ]
    assert nachrichten[2].anhaenge == () and nachrichten[2].betreff.endswith("Ihre Buchung ist bestätigt")
    erste = nachrichten[0]
    assert erste.datum == "2025-11-05"
    assert "\r" not in erste.betreff and "\n" not in erste.betreff and GEMEIN in erste.betreff
    assert [(a.id, a.name) for a in erste.anhaenge] == [
        ("0000aaaa1111bbbb:1.0", "Rechnung.pdf"),
        ("0000aaaa1111bbbb:3", f"{GEMEIN}.pdf"),  # octet-stream mit Endung .pdf; GIF nicht
    ]
    assert not any("boese" in u for u in google.anfragen)  # ungültige ID nicht abgefragt
    anzahl = len(google.anfragen)
    g.suche("has:attachment")
    assert len(google.anfragen) == anzahl + 1  # Nachrichten zwischengespeichert, nur die Suche neu
    assert google.token_abrufe == 1  # Zugriffstoken wiederverwendet


def test_mailtext_ohne_links_und_pin() -> None:
    g = _gmail(NachgebautesGmail())
    text = g.mailtext("0000eeee3333ffff")  # Textteil hat Vorrang vor HTML
    assert "Anreise Dienstag, 9. März 2027" in text
    assert "4711" not in text and "PIN: [entfernt]" in text
    assert "https://" not in text and "geheim123" not in text and "[Link entfernt]" in text


def test_mailtext_aus_html() -> None:
    text = _gmail(NachgebautesGmail()).mailtext("0000ffff4444aaaa")
    assert [z for z in text.splitlines() if z][:2] == ["Anreise 9. März", "Hotel & Söhne"]
    assert "color" not in text and "alert" not in text and "x.example" not in text
    assert "beispiel.example" not in text
    with pytest.raises(GmailFehler, match="Ungültige"):
        _gmail(NachgebautesGmail()).mailtext("../x")


def test_anhang_laden() -> None:
    g = _gmail(NachgebautesGmail())
    g.suche("x")
    assert g.lade("0000aaaa1111bbbb:1.0") == PDF
    assert g.lade("0000cccc2222dddd:1") == b"MZ kein Bild"  # klein: direkt in der Nachricht
    with pytest.raises(GmailFehler, match="nicht gefunden"):
        g.lade("0000aaaa1111bbbb:2")  # GIF ist kein Beleg
    with pytest.raises(GmailFehler, match="Ungültige"):
        g.lade("../etc:1")


def test_zu_grosser_anhang(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(belege, "MAX_GROESSE", 100)
    g = _gmail(NachgebautesGmail())
    with pytest.raises(GmailFehler, match="größer"):
        g.lade("0000aaaa1111bbbb:1.0")


def test_widerrufenes_token() -> None:
    with pytest.raises(NeuVerbinden, match="neu verbinden"):
        _gmail(NachgebautesGmail(gesperrt=True)).suche("x")


def test_suchausdruck_ohne_filter_unveraendert() -> None:
    assert gmail.suchausdruck(gmail.STANDARD_SUCHE, None, None, "alle") == gmail.STANDARD_SUCHE


def test_suchausdruck_zeitraum_ersetzt_jahresgrenze() -> None:
    basis = "newer_than:1y -older_than:2d after:2020/1/1 before:2030/1/1 (Buchung OR booking)"
    q = gmail.suchausdruck(basis, date(2025, 1, 1), date(2025, 3, 31), "alle")
    assert q == "(Buchung OR booking) after:2025/01/01 before:2025/04/01"  # before ist exklusiv
    assert gmail.suchausdruck("newer_than:1y", date(2024, 2, 29), None, "alle") == "after:2024/02/29"
    assert gmail.suchausdruck("x", None, date(2025, 12, 31), "alle") == "x before:2026/01/01"


def test_suchausdruck_art() -> None:
    buchung = gmail.suchausdruck("newer_than:1y", None, None, "buchung")
    assert buchung.startswith("newer_than:1y (") and "Buchungsbestätigung" in buchung
    assert gmail.suchausdruck("newer_than:1y", None, None, "rechnung") == "newer_than:1y has:attachment"
    with pytest.raises(ValueError):
        gmail.suchausdruck("x", None, None, "boese")
    with pytest.raises(ValueError):
        gmail.suchausdruck("x", date(2025, 2, 1), date(2025, 1, 31), "alle")


def test_suche_blaettern() -> None:
    google = NachgebautesGmail(weitere_seite="12345678901234567890")
    g = _gmail(google)
    erste, weiter = g.suche_seite("has:attachment")
    assert len(erste) == 4 and weiter == "12345678901234567890"
    zweite, weiter = g.suche_seite("has:attachment", "12345678901234567890")
    assert [n.id for n in zweite] == ["0000ffff4444aaaa"] and weiter == ""
    assert google.suchen[-1]["pageToken"] == "12345678901234567890"
    with pytest.raises(GmailFehler):
        g.suche_seite("x", "../boese")


@pytest.mark.parametrize("suche", ["", "a\nb", "x" * 301, "\x00"])
def test_suche_pruefen(suche: str) -> None:
    with pytest.raises(ValueError):
        gmail.pruefe_suche(suche)


# --- Seiten --------------------------------------------------------------------------------------


def _app(tmp_path: Path) -> FastAPI:
    daten = tmp_path / "daten"
    daten.mkdir()
    (tmp_path / "geheim").mkdir(mode=0o700)
    mit_konto(daten)
    app = erstelle_app(
        lade_einstellungen(
            {"REISEKOSTEN_DATENVERZEICHNIS": str(daten), "REISEKOSTEN_GEHEIM": str(tmp_path / "geheim")}
        )
    )
    innen = innere_app(app)
    innen.state.uhr = StellbareUhr()
    innen.state.gmail_transport = NachgebautesGmail()
    return app


@pytest.fixture
def c(tmp_path: Path) -> TestClient:
    testclient = client(_app(tmp_path))
    assert anmelden(testclient) == 303
    return testclient


def _google(c: TestClient) -> NachgebautesGmail:
    g = innere_app(c.app).state.gmail_transport  # type: ignore[arg-type]
    assert isinstance(g, NachgebautesGmail)
    return g


def _client_hochladen(c: TestClient, inhalt: bytes, passwort: str = PASSWORT) -> int:
    antwort = c.post(
        "/system/gmail/client",
        data={"passwort": passwort},
        files={"datei": ("client.json", inhalt, "application/json")},
    )
    return int(antwort.status_code)


def _verbinden_starten(c: TestClient) -> str:
    seite = c.post("/system/gmail/verbinden", data={"passwort": PASSWORT})
    assert seite.status_code == 200, seite.text
    treffer = re.search(r'href="(https://accounts\.google\.com/[^"]+)"', seite.text)
    assert treffer and "Weiter zu Google" in seite.text
    p = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(treffer.group(1).replace("&amp;", "&")).query))
    _google(c).challenge = p["code_challenge"]
    assert p["redirect_uri"] == "https://testserver/reisekosten/gmail/rueckruf"
    return p["state"]


def _verbunden(c: TestClient, tmp_path: Path) -> None:
    assert _client_hochladen(c, json.dumps(CLIENT).encode()) == 303
    state = _verbinden_starten(c)
    antwort = c.get("/gmail/rueckruf", params={"state": state, "code": "code-1"})
    assert antwort.status_code == 200, antwort.text


def test_nicht_eingerichtet(c: TestClient) -> None:
    assert "noch nicht verbunden" in c.get("/gmail").text
    seite = c.get("/system").text
    assert "https://testserver/reisekosten/gmail/rueckruf" in seite  # zum Eintragen bei Google
    assert "/system/gmail/verbinden" not in seite  # erst nach dem Client


def test_client_hochladen(c: TestClient, tmp_path: Path) -> None:
    assert _client_hochladen(c, json.dumps(CLIENT).encode(), passwort="falsch") == 400
    assert _client_hochladen(c, json.dumps({"installed": CLIENT["web"]}).encode()) == 400
    assert not (tmp_path / "geheim" / "gmail-client.json").exists()
    assert _client_hochladen(c, json.dumps(CLIENT).encode()) == 303
    datei = tmp_path / "geheim" / "gmail-client.json"
    assert oct(datei.stat().st_mode)[-3:] == "600"
    seite = c.get("/system").text
    assert "Projekt 123456789012-…" in seite and "GOCSPX" not in seite


def test_verbinden_und_rueckruf(c: TestClient, tmp_path: Path) -> None:
    _client_hochladen(c, json.dumps(CLIENT).encode())
    state = _verbinden_starten(c)
    ohne_cookie = client(c.app)  # type: ignore[arg-type]  # Rückruf kommt von Google: ohne Sitzungs-Cookie (SameSite=Strict)
    antwort = ohne_cookie.get("/gmail/rueckruf", params={"state": state, "code": "code-1"})
    assert antwort.status_code == 200 and "Gmail verbunden: ich@example.org" in antwort.text
    assert "/reisekosten/system#gmail" in antwort.text
    token = tmp_path / "geheim" / "gmail-token.json"
    assert oct(token.stat().st_mode)[-3:] == "600"
    assert json.loads(token.read_text())["refresh_token"] == DAUER
    assert "dauer-1" not in antwort.text and "dauer-1" not in c.get("/system").text
    assert "verbunden mit <strong>ich@example.org</strong>" in c.get("/system").text
    # state gilt nur einmal
    noch_mal = ohne_cookie.get("/gmail/rueckruf", params={"state": state, "code": "code-1"})
    assert noch_mal.status_code == 400 and "ungültig oder abgelaufen" in noch_mal.text


def test_rueckruf_abgelehnt_oder_unbekannt(c: TestClient, tmp_path: Path) -> None:
    _client_hochladen(c, json.dumps(CLIENT).encode())
    assert c.get("/gmail/rueckruf", params={"state": "x" * 30, "code": "code-1"}).status_code == 400
    assert c.get("/gmail/rueckruf", params={"state": "<script>", "code": "c"}).status_code == 400
    state = _verbinden_starten(c)
    antwort = c.get("/gmail/rueckruf", params={"state": state, "error": "access_denied"})
    assert antwort.status_code == 400 and "nicht erlaubt" in antwort.text
    state = _verbinden_starten(c)
    antwort = c.get("/gmail/rueckruf", params={"state": state, "code": "falsch"})
    assert antwort.status_code == 502 and "invalid_grant" in antwort.text
    assert not (tmp_path / "geheim" / "gmail-token.json").exists()


def test_anmeldung_laeuft_ab(c: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _client_hochladen(c, json.dumps(CLIENT).encode())
    jetzt = [1000.0]
    monkeypatch.setattr(system_routen, "_monoton", lambda: jetzt[0])
    state = _verbinden_starten(c)
    jetzt[0] += 601
    assert c.get("/gmail/rueckruf", params={"state": state, "code": "code-1"}).status_code == 400


def test_verbinden_braucht_passwort(c: TestClient) -> None:
    _client_hochladen(c, json.dumps(CLIENT).encode())
    antwort = c.post("/system/gmail/verbinden", data={"passwort": "falsch"})
    assert antwort.status_code == 400 and "accounts.google.com" not in antwort.text


def _entwurf_nr(antwort: httpx.Response) -> int:
    assert antwort.status_code == 303, antwort.text
    treffer = re.fullmatch(r"/reisekosten/entwuerfe/(\d+)", antwort.headers["location"])
    assert treffer, antwort.headers["location"]
    return int(treffer.group(1))


def test_liste_mit_und_ohne_anhang(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    seite = c.get("/gmail").text
    assert "Nachrichten (4)" in seite
    assert seite.count(">Als Buchung übernehmen</button>") == 4
    assert seite.count("Als Rechnung übernehmen:") == 3  # zwei PDFs, ein „Foto“; GIF nicht
    assert "<script>alert" not in seite and "&lt;script&gt;" in seite
    assert "logo.gif" not in seite


def test_als_rechnung_uebernehmen(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    nr = _entwurf_nr(c.post("/gmail/0000aaaa1111bbbb:1.0/rechnung"))
    formular = c.get(f"/entwuerfe/{nr}").text  # direkt das vorausgefüllte Wochenformular
    assert 'value="2026-11-03T' in formular
    db = verbinde(tmp_path / "daten")
    try:
        assert list(liste_gmail(db)) == ["0000aaaa1111bbbb:1.0"]
        datei, name, buchung = db.execute("SELECT datei, originalname, buchung FROM entwurf").fetchone()
        assert db.execute("SELECT count(*) FROM entwurf").fetchone()[0] == 1
        assert buchung == 0  # Anhang = Rechnung
    finally:
        db.close()
    assert name == "Rechnung.pdf" and datei.startswith("belege/2026/")  # Jahr der Anreise aus dem PDF
    # noch einmal: kein zweiter Entwurf
    assert c.post("/gmail/0000aaaa1111bbbb:1.0/rechnung").headers["location"] == "/reisekosten/gmail"
    assert "</svg> Rechnung.pdf übernommen" in c.get("/gmail").text
    # kein Beleg (kein PDF/Bild): abgelehnt, nichts gemerkt
    kaputt = c.post("/gmail/0000cccc2222dddd:1/rechnung")
    assert kaputt.status_code == 400 and "Nicht übernommen" in kaputt.text
    assert c.post("/gmail/../x:1/rechnung").status_code in (303, 404)
    assert c.post("/gmail/0000aaaa1111bbbb:9/rechnung").status_code == 502  # gibt es nicht


def test_als_buchung_uebernehmen_bis_in_die_planung(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    nr = _entwurf_nr(c.post("/gmail/0000eeee3333ffff/buchung"))
    formular = c.get(f"/entwuerfe/{nr}").text
    assert 'value="2027-03-09T' in formular and 'value="2027-03-11T' in formular
    assert "Hotel Beispielhof &#34;Am Fluss&#34; &amp; Söhne by XY" in formular
    assert "kostenlos stornierbar bis 07.03.2027 23:59" in formular  # Notiz
    assert 'value="126,26"' in formular and 'value="4,00"' in formular
    assert "keine Rechnung" in formular
    db = verbinde(tmp_path / "daten")
    try:
        datei, name, buchung = db.execute("SELECT datei, originalname, buchung FROM entwurf").fetchone()
    finally:
        db.close()
    assert buchung == 1  # Mailtext = Buchungsbestätigung
    assert "Buchung anlegen" in formular and "Kosten laut Buchung (vorläufig)" in formular
    assert datei.startswith("belege/2027/")  # Jahr der Anreise
    assert name == "Mail 2025-12-06 Danke! Ihre Buchung ist bestätigt.pdf"  # ohne Emoji
    abgelegt = rechnungen_text(tmp_path / "daten" / datei)
    assert "4711" not in abgelegt and "geheim123" not in abgelegt and "Betreff:" in abgelegt
    antwort = c.post(
        "/aufenthalte",
        data={
            "anreise": "2027-03-09T07:00", "abreise": "2027-03-11T18:00",
            "unterkunft": "Hotel Beispielhof", "familienheimfahrt": "1", "gestellt_fruehstueck": "0",
            "gestellt_mittag_abend": "0", "entwurf": str(nr),
            "pos_ok_0": "1", "pos_art_0": "uebernachtung", "pos_betrag_0": "126,26",
            "pos_ok_1": "1", "pos_art_1": "city_tax", "pos_betrag_1": "4,00",
        },
    )  # fmt: skip
    assert antwort.status_code == 303
    db = verbinde(tmp_path / "daten")
    try:  # ohne Feld „art“ entscheidet der Entwurf: Buchung; ohne „stand“: in der Zukunft gebucht
        assert db.execute("SELECT buchung FROM beleg").fetchone()[0] == 1
        assert db.execute("SELECT stand FROM aufenthalt").fetchone()[0] == "gebucht"
    finally:
        db.close()
    planung = c.get("/planung?ab=2027-03&monate=3&ansicht=liste").text
    assert "Hotel Beispielhof" in planung and "130,26" in planung
    assert re.search(r'symbol gut"[^>]*>.*?</svg> gebucht', planung) and "(vorläufig)" in planung
    assert "</svg> als Buchung übernommen" in c.get("/gmail").text


def test_ausblenden_und_wieder(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    c.post("/gmail/0000aaaa1111bbbb/ignorieren", data={"name": GEMEIN})
    seite = c.get("/gmail").text
    assert "Nachrichten (3)" in seite and "Ausgeblendet (1)" in seite
    c.post("/gmail/0000aaaa1111bbbb/wieder")
    assert "Ausgeblendet (" not in c.get("/gmail").text


def test_filter_und_aeltere_laden(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    _google(c).weitere_seite = "98765432109876543210"
    seite = c.get("/gmail", params={"von": "2025-01-01", "bis": "2025-03-31", "art": "buchung"})
    assert seite.status_code == 200, seite.text
    q = _google(c).suchen[-1]["q"]
    assert "newer_than" not in q and "after:2025/01/01 before:2025/04/01" in q and "Buchungsbestätigung" in q
    assert 'value="2025-01-01"' in seite.text and 'value="buchung" selected' in seite.text
    treffer = re.search(r'href="([^"]*weiter=98765432109876543210[^"]*)"[^>]*>Ältere laden', seite.text)
    assert treffer, seite.text
    adresse = treffer.group(1).replace("&amp;", "&").removeprefix("/reisekosten")
    zweite = c.get(adresse)
    assert (
        zweite.status_code == 200 and "Nachrichten (1)" in zweite.text and "Ältere laden" not in zweite.text
    )
    assert _google(c).suchen[-1]["q"] == q and _google(c).suchen[-1]["pageToken"] == "98765432109876543210"
    assert "Neueste anzeigen" in zweite.text
    # Ausblenden auf Seite 2 führt zurück auf dieselbe Ansicht
    ansicht = urllib.parse.urlsplit(adresse).query
    antwort = c.post("/gmail/0000ffff4444aaaa/ignorieren", data={"name": "x", "ansicht": ansicht})
    assert antwort.headers["location"] == "/reisekosten/gmail?" + ansicht
    boese = c.post("/gmail/0000ffff4444aaaa/wieder", data={"ansicht": "x=1&von=<script>"})
    assert boese.headers["location"] == "/reisekosten/gmail"


@pytest.mark.parametrize(
    "params",
    [
        {"von": "2025-02-30"},
        {"von": "2025-03-01", "bis": "2025-02-01"},
        {"art": "<script>"},
        {"weiter": "../x"},
    ],
)
def test_filter_falsch(c: TestClient, tmp_path: Path, params: dict[str, str]) -> None:
    _verbunden(c, tmp_path)
    anzahl = len(_google(c).suchen)
    seite = c.get("/gmail", params=params)
    assert seite.status_code == 400 and 'role="alert"' in seite.text and "<script>" not in seite.text
    assert len(_google(c).suchen) == anzahl  # nichts an Google geschickt


def test_ohne_filter_wie_bisher(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    seite = c.get("/gmail").text
    assert _google(c).suchen[-1]["q"] == gmail.STANDARD_SUCHE and "pageToken" not in _google(c).suchen[-1]
    assert "Ältere laden" not in seite and "Neueste anzeigen" not in seite


def test_abgelaufene_verbindung(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    _google(c).gesperrt = True
    innere_app(c.app).state.gmail_zwischenspeicher = None  # type: ignore[arg-type]  # neues Zugriffstoken nötig
    seite = c.get("/gmail")
    assert seite.status_code == 502 and "neu verbinden" in seite.text
    assert "/reisekosten/system#gmail" in seite.text


def test_trennen(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    assert c.post("/system/gmail/trennen", data={"passwort": "falsch"}).status_code == 400
    assert c.post("/system/gmail/trennen", data={"passwort": PASSWORT}).status_code == 303
    assert _google(c).widerrufen == ["dauer-1"]  # auch bei Google zurückgezogen
    assert not (tmp_path / "geheim" / "gmail-token.json").exists()
    assert (tmp_path / "geheim" / "gmail-client.json").exists()
    assert "noch nicht verbunden" in c.get("/gmail").text


def test_client_entfernen_trennt_auch(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    assert c.post("/system/gmail/client/entfernen", data={"passwort": PASSWORT}).status_code == 303
    assert list((tmp_path / "geheim").iterdir()) == []


def test_suche_einstellen(c: TestClient, tmp_path: Path) -> None:
    assert c.post("/system/gmail/suche", data={"suche": "a\nb"}).status_code == 400
    assert (
        c.post("/system/gmail/suche", data={"suche": " from:hotel.example has:attachment "}).status_code
        == 303
    )
    db = verbinde(tmp_path / "daten")
    try:
        assert lade_einstellung(db, "gmail_suche") == "from:hotel.example has:attachment"
    finally:
        db.close()
    _verbunden(c, tmp_path)
    c.get("/gmail")
    suche = [u for u in _google(c).anfragen if "/messages?" in u][-1]
    assert (
        dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(suche).query))["q"]
        == "from:hotel.example has:attachment"
    )
    c.post("/system/gmail/suche", data={"zuruecksetzen": "1"})
    assert gmail.STANDARD_SUCHE.split()[0] in c.get("/system").text


# --- Vorschau, Zurück, Zurücksetzen -------------------------------------------------------------

_WOCHE = {
    "anreise": "2027-03-09T07:00", "abreise": "2027-03-11T18:00",
    "unterkunft": "Hotel Beispielhof", "familienheimfahrt": "1", "gestellt_fruehstueck": "0",
    "gestellt_mittag_abend": "0",
}  # fmt: skip


def _abfrage(sql: str, tmp_path: Path) -> list[tuple[object, ...]]:
    db = verbinde(tmp_path / "daten")
    try:
        return [tuple(z) for z in db.execute(sql)]
    finally:
        db.close()


def _block(seite: str, betreff: str) -> str:
    """HTML des Listeneintrags mit diesem Betreff."""
    start = seite.index(betreff)
    return seite[start : seite.find("</li>", start)]


def test_vorschau_zeitraum_in_der_liste(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    seite = c.get("/gmail").text
    buchung = _block(seite, "Danke! Ihre Buchung ist bestätigt")
    assert "Di 09.03.–Do 11.03.2027" in buchung and "KW 10" in buchung and "2 Nächte" in buchung
    assert "stornierbar bis 07.03.2027 23:59" in buchung
    assert "schon erfasst" not in buchung
    assert "KW " not in _block(seite, "klein") and "KW " not in _block(seite, "Reservierung")
    # Woche schon da → Hinweis mit Link (z. B. doppelte Buchungsmail)
    assert c.post("/aufenthalte", data=_WOCHE).status_code == 303
    (woche,) = _abfrage("SELECT id FROM aufenthalt", tmp_path)
    buchung = _block(c.get("/gmail").text, "Danke! Ihre Buchung ist bestätigt")
    assert "schon erfasst" in buchung and f'href="/reisekosten/aufenthalte/{woche[0]}"' in buchung


def test_vorschau_angrenzende_woche_ist_kein_treffer(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    danach = _WOCHE | {"anreise": "2027-03-11T07:00", "abreise": "2027-03-12T18:00"}  # beginnt am Abreisetag
    assert c.post("/aufenthalte", data=danach).status_code == 303
    assert "schon erfasst" not in _block(c.get("/gmail").text, "Danke! Ihre Buchung ist bestätigt")


def test_zurueck_zu_gmail_und_verwerfen_setzt_zurueck(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    ansicht = "von=2025-01-01&art=buchung"
    antwort = c.post("/gmail/0000eeee3333ffff/buchung", data={"ansicht": ansicht})
    assert antwort.status_code == 303
    ort = antwort.headers["location"]
    assert re.fullmatch(r"/reisekosten/entwuerfe/\d+\?ansicht=von%3D2025-01-01%26art%3Dbuchung", ort), ort
    nr = int(re.findall(r"\d+", ort.split("?")[0])[0])
    formular = c.get(ort.removeprefix("/reisekosten")).text
    assert (
        'href="/reisekosten/gmail?von=2025-01-01&amp;art=buchung"' in formular
        and "Zurück zu Gmail" in formular
    )
    assert f'name="ansicht" value="{ansicht.replace("&", "&amp;")}"' in formular
    (datei,) = _abfrage("SELECT datei FROM entwurf", tmp_path)[0]
    verworfen = c.post(f"/entwuerfe/{nr}/loeschen", data={"ansicht": ansicht})
    assert verworfen.headers["location"] == "/reisekosten/gmail?von=2025-01-01&art=buchung"
    assert _abfrage("SELECT * FROM entwurf", tmp_path) == []
    assert not (tmp_path / "daten" / str(datei)).exists()
    assert _abfrage("SELECT * FROM gmail_anhang", tmp_path) == []  # Mail wieder frei
    seite = c.get("/gmail").text
    assert (
        "</svg> als Buchung übernommen" not in seite and seite.count(">Als Buchung übernehmen</button>") == 4
    )
    # ohne Ansicht: zurück zur ungefilterten Gmail-Seite; Entwurf ohne Gmail-Herkunft wie bisher zur Übersicht
    nr = _entwurf_nr(c.post("/gmail/0000eeee3333ffff/buchung"))
    assert "Zurück zu Gmail" in c.get(f"/entwuerfe/{nr}").text
    assert c.post(f"/entwuerfe/{nr}/loeschen").headers["location"] == "/reisekosten/gmail"


def test_zuruecksetzen_offener_entwurf(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    nr = _entwurf_nr(c.post("/gmail/0000aaaa1111bbbb:1.0/rechnung"))
    eintrag = _block(c.get("/gmail").text, "Ihre Buchung")
    assert "</svg> Rechnung.pdf übernommen" in eintrag and f'href="/reisekosten/entwuerfe/{nr}"' in eintrag
    antwort = c.post("/gmail/0000aaaa1111bbbb:1.0/zuruecksetzen", data={"ansicht": "art=rechnung"})
    assert antwort.headers["location"] == "/reisekosten/gmail?art=rechnung"
    assert c.get(f"/entwuerfe/{nr}").status_code == 404
    assert _abfrage("SELECT * FROM gmail_anhang", tmp_path) == []
    assert 'Als Rechnung übernehmen: <span class="name">Rechnung.pdf' in c.get("/gmail").text
    assert c.post("/gmail/../boese/zuruecksetzen").status_code in (303, 404)  # unbekannt: nichts passiert


def test_zuruecksetzen_nach_angelegter_woche_laesst_woche_stehen(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    nr = _entwurf_nr(c.post("/gmail/0000eeee3333ffff/buchung"))
    daten = _WOCHE | {
        "entwurf": str(nr),
        "pos_ok_0": "1",
        "pos_art_0": "uebernachtung",
        "pos_betrag_0": "126,26",
    }
    assert c.post("/aufenthalte", data=daten).status_code == 303
    ((woche, beleg),) = _abfrage("SELECT aufenthalt_id, id FROM beleg", tmp_path)
    assert _abfrage("SELECT entwurf_id, beleg_id FROM gmail_anhang", tmp_path) == [(None, beleg)]
    eintrag = _block(c.get("/gmail").text, "Danke! Ihre Buchung ist bestätigt")
    assert (
        "</svg> als Buchung übernommen" in eintrag and f'href="/reisekosten/aufenthalte/{woche}"' in eintrag
    )
    assert "bleibt in der Woche" in eintrag
    assert (
        "Di 09.03.–Do 11.03.2027" in eintrag and "schon erfasst" not in eintrag
    )  # eigene Woche: kein Hinweis
    c.post("/gmail/0000eeee3333ffff:mail/zuruecksetzen")
    assert _abfrage("SELECT * FROM gmail_anhang", tmp_path) == []
    assert _abfrage("SELECT id FROM beleg", tmp_path) == [(beleg,)]  # Beleg und Woche bleiben
    assert _abfrage("SELECT id FROM aufenthalt", tmp_path) == [(woche,)]


def test_ausgeblendete_mail_zuruecksetzen(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    c.post("/gmail/0000aaaa1111bbbb/ignorieren", data={"name": "x"})
    c.post("/gmail/0000aaaa1111bbbb/zuruecksetzen")
    assert "Ausgeblendet (" not in c.get("/gmail").text


def test_migration_verknuepft_gmail_mit_entwurf_und_beleg(tmp_path: Path) -> None:
    from reisekosten.datenbank import SCHEMA_VERSIONEN, migriere

    daten = tmp_path / "d"
    daten.mkdir()
    db = verbinde(daten)
    for nummer, skript in enumerate(SCHEMA_VERSIONEN[:7], start=1):
        db.executescript(f"BEGIN; {skript} PRAGMA user_version = {nummer}; COMMIT;")
    db.executescript(
        "INSERT INTO aufenthalt (id, anreise, abreise, notiz)"
        " VALUES (1, '2026-10-06T07:00', '2026-10-08T18:00', '');"
        "INSERT INTO beleg (id, aufenthalt_id, datei, originalname, typ, groesse, hochgeladen) VALUES"
        " (5, 1, 'belege/2026/a.pdf', 'Mail 2026-10-01 Buchung.pdf', 'application/pdf', 1, 'x');"
        "INSERT INTO entwurf (id, datei, originalname, typ, groesse, hochgeladen) VALUES"
        " (7, 'belege/2026/b.pdf', 'Rechnung.pdf', 'application/pdf', 1, 'x');"
        "INSERT INTO gmail_anhang (id, name, status, geaendert) VALUES"
        " ('aaaa1111bbbb2222:mail', 'Mail 2026-10-01 Buchung.pdf', 'uebernommen', 'x'),"
        " ('cccc3333dddd4444:1', 'Rechnung.pdf', 'uebernommen', 'x'),"
        " ('eeee5555ffff6666', 'Mail 2026-10-01 Buchung.pdf', 'ignoriert', 'x');"
    )
    migriere(db)
    zeilen = {z[0]: (z[1], z[2]) for z in db.execute("SELECT id, entwurf_id, beleg_id FROM gmail_anhang")}
    db.close()
    assert zeilen == {
        "aaaa1111bbbb2222:mail": (None, 5),
        "cccc3333dddd4444:1": (7, None),
        "eeee5555ffff6666": (None, None),  # ausgeblendet: keine Verknüpfung
    }


def test_nur_buchungen_ohne_werbung_und_bewertungen() -> None:
    q = gmail.suchausdruck(gmail.STANDARD_SUCHE, None, None, "buchung")
    for teil in ("-category:promotions", "-category:social", "-subject:Bewerten", "-from:newsletter"):
        assert teil in q
    assert "Hotel" in q  # Bezug zur Unterkunft nötig
    assert "-category:promotions" not in gmail.suchausdruck(gmail.STANDARD_SUCHE, None, None, "alle")
    assert gmail.suchausdruck("x" * gmail.MAX_SUCHE, None, None, "buchung")  # lange Grundsuche geht


# --- Geschwindigkeit -------------------------------------------------------------------------------


@dataclass
class GleichzeitigZaehlendesGmail(NachgebautesGmail):
    """Wie Google, aber jede Nachricht braucht etwas Zeit; zählt, wie viele Abrufe gleichzeitig laufen."""

    laufend: int = 0
    hoechstens: int = 0
    sperre: threading.Lock = field(default_factory=threading.Lock)

    def __call__(self, anfrage: urllib.request.Request, max_bytes: int) -> tuple[int, bytes]:
        einzeln = "/messages/" in anfrage.full_url
        if einzeln:
            with self.sperre:
                self.laufend += 1
                self.hoechstens = max(self.hoechstens, self.laufend)
            time.sleep(0.05)
        try:
            return super().__call__(anfrage, max_bytes)
        finally:
            if einzeln:
                with self.sperre:
                    self.laufend -= 1


def test_suche_laedt_nachrichten_gleichzeitig() -> None:
    google = GleichzeitigZaehlendesGmail()
    basis = google.nachrichten["0000eeee3333ffff"]
    for i in range(20):
        kennung = f"1111{i:04d}aaaa{i:04d}"
        google.nachrichten[kennung] = json.loads(json.dumps(basis)) | {"id": kennung}
    nachrichten = _gmail(google).suche("x")
    assert [n.id for n in nachrichten] == list(google.nachrichten)  # Reihenfolge wie bei Google
    assert 1 < google.hoechstens <= gmail.GLEICHZEITIG


def test_lade_anzeige(c: TestClient, tmp_path: Path) -> None:
    _verbunden(c, tmp_path)
    _google(c).weitere_seite = "98765432109876543210"
    seite = c.get("/gmail").text
    assert 'class="gmail-filter" data-laedt' in seite  # Suchen
    assert re.search(r"<a [^>]*data-laedt[^>]*>Ältere laden", seite)
    assert 'action="/reisekosten/gmail/0000eeee3333ffff/buchung" class="inline" data-laedt' in seite
    assert re.search(r'<a [^>]*href="/reisekosten/gmail"[^>]*data-laedt', c.get("/eingang").text)
    js = c.get("/statisch/app.js").text
    assert "data-laedt" in js and "pageshow" in js  # beim Zurückblättern wieder normal
