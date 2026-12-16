"""Eigene Liniensymbole (24 × 24, Strich in Textfarbe) als Inline-SVG für die Vorlagen: {{ symbol("zug") }}.

Selbst gezeichnet (keine fremde Symbolbibliothek, kein Paket). Inline statt Datei: funktioniert offline, im
Export und unter der strengen Content-Security-Policy (keine data:-Bilder, keine Inline-Stile nötig).
Die Symbole sind Schmuck (aria-hidden); die Bedeutung trägt immer der Text daneben.
"""

from __future__ import annotations

import re

from markupsafe import Markup

# Name → Inhalt des <svg>: nur feste Pfade, keine Eingaben
_PFADE: dict[str, str] = {
    "haus": '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z"/>',
    "ablage": (
        '<path d="M5.5 5h13l2.5 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6z"/><path d="M3 13h5l1.5 3h5l1.5-3h5"/>'
    ),
    "kalender": (
        '<rect x="3" y="5" width="18" height="16" rx="2.5"/>'
        '<path d="M3 10h18M8 3v4M16 3v4"/>'
        '<path d="M8 14h.01M12 14h.01M16 14h.01M8 17.5h.01M12 17.5h.01"/>'
    ),
    "plus": '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
    "euro": '<path d="M17.5 6.5a7 7 0 1 0 0 11"/><path d="M4 10.5h9M4 13.5h9"/>',
    "zug": (
        '<rect x="5" y="3" width="14" height="14" rx="3.5"/>'
        '<path d="M5 10.5h14M9 3v7.5M15 3v7.5"/>'
        '<path d="M8.5 13.75h.01M15.5 13.75h.01M8 21l2-4M16 21l-2-4"/>'
    ),
    "regler": (
        '<path d="M4 7h9M17 7h3M4 12h3M11 12h9M4 17h11M19 17h1"/>'
        '<circle cx="15" cy="7" r="2"/>'
        '<circle cx="9" cy="12" r="2"/>'
        '<circle cx="17" cy="17" r="2"/>'
    ),
    "zahnrad": (
        '<circle cx="12" cy="12" r="3"/>'
        '<circle cx="12" cy="12" r="7"/>'
        '<path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1 7 17M17 '
        '7l2.1-2.1"/>'
    ),
    "bett": (
        '<path d="M3 6v13M3 15h18v4M21 15v-2.5A2.5 2.5 0 0 0 18.5 10H11v5"/><circle cx="7" cy="12" r="2"/>'
    ),
    "dokument": (
        '<path d="M6 3h8l5 5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z"/>'
        '<path d="M14 3v5h5M8.5 13h7M8.5 17h5"/>'
    ),
    "umschlag": '<rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="m3.5 7 8.5 6 8.5-6"/>',
    "wolke": '<path d="M7 19h10.5a4 4 0 0 0 .6-7.96A6 6 0 0 0 6.6 9.6 4.7 4.7 0 0 0 7 19z"/>',
    "warnung": (
        '<path d="M10.3 4.2 2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 1.7-3L13.7 4.2a2 2 0 0 '
        '0-3.4 0z"/>'
        '<path d="M12 9.5v4M12 17h.01"/>'
    ),
    "haken": '<circle cx="12" cy="12" r="9"/><path d="m8 12.5 2.7 2.7 5.3-5.7"/>',
    "drucker": (
        '<path d="M7 9V3.5h10V9"/>'
        '<path d="M7 18H5a1 1 0 0 1-1-1v-6.5A1.5 1.5 0 0 1 5.5 9h13a1.5 1.5 0 0 1 1.5 1.5V17a1 1 0 '
        '0 1-1 1h-2"/>'
        '<rect x="7" y="14" width="10" height="7" rx="1"/>'
    ),
    "holen": '<path d="M12 3v12M7 10l5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    "frage": (
        '<circle cx="12" cy="12" r="9"/>'
        '<path d="M9.5 9.3a2.6 2.6 0 1 1 3.6 2.4c-.7.3-1.1.9-1.1 1.6v.5"/>'
        '<path d="M12 17h.01"/>'
    ),
    "schloss": '<rect x="5" y="10.5" width="14" height="10" rx="2"/><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3"/>',
    "kreuz": '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6M15 9l-6 6"/>',
    "sonne": (
        '<circle cx="12" cy="12" r="4"/>'
        '<path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4"/>'
        '<path d="M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>'
    ),
    "mehr": ('<circle cx="12" cy="12" r="9"/><path d="M8 12h.01M12 12h.01M16 12h.01" stroke-width="2.6"/>'),
    "laptop": (
        '<rect x="4.5" y="5" width="15" height="10.5" rx="1.5"/><path d="M2.5 19h19M10 19l.5-1.5h3L14 19"/>'
    ),
    "mond": '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
}

NAMEN = frozenset(_PFADE)
_KLASSE = re.compile(r"[a-z0-9-]*")


def symbol(name: str, klasse: str = "") -> Markup:
    """Inline-SVG eines Symbols; unbekannte Namen sind ein Programmfehler (KeyError, im Test entdeckt)."""
    if not _KLASSE.fullmatch(klasse):
        raise ValueError("Klasse: nur Kleinbuchstaben, Ziffern und Bindestriche")
    zusatz = f" {klasse}" if klasse else ""
    return Markup(  # noqa: S704  # feste Pfade oben, Klasse geprüft
        f'<svg class="symbol{zusatz}" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" '
        f'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{_PFADE[name]}</svg>"
    )
