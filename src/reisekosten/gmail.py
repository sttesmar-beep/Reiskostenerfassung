"""Gmail: Buchungsbestätigungen und Rechnungen finden – nur lesen, per OAuth.

Übernommen werden Anhänge (Rechnungen) oder der Mailtext selbst (Buchungsbestätigung ohne Anhang); aus dem
Mailtext werden Links und die Buchungs-PIN entfernt, bevor er gespeichert wird.

Ablauf: Der Kontoinhaber erlaubt einmal bei Google den Lesezugriff (Bereich gmail.readonly). Die App
erhält dafür ein Dauer-Token (refresh_token), das als Datei außerhalb des Repositorys liegt (Rechte 600).
Damit holt sie bei Bedarf ein kurzlebiges Zugriffstoken. In Gmail wird nichts verändert.
Schutz der Anmeldung: Zufalls-„state“ (einmalig, 10 Minuten) und PKCE (S256).
Tokens, Codes und Client-Geheimnis werden nie protokolliert und nie angezeigt.
"""

from __future__ import annotations

import base64
import hashlib
import html.parser
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from reisekosten import belege
from reisekosten.drive import MIME_TYPEN
from reisekosten.drive import TOKEN_URI as TOKEN_URI

log = logging.getLogger(__name__)

AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
_AUTH_URIS = (AUTH_URI, "https://accounts.google.com/o/oauth2/v2/auth")
REVOKE_URI = "https://oauth2.googleapis.com/revoke"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
BEREICH = "https://www.googleapis.com/auth/gmail.readonly"
STANDARD_SUCHE = (
    "newer_than:1y "
    "(Rechnung OR Buchungsbestätigung OR Reservierung OR Buchung OR invoice OR booking OR confirmation)"
)
MAX_MAILTEXT = 2 * 1024 * 1024
MAX_SUCHE = 300  # Zeichen
MAX_NACHRICHTEN = 25  # je Suche (jede Nachricht ist eine Anfrage)
GLEICHZEITIG = 8  # Abrufe bei Google gleichzeitig (weit unter Googles Grenze je Nutzer und Sekunde)
MAX_CLIENT = 16 * 1024  # Client-Datei beim Hochladen
MAX_ANTWORT = 10 * 1024 * 1024
ZEITLIMIT = 30
_NACHRICHT_ID = re.compile(r"[0-9a-f]{8,32}")
_TEIL = re.compile(r"[0-9]{1,4}(?:\.[0-9]{1,4}){0,5}")
_ANHANG_ID = re.compile(r"([0-9a-f]{8,32}):([0-9]{1,4}(?:\.[0-9]{1,4}){0,5})")
_SEITE = re.compile(r"[0-9A-Za-z_-]{1,200}")  # nextPageToken von Gmail
_STEUERZEICHEN = re.compile(r"[\x00-\x1f\x7f]")
_ENDUNGEN = (".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic")


def parallel[T, E](arbeit: Callable[[E], T], eingaben: Iterable[E]) -> list[T]:
    """Ergebnisse in der Reihenfolge der Eingaben; bis zu GLEICHZEITIG Abrufe gleichzeitig (Netz-Wartezeit).
    Ein Fehler wird wie beim einzelnen Abruf weitergereicht."""
    liste = list(eingaben)
    if len(liste) <= 1:
        return [arbeit(e) for e in liste]
    with ThreadPoolExecutor(max_workers=min(GLEICHZEITIG, len(liste)), thread_name_prefix="gmail") as pool:
        return list(pool.map(arbeit, liste))


class GmailFehler(Exception):
    """Fehler beim Zugriff auf Gmail; der Text ist für die Oberfläche gedacht (ohne Geheimnisse)."""


class NeuVerbinden(GmailFehler):
    """Google akzeptiert das Dauer-Token nicht mehr (widerrufen, abgelaufen): neu verbinden."""


