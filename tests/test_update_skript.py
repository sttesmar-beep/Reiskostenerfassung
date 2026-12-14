"""tools/update.sh mit nachgebildetem docker/curl und echtem git-Repository (ohne Container, ohne root)."""

import fcntl
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
BRANCH = "claude/bold-galileo-o7494y"

pytestmark = pytest.mark.repository

DOCKER_STUB = r"""#!/usr/bin/env bash
echo "docker $*" >> "$STUB_DIR/docker.log"
zustand="$STUB_DIR/laufend"
case "$*" in
  *"{{.Config.Image}}"*) [[ -f "$zustand" ]] && echo "reisekosten:$(cat "$zustand")" || exit 1 ;;
  *"{{.State.Health.Status}}"*) echo healthy ;;
  compose*" up -d"*) echo -n "$REISEKOSTEN_VERSION" > "$zustand" ;;
  *) exit 0 ;;
esac
"""
CURL_STUB = """#!/usr/bin/env bash
exit "${STUB_CURL_EXIT:-0}"
"""


def _git(*argumente: str, cwd: Path) -> str:
    return subprocess.run(  # noqa: S603
        ["git", *argumente],  # noqa: S607
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        },
    ).stdout.strip()


@pytest.fixture
def umgebung(tmp_path: Path) -> dict[str, str]:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name, inhalt in (("docker", DOCKER_STUB), ("curl", CURL_STUB)):
        (stubs / name).write_text(inhalt)
        (stubs / name).chmod(0o755)
    # origin mit zwei Ständen; Programmordner steht auf dem alten, der Container läuft mit dem alten
    origin = tmp_path / "origin"
    origin.mkdir()
    _git("init", "-q", "-b", BRANCH, cwd=origin)
    (origin / "datei").write_text("alt")
    _git("add", ".", cwd=origin)
    _git("commit", "-qm", "alt", cwd=origin)
    alt = _git("rev-parse", "HEAD", cwd=origin)
    programm = tmp_path / "programm"
    _git("clone", "-q", "--branch", BRANCH, str(origin), str(programm), cwd=tmp_path)
    (origin / "datei").write_text("neu")
    _git("commit", "-qam", "neu", cwd=origin)
    (tmp_path / "laufend").write_text(alt)
    (tmp_path / "daten").mkdir()
    return {
        **os.environ,
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "STUB_DIR": str(tmp_path),
        "REISEKOSTEN_PROGRAMM": str(programm),
        "REISEKOSTEN_DATEN": str(tmp_path / "daten"),
        "REISEKOSTEN_SICHERUNGEN": str(tmp_path / "sicherungen"),
        "REISEKOSTEN_PROTOKOLLE": str(tmp_path / "log"),
        "REISEKOSTEN_SPERRE": str(tmp_path / "sperre"),
        "REISEKOSTEN_HTTPS_VERSUCHE": "2",
        "REISEKOSTEN_APP_UID": str(os.getuid()),
        "REISEKOSTEN_STEUERUNG": str(tmp_path / "steuerung"),
        "ALT": alt,
        "NEU": _git("rev-parse", "HEAD", cwd=origin),
    }


