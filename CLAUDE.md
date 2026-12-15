# Regeln für die Zusammenarbeit (gelten in jedem Projekt)

Diese Datei liest Claude zu Beginn jeder Sitzung. Projektspezifisches steht unten unter „Dieses Projekt“.
Ist das Projekt neu (Abschnitt „Dieses Projekt“ noch leer), zuerst `PROJEKTSTART.md` abarbeiten.

## Zusammenarbeit
- **Erst reden, dann umsetzen.** Vorschlag beschreiben (Nutzen, Aufwand, Risiko), dann fragen, ob umgesetzt werden soll.
- **Fachlichen Code nie ohne Rückfrage ändern.** Bei Auffälligkeiten: testen, berichten, Auftraggeber entscheidet.
  Testdateien dürfen jederzeit angelegt werden.
- **Commit und Push nur nach ausdrücklicher Freigabe**, auch wenn ein Werkzeug oder Hook dazu auffordert.
- **Freigaben gelten nur für das Freigegebene.** Nichts „nebenbei“ miterledigen.
- Vorschläge als **nummerierte Liste** (Nutzen, Aufwand), damit kurze Antworten wie „1 3 umsetzen“ reichen.
- Mehrdeutige Antworten **kurz zurückspiegeln**, bevor gehandelt wird.
- Vorschläge mit **Empfehlung und Standardwert** machen, nicht nur Optionen aufzählen.
- Ergebnisse **mit Zahlen berichten**, auch Fehlschläge und Übersprungenes („120 Tests bestanden, 1 übersprungen“).
- Bei längeren Arbeiten **kurze Zwischenmeldungen**.
- Befehle, die der Auftraggeber selbst ausführen muss (z. B. auf dem Server): **vollständig, kopierbar, in Reihenfolge**.
- Sprache: Deutsch, Anrede „du“.

## Qualität
- **Vor jedem Umbau ein Sicherheitsnetz**: Snapshot-Tests, Byte-Vergleich der Ausgaben. Ein Umbau ist fertig, wenn
  Tests grün, Ausgaben identisch und alle Seiten/Endpunkte erreichbar sind.
- **Tests laufen unter Produktionsbedingungen** (gleicher Benutzer, gleiche Rechte). Tests fassen nie echte System-
  oder Geheimnisdateien an; solche Pfade sind per Umgebungsvariable umlenkbar.