def gueltige_anhang_id(wert: str) -> bool:
    """Anhang-Kennung der App: „<Nachricht-ID>:<Teil-Nummer>“."""
    return bool(_ANHANG_ID.fullmatch(wert))


def gueltige_nachricht_id(wert: str) -> bool:
    return bool(_NACHRICHT_ID.fullmatch(wert))


class _HtmlText(html.parser.HTMLParser):
    """Sichtbarer Text einer HTML-Mail, Blöcke und Tabellenzeilen als eigene Zeilen."""

    BLOCK = frozenset(
        ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "hr")
    )
    UNSICHTBAR = frozenset(("script", "style", "head", "title"))

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.teile: list[str] = []
        self._versteckt = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.UNSICHTBAR:
            self._versteckt += 1
        elif tag in self.BLOCK:
            self.teile.append("\n")
        elif tag in ("td", "th"):
            self.teile.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.UNSICHTBAR:
            self._versteckt = max(0, self._versteckt - 1)
        elif tag in self.BLOCK:
            self.teile.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._versteckt:
            self.teile.append(data)


def html_zu_text(quelle: str) -> str:
    leser = _HtmlText()
    leser.feed(quelle)
    leser.close()
    zeilen = [" ".join(z.split()) for z in "".join(leser.teile).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(zeilen)).strip()


_LINK = re.compile(r"https?://\S+|\bwww\.\S+", re.I)
_PIN = re.compile(r"(\bPIN\b\s*(?:-?code)?\s*:?\s*)\d{3,10}", re.I)


def bereinige(text: str) -> str:
    """Mailtext zum Ablegen: ohne Links (können Anmelde-Kennungen enthalten) und ohne Buchungs-PIN
    (damit ließe sich die Buchung stornieren); Steuerzeichen außer Zeilenumbruch und Tab entfernt."""
    text = _LINK.sub("[Link entfernt]", text)
    text = _PIN.sub(r"\1[entfernt]", text)
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", text.replace("\r\n", "\n").replace("\r", "\n"))


def pruefe_suche(text: str) -> str:
    """Gmail-Suchausdruck aus der Einstellung (ValueError bei ungültig)."""
    text = text.strip()
    if not text or len(text) > MAX_SUCHE or _STEUERZEICHEN.search(text):
        raise ValueError(f"Suche: 1 bis {MAX_SUCHE} Zeichen, ohne Zeilenumbrüche.")
    return text


# Filter der Gmail-Seite: was zur gespeicherten Suche hinzukommt
MAX_AUSDRUCK = 1000  # Zeichen: Grundsuche plus Filter der Seite
ARTEN = {
    "alle": "",
    # Buchung einer Unterkunft – ohne Werbung, soziale Netze, Newsletter und Bewertungsaufforderungen
    "buchung": "(Buchungsbestätigung OR Reservierungsbestätigung OR Reservierung OR Buchung OR booking "
    "OR reservation OR confirmation) (Hotel OR Unterkunft OR Zimmer OR Übernachtung OR Apartment OR "
    "Aparthotel OR Pension OR room OR accommodation OR property) -category:promotions -category:social "
    "-from:newsletter -subject:Newsletter -subject:Bewerten -subject:Bewertung -subject:review",
    "rechnung": "has:attachment",
}
_ZEITANGABE = re.compile(r"(?<!\S)-?(?:newer_than|older_than|newer|older|after|before):\S+")


