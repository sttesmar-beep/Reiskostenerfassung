# Betrieb

<!-- Beim Projektstart (Schritt 4) ausfüllen. Alle Befehle kopierbar, in Reihenfolge, als root bzw. mit Angabe des Benutzers. -->

## Übersicht
| Was | Wo |
|---|---|
| Programmordner | … |
| Dienst / Benutzer | … |
| Geheimnisse | `/etc/<projekt>.env` (chmod 600) |
| Sicherungen | lokal: … · zweiter Ort: … |
| Protokolle | Update: … · Sicherung: … |

## Zustand prüfen
```bash
# …
```

## Update
```bash
# Ein Befehl: holen, Pakete, Tests, Prüfung, Neustart – bei Fehlern automatisch zurück.
```

## Sicherung
```bash
# sofort sichern:
# Zeitplan einrichten (täglich, zweiter Ort):
```

## Sicherung prüfen (monatlich)
```bash
# Probe-Wiederherstellung in Testordner, ohne den Betrieb anzufassen:
```

## Ernstfall: Wiederherstellen
1. Sicherung zuerst prüfen: `…`
2. Heutigen Stand trotzdem sichern: `…`
3. Dienst anhalten: `…`
4. Daten zurückspielen: `…`
5. Rechte setzen, prüfen, starten: `…`

Neuer Server: zusätzlich Geheimnis-Datei zurückholen (chmod 600) und Einrichtung wiederholen.

## Jährlich: Steuersätze prüfen
Sobald das BMF-Schreiben zu den Reisekosten für das neue Jahr erscheint (meist Ende des Vorjahres):
1. Jede Regel in `docs/steuerregeln.md` gegen die aktuelle Quelle prüfen, Datum und Status aktualisieren.
2. Neue Sätze als neues Steuerjahr in die Tabelle der App eintragen (alte Jahre bleiben unverändert).
3. Tests laufen lassen; Abweichungen bewusst prüfen.
