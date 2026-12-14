"""Schritt 3: Anmeldung mit eigenem Konto, Hash, Sperre, Abmelden, Sitzungen."""

from datetime import timedelta
from pathlib import Path

import pytest

from reisekosten.anmeldung import MAX_FEHLVERSUCHE, SITZUNGSDAUER, SPERRDAUER, lege_konto_an, setze_passwort
from reisekosten.datenbank import verbinde
from tests.hilfen import NAME, PASSWORT, StellbareUhr, anmelden, client, erzeuge_app, mit_konto
from tests.testdaten import GEMEINE_TEXTE


def test_ohne_anmeldung_weiter_zur_anmeldeseite(tmp_path: Path) -> None:
    antwort = client(erzeuge_app(tmp_path)).get("/")
    assert antwort.status_code == 303
    assert antwort.headers["location"] == "/reisekosten/anmelden"


def test_passwort_wird_nur_als_hash_gespeichert(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    db = verbinde(tmp_path)
    hash_wert = db.execute("SELECT passwort_hash FROM benutzer").fetchone()[0]
    db.close()
    assert hash_wert.startswith("$argon2id$")
    assert PASSWORT not in hash_wert
    assert PASSWORT.encode() not in (tmp_path / "reisekosten.sqlite3").read_bytes()


def test_cookie_ist_abgesichert(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    antwort = c.post("/anmelden", data={"name": NAME, "passwort": PASSWORT})
    cookie = antwort.headers["set-cookie"].lower()
    for merkmal in ("httponly", "secure", "samesite=strict", "path=/reisekosten/"):
        assert merkmal in cookie
    assert antwort.headers["location"] == "/reisekosten/"


@pytest.mark.parametrize(("name", "passwort"), [(NAME, "falsch-falsch-falsch"), ("unbekannt", PASSWORT)])
def test_gleiche_meldung_bei_falschem_namen_oder_passwort(tmp_path: Path, name: str, passwort: str) -> None:
    mit_konto(tmp_path)
    antwort = client(erzeuge_app(tmp_path)).post("/anmelden", data={"name": name, "passwort": passwort})
    assert antwort.status_code == 401
    assert "Name oder Passwort falsch." in antwort.text
    assert "set-cookie" not in antwort.headers


def test_sperre_nach_fehlversuchen_und_entsperren(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    uhr = StellbareUhr()
    c = client(erzeuge_app(tmp_path, uhr))
    for _ in range(MAX_FEHLVERSUCHE - 1):
        assert anmelden(c, passwort="falsch-falsch-falsch") == 401
    assert anmelden(c, passwort="falsch-falsch-falsch") == 429
    assert anmelden(c) == 429  # auch das richtige Passwort hilft während der Sperre nicht
    uhr.vor(SPERRDAUER - timedelta(seconds=1))
    assert anmelden(c) == 429
    uhr.vor(timedelta(seconds=2))
    assert anmelden(c) == 303


def test_erfolgreiche_anmeldung_setzt_fehlversuche_zurueck(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    for _ in range(MAX_FEHLVERSUCHE - 1):
        anmelden(c, passwort="falsch-falsch-falsch")
    assert anmelden(c) == 303
    for _ in range(MAX_FEHLVERSUCHE - 1):
        assert anmelden(c, passwort="falsch-falsch-falsch") == 401


def test_abmelden_beendet_sitzung(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    anmelden(c)
    token = c.cookies.get("reisekosten_sitzung")
    assert c.get("/").status_code == 200
    assert c.post("/abmelden").status_code == 303
    assert c.get("/").status_code == 303
    c.cookies.set("reisekosten_sitzung", token or "")  # altes Token darf nicht mehr gelten
    assert c.get("/").status_code == 303


def test_sitzung_laeuft_ab(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    uhr = StellbareUhr()
    c = client(erzeuge_app(tmp_path, uhr))
    anmelden(c)
    uhr.vor(SITZUNGSDAUER - timedelta(seconds=1))
    assert c.get("/").status_code == 200
    uhr.vor(timedelta(seconds=2))
    assert c.get("/").status_code == 303


def test_gefaelschtes_token_wird_abgelehnt(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    c.cookies.set("reisekosten_sitzung", "erfunden")
    assert c.get("/").status_code == 303


def test_fremder_origin_wird_abgelehnt(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    antwort = c.post(
        "/anmelden", data={"name": NAME, "passwort": PASSWORT}, headers={"origin": "https://boese.example"}
    )
    assert antwort.status_code == 403
    eigene = c.post(
        "/anmelden", data={"name": NAME, "passwort": PASSWORT}, headers={"origin": "https://testserver"}
    )
    assert eigene.status_code == 303


def test_gemeine_eingaben_brechen_nichts(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    for text in GEMEINE_TEXTE:
        assert anmelden(c, name=text, passwort=text) in (401, 422, 429)
    db = verbinde(tmp_path)
    assert db.execute("SELECT COUNT(*) FROM benutzer").fetchone()[0] == 1  # Tabelle unversehrt
    db.close()


def test_passwortregeln(tmp_path: Path) -> None:
    db = verbinde(tmp_path)
    from reisekosten.datenbank import migriere

    migriere(db)
    with pytest.raises(ValueError, match="mindestens"):
        lege_konto_an(db, "kurz", "zu-kurz")
    with pytest.raises(ValueError, match="leer"):
        lege_konto_an(db, "  ", PASSWORT)
    db.close()


def test_neues_passwort_beendet_alle_sitzungen(tmp_path: Path) -> None:
    mit_konto(tmp_path)
    c = client(erzeuge_app(tmp_path))
    anmelden(c)
    db = verbinde(tmp_path)
    setze_passwort(db, NAME, "ganz-neues-Passwort-456")
    db.close()
    assert c.get("/").status_code == 303
    assert anmelden(c) == 401
    assert anmelden(c, passwort="ganz-neues-Passwort-456") == 303
