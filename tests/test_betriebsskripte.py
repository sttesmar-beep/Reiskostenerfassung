"""Betriebsskripte mit nachgebildetem docker-Befehl ausführen (ohne echten Container, ohne Root)."""

import os
import subprocess
import tarfile
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.repository

# Nachbildung von "docker": "run ... sichern ZIEL" legt eine Datenbank im gemounteten Zielordner an,
# "pruefe-daten" ist erfolgreich, "inspect" meldet die laufende Version.
DOCKER_STUB = r"""#!/usr/bin/env bash
echo "docker $*" >> "$STUB_PROTOKOLL"
case "$1" in
  inspect) echo "reisekosten:abc123" ;;
  run)
    if [[ " $* " == *" sichern "* ]]; then
      for a in "$@"; do
        if [[ "$a" == *":/arbeit" ]]; then ziel="${a%:/arbeit}"; fi
      done
      mkdir -p "$ziel/daten/belege" && echo db > "$ziel/daten/reisekosten.sqlite3"
      echo beleg > "$ziel/daten/belege/b.pdf"
    fi
    [[ " $* " == *" pruefe-daten "* && -n "${STUB_PRUEFUNG_SCHEITERT:-}" ]] && exit 1
    exit 0 ;;
esac
"""


def _umgebung(tmp_path: Path) -> dict[str, str]:
    stub = tmp_path / "bin" / "docker"
    stub.parent.mkdir()
    stub.write_text(DOCKER_STUB)
    stub.chmod(0o755)
    (tmp_path / "daten").mkdir()
    return {
        **os.environ,
        "PATH": f"{stub.parent}:{os.environ['PATH']}",
        "STUB_PROTOKOLL": str(tmp_path / "docker.log"),
        "REISEKOSTEN_DATEN": str(tmp_path / "daten"),
        "REISEKOSTEN_SICHERUNGEN": str(tmp_path / "sicherungen"),
        "REISEKOSTEN_PROTOKOLLE": str(tmp_path / "log"),
        "REISEKOSTEN_APP_UID": str(os.getuid()),
    }


def _sicherung(env: dict[str, str], praefix: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(WURZEL / "tools" / "sicherung.sh"), praefix],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_erste_sicherung_schreibt_status_und_pfad(tmp_path: Path) -> None:
    env = _umgebung(tmp_path)
    lauf = _sicherung(env, "manuell")
    assert lauf.returncode == 0, lauf.stderr
    datei = Path(lauf.stdout.strip().splitlines()[-1])
    assert datei.name.startswith("manuell_")
    assert datei.exists()
    assert oct(datei.stat().st_mode)[-3:] == "600"
    with tarfile.open(datei) as archiv:
        assert "daten/reisekosten.sqlite3" in archiv.getnames()
    status = (tmp_path / "sicherungen" / "STATUS").read_text()
    assert status.startswith("ok ")
    assert not list((tmp_path / "sicherungen").glob(".arbeit-*"))  # Arbeitsordner aufgeräumt


def test_alte_taegliche_sicherungen_werden_aufgeraeumt(tmp_path: Path) -> None:
    env = _umgebung(tmp_path) | {"REISEKOSTEN_SICHERUNGEN_BEHALTEN": "2"}
    ordner = tmp_path / "sicherungen"
    ordner.mkdir()
    for tag in range(1, 5):
        alt = ordner / f"taeglich_2026-12-0{tag}_031700.tar.gz"
        alt.write_text("alt")
        os.utime(alt, (1_700_000_000 + tag, 1_700_000_000 + tag))
    (ordner / "manuell_2026-01-01_000000.tar.gz").write_text("bleibt")
    assert _sicherung(env, "taeglich").returncode == 0
    taeglich = sorted(p.name for p in ordner.glob("taeglich_*.tar.gz"))
    assert len(taeglich) == 2
    assert "taeglich_2026-12-04_031700.tar.gz" in taeglich  # neueste alte bleibt
    assert (ordner / "manuell_2026-01-01_000000.tar.gz").exists()


def test_fehlgeschlagene_pruefung_meldet_fehler(tmp_path: Path) -> None:
    env = _umgebung(tmp_path) | {"STUB_PRUEFUNG_SCHEITERT": "1"}
    lauf = _sicherung(env, "manuell")
    assert lauf.returncode == 1
    assert (tmp_path / "sicherungen" / "STATUS").read_text().startswith("fehler ")
    assert not list((tmp_path / "sicherungen").glob("*.tar.gz"))


def _probe(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        [str(WURZEL / "tools" / "probe-wiederherstellung.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_probe_mit_neuester_sicherung(tmp_path: Path) -> None:
    env = _umgebung(tmp_path)
    assert _sicherung(env, "manuell").returncode == 0
    lauf = _probe(env)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "Probe erfolgreich" in lauf.stdout
    assert "rm -f reisekosten-probe-" in (tmp_path / "docker.log").read_text()  # Probe-Container entfernt


def test_probe_ohne_sicherung_meldet_fehler(tmp_path: Path) -> None:
    lauf = _probe(_umgebung(tmp_path))
    assert lauf.returncode == 1
