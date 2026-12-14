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


# --- Update aus der App ---------------------------------------------------------------------------------

SYSTEMD = WURZEL / "deploy" / "systemd"


def test_container_darf_status_nur_lesen() -> None:
    text = COMPOSE.read_text("utf-8")
    assert "- /srv/reisekosten/steuerung/status:/steuerung/status:ro" in text
    assert "- /srv/reisekosten/steuerung/anfrage:/steuerung/anfrage\n" in text
    assert "docker.sock" not in text  # die App bekommt nie Zugriff auf Docker


def test_systemd_startet_nur_feste_befehle() -> None:
    dienste = sorted(SYSTEMD.glob("*.service"))
    assert [d.name for d in dienste] == ["reisekosten-pruefen.service", "reisekosten-update.service"]
    for dienst in dienste:
        befehle = [z for z in dienst.read_text("utf-8").splitlines() if z.startswith("ExecStart")]
        art = dienst.name.removeprefix("reisekosten-").removesuffix(".service")
        assert befehle == [f"ExecStart=/opt/reisekosten/tools/anfrage.sh {art}"]
    for pfad in SYSTEMD.glob("*.path"):
        art = pfad.name.removeprefix("reisekosten-").removesuffix(".path")
        assert f"PathExists=/srv/reisekosten/steuerung/anfrage/{art}\n" in pfad.read_text("utf-8")


def test_einrichtung_setzt_besitzer_der_austauschordner() -> None:
    text = (WURZEL / "tools" / "einrichten.sh").read_text("utf-8")
    assert 'install -d -m 755 -o root -g root "$STEUERUNG" "$STATUS"' in text
    assert 'install -d -m 700 -o "$APP_UID" -g "$APP_UID" "$ANFRAGE"' in text
