"""Befehle: python -m reisekosten [server | konto-anlegen NAME | passwort-setzen NAME]."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys

import uvicorn

from reisekosten.anmeldung import lege_konto_an, setze_passwort
from reisekosten.app import erstelle_app
from reisekosten.datenbank import migriere, verbinde
from reisekosten.einstellungen import lade_einstellungen
from reisekosten.protokoll import richte_logging_ein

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
