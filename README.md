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
| `REISEKOSTEN_HOST` / `REISEKOSTEN_PORT` | `127.0.0.1` / `8000` | Adresse des Servers (im Container `0.0.0.0`) |

## Aufbau
| Bereich | Ordner/Dateien |
|---|---|
| Code | `src/reisekosten/` |
| Tests, Testdaten-Generator, Snapshot-Helfer | `tests/` |
| Werkzeuge/Betrieb | `tools/` (Update, Sicherung, Probe, Wiederherstellung), `deploy/`, `Dockerfile` |
| Doku | `docs/` |

## Betrieb
Update, Sicherung und Ernstfall: siehe [`docs/betrieb.md`](docs/betrieb.md).

## Code-Stil
ruff (Format und Linter) und mypy (strenge Typprüfung), Konfiguration in `pyproject.toml`. Fachbegriffe deutsch, Technik englisch.

## Entscheidungen
Siehe [`docs/entscheidungen.md`](docs/entscheidungen.md).
