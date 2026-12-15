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

# Arrangement: Tarif je Abschnitt als Zeitraum mit Preis pro Nacht, Summe vor dem Wort „Summe“
ARRANGEMENT = """Musterhof Hotel
Datum 15.09.2026Rechnung
Übernachtungen
BeschreibungAnzahl Einzelpreis GesamtpreisMwSt. (%)
1 195,75 € 195,75 €7
195,75 €Summe Übernachtungen
Gesamtsumme 195,75 €
7,00 % 182,94 € 12,81 € 195,75 €
Total 182,94 € 12,81 € 195,75 €
Arrangement
14.09.2026 - 15.09.2026 à 60,75 € pro Nacht
15.09.2026 - 17.09.2026 à 67,50 € pro Nacht
Zeitstempel des Belegs 15.09.2026 02:31:12
"""

# Apartmenthotel: Euro-Zeichen vor dem Betrag, Zeitraum nur durch Leerzeichen und ein Pfeilsymbol der
# Schrift (Unicode-Privatbereich) getrennt, „Stay“
APARTMENT = """Besteuerungsdatum 12.11.2026
GESAMTBETRAG €142,56
SALDO €0,00
RECHNUNGSPOSTEN KONSUMIERT MWST BRUTTOANZAHL GESAMTBETRAG
Stay AB123 \ue0814711, Max Muster, 10.11.2026 \ue088 12.11.2026, Smart, 310
Stay Paket 10.11.2026 \ue088 11.11.2026 10.11.2026
11.11.2026
€142,56 1 €142,56
0 % €4,00 €0,00 €4,00
7 % €129,50 €9,06 €138,56
Gesamtbetrag €133,50 €9,06 €142,56
Externe Zahlungen Vertriebspartner 4711 15.10.2026 €142,56
"""

# Hostel: „mit Frühstück“ ohne Wort für Zimmer, Summe als „Saldo Leistungen“
HOSTEL = """Muster Hostel
Datum: 19.11.2026 Zimmer: 406
Rechnungsnummer: 7904 Anreise: 17.11.2026
Reservierungnummer: 5063/1 Abreise: 19.11.2026
Gast: Muster, Max , Zimmer: 406 , vom 17.11.2026 bis 19.11.2026
Bezeichnung Menge Einzelpreis EUR Gesamtpreis EUR
Buchung OTA mit Frühstück 2 116,10 232,20
Saldo Leistungen 232,20
19.11.2026 Booking.com -232,20
Saldo Zahlungen -232,20
In dieser Rechnung sind folgende Mehrwertsteuerbeträge enthalten:
MwSt 7% 213,27 14,93 228,20
Ohne Steuer 4,00 0,00 4,00
"""

# Designhotel mit Preis je Nacht in mehreren Zwischenzeilen
DESIGN_ZWEI_PREISE = """Bliss Design Hotel
Übernachtungen
Anzahl Beschreibung MwSt % Total
2 Nächte Einzelzimmer 01.12. - 03.12.2026
Personen: 1 - Gäste: Max Muster
01.12. - 02.12.2026 41,00 € / Nacht
02.12. - 03.12.2026 42,62 € / Nacht
7 83,62 €
Summe Übernachtungen: 83,62 €
Gesamt: 83,62 €
"""

# Stadthotel: „ohne Frühstück“, Übernachtungsgebühr der Stadt, Hotel als einzelnes Wort
OHNE_FRUEHSTUECK = """Hotel
The Muster Hotel Frankfurt
Buchungszeitraum: 27.10.2026 - 28.10.2026
Übernachtung ohne Frühstück 89,00 €
Übernachtungsgebühr 2,00 €
Gesamtsumme 91,00 €
"""

# Nur ein Gesamtbetrag, keine erkennbare Position
NUR_GESAMT = """Muster Hotel
Leistungszeitraum 05.10.2026 - 07.10.2026
Gesamtbetrag 150,00 €
"""

