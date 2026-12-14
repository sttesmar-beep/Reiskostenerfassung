"""Die Verbindung entsteht in einer Abhängigkeit (Threadpool) und wird in async-Routen genutzt."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from reisekosten.app import Db
from reisekosten.einstellungen import lade_einstellungen


def test_verbindung_in_async_route_nutzbar(tmp_path: Path) -> None:
    app = FastAPI()
    app.state.einstellungen = lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(tmp_path)})

    @app.get("/")
    async def route(db: Db) -> dict[str, int]:
        return {"wert": int(db.execute("SELECT 1").fetchone()[0])}

    assert TestClient(app).get("/").json() == {"wert": 1}
