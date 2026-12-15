"""Projektregeln als Tests, damit sie nicht vergessen werden (siehe CLAUDE.md)."""

import ast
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


def test_programmaufrufe_nur_in_der_texterkennung() -> None:
    """Externe Programme nur an einer Stelle (tesseract, pdftoppm), nie über eine Shell."""
    muster = re.compile(r"\bsubprocess\b|os\.system|os\.popen|os\.exec|os\.spawn|shell\s*=\s*True")
    treffer = [
        f"{p.name}: {z.strip()}"
        for p in QUELLEN
        if p.name != "texterkennung.py"
        for z in p.read_text("utf-8").splitlines()
        if muster.search(z)
    ]
    assert treffer == []
    assert "shell=True" not in (WURZEL / "src/reisekosten/texterkennung.py").read_text("utf-8")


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


# Regeln ohne eigene Berechnung (Begründung je Eintrag)
_REGELN_OHNE_RECHNUNG = {
    "DHF-01": "Voraussetzung, prüft der Nutzer (Hinweis in der WISO-Eingabehilfe)",
    "VP-06": "Dienstreisen derzeit nicht erfasst",
    "DR-01": "Dienstreisen derzeit nicht erfasst; Satz steht in steuersaetze.py",
    "BL-01": "App löscht Belege nie automatisch (nur auf Wunsch, test_seiten)",
    "BL-02": "Projektregel, geprüft durch test_keine_echten_belege_im_repository",
}


@pytest.mark.repository  # docs/ liegt nicht im Image
def test_jede_steuerregel_hat_einen_test() -> None:
    """CLAUDE.md: die App rechnet nur nach gelisteten Regeln, je Regel ein Test."""
    regeln = set(
        re.findall(r"^\| ([A-Z]{2,3}-\d{2}) \|", (WURZEL / "docs/steuerregeln.md").read_text("utf-8"), re.M)
    )
    tests = "\n".join(p.read_text("utf-8") for p in (WURZEL / "tests").glob("test_*.py"))
    assert len(regeln) >= 25
    ohne_test = sorted(r for r in regeln - set(_REGELN_OHNE_RECHNUNG) if r not in tests)
    assert ohne_test == []


# Liegen nicht im Container (.dockerignore lässt nur pyproject.toml, uv.lock, README.md, src/, tests/ durch)
_NUR_IM_REPOSITORY = {
    ".github",
    ".gitignore",
    ".dockerignore",
    "Dockerfile",
    "deploy",
    "docs",
    "tools",
    ".git",
}


def _hat_repository_marker(knoten: ast.AST) -> bool:
    return "pytest.mark.repository" in ast.unparse(knoten)


def test_repository_dateien_nur_in_markierten_tests() -> None:
    """Tests, die Dateien nur aus dem Repository lesen, brauchen @pytest.mark.repository – sonst scheitert der
    Update-Lauf im Container (so geschehen am 15.12.2026 mit .github/workflows/pruefung.yml)."""
    verstoesse = []
    for datei in sorted((WURZEL / "tests").glob("test_*.py")):
        baum = ast.parse(datei.read_text("utf-8"))
        modul_markiert = any(
            isinstance(k, ast.Assign) and any(getattr(z, "id", "") == "pytestmark" for z in k.targets)
            and _hat_repository_marker(k.value)
            for k in baum.body
        )  # fmt: skip
        if modul_markiert:
            continue
        for k in baum.body:
            if not (isinstance(k, ast.FunctionDef) and k.name.startswith("test_")):
                continue
            if any(_hat_repository_marker(d) for d in k.decorator_list):
                continue
            texte = {c.value for c in ast.walk(k) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
            if texte & _NUR_IM_REPOSITORY:
                verstoesse.append(f"{datei.name}::{k.name}")
    assert verstoesse == []
