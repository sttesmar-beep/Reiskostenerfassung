"""Betriebsdateien: Syntax der Skripte und Grundregeln für Container und Traefik."""

import re
import subprocess
from pathlib import Path

import pytest

from reisekosten.einstellungen import STANDARD_PFAD_PRAEFIX

WURZEL = Path(__file__).resolve().parent.parent
SKRIPTE = sorted((WURZEL / "tools").glob("*.sh"))
COMPOSE = WURZEL / "deploy" / "docker-compose.yml"
DOCKERFILE = WURZEL / "Dockerfile"

pytestmark = pytest.mark.repository  # Betriebsdateien liegen nicht im Container


@pytest.mark.parametrize("skript", SKRIPTE, ids=lambda p: p.name)
def test_skript_syntax(skript: Path) -> None:
    subprocess.run(["bash", "-n", str(skript)], check=True)  # noqa: S603, S607


@pytest.mark.parametrize("skript", SKRIPTE, ids=lambda p: p.name)
def test_skripte_brechen_bei_fehlern_ab(skript: Path) -> None:
    text = skript.read_text("utf-8")
    assert "set -euo pipefail" in text or "gemeinsam.sh" in text


def test_container_ohne_offenen_port_und_abgesichert() -> None:
    text = COMPOSE.read_text("utf-8")
    assert "ports:" not in text
    for regel in ("read_only: true", "cap_drop: [ALL]", "no-new-privileges:true", "/etc/reisekosten.env"):
        assert regel in text


def test_traefik_regel_passt_zum_praefix() -> None:
    assert f"PathPrefix(`{STANDARD_PFAD_PRAEFIX}`)" in COMPOSE.read_text("utf-8")
    assert f"{STANDARD_PFAD_PRAEFIX}/gesundheit" in DOCKERFILE.read_text("utf-8")


def test_app_laeuft_nicht_als_root() -> None:
    teile = re.split(r"^FROM \S+ AS app$", DOCKERFILE.read_text("utf-8"), maxsplit=1, flags=re.M)
    assert len(teile) == 2, "Ziel „app“ fehlt im Dockerfile"
    assert "USER 10001" in teile[1].splitlines()
