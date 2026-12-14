"""Zugänge zu Google (Drive-Dienstkonto, Gmail-OAuth): woher Schlüssel und Einstellungen kommen,
Wiederverwendung der Verbindung und der Status für die Seite „System“ (nie mit geheimen Inhalten).

Reihenfolge: in der App hochgeladene Dateien (Ablage „geheim“) und Einstellungen in der Datenbank gehen vor;
sonst gelten die Werte aus der Server-Umgebung (REISEKOSTEN_DRIVE_SCHLUESSEL, REISEKOSTEN_DRIVE_ORDNER).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request

from reisekosten import drive, geheimnisse, gmail
from reisekosten.drive import Drive, DriveFehler, DriveQuelle
from reisekosten.gmail import Gmail, GmailFehler
from reisekosten.speicher import lade_einstellung
from reisekosten.web import einstellungen

DRIVE_SCHLUESSEL = "drive.json"
GMAIL_CLIENT = "gmail-client.json"
GMAIL_TOKEN = "gmail-token.json"  # noqa: S105  # Dateiname, kein Passwort
EINSTELLUNG_ORDNER = "drive_ordner"
EINSTELLUNG_SUCHE = "gmail_suche"


def _datei(request: Request, name: str) -> Path | None:
    ablage = einstellungen(request).geheim
    if ablage is None:
        return None
    pfad = ablage / name
    return pfad if pfad.is_file() else None


def _kennung(pfad: Path) -> tuple[str, int, int]:
    s = pfad.stat()
    return str(pfad), s.st_mtime_ns, s.st_size


def _zeit(pfad: Path) -> str:
    return datetime.fromtimestamp(pfad.stat().st_mtime, UTC).isoformat(timespec="minutes")


def ablage_beschreibbar(request: Request) -> bool:
    ablage = einstellungen(request).geheim
    return ablage is not None and geheimnisse.beschreibbar(ablage)


def vergiss_verbindungen(request: Request) -> None:
    """Nach jeder Änderung an Schlüsseln oder Einstellungen: beim nächsten Zugriff neu aufbauen."""
    request.app.state.drive_zwischenspeicher = None
    request.app.state.gmail_zwischenspeicher = None


# --- Drive ---------------------------------------------------------------------------------------
def drive_schluesselpfad(request: Request) -> Path | None:
    hochgeladen = _datei(request, DRIVE_SCHLUESSEL)
    if hochgeladen is not None:
        return hochgeladen
    server = einstellungen(request).drive_schluessel
    return server if server is not None and server.is_file() else None


def drive_ordner(request: Request, db: sqlite3.Connection) -> tuple[str, str]:
    """(Ordner-ID, Herkunft „App“/„Server“/"")."""
    if wert := lade_einstellung(db, EINSTELLUNG_ORDNER):
        return wert, "App"
    if wert := einstellungen(request).drive_ordner:
        return wert, "Server"
    return "", ""


def drive_transport(request: Request) -> drive.Transport:
    transport: drive.Transport | None = getattr(request.app.state, "drive_transport", None)
    return transport or drive._https_transport


def drive_quelle(request: Request, db: sqlite3.Connection) -> DriveQuelle | None:
    """Drive-Zugang; wird wiederverwendet, solange Schlüsseldatei und Ordner gleich bleiben."""
    fest: DriveQuelle | None = getattr(request.app.state, "drive", None)  # Nachbau in Tests
    if fest is not None:
        return fest
    pfad = drive_schluesselpfad(request)
    ordner, _ = drive_ordner(request, db)
    if pfad is None or not ordner:
        return None
    kennung = (*_kennung(pfad), ordner)
    gespeichert = getattr(request.app.state, "drive_zwischenspeicher", None)
    if gespeichert is not None and gespeichert[0] == kennung:
        q: DriveQuelle = gespeichert[1]
        return q
    neu = Drive(pfad, ordner, transport=drive_transport(request))  # DriveFehler bei falscher Einrichtung
    request.app.state.drive_zwischenspeicher = (kennung, neu)
    return neu


@dataclass(frozen=True)
class DriveStatus:
    schluessel: bool
    herkunft: str  # „App“ (hochgeladen) oder „Server“
    konto: str
    schluessel_id: str  # gekürzt
    seit: str
    ordner: str
    ordner_herkunft: str
    fehler: str


def drive_status(request: Request, db: sqlite3.Connection) -> DriveStatus:
    pfad = drive_schluesselpfad(request)
    ordner, ordner_herkunft = drive_ordner(request, db)
    if pfad is None:
        return DriveStatus(False, "", "", "", "", ordner, ordner_herkunft, "")
    herkunft = "App" if pfad == _datei(request, DRIVE_SCHLUESSEL) else "Server"
    try:
        konto = drive.lies_schluessel(pfad.read_bytes())
    except (OSError, DriveFehler) as f:
        fehler = str(f) if isinstance(f, DriveFehler) else "Schlüsseldatei ist nicht lesbar."
        return DriveStatus(True, herkunft, "", "", _zeit(pfad), ordner, ordner_herkunft, fehler)
    kurz = f"{konto.schluessel_id[:8]}…" if konto.schluessel_id else ""
    return DriveStatus(True, herkunft, konto.konto, kurz, _zeit(pfad), ordner, ordner_herkunft, "")


# --- Gmail ---------------------------------------------------------------------------------------
def rueckruf_adresse(request: Request) -> str:
    """Adresse, an die Google nach der Erlaubnis zurückleitet (muss in der Cloud Console eingetragen sein).

    Hinter Traefik kommt die Anfrage per http an; im Betrieb (Secure-Cookie) ist die Adresse immer https.
    """
    e = einstellungen(request)
    schema = "https" if e.cookie_secure else request.url.scheme
    host = request.headers.get("host", "localhost")
    return f"{schema}://{host}{request.scope.get('root_path', '')}/gmail/rueckruf"


def gmail_client(request: Request) -> gmail.OAuthClient | None:
    pfad = _datei(request, GMAIL_CLIENT)
    if pfad is None:
        return None
    try:
        return gmail.lies_client(pfad.read_bytes())
    except (OSError, GmailFehler):
        return None


def gmail_verbindung(request: Request) -> gmail.Verbindung | None:
    pfad = _datei(request, GMAIL_TOKEN)
    if pfad is None:
        return None
    try:
        return gmail.lies_verbindung(pfad.read_bytes())
    except (OSError, GmailFehler):
        return None


def gmail_transport(request: Request) -> gmail.Transport:
    transport: gmail.Transport | None = getattr(request.app.state, "gmail_transport", None)
    return transport or gmail._https_transport


def gmail_suche(db: sqlite3.Connection) -> str:
    return lade_einstellung(db, EINSTELLUNG_SUCHE) or gmail.STANDARD_SUCHE


def gmail_quelle(request: Request) -> Gmail | None:
    """Gmail-Zugang; wird wiederverwendet, solange Client- und Token-Datei gleich bleiben."""
    fest: Gmail | None = getattr(request.app.state, "gmail", None)  # Nachbau in Tests
    if fest is not None:
        return fest
    client_pfad, token_pfad = _datei(request, GMAIL_CLIENT), _datei(request, GMAIL_TOKEN)
    if client_pfad is None or token_pfad is None:
        return None
    kennung = (_kennung(client_pfad), _kennung(token_pfad))
    gespeichert = getattr(request.app.state, "gmail_zwischenspeicher", None)
    if gespeichert is not None and gespeichert[0] == kennung:
        q: Gmail = gespeichert[1]
        return q
    try:
        client = gmail.lies_client(client_pfad.read_bytes())
        verbindung = gmail.lies_verbindung(token_pfad.read_bytes())
    except OSError:
        raise GmailFehler("Gmail-Zugangsdaten sind nicht lesbar.") from None
    neu = Gmail(client, verbindung, transport=gmail_transport(request))
    request.app.state.gmail_zwischenspeicher = (kennung, neu)
    return neu


@dataclass(frozen=True)
class GmailStatus:
    client: bool
    client_id: str  # gekürzt (Anfang der Projektnummer)
    client_fehler: str
    verbunden: bool
    email: str
    seit: str
    suche: str
    rueckruf: str


def gmail_status(request: Request, db: sqlite3.Connection) -> GmailStatus:
    client_pfad = _datei(request, GMAIL_CLIENT)
    client_id = fehler = ""
    if client_pfad is not None:
        try:
            client_id = gmail.lies_client(client_pfad.read_bytes()).client_id.split("-", 1)[0][:12] + "-…"
        except (OSError, GmailFehler) as f:
            fehler = str(f) if isinstance(f, GmailFehler) else "Client-Datei ist nicht lesbar."
    v = gmail_verbindung(request)
    return GmailStatus(
        client=client_pfad is not None,
        client_id=client_id,
        client_fehler=fehler,
        verbunden=v is not None,
        email=v.email if v else "",
        seit=v.verbunden[:16].replace("T", " ") if v else "",
        suche=gmail_suche(db),
        rueckruf=rueckruf_adresse(request),
    )


def status_werte(request: Request, db: sqlite3.Connection) -> dict[str, Any]:
    """Alles für die Abschnitte „Google Drive“ und „Gmail“ der Seite „System“."""
    return {
        "drive": drive_status(request, db),
        "gmail": gmail_status(request, db),
        "ablage": einstellungen(request).geheim is not None,
        "ablage_beschreibbar": ablage_beschreibbar(request),
    }


def gmail_quelle_oder_none(request: Request) -> Gmail | None:
    try:
        return gmail_quelle(request)
    except GmailFehler:
        return None
