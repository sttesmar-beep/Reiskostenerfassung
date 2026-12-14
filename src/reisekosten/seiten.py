"""HTML-Seiten über Jinja2-Vorlagen (automatisches Maskieren von Sonderzeichen)."""

from __future__ import annotations

from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape

_umgebung = Environment(
    loader=PackageLoader("reisekosten", "vorlagen"),
    autoescape=select_autoescape(default=True, default_for_string=True),
    undefined=StrictUndefined,  # fehlende Werte sind ein Fehler, keine leere Stelle
)


def rendere(vorlage: str, **werte: object) -> str:
    return _umgebung.get_template(vorlage).render(**werte)