def suchausdruck(basis: str, von: date | None, bis: date | None, art: str) -> str:
    """Gespeicherte Suche plus Filter der Seite. Mit Zeitraum ersetzen von/bis die Zeitangaben der
    gespeicherten Suche (z. B. newer_than:1y), damit auch ältere Mails erreichbar sind.
    ValueError bei Fehler."""
    if art not in ARTEN:
        raise ValueError("Unbekannte Art.")
    if von and bis and von > bis:
        raise ValueError("Zeitraum: „von“ liegt nach „bis“.")
    teile = [pruefe_suche(basis)]
    if von or bis:
        teile = [" ".join(_ZEITANGABE.sub(" ", teile[0]).split())]
        if von:
            teile.append(f"after:{von:%Y/%m/%d}")
        if bis:
            teile.append(f"before:{bis + timedelta(days=1):%Y/%m/%d}")  # before ist exklusiv
    teile.append(ARTEN[art])
    ausdruck = " ".join(t for t in teile if t)
    if len(ausdruck) > MAX_AUSDRUCK:
        raise ValueError("Suche mit Filtern zu lang – Grundsuche unter System kürzen.")
    return ausdruck


# --- Zugangsdaten --------------------------------------------------------------------------------
@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str = field(repr=False)


def lies_client(inhalt: bytes) -> OAuthClient:
    """Prüft die Client-Datei aus der Google Cloud Console (OAuth-Client vom Typ „Webanwendung“)."""
    try:
        daten = json.loads(inhalt.decode("utf-8"))
    except ValueError:
        raise GmailFehler("Client-Datei ist kein gültiges JSON.") from None
    if not isinstance(daten, dict):
        raise GmailFehler("Client-Datei ist kein OAuth-Client von Google.")
    if "web" not in daten:
        if "installed" in daten:
            raise GmailFehler("Client-Typ „Desktop“ passt nicht – bitte einen Client vom Typ „Webanwendung“.")
        raise GmailFehler("Client-Datei ist kein OAuth-Client von Google.")
    web = daten["web"]
    if not isinstance(web, dict):
        raise GmailFehler("Client-Datei ist kein OAuth-Client von Google.")
    client_id = web.get("client_id")
    geheimnis = web.get("client_secret")
    if not isinstance(client_id, str) or not re.fullmatch(
        r"[A-Za-z0-9-]{1,100}\.apps\.googleusercontent\.com", client_id
    ):
        raise GmailFehler("Client-Datei nennt keine gültige Client-ID.")
    if not isinstance(geheimnis, str) or not re.fullmatch(r"[A-Za-z0-9_-]{10,100}", geheimnis):
        raise GmailFehler("Client-Datei enthält kein gültiges Client-Geheimnis.")
    if web.get("token_uri", TOKEN_URI) != TOKEN_URI or web.get("auth_uri", AUTH_URI) not in _AUTH_URIS:
        raise GmailFehler("Client-Datei nennt unerwartete Anmeldeadressen.")
    return OAuthClient(client_id, geheimnis)


@dataclass(frozen=True)
class Verbindung:
    """Inhalt der Token-Datei."""

    email: str
    verbunden: str  # ISO-Zeitpunkt
    refresh_token: str = field(repr=False)


def lies_verbindung(inhalt: bytes) -> Verbindung:
    try:
        daten = json.loads(inhalt.decode("utf-8"))
        return Verbindung(str(daten["email"]), str(daten["verbunden"]), str(daten["refresh_token"]))
    except (ValueError, KeyError, TypeError):
        raise GmailFehler("Gespeicherte Gmail-Verbindung ist unlesbar – bitte neu verbinden.") from None


def verbindung_json(v: Verbindung) -> bytes:
    return json.dumps({"email": v.email, "verbunden": v.verbunden, "refresh_token": v.refresh_token}).encode()


# --- HTTP ----------------------------------------------------------------------------------------
Transport = Callable[[urllib.request.Request, int], tuple[int, bytes]]


