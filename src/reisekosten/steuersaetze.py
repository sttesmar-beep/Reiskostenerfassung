"""Steuersätze je Jahr – die einzige Stelle für Beträge (Quellen: docs/steuerregeln.md)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Steuersaetze:
    jahr: int
    verpflegung_8h: Decimal  # VP-01
    verpflegung_24h: Decimal  # VP-02
    kuerzung_fruehstueck: Decimal  # VP-03 (20 % von 24 h)
    kuerzung_mittag_abend: Decimal  # VP-03 (40 % von 24 h)
    entfernungspauschale_km: Decimal  # DHF-04, AW-01
    unterkunft_max_monat: Decimal  # DHF-02
    pkw_km_dienstreise: Decimal  # DR-01
    homeoffice_tag: Decimal  # HO-01
    homeoffice_max_jahr: Decimal  # HO-03


SAETZE: dict[int, Steuersaetze] = {
    2026: Steuersaetze(
        jahr=2026,
        verpflegung_8h=Decimal("14.00"),
        verpflegung_24h=Decimal("28.00"),
        kuerzung_fruehstueck=Decimal("5.60"),
        kuerzung_mittag_abend=Decimal("11.20"),
        entfernungspauschale_km=Decimal("0.38"),
        unterkunft_max_monat=Decimal("1000.00"),
        pkw_km_dienstreise=Decimal("0.30"),
        homeoffice_tag=Decimal("6.00"),
        homeoffice_max_jahr=Decimal("1260.00"),
    ),
    # 2027: alle Sätze unverändert (Recherche 2026-12-15, docs/steuerregeln.md)
    2027: Steuersaetze(
        jahr=2027,
        verpflegung_8h=Decimal("14.00"),
        verpflegung_24h=Decimal("28.00"),
        kuerzung_fruehstueck=Decimal("5.60"),
        kuerzung_mittag_abend=Decimal("11.20"),
        entfernungspauschale_km=Decimal("0.38"),
        unterkunft_max_monat=Decimal("1000.00"),
        pkw_km_dienstreise=Decimal("0.30"),
        homeoffice_tag=Decimal("6.00"),
        homeoffice_max_jahr=Decimal("1260.00"),
    ),
}


class UnbekanntesSteuerjahr(LookupError):
    pass


def saetze(jahr: int) -> Steuersaetze:
    try:
        return SAETZE[jahr]
    except KeyError:
        raise UnbekanntesSteuerjahr(
            f"Für {jahr} sind noch keine Steuersätze hinterlegt (siehe docs/betrieb.md, jährliche Prüfung)"
        ) from None
