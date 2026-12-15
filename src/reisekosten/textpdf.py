"""Reinen Text als einfaches PDF ablegen (z. B. eine Buchungsbestätigung, die nur als Mailtext existiert).

Ohne zusätzliche Pakete: Standardschrift Helvetica mit WinAnsi-Kodierung (deutsche Umlaute, €, typografische
Anführungszeichen). Zeichen, die diese Kodierung nicht kennt (z. B. Emoji), fallen weg. Lange Zeilen werden
umbrochen, viele Zeilen auf mehrere Seiten verteilt. Der Text bleibt im PDF lesbar (für den Rechnungsleser).
"""

from __future__ import annotations

import textwrap

ZEICHEN_JE_ZEILE = 95  # Helvetica 9 pt auf A4 mit Rand
ZEILEN_JE_SEITE = 66
MAX_SEITEN = 30


def _kodiert(zeile: str) -> str:
    """Zeile in WinAnsi (als latin-1-Zeichen für den PDF-String), Sonderzeichen des PDF maskiert."""
    roh = "".join(z for z in zeile if _darstellbar(z)).encode("cp1252").decode("latin-1")
    return roh.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _darstellbar(zeichen: str) -> bool:
    if zeichen == "\t":
        return True
    try:
        zeichen.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return zeichen >= " "


def _zeilen(titel: str, text: str) -> list[str]:
    ergebnis: list[str] = []
    for roh in [*([titel, ""] if titel else []), *text.splitlines()]:
        zeile = "".join(z for z in roh.expandtabs(4).rstrip() if _darstellbar(z))
        ergebnis.extend(
            textwrap.wrap(zeile, ZEICHEN_JE_ZEILE, break_long_words=True, drop_whitespace=True) or [""]
        )
    return ergebnis or ["(kein Text)"]


def pdf_aus_text(titel: str, text: str) -> bytes:
    zeilen = _zeilen(titel, text)
    seiten = [zeilen[i : i + ZEILEN_JE_SEITE] for i in range(0, len(zeilen), ZEILEN_JE_SEITE)][:MAX_SEITEN]
    if not any(z.strip() for z in zeilen):
        seiten = [["(kein Text)"]]
    # Objekte: 1 Katalog, 2 Seitenbaum, 3 Schrift, danach je Seite: Seite + Inhalt
    objekte: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # Seitenbaum, wird unten gesetzt
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    kinder = []
    for seite in seiten:
        inhalt = (
            "BT /F1 9 Tf 40 805 Td 11.6 TL " + " ".join(f"({_kodiert(z)}) Tj T*" for z in seite) + " ET"
        ).encode("latin-1")
        nr_seite = len(objekte) + 1
        kinder.append(f"{nr_seite} 0 R")
        objekte.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {nr_seite + 1} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>".encode("ascii")
        )
        objekte.append(b"<< /Length %d >>\nstream\n" % len(inhalt) + inhalt + b"\nendstream")
    objekte[1] = f"<< /Type /Pages /Kids [{' '.join(kinder)}] /Count {len(kinder)} >>".encode("ascii")
    ausgabe = b"%PDF-1.4\n"
    positionen = []
    for nr, obj in enumerate(objekte, start=1):
        positionen.append(len(ausgabe))
        ausgabe += b"%d 0 obj\n" % nr + obj + b"\nendobj\n"
    xref = len(ausgabe)
    ausgabe += f"xref\n0 {len(objekte) + 1}\n0000000000 65535 f \n".encode("ascii")
    ausgabe += "".join(f"{p:010d} 00000 n \n" for p in positionen).encode("ascii")
    ausgabe += f"trailer\n<< /Size {len(objekte) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
        "ascii"
    )
    return ausgabe
