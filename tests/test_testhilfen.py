from pathlib import Path

import pytest

from tests.snapshot import pruefe_snapshot
from tests.testdaten import GEMEINE_TEXTE, zufaelliger_betrag, zufall


def test_testdaten_sind_deterministisch() -> None:
    a = [zufaelliger_betrag(zufall()) for _ in range(5)]
    b = [zufaelliger_betrag(zufall()) for _ in range(5)]
    assert a == b


def test_gemeine_texte_enthalten_sonderzeichen() -> None:
    alle = "".join(GEMEINE_TEXTE)
    for zeichen in ("'", '"', "%", "_", ";", "Ü"):
        assert zeichen in alle


def test_snapshot_erkennt_abweichung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SNAPSHOTS_AKTUALISIEREN", "1")
    pruefe_snapshot("probe.txt", "Übernachtung 172,95 €", ordner=tmp_path)
    monkeypatch.delenv("SNAPSHOTS_AKTUALISIEREN")
    pruefe_snapshot("probe.txt", "Übernachtung 172,95 €", ordner=tmp_path)
    with pytest.raises(AssertionError):
        pruefe_snapshot("probe.txt", "Übernachtung 172,96 €", ordner=tmp_path)


def test_snapshot_fehlt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SNAPSHOTS_AKTUALISIEREN", raising=False)
    with pytest.raises(AssertionError, match="fehlt"):
        pruefe_snapshot("gibt-es-nicht.txt", "x", ordner=tmp_path)
