"""Befehle: python -m reisekosten [server | konto-anlegen NAME | passwort-setzen NAME | sichern ZIEL
| pruefe-daten]."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from pathlib import Path

import uvicorn

from reisekosten.anmeldung import lege_konto_an, setze_passwort
from reisekosten.app import erstelle_app
from reisekosten.datenbank import migriere, verbinde
from reisekosten.einstellungen import lade_einstellungen
from reisekosten.protokoll import richte_logging_ein
from reisekosten.sicherung import pruefe_daten, sichere

log = logging.getLogger("reisekosten")


def _passwort_abfragen() -> str:
    # Passwort nur interaktiv, nie als Argument oder Umgebungsvariable (sonst landet es in Logs/History).
    erstes = getpass.getpass("Neues Passwort: ")
    if erstes != getpass.getpass("Wiederholen: "):
        raise SystemExit("Passwörter stimmen nicht überein.")
    return erstes


def main(argumente: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reisekosten")
    befehle = parser.add_subparsers(dest="befehl")
    befehle.add_parser("server", help="Web-Server starten (Standard)")
    for befehl in ("konto-anlegen", "passwort-setzen"):
        befehle.add_parser(befehl).add_argument("name")
    befehle.add_parser("sichern", help="konsistente Kopie der Daten anlegen").add_argument("ziel", type=Path)
    pruefen = befehle.add_parser("pruefe-daten", help="Daten vollständig lesen und prüfen")
    pruefen.add_argument("--migrieren", action="store_true", help="Schema anheben (nur auf Kopien!)")
    args = parser.parse_args(argumente)

    einstellungen = lade_einstellungen()
    if args.befehl in (None, "server"):
        uvicorn.run(
            erstelle_app(einstellungen),
            host=os.environ.get("REISEKOSTEN_HOST", "127.0.0.1"),
            port=int(os.environ.get("REISEKOSTEN_PORT", "8000")),
            proxy_headers=True,
            log_config=None,  # eigenes Logging (protokoll.py)
        )
        return 0

    richte_logging_ein(einstellungen.log_level)
    if args.befehl == "sichern":
        sichere(einstellungen.datenverzeichnis, args.ziel)
        return 0
    if args.befehl == "pruefe-daten":
        try:
            befund = pruefe_daten(einstellungen.datenverzeichnis, migrieren=args.migrieren)
        except (OSError, RuntimeError) as fehler:
            log.error("Datenprüfung fehlgeschlagen: %s", fehler)
            return 1
        log.info(
            "Daten in Ordnung: Schema %d, %d Konto/Konten, %d weitere Datei(en)",
            befund.schema_version,
            befund.benutzer,
            befund.weitere_dateien,
        )
        return 0
    db = verbinde(einstellungen.datenverzeichnis)
    try:
        migriere(db)
        passwort = _passwort_abfragen()
        try:
            if args.befehl == "konto-anlegen":
                lege_konto_an(db, args.name, passwort)
            else:
                setze_passwort(db, args.name, passwort)
        except ValueError as fehler:
            log.error("%s", fehler)
            return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