# Paketpreis mit Aufschlüsselung (zählt nicht doppelt), Tourismusbeitrag, Texterkennungs-Rauschen
PAKET = """Grand Hotel Muster + Musterstr, 48-50
Rechnung Datum 13.10.2026
Übernachtungen
Anzahl Beschreibung Einzelpreis MwSt. (%) Gesamtpreis
1 Einzelzimmer 110,70€ 7/19 110,70 €
Zimmernummer: 114
Datum: 13.10.2026 - 15.10.2026
Personenanzahl: 1
Im Paketpreis enthaltene Logis (7,0%) : 85,70 €
Sonstige Leistungen (19,0%) : 25,00€
Summe Übernachtungen 110,70 €
nn ne nn en
1 Tourismusbeitrag 4,00 € 0 4,00 €
1 Tourismusabgabe / Tourism Fee — | 2,00€ 2 7 we oe
nenne men Bene Gesamtsumme 116,70 €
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


def _seitenbild(zeilen: list[str], format_: str, dpi: int) -> bytes:
    """Rendert das Text-PDF mit pdftoppm zu einem Bild – Testvorlage für Fotos und Scans."""
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        ordner = Path(tmp)
        (ordner / "r.pdf").write_bytes(pdf_mit_text(zeilen))
        schalter = ["-png"] if format_ == "png" else []
        subprocess.run(  # noqa: S603
            ["pdftoppm", "-r", str(dpi), "-gray", *schalter, "-singlefile", "r.pdf", "bild"],  # noqa: S607
            cwd=ordner,
            check=True,
            capture_output=True,
        )
        return next(ordner.glob("bild.*")).read_bytes()


def foto_png(zeilen: list[str]) -> bytes:
    return _seitenbild(zeilen, "png", 300)


def scan_pdf(zeilen: list[str]) -> bytes:
    """PDF, das nur ein Bild der Seite enthält (wie ein Scanner) – kein Text für pypdf."""
    import zlib

    pgm = _seitenbild(zeilen, "pgm", 200)
    teile = pgm.split(b"\n", 3)  # P5, Breite Höhe, 255, Pixel
    breite, hoehe = (int(x) for x in teile[1].split())
    pixel = zlib.compress(teile[3])
    inhalt = "q 595 0 0 842 0 0 cm /Im1 Do Q"
    objekte: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /XObject << /Im1 5 0 R >> >> >>",
        f"<< /Length {len(inhalt)} >>\nstream\n{inhalt}\nendstream".encode(),
        f"<< /Type /XObject /Subtype /Image /Width {breite} /Height {hoehe} /ColorSpace /DeviceGray "
        f"/BitsPerComponent 8 /Filter /FlateDecode /Length {len(pixel)} >>\nstream\n".encode()
        + pixel
        + b"\nendstream",
    ]
    ausgabe = b"%PDF-1.4\n"
    positionen = []
    for nr, obj in enumerate(objekte, start=1):
        positionen.append(len(ausgabe))
        ausgabe += f"{nr} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(ausgabe)
    ausgabe += f"xref\n0 {len(objekte) + 1}\n0000000000 65535 f \n".encode()
    ausgabe += "".join(f"{p:010d} 00000 n \n" for p in positionen).encode()
    ausgabe += f"trailer\n<< /Size {len(objekte) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return ausgabe


# Buchungsbestätigung von Booking.com (Mailtext, Aufbau wie das Original; alle Werte erfunden, BL-02)
BOOKING = """   Booking.com
   Bestätigungsnummer: 1234567890
   PIN: 4711 (Vertraulich)

Vielen Dank, Erika! Ihre Buchung in Musterstadt ist bestätigt.

   [checkmark.png] Die Unterkunft Hotel Beispielhof "Am Fluss" & Söhne by XY
   erwartet Sie am Di., 9. März
   [lock_closed.png] Bitte halten Sie Ihre Buchungs-PIN geheim, denn diese
   Nummer kann zur Änderung oder Stornierung Ihrer Buchung verwendet
   werden.
   Sie können bis um 23:59 Uhr am 7. März 2027 [CET)] KOSTENFREI
   stornieren.

Hotel Beispielhof "Am Fluss" & Söhne by XY

Buchungsinformationen

   Anreise Dienstag, 9. März 2027 (ab 15:00)
   Abreise Donnerstag, 11. März 2027 (bis 11:00)
   Ihre Buchung 2 Nächte, Einzelzimmer
   Sie haben gebucht für 1 Erwachsener
   Lage
    Musterweg 1, 12345 Musterstadt, Deutschland

   Stornierungsgebühren
     * bis 7. März 2027 23:59: € 0
     * ab 8. März 2027 00:00: € 126,26

                                Preisangaben

   1 Einzelzimmer
   € 118,00
   Mehrwertsteuer
   € 8,26
   Übernachtungssteuer
   € 4
     __________________________________________________________________

   Gesamtpreis
   € 130,26

Zahlungsinformationen
     __________________________________________________________________

   Gesamtkosten
   € 126,26
   Insgesamt bezahlt
   € 0

   Einige Gebühren müssen an die Unterkunft direkt bezahlt werden:
   Übernachtungssteuer € 4
   € 2 pro Person pro Nacht

Einzelzimmer

   Name des Gastes
   Erika Mustermann
   Mahlzeiten
   Frühstück kostet € 15,00 pro Person pro Nacht

   Urheberrecht © 1996–2026 Booking.com. Alle Rechte vorbehalten.
"""

# Variante: Frühstück im Preis, Mehrwertsteuer schon im Zimmerpreis enthalten, Tausenderpunkt
BOOKING_INKL = (
    BOOKING.replace("€ 118,00", "€ 1.118,00")
    .replace("Mehrwertsteuer\n   € 8,26", "Mehrwertsteuer (inbegriffen)\n   € 73,14")
    .replace("€ 130,26", "€ 1.122,00")
    .replace("Frühstück kostet € 15,00 pro Person pro Nacht", "Frühstück inbegriffen")
)


def mehrseitig(seiten: list[bytes]) -> bytes:
    """Fügt einseitige Test-PDFs zu einem PDF zusammen (pypdf ist ohnehin Abhängigkeit)."""
    import io

    from pypdf import PdfReader, PdfWriter

    schreiber = PdfWriter()
    for seite in seiten:
        schreiber.add_page(PdfReader(io.BytesIO(seite)).pages[0])
    puffer = io.BytesIO()
    schreiber.write(puffer)
    return puffer.getvalue()
