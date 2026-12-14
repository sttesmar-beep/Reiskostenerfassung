"""Snapshot-Helfer: vergleicht Ausgaben mit gespeicherten Dateien in tests/snapshots/.

Snapshots werden nur bewusst aktualisiert: SNAPSHOTS_AKTUALISIEREN=1 setzen,
danach den Unterschied in git lesen.
"""

from __future__ import annotations

import os
from pathlib import Path

SNAPSHOT_ORDNER = Path(__file__).parent / "snapshots"


def pruefe_snapshot(name: str, inhalt: str | bytes, ordner: Path = SNAPSHOT_ORDNER) -> None:
    daten = inhalt.encode("utf-8") if isinstance(inhalt, str) else inhalt
    datei = ordner / name
    if os.environ.get("SNAPSHOTS_AKTUALISIEREN") == "1":
        datei.parent.mkdir(parents=True, exist_ok=True)
        datei.write_bytes(daten)
        return
    if not datei.exists():
        raise AssertionError(f"Snapshot fehlt: {datei} (mit SNAPSHOTS_AKTUALISIEREN=1 anlegen)")
    erwartet = datei.read_bytes()
    if erwartet != daten:
        raise AssertionError(f"Snapshot weicht ab: {datei}")