def _https_transport(anfrage: urllib.request.Request, max_bytes: int) -> tuple[int, bytes]:
    """Gibt (HTTP-Status, Inhalt) zurück; Fehlerstatus werfen nicht (Inhalt nennt den Grund)."""
    if not anfrage.full_url.startswith("https://"):
        raise GmailFehler("Nur HTTPS-Adressen erlaubt.")
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITLIMIT) as antwort:  # noqa: S310  # nur https
            status, inhalt = antwort.status, antwort.read(max_bytes + 1)
    except urllib.error.HTTPError as fehler:
        status, inhalt = fehler.code, fehler.read(64 * 1024)
    except (urllib.error.URLError, TimeoutError, OSError):
        log.warning("Gmail nicht erreichbar")
        raise GmailFehler("Google ist gerade nicht erreichbar – bitte später erneut versuchen.") from None
    if len(inhalt) > max_bytes:
        raise GmailFehler(f"Antwort größer als {max_bytes // (1024 * 1024)} MB.")
    return status, inhalt


def _json(inhalt: bytes) -> dict[str, Any]:
    try:
        daten = json.loads(inhalt)
    except ValueError:
        raise GmailFehler("Unerwartete Antwort von Google.") from None
    if not isinstance(daten, dict):
        raise GmailFehler("Unerwartete Antwort von Google.")
    return daten


def _fehlercode(inhalt: bytes) -> str:
    """Fehlerkennung aus einer Google-Antwort (nur harmlose Zeichen, für Log und Oberfläche)."""
    try:
        fehler = json.loads(inhalt).get("error", "")
    except (ValueError, AttributeError):
        return ""
    if isinstance(fehler, dict):
        fehler = fehler.get("status", "")
    return fehler if isinstance(fehler, str) and re.fullmatch(r"[A-Za-z_]{1,40}", fehler) else ""


