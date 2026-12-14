"""Projektregeln als Tests, damit sie nicht vergessen werden (siehe CLAUDE.md)."""

import re
import subprocess
from pathlib import Path

import pytest

WURZEL = Path(__file__).resolve().parent.parent
QUELLEN = sorted((WURZEL / "src").rglob("*.py"))


def _git_dateien() -> list[str]:
    ausgabe = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],  # noqa: S607
        cwd=WURZEL,
        capture_output=True,
        text=True,
        check=True,
    )
    return sorted(ausgabe.stdout.splitlines())


def test_quellen_vorhanden() -> None:
    assert QUELLEN


def test_kein_sql_aus_zusammengesetztem_text() -> None:
    """Datenbankabfragen nur mit Parametern (BL/Sicherheit)."""
    muster = re.compile(r"\.execute(many|script)?\(\s*(f[\"']|[\"'].*[\"']\s*(%|\+|\.format)|\w+\s*\))")
    treffer = [
        f"{p}: {z}"
        for p in QUELLEN
        for z in p.read_text("utf-8").splitlines()
        if muster.search(z) and "# sql-erlaubt:" not in z
    ]
    assert treffer == []


@pytest.mark.repository
def test_keine_echten_belege_im_repository() -> None:
    """BL-02: Belege/Lohnabrechnungen nie ins Repository; Testbelege nur unter tests/."""
    endungen = (".pdf", ".jpg", ".jpeg", ".png", ".heic")
    verboten = [d for d in _git_dateien() if d.lower().endswith(endungen) and not d.startswith("tests/")]
    assert verboten == []


@pytest.mark.repository
def test_keine_geheimnisse_im_repository() -> None:
    namen = [d for d in _git_dateien() if Path(d).name == ".env" or d.endswith((".pem", ".key"))]
    assert namen == []


@pytest.mark.repository
def test_datenordner_wird_ignoriert() -> None:
    zeilen = (WURZEL / ".gitignore").read_text("utf-8").splitlines()
    assert "daten/" in zeilen
