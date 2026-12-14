from pathlib import Path

from fastapi.testclient import TestClient

from reisekosten.app import erstelle_app, gesundheit
from reisekosten.einstellungen import lade_einstellungen
from reisekosten.seiten import rendere
from tests.testdaten import GEMEINE_TEXTE


def _client(tmp_path: Path) -> TestClient:
    app = erstelle_app(lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(tmp_path)}))
    return TestClient(app, root_path="/reisekosten")


def test_app_kennt_praefix(tmp_path: Path) -> None:
    app = erstelle_app(lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(tmp_path)}))
    assert app.state.pfad_praefix == "/reisekosten"


def test_gesundheit_erreichbar(tmp_path: Path) -> None:
    antwort = _client(tmp_path).get("/gesundheit")
    assert antwort.status_code == 200
    assert antwort.json() == {"status": "ok"}


def test_startseite_erreichbar(tmp_path: Path) -> None:
    antwort = _client(tmp_path).get("/")
    assert antwort.status_code == 200
    assert "text/html" in antwort.headers["content-type"]
    assert "<h1>Übersicht</h1>" in antwort.text
    assert "<title>Übersicht – Reisekosten</title>" in antwort.text  # noqa: RUF001 (kein doppelter Titel)


def test_keine_oeffentliche_api_doku(tmp_path: Path) -> None:
    client = _client(tmp_path)
    for pfad in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(pfad).status_code == 404


def test_gesundheit_direkt() -> None:
    assert gesundheit() == {"status": "ok"}


def test_vorlagen_maskieren_sonderzeichen() -> None:
    for text in GEMEINE_TEXTE:
        html = rendere("start.html", titel="T", hinweis=text + "<script>")
        assert "<script>" not in html