def _formular(url: str, werte: dict[str, str]) -> urllib.request.Request:
    return urllib.request.Request(  # noqa: S310  # nur feste https-Adressen
        url,
        data=urllib.parse.urlencode(werte).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


def _b64_lesen(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise GmailFehler("Anhang von Google ist beschädigt.") from None


# --- Anmeldung (OAuth mit PKCE) ------------------------------------------------------------------
def neue_anmeldung() -> tuple[str, str, str]:
    """(state, code_verifier, code_challenge) für eine Anmeldung."""
    verifier = secrets.token_urlsafe(48)
    return secrets.token_urlsafe(24), verifier, _b64(hashlib.sha256(verifier.encode("ascii")).digest())


def anmeldeadresse(client: OAuthClient, rueckruf: str, state: str, challenge: str) -> str:
    parameter = {
        "client_id": client.client_id,
        "redirect_uri": rueckruf,
        "response_type": "code",
        "scope": BEREICH,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URI}?{urllib.parse.urlencode(parameter)}"


def tausche_code(
    client: OAuthClient, code: str, rueckruf: str, verifier: str, transport: Transport = _https_transport
) -> str:
    """Tauscht den Code aus dem Rückruf gegen das Dauer-Token (refresh_token)."""
    status, inhalt = transport(
        _formular(
            TOKEN_URI,
            {
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client.client_id,
                "client_secret": client.client_secret,
                "redirect_uri": rueckruf,
                "code_verifier": verifier,
            },
        ),
        1024 * 1024,
    )
    if status != 200:
        code_text = _fehlercode(inhalt)
        log.warning("Gmail-Anmeldung abgelehnt: HTTP %d %s", status, code_text)
        raise GmailFehler(f"Google hat die Anmeldung abgelehnt ({code_text or f'HTTP {status}'}).")
    daten = _json(inhalt)
    if BEREICH not in str(daten.get("scope", "")).split():
        raise GmailFehler("Der Lesezugriff auf Gmail wurde nicht erlaubt (Häkchen bei Google gesetzt?).")
    token = daten.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise GmailFehler(
            "Google hat kein Dauer-Token geliefert – unter myaccount.google.com → Sicherheit → "
            "Drittanbieter-Zugriff die App entfernen und neu verbinden."
        )
    return token


# --- Nachrichten ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class Anhang:
    nachricht: str
    teil: str
    name: str
    mime: str
    groesse: int

    @property
    def id(self) -> str:
        return f"{self.nachricht}:{self.teil}"


@dataclass(frozen=True)
class Nachricht:
    id: str
    datum: str  # ISO-Datum (UTC) laut Gmail
    absender: str
    betreff: str
    anhaenge: tuple[Anhang, ...]


def _text(wert: object, laenge: int = 200) -> str:
    return _STEUERZEICHEN.sub(" ", str(wert))[:laenge].strip()


def _anhaenge(nachricht_id: str, teil: dict[str, Any]) -> list[tuple[Anhang, dict[str, Any]]]:
    """Alle Anhänge (PDF/Fotos) einer Nachricht mit ihrem Body-Eintrag, in Reihenfolge."""
    ergebnis: list[tuple[Anhang, dict[str, Any]]] = []
    name = _text(teil.get("filename", ""), 255)
    mime = str(teil.get("mimeType", ""))
    body = teil.get("body") if isinstance(teil.get("body"), dict) else {}
    teil_id = str(teil.get("partId", ""))
    passend = mime in MIME_TYPEN or (
        mime == "application/octet-stream" and name.casefold().endswith(_ENDUNGEN)
    )
    if name and passend and _TEIL.fullmatch(teil_id) and isinstance(body, dict):
        groesse = body.get("size", 0)
        a = Anhang(nachricht_id, teil_id, name, mime, groesse if isinstance(groesse, int) else 0)
        ergebnis.append((a, body))
    for unter in teil.get("parts", []) or []:
        if isinstance(unter, dict):
            ergebnis.extend(_anhaenge(nachricht_id, unter))
    return ergebnis


class Gmail:
    def __init__(
        self,
        client: OAuthClient,
        verbindung: Verbindung,
        transport: Transport = _https_transport,
        uhr: Callable[[], float] = time.time,
    ) -> None:
        self._client = client
        self._refresh = verbindung.refresh_token
        self.konto = verbindung.email
        self._transport = transport
        self._uhr = uhr
        self._token: tuple[str, float] | None = None
        self._sperre = threading.Lock()
        self._nachrichten: dict[str, tuple[Nachricht, dict[str, Any]]] = {}
        self._payloads: dict[str, dict[str, Any]] = {}  # bis der Mailtext gelesen ist
        self._texte: dict[str, str] = {}  # bereinigter Mailtext (für Vorschau und Übernahme)

    def _zugriffstoken(self) -> str:
        with self._sperre:
            jetzt = self._uhr()
            if self._token and self._token[1] > jetzt + 60:
                return self._token[0]
            status, inhalt = self._transport(
                _formular(
                    TOKEN_URI,
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh,
                        "client_id": self._client.client_id,
                        "client_secret": self._client.client_secret,
                    },
                ),
                1024 * 1024,
            )
            if status in (400, 401):
                code = _fehlercode(inhalt)
                log.warning("Gmail-Token abgelehnt: HTTP %d %s", status, code)
                if code == "invalid_grant":
                    raise NeuVerbinden(
                        "Google akzeptiert die Gmail-Verbindung nicht mehr (abgelaufen oder widerrufen) – "
                        "unter „System“ neu verbinden."
                    )
                raise GmailFehler(f"Anmeldung bei Google abgelehnt ({code or status}) – Client-Datei prüfen.")
            if status != 200:
                raise GmailFehler(f"Google meldet einen Fehler (HTTP {status}).")
            daten = _json(inhalt)
            token = daten.get("access_token")
            if not isinstance(token, str) or not token:
                raise GmailFehler("Google hat kein Zugriffstoken geliefert.")
            dauer = daten.get("expires_in", 3600)
            self._token = (token, jetzt + (dauer if isinstance(dauer, int) else 3600))
            return token

    def _hole(self, pfad: str, max_bytes: int = MAX_ANTWORT) -> dict[str, Any]:
        anfrage = urllib.request.Request(  # noqa: S310  # nur Adressen unter API
            f"{API}{pfad}", headers={"Authorization": f"Bearer {self._zugriffstoken()}"}
        )
        status, inhalt = self._transport(anfrage, max_bytes)
        if status == 429:
            raise GmailFehler("Google meldet zu viele Anfragen – bitte in einer Minute erneut versuchen.")
        if status == 403:
            raise GmailFehler("Zugriff verweigert – ist die Gmail API im Google-Projekt aktiviert?")
        if status == 404:
            raise GmailFehler("Nachricht nicht gefunden (gelöscht?).")
        if status != 200:
            log.warning("Gmail antwortet mit HTTP %d", status)
            raise GmailFehler(f"Gmail meldet einen Fehler (HTTP {status}).")
        return _json(inhalt)

    def profil(self) -> str:
        """E-Mail-Adresse des verbundenen Postfachs."""
        adresse = self._hole("/profile").get("emailAddress")
        if not isinstance(adresse, str) or "@" not in adresse:
            raise GmailFehler("Google hat keine E-Mail-Adresse geliefert.")
        return _text(adresse)

    def _nachricht(self, nachricht_id: str, frisch: bool = False) -> tuple[Nachricht, dict[str, Any]]:
        if not frisch and nachricht_id in self._nachrichten:
            return self._nachrichten[nachricht_id]
        daten = self._hole(f"/messages/{nachricht_id}?format=full")
        payload = daten.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        kopf = {
            str(h.get("name", "")).casefold(): h.get("value", "")
            for h in payload.get("headers", []) or []
            if isinstance(h, dict)
        }
        try:
            datum = datetime.fromtimestamp(int(daten.get("internalDate", 0)) / 1000, UTC).date().isoformat()
        except (ValueError, TypeError, OverflowError):
            datum = ""
        teile = _anhaenge(nachricht_id, payload)
        n = Nachricht(
            nachricht_id,
            datum,
            _text(kopf.get("from", "")),
            _text(kopf.get("subject", "")),
            tuple(a for a, _ in teile),
        )
        if len(self._nachrichten) > 200:
            self._nachrichten.clear()
            self._payloads.clear()
            self._texte.clear()
        self._nachrichten[nachricht_id] = (n, {a.teil: body for a, body in teile})
        self._payloads[nachricht_id] = payload
        return self._nachrichten[nachricht_id]

    def suche(self, ausdruck: str) -> list[Nachricht]:
        """Neueste passende Nachrichten (höchstens MAX_NACHRICHTEN), mit und ohne Anhang."""
        return self.suche_seite(ausdruck)[0]

    def suche_seite(self, ausdruck: str, seite: str = "") -> tuple[list[Nachricht], str]:
        """Eine Seite passender Nachrichten (neueste zuerst) und die Kennung der nächsten (älteren) Seite
        ("" = keine weitere)."""
        if not ausdruck.strip() or len(ausdruck) > MAX_AUSDRUCK or _STEUERZEICHEN.search(ausdruck):
            raise GmailFehler("Ungültige Suche.")
        werte = {"q": ausdruck.strip(), "maxResults": str(MAX_NACHRICHTEN)}
        if seite:
            if not _SEITE.fullmatch(seite):
                raise GmailFehler("Ungültige Seitenangabe.")
            werte["pageToken"] = seite
        antwort = self._hole(f"/messages?{urllib.parse.urlencode(werte)}")
        ids = [
            str(m.get("id"))
            for m in antwort.get("messages", []) or []
            if isinstance(m, dict) and _NACHRICHT_ID.fullmatch(str(m.get("id", "")))
        ]
        weiter = str(antwort.get("nextPageToken", "") or "")
        nachrichten = [n for n, _ in parallel(self._nachricht, ids)]
        return nachrichten, weiter if _SEITE.fullmatch(weiter) else ""

    def nachricht(self, nachricht_id: str) -> Nachricht:
        if not _NACHRICHT_ID.fullmatch(nachricht_id):
            raise GmailFehler("Ungültige Nachrichten-Kennung.")
        return self._nachricht(nachricht_id)[0]

    def _teilinhalt(self, nachricht_id: str, body: dict[str, Any], max_bytes: int) -> bytes:
        if isinstance(body.get("data"), str):
            inhalt = _b64_lesen(body["data"])
        else:
            kennung = body.get("attachmentId")
            if not isinstance(kennung, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,1000}", kennung):
                raise GmailFehler("Anhang nicht gefunden.")
            daten = self._hole(f"/messages/{nachricht_id}/attachments/{kennung}", max_bytes * 2)
            inhalt = _b64_lesen(str(daten.get("data", "")))
        if len(inhalt) > max_bytes:
            raise GmailFehler(f"Inhalt größer als {max_bytes // (1024 * 1024)} MB.")
        return inhalt

    def mailtext(self, nachricht_id: str) -> str:
        """Bereinigter Text der Nachricht: der Textteil, sonst der sichtbare Text des HTML-Teils."""
        if not _NACHRICHT_ID.fullmatch(nachricht_id):
            raise GmailFehler("Ungültige Nachrichten-Kennung.")
        if nachricht_id in self._texte:
            return self._texte[nachricht_id]
        payload = self._payloads.pop(nachricht_id, None) or self._hole(
            f"/messages/{nachricht_id}?format=full"
        ).get("payload")
        gefunden: dict[str, dict[str, Any]] = {}
        stapel = [payload] if isinstance(payload, dict) else []
        while stapel:
            teil = stapel.pop(0)
            mime = str(teil.get("mimeType", ""))
            body = teil.get("body")
            if mime in ("text/plain", "text/html") and not teil.get("filename") and isinstance(body, dict):
                gefunden.setdefault(mime, body)
            stapel.extend(u for u in teil.get("parts", []) or [] if isinstance(u, dict))
        for mime in ("text/plain", "text/html"):
            if mime in gefunden:
                roh = self._teilinhalt(nachricht_id, gefunden[mime], MAX_MAILTEXT).decode("utf-8", "replace")
                text = html_zu_text(roh) if mime == "text/html" else roh
                if text.strip():
                    self._texte[nachricht_id] = bereinige(text)
                    return self._texte[nachricht_id]
        raise GmailFehler("Die Nachricht enthält keinen lesbaren Text.")

    def anhang(self, anhang_id: str) -> tuple[Anhang, Nachricht]:
        treffer = _ANHANG_ID.fullmatch(anhang_id)
        if not treffer:
            raise GmailFehler("Ungültige Anhang-Kennung.")
        n, _ = self._nachricht(treffer.group(1))
        for a in n.anhaenge:
            if a.teil == treffer.group(2):
                return a, n
        raise GmailFehler("Anhang nicht gefunden.")

    def lade(self, anhang_id: str) -> bytes:
        """Inhalt eines Anhangs (höchstens belege.MAX_GROESSE)."""
        a, _ = self.anhang(anhang_id)
        if a.groesse > belege.MAX_GROESSE:
            raise GmailFehler(f"Anhang größer als {belege.MAX_GROESSE // (1024 * 1024)} MB.")
        _, bodies = self._nachricht(a.nachricht, frisch=True)  # Anhang-Kennungen von Gmail sind kurzlebig
        return self._teilinhalt(a.nachricht, bodies.get(a.teil, {}), belege.MAX_GROESSE)

    def widerrufe(self) -> bool:
        """Zieht die Erlaubnis bei Google zurück (beim Trennen). False, wenn Google nicht zustimmt."""
        try:
            status, _ = self._transport(_formular(REVOKE_URI, {"token": self._refresh}), 64 * 1024)
        except GmailFehler:
            return False
        return status == 200
