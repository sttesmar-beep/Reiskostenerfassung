import re
from pathlib import Path

import pytest

from reisekosten.app import gesundheit
from reisekosten.seiten import rendere
from tests.hilfen import anmelden, client, erzeuge_app, mit_konto
from tests.testdaten import GEMEINE_TEXTE


def test_app_kennt_praefix(tmp_path: Path) -> None:
    assert erzeuge_app(tmp_path).state.pfad_praefix == "/reisekosten"


def test_gesundheit_ohne_anmeldung_erreichbar(tmp_path: Path) -> None:
    antwort = client(erzeuge_app(tmp_path)).get("/gesundheit")
    assert antwort.status_code == 200
    assert antwort.json() == {"status": "ok"}


def test_startseite_nach_anmeldung(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    assert anmelden(c) == 303
    antwort = c.get("/")
    assert antwort.status_code == 200
    assert "text/html" in antwort.headers["content-type"]
    assert "Übersicht</h1>" in antwort.text and '<svg class="symbol"' in antwort.text
    assert "<title>Übersicht – Reisekosten</title>" in antwort.text  # kein doppelter Titel
    assert 'action="/reisekosten/abmelden"' in antwort.text


def test_keine_oeffentliche_api_doku(tmp_path: Path) -> None:
    c = client(erzeuge_app(tmp_path))
    for pfad in ("/docs", "/redoc", "/openapi.json"):
        assert c.get(pfad).status_code == 404


def test_sicherheits_header(tmp_path: Path) -> None:
    antwort = client(erzeuge_app(tmp_path)).get("/anmelden")
    assert "frame-ancestors 'none'" in antwort.headers["content-security-policy"]
    assert antwort.headers["x-content-type-options"] == "nosniff"
    assert antwort.headers["cache-control"] == "no-store"


def test_ohne_schraegstrich_weiter_zum_praefix(tmp_path: Path) -> None:
    antwort = client(erzeuge_app(tmp_path)).get("https://testserver/reisekosten")
    assert antwort.status_code == 308
    assert antwort.headers["location"] == "/reisekosten/"


def test_ausserhalb_des_praefix_nichts(tmp_path: Path) -> None:
    c = client(erzeuge_app(tmp_path))
    assert c.get("https://testserver/gesundheit").status_code == 404
    assert c.get("https://testserver/").status_code == 404


def test_ohne_praefix_direkt_erreichbar(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from reisekosten.app import erstelle_app
    from reisekosten.einstellungen import lade_einstellungen

    app = erstelle_app(
        lade_einstellungen({"REISEKOSTEN_DATENVERZEICHNIS": str(tmp_path), "REISEKOSTEN_PFAD_PRAEFIX": "/"})
    )
    assert TestClient(app).get("/gesundheit").status_code == 200


def test_gesundheit_direkt() -> None:
    assert gesundheit() == {"status": "ok"}


def test_vorlagen_maskieren_sonderzeichen() -> None:
    for text in GEMEINE_TEXTE:
        html = rendere("anmelden.html", titel="T", fehler=text + "<script>", ziel="/x", basis="")
        assert "<script>" not in html


ANMELDEN_MUSTER = r"<h1>(<svg[^>]*>.*</svg> )?Anmelden</h1>"  # wie im CI-Schritt „Start- und Seitenprüfung“


def test_anmeldeseite_wie_ci(tmp_path: Path) -> None:
    """Überschrift der Anmeldeseite mit Symbol – dieselbe Prüfung wie in der CI (läuft auch im Container)."""
    seite = client(erzeuge_app(tmp_path)).get("/anmelden").text
    assert re.search(ANMELDEN_MUSTER, seite)


@pytest.mark.repository  # .github liegt nicht im Container
def test_ci_prueft_dasselbe_muster() -> None:
    ci = Path(__file__).parents[1] / ".github" / "workflows" / "pruefung.yml"
    assert f'grep -qE "{ANMELDEN_MUSTER}"' in ci.read_text("utf-8")
