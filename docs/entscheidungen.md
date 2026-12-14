# Entscheidungen

Warum etwas so gebaut ist. Neueste oben. Je Eintrag: Datum · Entscheidung · Begründung · verworfene Alternative.

| Datum | Entscheidung | Begründung | Verworfen |
|---|---|---|---|
| 2026-12-14 | Docker-Image wird auf dem Server gebaut (Update-Befehl: holen, bauen, im Container testen, umschalten, bei Fehler zurück) | Einfach, keine Registry und kein Registry-Token nötig; Server braucht nur einen Deploy-Key mit Lesezugriff | Bauen in GitHub + GitHub-Registry |
| 2026-12-14 | App hängt selbst unter `/reisekosten` (Mount), Traefik leitet den vollen Pfad weiter | Der echte Server behandelte den Root-Path anders als der Testclient (404 im Browser, Tests grün). Mit Mount gilt ein Weg für Test, lokal und Betrieb. | uvicorn `--root-path` (Sonderweg), Traefik-StripPrefix |
| 2026-12-14 | Anmeldung: Argon2id-Hash, 5 Fehlversuche → 15 min Sperre, Sitzung 30 Tage (Token nur als SHA-256 in der DB), Cookie HttpOnly/Secure/SameSite=Strict, Origin-Prüfung, Sicherheits-Header (CSP) | Ein Nutzer, vertrauliche Daten im Netz; kein Server-Geheimnis nötig. Konto und Passwort nur per Befehl auf dem Server (Passwort interaktiv, nie in Datei/Umgebung) | Registrierung im Browser; Passwort-Hash in Umgebungsvariable |
| 2026-12-14 | Eine Warnungs-Ausnahme in pytest: Starlette empfiehlt `httpx2` statt `httpx` für den TestClient | Freigegeben ist `httpx`; alle anderen Warnungen bleiben Fehler | Umstieg auf `httpx2` (später, nach Freigabe) |
| 2026-12-14 | Pakete: uv (Lock-Datei), fastapi, uvicorn, jinja2; Entwicklung: ruff, mypy (strict), pytest, httpx | Freigegeben vom Auftraggeber; SQLite ohne ORM (eingebaut, Abfragen mit Parametern) | ORM (SQLAlchemy) – unnötig für eine Person |
| 2026-12-14 | Steuerliche Einordnung: doppelte Haushaltsführung (seit 15.09.2026) statt Dienstreise für die Aufenthalte am Arbeitsort | Erste Tätigkeitsstätte ist das Büro am Arbeitgebersitz, eigene Mietwohnung am Wohnort. App unterscheidet Familienheimfahrt, Unterkunft am Arbeitsort, Bürotag und Dienstreise. | Alles als Dienstreise erfassen (steuerlich falsch) |
| 2026-12-14 | Steuerregeln nur aus `docs/steuerregeln.md`, je Regel Quelle, Status und Test; Sätze je Steuerjahr in einer Tabelle | Nachvollziehbar, jährlich prüfbar, eine Stelle für alle Zahlen | Sätze fest im Code |
| 2026-12-14 | Ausgabe: „Eingabehilfe WISO“ in drei Abschnitten (doppelte Haushaltsführung, Wege zur Arbeit, Reisekosten) + PDF mit Aufstellung und Belegen | WISO bietet keinen Import für diese Angaben; Werte werden übertragen, Belege nur vorgehalten (Belegvorhaltepflicht) | Datei-Import in WISO (nicht möglich) |
| 2026-12-14 | Namen im Code: Deutsch für Fachbegriffe, Englisch für Technik | Gleiche Begriffe wie Steuerformular und WISO | Durchgehend Englisch |
| 2026-12-14 | Anmeldung: ein eigenes Konto, Passwort nur als Hash, Sperre nach Fehlversuchen, Abmelden | Nur ein Nutzer; vertrauliche Steuerdaten im Netz erreichbar | Keine Anmeldung / Basic-Auth im Proxy |
| 2026-12-14 | Hosting: Hostinger-VPS, eigener Docker-Container hinter vorhandenem Traefik, Unterpfad `/reisekosten`, kein eigener offener Port | Traefik liefert HTTPS und leitet nur an Container mit Labels weiter; Traefik und die vorhandene App bleiben unverändert | systemd-Dienst + Änderung der Traefik-Konfiguration (beträfe alle Dienste); eigene Subdomain (später möglich) |
| 2026-12-14 | Datenbank: SQLite (Datei) | Ein Nutzer, kleiner Server; kein zusätzlicher Dienst, Sicherung = Datei + Belegordner | PostgreSQL (erst bei mehreren gleichzeitigen Nutzern nötig) |
| 2026-12-14 | Technik: Web-App als PWA (Android installierbar), Backend Python/FastAPI | Ein Code für Handy und Browser, Kamera/PDF-Upload möglich, kein Play Store nötig | Flutter/native Android-App (doppelter Aufwand, Store-Pflege) |
