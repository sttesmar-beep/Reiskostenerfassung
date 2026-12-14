"""Gemeinsame Test-Hilfen: App mit eigener Datenbank im Testordner und steuerbarer Uhr."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten.anmeldung import lege_konto_an
from reisekosten.app import erstelle_app, innere_app
from reisekosten.datenbank import migriere, verbinde
from reisekosten.einstellungen import lade_einstellungen

NAME = "stefan"
PASSWORT = "Ü'%_;\"-Passwort-123"  # absichtlich gemein


@dataclass
class StellbareUhr:
    jetzt: datetime = field(default_factory=lambda: datetime(2026, 12, 14, 9, 0, tzinfo=UTC))

    def __call__(self) -> datetime:
        return self.jetzt

    def vor(self, dauer: timedelta) -> None:
        self.jetzt += dauer


def erzeuge_app(datenverzeichnis: Path, uhr: StellbareUhr | None = None) -> FastAPI:
    app = erstelle_app(lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(datenverzeichnis)}))
    innere_app(app).state.uhr = uhr or StellbareUhr()
    return app


def mit_konto(datenverzeichnis: Path) -> None:
    db = verbinde(datenverzeichnis)
    try:
        migriere(db)
        lege_konto_an(db, NAME, PASSWORT)
    finally:
        db.close()


def client(app: FastAPI) -> TestClient:
    # Wie im Betrieb hinter Traefik: https (damit das Secure-Cookie zurückkommt) und volle Pfade mit Präfix.
    return TestClient(app, base_url="https://testserver/reisekosten", follow_redirects=False)


def anmelden(c: TestClient, name: str = NAME, passwort: str = PASSWORT) -> int:
    return int(c.post("/anmelden", data={"name": name, "passwort": passwort}).status_code)
