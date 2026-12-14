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
<!-- Projektstart Schritt 1 (Klären) läuft – Stand 2026-12-14. -->
- Zweck: Erfassung eigener Dienstreisen (Angestellter) als Werbungskosten, Anlage N. Ergebnis pro Steuerjahr:
  „Eingabehilfe WISO“ (Werte in WISO-Feldreihenfolge, manuelle Übertragung – kein Import) + PDF mit Aufstellung und Belegen.
- Nutzer: nur der Auftraggeber, eigenes Konto (Passwort-Hash, Sperre nach Fehlversuchen).
- Fachliches:
  - Hauptverkehrsmittel Bahn mit BahnCard 100: alle Fahrten werden erfasst (Datum, Strecke, Zeiten, Anlass,
    optional Vergleichspreis Flexpreis). Abgesetzt wird der BahnCard-Preis pro Jahr; Regel (voll/anteilig) als
    Einstellung, Standard anteilig nach Vergleichspreisen – mit Steuerberater/WISO klären.
  - Pkw nur als Ausnahme (Kilometersatz je Jahr in Tabelle).
  - Verpflegungspauschalen aus Abfahrts-/Ankunftszeiten; Kürzung bei gestellten Mahlzeiten.
  - Übernachtung (ohne Frühstück), Reisenebenkosten; Belege als Foto oder PDF (DB-Tickets).
  - Arbeitgeber-Erstattung je Reise vorgesehen (derzeit 0 €), wird abgezogen.
  - Pauschalen/Sätze je Steuerjahr an genau einer Stelle (Tabelle), nicht im Code.
- Technik (Vorschlag, noch nicht freigegeben): PWA (Android installierbar + Browser), Backend Python/FastAPI, PostgreSQL.
- Sprache der Namen im Code: offen (Vorschlag: Deutsch für Fachbegriffe)
- Prüfbefehle (lokal = CI): folgt in Schritt 2
- Wie wird ausgeliefert / Server: Hostinger-VPS, Ubuntu 24.04, srv1454264.hstgr.cloud – dort läuft bereits eine
  andere App (Ports/Reverse-Proxy noch klären). Adresse vorerst Unterpfad
  https://srv1454264.hstgr.cloud/reisekosten (Übergang; eigene Subdomain später empfohlen).
- Push-Befehl / Branch: `git push -u origin claude/bold-galileo-o7494y` (nur nach Freigabe)
- Besonderheiten: offen – Ausland?, Start-Steuerjahr (Vorschlag 2026), private Nutzung der BahnCard 100?
