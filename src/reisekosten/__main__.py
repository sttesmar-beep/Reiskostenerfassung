"""Serverstart: python -m reisekosten (im Container hinter Traefik)."""

from __future__ import annotations

import os

import uvicorn

from reisekosten.app import erstelle_app
from reisekosten.einstellungen import lade_einstellungen


def main() -> None:
    einstellungen = lade_einstellungen()
    uvicorn.run(
        erstelle_app(einstellungen),
        host=os.environ.get("REISEKOSTEN_HOST", "127.0.0.1"),
        port=int(os.environ.get("REISEKOSTEN_PORT", "8000")),
        root_path=einstellungen.pfad_praefix,
        proxy_headers=True,
        log_config=None,  # eigenes Logging (protokoll.py)
    )


if __name__ == "__main__":
    main()
