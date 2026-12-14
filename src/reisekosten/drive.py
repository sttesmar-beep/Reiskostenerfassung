"""Google Drive: Rechnungen aus einem freigegebenen Ordner lesen – nur lesen, mit einem Dienstkonto.

Der Ordner wird in Drive mit der Adresse des Dienstkontos als „Betrachter“ geteilt; die App sieht nur ihn.
Der Schlüssel liegt als Datei außerhalb des Repositorys (nur für den Dienst lesbar). Anmeldung bei Google:
signiertes JWT (RS256) gegen ein Zugriffstoken, das bis kurz vor Ablauf wiederverwendet wird.
Token und signierte Anfragen werden nie protokolliert.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from reisekosten import belege

log = logging.getLogger(__name__)

TOKEN_URI = "https://oauth2.googleapis.com/token"  # noqa: S105  # Adresse, kein Passwort
API = "https://www.googleapis.com/drive/v3/files"
BEREICH = "https://www.googleapis.com/auth/drive.readonly"
ZEITLIMIT = 30  # Sekunden je Anfrage
MAX_ANTWORT = 5 * 1024 * 1024  # Listen und Token
MAX_SEITEN = 20  # Seiten der Dateiliste (je 200 Dateien)
MIME_TYPEN = ("application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic")
ORDNER_MIME = "application/vnd.google-apps.folder"
MAX_SCHLUESSEL = 64 * 1024  # Schlüsseldatei beim Hochladen
_ID = re.compile(r"[A-Za-z0-9_-]{10,200}")
_ORDNER_IM_LINK = re.compile(r"(?:/folders/|[?&]id=)([A-Za-z0-9_-]{10,200})")


def gueltige_id(wert: str) -> bool:
    """Drive-IDs bestehen nur aus Buchstaben, Ziffern, „-“ und „_“ (wichtig: sie stehen in Abfragen)."""
    return bool(_ID.fullmatch(wert))


def ordner_aus_link(text: str) -> str | None:
    """Ordner-ID aus einem Drive-Link (…/folders/<ID>, …?id=<ID>) oder die ID selbst; sonst None."""
    text = text.strip()
    if gueltige_id(text):
        return text
    if not text.startswith("https://drive.google.com/"):
        return None
    treffer = _ORDNER_IM_LINK.search(text)
    return treffer.group(1) if treffer else None


class DriveFehler(Exception):
    """Fehler beim Zugriff auf Drive; der Text ist für die Oberfläche gedacht (ohne Geheimnisse)."""


@dataclass(frozen=True)
class Dienstkonto:
    """Geprüfter Schlüssel eines Dienstkontos (der private Schlüssel bleibt im Objekt)."""

    konto: str
    schluessel_id: str
    schluessel: Any  # RSAPrivateKey (cryptography wird erst bei Bedarf geladen)


def lies_schluessel(inhalt: bytes) -> Dienstkonto:
    """Prüft eine Schlüsseldatei von Google (JSON eines Dienstkontos). Fehlertexte ohne Geheimnisse."""
    try:
        daten = json.loads(inhalt.decode("utf-8"))
    except ValueError:
        raise DriveFehler("Schlüsseldatei ist kein gültiges JSON.") from None
    if not isinstance(daten, dict) or daten.get("type") != "service_account":
        raise DriveFehler("Schlüsseldatei ist kein Dienstkonto-Schlüssel (JSON von Google).")
    if daten.get("token_uri", TOKEN_URI) != TOKEN_URI:  # Signatur nie an fremde Adressen schicken
        raise DriveFehler("Schlüsseldatei nennt eine unerwartete Anmeldeadresse.")
    konto = daten.get("client_email")
    if (
        not isinstance(konto, str)
        or not re.fullmatch(r"[a-z0-9.-]{1,100}@[a-z0-9.-]{1,100}", konto)
        or (not konto.endswith(".iam.gserviceaccount.com"))
    ):
        raise DriveFehler("Schlüsseldatei nennt keine gültige Adresse eines Dienstkontos.")
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        schluessel = load_pem_private_key(str(daten["private_key"]).encode("ascii"), password=None)
    except (KeyError, ValueError, TypeError, UnicodeEncodeError):
        raise DriveFehler("Privater Schlüssel in der Schlüsseldatei ist ungültig.") from None
    if not isinstance(schluessel, RSAPrivateKey):
        raise DriveFehler("Privater Schlüssel ist kein RSA-Schlüssel.")
    schluessel_id = str(daten.get("private_key_id", ""))
    return Dienstkonto(
        konto, schluessel_id if re.fullmatch(r"[A-Za-z0-9_-]{0,64}", schluessel_id) else "", schluessel
    )


@dataclass(frozen=True)
class DriveDatei:
    id: str
    name: str
    mime: str
    groesse: int
    geaendert: str  # ISO-Zeitpunkt (UTC) laut Drive


class DriveQuelle(Protocol):
    """Was die Seiten von Drive brauchen (im Test durch einen Nachbau ersetzt)."""

    konto: str

    def dateien(self) -> list[DriveDatei]: ...

    def lade(self, datei_id: str) -> bytes: ...


Transport = Callable[[urllib.request.Request, int], bytes]


def _https_transport(anfrage: urllib.request.Request, max_bytes: int) -> bytes:
    if not anfrage.full_url.startswith("https://"):
        raise DriveFehler("Nur HTTPS-Adressen erlaubt.")
    try:
        with urllib.request.urlopen(anfrage, timeout=ZEITLIMIT) as antwort:  # noqa: S310  # nur https
            inhalt: bytes = antwort.read(max_bytes + 1)
    except urllib.error.HTTPError as fehler:
        raise _http_fehler(fehler.code) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        log.warning("Google Drive nicht erreichbar")
        raise DriveFehler(
            "Google Drive ist gerade nicht erreichbar – bitte später erneut versuchen."
        ) from None
    if len(inhalt) > max_bytes:
        raise DriveFehler(f"Datei größer als {max_bytes // (1024 * 1024)} MB.")
    return inhalt


def _http_fehler(status: int) -> DriveFehler:
    log.warning("Google antwortet mit HTTP %d", status)
    if status in (401, 400):
        return DriveFehler("Anmeldung bei Google abgelehnt – Schlüssel des Dienstkontos prüfen (gesperrt?).")
    if status in (403, 404):
        return DriveFehler("Ordner oder Datei nicht gefunden – ist der Ordner mit dem Dienstkonto geteilt?")
    if status == 429:
        return DriveFehler("Google meldet zu viele Anfragen – bitte in einer Minute erneut versuchen.")
    return DriveFehler(f"Google Drive meldet einen Fehler (HTTP {status}).")


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode("ascii")


class Drive:
    def __init__(
        self,
        schluessel: Path | bytes,
        ordner_id: str,
        transport: Transport = _https_transport,
        uhr: Callable[[], float] = time.time,
    ) -> None:
        """schluessel: Pfad der Schlüsseldatei oder ihr Inhalt; ordner_id leer = nur Anmeldung testen."""
        if ordner_id and not _ID.fullmatch(ordner_id):
            raise DriveFehler("Ordner-ID ungültig.")
        if isinstance(schluessel, Path):
            try:
                schluessel = schluessel.read_bytes()
            except OSError:
                raise DriveFehler("Schlüsseldatei des Dienstkontos fehlt oder ist unlesbar.") from None
        dienstkonto = lies_schluessel(schluessel)
        self._schluessel = dienstkonto.schluessel
        self._schluessel_id = dienstkonto.schluessel_id
        self.konto = dienstkonto.konto
        self.ordner_id = ordner_id
        self._transport = transport
        self._uhr = uhr
        self._token: tuple[str, float] | None = None
        self._sperre = threading.Lock()

    # --- Anmeldung -------------------------------------------------------------------------------
    def _signiertes_jwt(self, jetzt: int) -> str:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding

        kopf = {"alg": "RS256", "typ": "JWT", "kid": self._schluessel_id}
        inhalt = {"iss": self.konto, "scope": BEREICH, "aud": TOKEN_URI, "iat": jetzt, "exp": jetzt + 3600}
        text = ".".join(_b64(json.dumps(t, separators=(",", ":")).encode()) for t in (kopf, inhalt))
        signatur = self._schluessel.sign(text.encode("ascii"), padding.PKCS1v15(), hashes.SHA256())
        return f"{text}.{_b64(signatur)}"

    def _zugriffstoken(self) -> str:
        with self._sperre:
            jetzt = self._uhr()
            if self._token and self._token[1] > jetzt + 60:
                return self._token[0]
            formular = urllib.parse.urlencode(
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": self._signiertes_jwt(int(jetzt)),
                }
            ).encode()
            anfrage = urllib.request.Request(  # feste https-Adresse
                TOKEN_URI,
                data=formular,
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            antwort = self._json(anfrage)
            token = antwort.get("access_token")
            if not isinstance(token, str) or not token:
                raise DriveFehler("Google hat kein Zugriffstoken geliefert.")
            dauer = antwort.get("expires_in", 3600)
            self._token = (token, jetzt + (dauer if isinstance(dauer, int) else 3600))
            return token

    # --- Abfragen --------------------------------------------------------------------------------
    def _json(self, anfrage: urllib.request.Request) -> dict[str, Any]:
        try:
            daten = json.loads(self._transport(anfrage, MAX_ANTWORT))
        except ValueError:
            raise DriveFehler("Unerwartete Antwort von Google.") from None
        if not isinstance(daten, dict):
            raise DriveFehler("Unerwartete Antwort von Google.")
        return daten

    def _anfrage(self, url: str) -> urllib.request.Request:
        return urllib.request.Request(  # noqa: S310  # nur Adressen unter API
            url, headers={"Authorization": f"Bearer {self._zugriffstoken()}"}
        )

    def anmeldung_testen(self) -> None:
        """Holt ein Zugriffstoken (DriveFehler, wenn Google den Schlüssel ablehnt)."""
        self._zugriffstoken()

    def ordner(self) -> str:
        """Name des eingestellten Ordners (DriveFehler, wenn nicht geteilt oder kein Ordner)."""
        self._ordner_pflicht()
        parameter = urllib.parse.urlencode({"fields": "name,mimeType", "supportsAllDrives": "true"})
        daten = self._json(self._anfrage(f"{API}/{self.ordner_id}?{parameter}"))
        if daten.get("mimeType") != ORDNER_MIME:
            raise DriveFehler("Die eingestellte ID gehört zu einer Datei, nicht zu einem Ordner.")
        return str(daten.get("name", ""))[:255]

    def _ordner_pflicht(self) -> None:
        if not self.ordner_id:
            raise DriveFehler("Kein Drive-Ordner eingestellt (Seite „System“).")

    def dateien(self) -> list[DriveDatei]:
        """Rechnungsdateien (PDF/Fotos) direkt im Ordner, sortiert nach Name und ID."""
        self._ordner_pflicht()
        ergebnis: list[DriveDatei] = []
        seite: str | None = None
        for _ in range(MAX_SEITEN):
            parameter = {
                "q": f"'{self.ordner_id}' in parents and trashed = false",
                "fields": "nextPageToken,files(id,name,mimeType,size,modifiedTime)",
                "pageSize": "200",
                "orderBy": "name",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if seite:
                parameter["pageToken"] = seite
            daten = self._json(self._anfrage(f"{API}?{urllib.parse.urlencode(parameter)}"))
            for d in daten.get("files", []):
                if not isinstance(d, dict) or d.get("mimeType") not in MIME_TYPEN:
                    continue  # Google-Dokumente, Tabellen, Unterordner
                if not _ID.fullmatch(str(d.get("id", ""))):
                    continue
                ergebnis.append(
                    DriveDatei(
                        id=str(d["id"]),
                        name=str(d.get("name", ""))[:255],
                        mime=str(d["mimeType"]),
                        groesse=int(d.get("size", 0) or 0),
                        geaendert=str(d.get("modifiedTime", "")),
                    )
                )
            seite = daten.get("nextPageToken")
            if not isinstance(seite, str) or not seite:
                break
        return sorted(ergebnis, key=lambda d: (d.name.casefold(), d.id))

    def lade(self, datei_id: str) -> bytes:
        """Inhalt einer Datei (höchstens belege.MAX_GROESSE)."""
        if not _ID.fullmatch(datei_id):
            raise DriveFehler("Ungültige Datei-ID.")
        url = f"{API}/{datei_id}?alt=media&supportsAllDrives=true"
        return self._transport(self._anfrage(url), belege.MAX_GROESSE)
