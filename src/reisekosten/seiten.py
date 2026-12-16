"""HTML-Seiten über Jinja2-Vorlagen (automatisches Maskieren von Sonderzeichen)."""

from __future__ import annotations

from importlib.resources import files

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

from reisekosten import eingaben, symbole

MONATE = (
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
)

_umgebung = Environment(
    loader=PackageLoader("reisekosten", "vorlagen"),
    autoescape=select_autoescape(default=True, default_for_string=True),
    undefined=StrictUndefined,  # fehlende Werte sind ein Fehler, keine leere Stelle
)
_umgebung.filters.update(
    euro=eingaben.euro,
    euro_ganz=eingaben.euro_ganz,
    prozent=eingaben.prozent_de,
    datum=eingaben.datum_de,
    datum_kurz=eingaben.datum_kurz,
    zeit=eingaben.zeit_de,
    wochentag=eingaben.wochentag,
    monat=lambda m: MONATE[m - 1],
)
_umgebung.globals["symbol"] = symbole.symbol


def rendere(vorlage: str, **werte: object) -> str:
    return _umgebung.get_template(vorlage).render(**werte)


def statische_datei(name: str) -> str:
    return files("reisekosten").joinpath("statisch", name).read_text("utf-8")
