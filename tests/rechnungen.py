"""Erfundene Hotelrechnungen (BL-02: keine echten Belege) im Aufbau typischer Hotels, plus PDF-Erzeuger."""

from __future__ import annotations

# Kettenhotel: eine Zeile je Nacht und Leistung, englische Kopfzeilen, Zahlung als eigene Zeile
KETTE = """ibis budget Musterstadt Ost
Erika Mustermann
Arrival 21.09.2026 Cashier 1001
Departure 24.09.2026 User ID TEST
Date VAT Description Qty. Debit EUR Credit EUR
21.09.26 1234 - Eurocard Mastercard
1 213,45
21.09.26  7% Übernachtung (7% MwSt) 1 52,65
21.09.26  7% Frühstück Speisen 1 10,80
21.09.26  19% Frühstück Getränke 1 2,70
21.09.26  0% City tax 1 2,00
22.09.26  7% Übernachtung (7% MwSt) 1 59,85
22.09.26  7% Frühstück Speisen 1 10,80
22.09.26  19% Frühstück Getränke 1 2,70
22.09.26  0% City tax 1 2,00
23.09.26  7% Übernachtung (7% MwSt) 1 54,45
23.09.26  7% Frühstück Speisen 1 10,80
23.09.26  19% Frühstück Getränke 1 2,70
23.09.26  0% City tax 1 2,00
Total 213,45 213,45
Balance 0,00
VAT Breakdown Net EUR VAT EUR Gross EUR
VAT1 - 19% 6,81 1,29 8.10
Thank you for choosing ibis budget Musterstadt Ost.
"""

# Designhotel: Beschreibung und Betrag in getrennten Zeilen, Preis pro Nacht als Zwischenzeile
DESIGN = """Bliss Design Hotel
Rechnung 100001
Übernachtungen
Anzahl Beschreibung MwSt % Total
2 Nächte Einzelzimmer 03.11. - 05.11.2026
Personen: 2 - Gäste: Max Muster
03.11. - 05.11.2026 45,06 € / Nacht
7 90,12 €
Summe Übernachtungen: 90,12 €
Gesamt: 90,12 €
MwSt % Netto MwSt Brutto
7 % 84,22 € 5,90 € 90,12 €
"""

# Nur City Tax (Zimmer über ein Portal gebucht, UK-05)
NUR_CITY_TAX = """Bliss Design Hotel
Anzahl Beschreibung Preis MwSt % Total
1 CityTax (pro Person/Nacht) 01.12. - 03.12.2026
2,00 € 0 4,00 €
Summe Leistungen: 4,00 €
Gesamt: 4,00 €
"""

# Gemein: inkl. Frühstück, Parken, Minibar, Tausenderpunkt, Jahreswechsel, Sonderzeichen
GEMEIN = """Hotel "Zur Post" & Söhne – Grand'Hôtel
Check-in: 29.12.2026
Check-out: 02.01.2027
4 Übernachtungen inkl. Frühstück 1.040,00 €
Parkhaus 4 x 15,00 € 60,00 €
Minibar 12,50 €
Gesamtbetrag 1.112,50 €
"""


def pdf_mit_text(zeilen: list[str]) -> bytes:
    """Minimales, gültiges PDF mit Textzeilen (Helvetica, WinAnsi) – ohne zusätzliche Pakete."""

    def text(z: str) -> str:
        roh = z.encode("cp1252", errors="replace").decode("latin-1")
        return roh.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    inhalt = "BT /F1 10 Tf 40 800 Td 14 TL " + " ".join(f"({text(z)}) Tj T*" for z in zeilen) + " ET"
    objekte = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(inhalt.encode('latin-1'))} >>\nstream\n{inhalt}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    ausgabe = b"%PDF-1.4\n"
    positionen = []
    for nr, obj in enumerate(objekte, start=1):
        positionen.append(len(ausgabe))
        ausgabe += f"{nr} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref = len(ausgabe)
    ausgabe += f"xref\n0 {len(objekte) + 1}\n0000000000 65535 f \n".encode()
    ausgabe += "".join(f"{p:010d} 00000 n \n" for p in positionen).encode()
    ausgabe += f"trailer\n<< /Size {len(objekte) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return ausgabe
