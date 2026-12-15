# Reisekosten

**Zweck:** Erfassung der eigenen Werbungskosten als Arbeitnehmer – doppelte Haushaltsführung (Unterkunft am
Arbeitsort, Familienheimfahrten, Verpflegung), Wege zur Arbeit und Dienstreisen – mit Belegen. Ergebnis je
Steuerjahr: eine „Eingabehilfe WISO“ und ein PDF mit Aufstellung und allen Belegen.
Web-App (PWA, auf Android installierbar), läuft unter `https://srv1454264.hstgr.cloud/reisekosten`.

Steuerliche Regeln mit Quellen: [`docs/steuerregeln.md`](docs/steuerregeln.md).

## Lokal einrichten
Voraussetzung: [uv](https://docs.astral.sh/uv/).
```bash
uv sync
```

## Lokal starten
```bash
uv run python -m reisekosten konto-anlegen NAME     # einmalig, fragt das Passwort ab
REISEKOSTEN_COOKIE_SECURE=0 uv run python -m reisekosten
```
Danach im Browser: http://127.0.0.1:8000/reisekosten/ (`REISEKOSTEN_COOKIE_SECURE=0` nur lokal ohne HTTPS)

## Prüfen (wie in der CI)
```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest
```

Snapshots bewusst aktualisieren (danach Unterschied in git lesen):
```bash
SNAPSHOTS_AKTUALISIEREN=1 uv run pytest
```

## Einstellungen (Umgebungsvariablen)
| Variable | Standard | Bedeutung |
|---|---|---|
| `REISEKOSTEN_DATENVERZEICHNIS` | `daten` | Datenbank und Belege (nie im Repository) |
| `REISEKOSTEN_PFAD_PRAEFIX` | `/reisekosten` | Unterpfad hinter Traefik |
| `REISEKOSTEN_LOGLEVEL` | `INFO` | DEBUG, INFO, WARNING, ERROR |
| `REISEKOSTEN_COOKIE_SECURE` | `1` | `0` nur lokal ohne HTTPS |
| `REISEKOSTEN_STEUERUNG` | – | Ordner für Update-Anfrage und -Status (im Container `/steuerung`); leer = aus |
| `REISEKOSTEN_VERSION` | – | laufender Stand (setzt der Update-Befehl) |
| `REISEKOSTEN_HOST` / `REISEKOSTEN_PORT` | `127.0.0.1` / `8000` | Adresse des Servers (im Container `0.0.0.0`) |

## Bedienung
1. **Grunddaten**: Beginn der doppelten Haushaltsführung, Wohn-/Arbeitsort, Entfernungen.
2. **Neue Woche** je Aufenthalt am Arbeitsort (Abfahrt und Ankunft zu Hause); Vorschlag = letzte Woche + 7 Tage.
   Hotelkosten laut Rechnung als Positionen (Frühstück getrennt), Belege als Foto oder PDF hochladen.
   Schneller: unter „Neue Woche“ die Hotelrechnung (PDF oder Foto) hochladen – Daten, Hotel und Kosten werden
   vorgeschlagen, du prüfst und legst an. Bei vorhandenen Belegen: „Kosten auslesen“. Fotos und Scans liest die
   Texterkennung (tesseract); lokal dafür `sudo apt-get install tesseract-ocr tesseract-ocr-deu poppler-utils`.
   **Drive**: Rechnungen aus dem freigegebenen Google-Drive-Ordner auswählen und übernehmen; sie erscheinen in
   der Übersicht als Entwurf. **Gmail**: je Mail „Als Buchung übernehmen“ (Buchungsbestätigung, auch ohne
   Anhang; Woche wird vorausgefüllt und steht danach in der Planung) oder „Als Rechnung übernehmen“ (Anhang).
   Einrichtung in der App unter „System“ (Schlüssel/Client hochladen, Ordner, Verbinden), Schritte bei Google:
   `docs/betrieb.md`.
   Extra-Rechnung (z. B. City Tax): hochladen und „zu dieser Woche hinzufügen“ wählen. Doppelt hochgeladene
   Rechnungen werden gemeldet.
   **Prüfung** in der Übersicht: sich überschneidende Wochen werden abgelehnt bzw. gemeldet; Kalenderwochen ohne
   Aufenthalt (z. B. Urlaub) mit Grund per „Stimmt so“ bestätigen.
3. **Kosten**: was du tatsächlich bezahlt hast (ohne Steuerwerte), nach Monaten und Wochen, mit Durchschnitt je Nacht.
   Schon gebuchte Wochen einfach mit Anreise in der Zukunft und gebuchtem Preis anlegen – sie erscheinen als „geplant“.
4. **Planung**: die nächsten 3/6/12 Monate als Kalender oder Liste – je Woche gebucht, ohne Preis, frei (Urlaub)
   oder fehlt.
   Fehlende Woche direkt anlegen (Tage und Zeiten wie zuletzt) oder als „Frei“ mit Grund markieren, auch im Voraus.
   Blättern mit „‹ früher“ / „später ›“ (um den gewählten Zeitraum) oder auf dem Handy durch Wischen.
5. **BahnCard**: Karte mit Zahlungsdatum und Preis; Vergleich mit Pauschalen und Amortisation.
6. **Übersicht → WISO-Eingabehilfe**: Werte für WISO, Aufstellung zum Drucken („Als PDF speichern“), ZIP mit allen Belegen.
7. **System**: laufende Version, „Update verfügbar“ mit Änderungen, Update starten (Passwort) mit Fortschritt
   (Einrichtung: `docs/betrieb.md`, „Update aus der App“).
8. Auf dem Handy in Chrome: Menü → „App installieren“ / „Zum Startbildschirm hinzufügen“.

## Aufbau
| Bereich | Ordner/Dateien |
|---|---|
| Code | `src/reisekosten/` – `berechnung.py` (alle Beträge), `steuersaetze.py` (Sätze je Jahr), `speicher.py` (Datenbank), `routen.py` (Seiten), `export.py` (WISO, CSV, ZIP), `belege.py`, `pruefungen.py` (Wochen-Prüfungen), `rechnung.py` (Rechnung auslesen), `texterkennung.py` (OCR), `drive.py` + `drive_routen.py` (Google Drive), `gmail.py` + `gmail_routen.py` (Gmail), `textpdf.py` (Mailtext als PDF), `google_zugang.py` + `geheimnisse.py` (Schlüssel/Tokens), `system_routen.py` (System: Update, Google), `pwa.py`, `vorlagen/`, `statisch/` |
| Tests, Testdaten-Generator, Snapshot-Helfer | `tests/` |
| Werkzeuge/Betrieb | `tools/` (Update, Sicherung, Probe, Wiederherstellung), `deploy/`, `Dockerfile` |
| Doku | `docs/` |

## Betrieb
Update, Sicherung und Ernstfall: siehe [`docs/betrieb.md`](docs/betrieb.md).

## Code-Stil
ruff (Format und Linter) und mypy (strenge Typprüfung), Konfiguration in `pyproject.toml`. Fachbegriffe deutsch, Technik englisch.

## Entscheidungen
Siehe [`docs/entscheidungen.md`](docs/entscheidungen.md).