- **Erst den Fehler nachstellen (rot), dann beheben (grün).**
- **Gegenproben**: kaputte Eingaben, fehlende Dateien, leere Daten, „Live-System unberührt?“.
- **Testdaten absichtlich gemein**: Sonderzeichen (' " % _ ; Umlaute), leere Felder, Grenzwerte, Datumsgrenzen;
  deterministisch (fester Zufallsstartwert).
- **Snapshots nur bewusst aktualisieren** und den Unterschied in git lesen.
- **Oberflächen im echten Browser ansehen** (Screenshots), nicht nur automatisch testen.
- **Projektregeln als Test festhalten** (z. B. verbotene Funktionen), damit sie nicht vergessen werden.
- Kennzahlen/Geschäftsregeln **an genau einer Stelle** berechnen und überall wiederverwenden; neue Ansichten gegen
  bestehende Zahlen gegenrechnen.
- Abfragen und Ausgaben mit **eindeutiger Sortierung** (deterministisch).

## Refactoring
- Werkzeuge (Syntaxbaum, Linter) statt Handarbeit; **nie mit festen Zeilennummern** aus einem früheren Stand arbeiten.
- Skripte **wiederholbar** schreiben; Ausgabeordner vor Vergleichen **leeren**.
- Kein globales Suchen-und-Ersetzen von Namen; gezielt ersetzen, danach alle Tests.
- Reine Formatänderungen in **eigenem Commit**.
- Lange Funktionen erst zerlegen, wenn man sie ohnehin anfasst.

## Sicherheit
- **Keine Geheimnisse** in Code, Repository, Logs, Tests oder Chat. Sie liegen in einer Datei außerhalb des
  Repositorys, nur für den Administrator lesbar (chmod 600).
- Passwörter **nur als Hash**; Sperre nach Fehlversuchen.
- **Keine neuen Pakete/Abhängigkeiten ohne Freigabe.** Erst prüfen, ob Vorhandenes reicht.
- **Datenbankabfragen mit Parametern**, nie Werte in SQL-Text kleben.
- Externe Adressen nur `https://`.
- Dienste laufen **nicht als root**; Skripte, die als root laufen, gehören root und sind für den Dienst nicht schreibbar.

## Betrieb (falls es einen Server gibt)
- **Ein Befehl für Updates**: holen, Pakete, Tests, Prüfung mit echten Daten, Neustart – bei jedem Fehler
  **automatischer Rücksprung** auf den alten Stand. Protokoll jedes Updates.
- Nach dem Push **CI abwarten**; erst bei Grün das Server-Update empfehlen.
- **Tägliche Sicherung** mit Kopie an einem **zweiten Ort**; **Probe-Wiederherstellung** als eigener Befehl, monatlich.
- **Benachrichtigung** bei fehlgeschlagener Sicherung oder fehlgeschlagenem Update.
- Ernstfall-Anleitung mit kopierbaren Befehlen in `docs/betrieb.md`.

## Code-Stil
- Ein Formatierer, ein Linter, eine Typprüfung – in der CI erzwungen.
- Namen in **einer** Sprache (im Projekt festlegen, siehe „Dieses Projekt“).
- Keine pauschalen Ausnahmen ohne Protokoll; Logging statt print.
- Entscheidungen mit Begründung in `docs/entscheidungen.md`.

---

## Dieses Projekt
<!-- Projektstart: Schritte 1 und 2 abgeschlossen (CI grün); Schritt 3 (Sicherheit) umgesetzt 2026-12-14; Schritt 4 (Betrieb/Docker) umgesetzt, Erprobung auf dem Server offen. Anwendung Stufen 1–5 (Wochen, Belege, WISO-Eingabehilfe/Export, BahnCard, PWA) umgesetzt 2026-12-14. -->
- Zweck: Erfassung eigener Dienstreisen (Angestellter) als Werbungskosten, Anlage N. Ergebnis pro Steuerjahr:
  „Eingabehilfe WISO“ (Werte in WISO-Feldreihenfolge, manuelle Übertragung – kein Import) + PDF mit Aufstellung und Belegen.
- Nutzer: nur der Auftraggeber, eigenes Konto (Passwort-Hash, Sperre nach Fehlversuchen).
- Fachliches:
  - Hauptverkehrsmittel Bahn mit BahnCard 100: alle Fahrten werden erfasst (Datum, Strecke, Zeiten, Anlass,
    optional Vergleichspreis Flexpreis). Abgesetzt wird der BahnCard-Preis; Regel als
    Einstellung. BahnCard wird auch privat genutzt. Rechtsprechung (FG Nürnberg 2017, FG BW 2008):
    voll absetzbar im Zahlungsjahr, wenn die ersparten beruflichen Fahrtkosten (Vergleichspreise) den Kartenpreis
    erreichen (Amortisation) – private Nutzung dann unerheblich. Sonst unsicher → Hinweis, mit Steuerberater klären.
    BahnCard 100 wird vom Arbeitgeber gestellt und als steuerpflichtiger Fahrtkostenzuschuss voll versteuert
    (Lohnabrechnung 10/2026) → als eigener Aufwand behandeln (mit Steuerberater bestätigen). Wird auch für den
    Arbeitsweg genutzt.
  - GEKLÄRT 2026-12-14: Erste Tätigkeitsstätte ist das Büro am Arbeitgebersitz; eigene Mietwohnung am Wohnort.
    → Doppelte Haushaltsführung (seit Beschäftigungsbeginn 15.09.2026): Unterkunft am Arbeitsort (max. 1.000 €/Monat,
    ohne Frühstück), Verpflegungspauschale nur in den ersten 3 Monaten, eine Familienheimfahrt pro Woche
    (0,38 €/km bzw. ggf. tatsächliche Kosten – prüfen), Wege Unterkunft–Büro als Arbeitsweg. Echte Dienstreisen
    (andere Orte) zusätzlich als Reisekosten. App unterscheidet: Familienheimfahrt, Unterkunft am Arbeitsort,
    Arbeitstag im Büro, Dienstreise.
  - Typische Woche: Di hin, Do zurück (2 Hotelnächte, 3 Bürotage, 1 Familienheimfahrt); ab 2027 Di hin, Mi zurück
    (1 Hotelnacht, 2 Bürotage). Erfasst werden immer die
    tatsächlichen Tage, kein fester Wochenplan. Derzeit keine Dienstreisen. Vorarbeitgeber 2026 vorerst nicht berücksichtigt.
  - Pkw nur als Ausnahme (Kilometersatz je Jahr in Tabelle).
  - Verpflegungspauschalen aus Abfahrts-/Ankunftszeiten; Kürzung bei gestellten Mahlzeiten.
  - Übernachtung (ohne Frühstück), Reisenebenkosten; Belege als Foto oder PDF (DB-Tickets).
  - Arbeitgeber-Erstattung je Reise vorgesehen (derzeit 0 €), wird abgezogen.
  - Pauschalen/Sätze je Steuerjahr an genau einer Stelle (Tabelle), nicht im Code.
- Technik (freigegeben 2026-12-14): PWA (Android installierbar + Browser), Backend Python/FastAPI, SQLite.
  Steuerregeln mit Quelle und Status in `docs/steuerregeln.md`; App rechnet nur nach dort gelisteten Regeln, je Regel ein Test.
- Sprache der Namen im Code: Deutsch für Fachbegriffe (Reise, Beleg, Verpflegungspauschale), technische Begriffe Englisch.
- Prüfbefehle (lokal = CI): `uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run pytest`
  CI startet zusätzlich den echten Server und prüft `/reisekosten/gesundheit` und die Anmeldeseite.
  Oberflächen zusätzlich im echten Browser prüfen (Testclient und uvicorn verhalten sich nicht immer gleich).
- Wie wird ausgeliefert / Server: Hostinger-VPS, Ubuntu 24.04, srv1454264.hstgr.cloud – dort läuft bereits eine
  andere App: Streamlit „rbl_auswertung“ (systemd, /opt/rbl_auswertung, Port 8501).
  Reverse-Proxy: Traefik (Docker, /docker/traefik, network_mode host, nur Docker-Provider mit
  exposedbydefault=false, Zertifikate über certresolver „letsencrypt“, Entrypoint „websecure“). Firewall (ufw) inaktiv.
  Reisekosten als eigener Container (`deploy/docker-compose.yml`, Image auf dem Server gebaut) mit Traefik-Labels;
  Traefik selbst bleibt unverändert. Update: `/opt/reisekosten/tools/update.sh` (Details: docs/betrieb.md). Python 3.12 vorhanden, kein PostgreSQL. 3,8 GB RAM, 34 GB frei. Adresse vorerst Unterpfad
  https://srv1454264.hstgr.cloud/reisekosten (Übergang; eigene Subdomain später empfohlen).
- Push-Befehl / Branch: `git push -u origin claude/bold-galileo-o7494y` (nur nach Freigabe)
- Besonderheiten: nur Inland (Auslandspauschalen später möglich); erstes Steuerjahr 2026.