def _update(env: dict[str, str], *argumente: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", str(WURZEL / "tools" / "update.sh"), *argumente],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_erfolgreiches_update(umgebung: dict[str, str], tmp_path: Path) -> None:
    lauf = _update(umgebung)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "Update erfolgreich" in lauf.stdout
    assert (tmp_path / "laufend").read_text() == umgebung["NEU"]
    assert _git("rev-parse", "HEAD", cwd=Path(umgebung["REISEKOSTEN_PROGRAMM"])) == umgebung["NEU"]
    assert "Update erfolgreich" in (tmp_path / "log" / "update.log").read_text()
    # danach: nichts zu tun
    zweiter = _update(umgebung)
    assert zweiter.returncode == 0
    assert "Schon aktuell" in zweiter.stdout


def test_fehlgeschlagenes_update_springt_zurueck(umgebung: dict[str, str], tmp_path: Path) -> None:
    lauf = _update(umgebung | {"STUB_CURL_EXIT": "22"})
    assert lauf.returncode == 1
    assert "FEHLER in Phase 'umschalten'" in lauf.stdout
    assert "Rücksprung abgeschlossen" in lauf.stdout
    assert (tmp_path / "laufend").read_text() == umgebung["ALT"]  # alter Container läuft wieder
    assert _git("rev-parse", "HEAD", cwd=Path(umgebung["REISEKOSTEN_PROGRAMM"])) == umgebung["ALT"]


def test_fehlgeschlagene_tests_schalten_nicht_um(umgebung: dict[str, str], tmp_path: Path) -> None:
    stub = Path(umgebung["PATH"].split(":")[0]) / "docker"
    stub.write_text(stub.read_text().replace("  *) exit 0 ;;", "  run*pruefung*) exit 1 ;;\n  *) exit 0 ;;"))
    lauf = _update(umgebung)
    assert lauf.returncode == 1
    assert "FEHLER in Phase 'tests'" in lauf.stdout
    assert (tmp_path / "laufend").read_text() == umgebung["ALT"]
    assert "compose" not in (tmp_path / "docker.log").read_text()  # nie umgeschaltet


def test_doppelstart_wird_verhindert(umgebung: dict[str, str]) -> None:
    with open(umgebung["REISEKOSTEN_SPERRE"], "w") as sperre:
        fcntl.flock(sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)  # ein anderes Update hält die Sperre
        lauf = _update(umgebung)
    assert lauf.returncode == 1
    assert "läuft bereits" in lauf.stderr


def test_strg_c_beim_umschalten_springt_zurueck(umgebung: dict[str, str], tmp_path: Path) -> None:
    env = umgebung | {"STUB_CURL_EXIT": "22", "REISEKOSTEN_HTTPS_VERSUCHE": "30"}
    prozess = subprocess.Popen(  # noqa: S603
        ["bash", str(WURZEL / "tools" / "update.sh")],  # noqa: S607
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    protokoll = tmp_path / "log" / "update.log"
    for _ in range(100):  # warten, bis das Skript auf HTTPS wartet
        if protokoll.exists() and "warte auf Erreichbarkeit" in protokoll.read_text():
            break
        time.sleep(0.1)
    os.killpg(prozess.pid, signal.SIGINT)  # wie Strg+C im Terminal: ganze Prozessgruppe
    ausgabe, _ = prozess.communicate(timeout=30)
    log = protokoll.read_text()
    assert prozess.returncode == 1, f"Rückgabe {prozess.returncode}\nAusgabe:\n{ausgabe}\nProtokoll:\n{log}"
    assert "abgebrochen (Strg+C oder Signal)" in log, ausgabe
    assert "Rücksprung abgeschlossen" in protokoll.read_text()
    assert (tmp_path / "laufend").read_text() == umgebung["ALT"]


def test_ruecksprung_auch_wenn_protokoll_wegbricht(umgebung: dict[str, str], tmp_path: Path) -> None:
    """Stirbt die Protokoll-Ausgabe (tee), muss der Rücksprung trotzdem vollständig laufen (kein SIGPIPE)."""
    env = umgebung | {"STUB_CURL_EXIT": "22", "REISEKOSTEN_HTTPS_VERSUCHE": "30"}
    prozess = subprocess.Popen(  # noqa: S603
        ["bash", str(WURZEL / "tools" / "update.sh")],  # noqa: S607
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    protokoll = tmp_path / "log" / "update.log"
    for _ in range(100):
        if protokoll.exists() and "warte auf Erreichbarkeit" in protokoll.read_text():
            break
        time.sleep(0.1)
    subprocess.run(["pkill", "-KILL", "-g", str(prozess.pid), "-x", "tee"], check=True)  # noqa: S603, S607
    time.sleep(0.2)
    os.killpg(prozess.pid, signal.SIGINT)
    prozess.communicate(timeout=30)
    assert prozess.returncode == 1
    assert (tmp_path / "laufend").read_text() == umgebung["ALT"]
    assert _git("rev-parse", "HEAD", cwd=Path(umgebung["REISEKOSTEN_PROGRAMM"])) == umgebung["ALT"]


# --- Status für die App, Anfrage aus der App, Prüfung auf neue Version ----------------------------------


def _status(tmp_path: Path, name: str = "update-status.txt") -> dict[str, str]:
    zeilen = (tmp_path / "steuerung" / "status" / name).read_text().splitlines()
    return dict(z.split("=", 1) for z in zeilen if "=" in z)


def test_status_nach_erfolg_und_wenn_schon_aktuell(umgebung: dict[str, str], tmp_path: Path) -> None:
    assert _update(umgebung).returncode == 0
    s = _status(tmp_path)
    assert (s["zustand"], s["schritt"], s["schritte"]) == ("erfolgreich", "6", "6")
    assert (s["alt"], s["neu"]) == (umgebung["ALT"], umgebung["NEU"])
    assert s["beginn"] and s["ende"]
    lauf = (tmp_path / "steuerung" / "status" / "update-lauf.log").read_text()
    assert "Update erfolgreich" in lauf
    datei = tmp_path / "steuerung" / "status" / "update-status.txt"
    assert oct(datei.stat().st_mode)[-3:] == "644"  # für die App (anderer Benutzer) lesbar

    assert _update(umgebung).returncode == 0
    assert _status(tmp_path)["zustand"] == "aktuell"
    assert "Update erfolgreich" not in (tmp_path / "steuerung" / "status" / "update-lauf.log").read_text()


def test_status_nach_fehlschlag(umgebung: dict[str, str], tmp_path: Path) -> None:
    assert _update(umgebung | {"STUB_CURL_EXIT": "22"}).returncode == 1
    s = _status(tmp_path)
    assert (s["zustand"], s["phase"], s["schritt"]) == ("fehlgeschlagen", "umschalten", "6")
    assert "HTTPS" in s["grund"]
    assert "Rücksprung abgeschlossen" in (tmp_path / "steuerung" / "status" / "update-lauf.log").read_text()


def test_doppelstart_laesst_status_unberuehrt(umgebung: dict[str, str], tmp_path: Path) -> None:
    ordner = tmp_path / "steuerung" / "status"
    ordner.mkdir(parents=True)
    (ordner / "update-status.txt").write_text("zustand=laeuft\n")
    with open(umgebung["REISEKOSTEN_SPERRE"], "w") as sperre:
        fcntl.flock(sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert _update(umgebung).returncode == 1
    assert _status(tmp_path)["zustand"] == "laeuft"


def _skript(name: str, env: dict[str, str], *argumente: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["bash", str(WURZEL / "tools" / name), *argumente],  # noqa: S607
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_pruefung_meldet_neue_version_mit_aenderungen(umgebung: dict[str, str], tmp_path: Path) -> None:
    lauf = _skript("pruefe-update.sh", umgebung)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    s = _status(tmp_path, "verfuegbar.txt")
    assert (s["laufend"], s["neu"]) == (umgebung["ALT"], umgebung["NEU"])
    zeilen = (tmp_path / "steuerung" / "status" / "verfuegbar.txt").read_text().splitlines()
    assert [z for z in zeilen if z.startswith("aenderung=")] == [f"aenderung={umgebung['NEU'][:7]} neu"]
    # Programmordner bleibt unverändert (nur gelesen)
    assert _git("rev-parse", "HEAD", cwd=Path(umgebung["REISEKOSTEN_PROGRAMM"])) == umgebung["ALT"]

    assert _update(umgebung).returncode == 0
    assert _skript("pruefe-update.sh", umgebung).returncode == 0
    zeilen = (tmp_path / "steuerung" / "status" / "verfuegbar.txt").read_text().splitlines()
    assert not [z for z in zeilen if z.startswith("aenderung=")]


def test_pruefung_waehrend_update_wird_uebersprungen(umgebung: dict[str, str], tmp_path: Path) -> None:
    with open(umgebung["REISEKOSTEN_SPERRE"], "w") as sperre:
        fcntl.flock(sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert _skript("pruefe-update.sh", umgebung).returncode == 0
    assert not (tmp_path / "steuerung" / "status" / "verfuegbar.txt").exists()


def test_anfrage_startet_update_und_entfernt_anfrage(umgebung: dict[str, str], tmp_path: Path) -> None:
    anfrage = tmp_path / "steuerung" / "anfrage"
    anfrage.mkdir(parents=True)
    fremd = tmp_path / "wichtig.txt"
    fremd.write_text("bleibt")
    (anfrage / "update").symlink_to(fremd)  # untergeschobener Link: nur der Link wird entfernt
    lauf = _skript("anfrage.sh", umgebung, "update")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert not (anfrage / "update").exists() and not (anfrage / "update").is_symlink()
    assert fremd.read_text() == "bleibt"
    assert (tmp_path / "laufend").read_text() == umgebung["NEU"]

    (anfrage / "pruefen").write_text("beliebiger Inhalt wird ignoriert; rm -rf /")
    assert _skript("anfrage.sh", umgebung, "pruefen").returncode == 0
    assert not (anfrage / "pruefen").exists()
    assert _status(tmp_path, "verfuegbar.txt")["neu"] == umgebung["NEU"]


@pytest.mark.parametrize("argument", ["", "boese", "../update"])
def test_anfrage_nur_feste_befehle(umgebung: dict[str, str], tmp_path: Path, argument: str) -> None:
    lauf = _skript("anfrage.sh", umgebung, argument)
    assert lauf.returncode == 2
    assert (tmp_path / "laufend").read_text() == umgebung["ALT"]
