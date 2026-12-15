# Betrieb

Alle Befehle als **root** auf dem Server (`ssh root@srv1454264.hstgr.cloud`), in der angegebenen Reihenfolge.

## Übersicht
| Was | Wo |
|---|---|
| Adresse | https://srv1454264.hstgr.cloud/reisekosten/ |
| Programmordner (gehört root) | `/opt/reisekosten` (git-Checkout) |
| Container / Benutzer | `reisekosten`, läuft als UID 10001, schreibgeschützt, ohne offenen Port, hinter Traefik |
| Daten (Datenbank, Belege) | `/srv/reisekosten/daten` (UID 10001, chmod 700) |
| Einstellungen | `/etc/reisekosten.env` (chmod 600, Vorlage: `.env.beispiel`) – enthält keine Passwörter |
| Schlüssel/Tokens für Google | `/srv/reisekosten/geheim/` (UID 10001, chmod 700, Dateien 600; nicht in der Sicherung): `drive.json`, `gmail-client.json`, `gmail-token.json` – werden in der App unter „System“ hochgeladen bzw. beim Verbinden angelegt |
| Sicherungen | lokal: `/srv/reisekosten/sicherungen` · zweiter Ort: **noch offen** |
| Protokolle | `/var/log/reisekosten/update.log`, `sicherung.log`, `probe.log` |
| Zeitplan | `/etc/cron.d/reisekosten` (Sicherung täglich 03:17, Probe am 1. des Monats 04:47) |
| Benachrichtigung | Systemprotokoll (`journalctl -t reisekosten`); E-Mail **noch offen** |

Die andere App (RBL) und Traefik werden von keinem dieser Befehle angefasst.

## Ersteinrichtung (einmalig)
1. Repository holen (öffentliches Repository; bei privatem Repository vorher Deploy-Key einrichten, siehe unten):
   ```bash
   git clone --branch claude/bold-galileo-o7494y https://github.com/sttesmar-beep/Reiskostenerfassung.git /opt/reisekosten
   ```
2. Ordner, Rechte, Einstellungen und Zeitplan einrichten:
   ```bash
   /opt/reisekosten/tools/einrichten.sh
   ```
3. Erstes Update (baut das Image, testet, startet):
   ```bash
   /opt/reisekosten/tools/update.sh --erzwingen
   ```
4. Konto anlegen (fragt das Passwort zweimal ab, mindestens 12 Zeichen):
   ```bash
   docker exec -it reisekosten python -m reisekosten konto-anlegen stefan
   ```
5. Im Browser prüfen: https://srv1454264.hstgr.cloud/reisekosten/

### Deploy-Key (nur bei privatem Repository)
```bash
ssh-keygen -t ed25519 -N "" -C "reisekosten-server" -f /root/.ssh/reisekosten_deploy
```
```bash
cat /root/.ssh/reisekosten_deploy.pub
```
Den ausgegebenen Schlüssel in GitHub eintragen: Repository › Settings › Deploy keys › Add deploy key
(nur Lesezugriff, „Allow write access“ **nicht** ankreuzen). Dann:
```bash
git -C /opt/reisekosten remote set-url origin git@github.com:sttesmar-beep/Reiskostenerfassung.git
```
```bash
git -C /opt/reisekosten config core.sshCommand "ssh -i /root/.ssh/reisekosten_deploy -o IdentitiesOnly=yes"
```

## Google Drive einrichten (Rechnungen aus dem Ordner „Berufliche Kosten“)
Voraussetzung: Dienstkonto in der Google Cloud Console mit aktivierter „Google Drive API“; der Ordner ist in Drive
mit der Adresse des Dienstkontos als **Betrachter** geteilt. Die App liest nur diesen Ordner und ändert nichts.

Einmalig auf dem Server (macht die Ablage für die App beschreibbar; wiederholbar):
```bash
/opt/reisekosten/tools/einrichten.sh
```
Danach alles in der App unter **System → Google Drive**:
1. „Schlüssel hochladen“: JSON-Schlüssel des Dienstkontos auswählen, Passwort eingeben. Die App meldet sich damit
   zur Probe bei Google an und speichert erst dann (Datei `drive.json`, Rechte 600). Der Inhalt wird nie angezeigt.
2. „Ordner“: Link aus der Adresszeile von Drive einfügen (`https://drive.google.com/drive/folders/…`) → speichern.
   Die Einstellung in der App geht vor `REISEKOSTEN_DRIVE_ORDNER` aus `/etc/reisekosten.env`.
3. „Verbindung testen“ zeigt Ordnername und Anzahl der Rechnungsdateien.

**Schlüssel tauschen** (z. B. wenn er in falsche Hände geraten sein könnte): in der Cloud Console beim Dienstkonto
unter „Schlüssel“ einen neuen JSON-Schlüssel erstellen, in der App hochladen (ersetzt den alten), dann den alten
Schlüssel in der Console löschen. Die heruntergeladene Datei auf dem PC danach löschen.
Fehlermeldung „Anmeldung bei Google abgelehnt“ = Schlüssel gelöscht/gesperrt; „nicht gefunden … geteilt?“ =
Ordnerfreigabe fehlt.

## Gmail einrichten (Buchungsbestätigungen und Rechnungen aus dem Postfach)
Die App liest mit Erlaubnis des Kontoinhabers (OAuth, Bereich `gmail.readonly` = nur lesen, das ganze Postfach) und
zeigt unter „Gmail“ die neuesten 25 Nachrichten zur eingestellten Suche. Je Nachricht „Als Buchung übernehmen“
(Mailtext als PDF, ohne Links und Buchungs-PIN) oder je Anhang „Als Rechnung übernehmen“; beides öffnet das
vorausgefüllte Wochenformular. In Gmail wird nichts verändert.

Einmalig in der Google Cloud Console (dasselbe Projekt wie für Drive ist möglich):
1. „APIs & Dienste“ → „Bibliothek“ → **Gmail API** aktivieren.
2. „OAuth-Zustimmungsbildschirm“ (bzw. „Google Auth Platform“): Nutzertyp **Extern**, App-Name z. B. „Reisekosten“,
   eigene E-Mail-Adresse; Bereich `https://www.googleapis.com/auth/gmail.readonly` hinzufügen; unter „Testnutzer“
   die eigene Gmail-Adresse eintragen.
3. Veröffentlichungsstatus: Im Status **„Testen“ läuft die Verbindung nach 7 Tagen ab** (dann in der App „Neu
   verbinden“). Mit **„In Produktion“** bleibt sie bestehen; ohne Prüfung durch Google erscheint beim Verbinden
   der Hinweis „Google hat diese App nicht überprüft“ → „Erweitert“ → „Weiter zu Reisekosten (unsicher)“. Für
   eine App, die nur man selbst nutzt, ist das üblich. (Noch nicht mit dem echten Konto erprobt.)
4. „Anmeldedaten“ → „Anmeldedaten erstellen“ → **OAuth-Client-ID**, Typ **Webanwendung**, autorisierte
   Weiterleitungs-URI genau so, wie sie in der App unter System → Gmail steht:
   `https://srv1454264.hstgr.cloud/reisekosten/gmail/rueckruf` → erstellen → **JSON herunterladen**.

Dann in der App unter **System → Gmail**:
1. „OAuth-Client hochladen“: die JSON-Datei, Passwort → „Prüfen und speichern“ (Datei `gmail-client.json`).
2. „Mit Gmail verbinden“ (Passwort) → „Weiter zu Google“ → Konto wählen, Lesezugriff erlauben → zurück zur App.
   Das Dauer-Token liegt danach in `gmail-token.json` (Rechte 600) und wird nie angezeigt.
3. Optional die Suche anpassen (Schreibweise wie im Gmail-Suchfeld).

**Trennen** (System → Gmail → „Trennen“) zieht die Erlaubnis auch bei Google zurück und löscht das Token. Zusätzlich
jederzeit möglich: myaccount.google.com → Sicherheit → „Drittanbieter-Apps mit Kontozugriff“.
Meldung „Google akzeptiert die Gmail-Verbindung nicht mehr“ = Token abgelaufen (Status „Testen“) oder widerrufen →
„Neu verbinden“. „Zugriff verweigert – Gmail API aktiviert?“ = Schritt 1 fehlt.

## Zustand prüfen
```bash
docker ps --filter name=reisekosten --format '{{.Image}} {{.Status}}'
```
```bash
curl -fsS https://srv1454264.hstgr.cloud/reisekosten/gesundheit
```
```bash
cat /srv/reisekosten/sicherungen/STATUS
```
```bash
tail -n 30 /var/log/reisekosten/update.log
```

## Update
Erst wenn die CI für den Stand grün ist:
```bash
/opt/reisekosten/tools/update.sh
```
Ablauf: holen → Image mit Tests bauen → Tests im Container als Dienst-Benutzer (ohne Netz) → neue Version liest
eine **Kopie** der echten Daten (inkl. Migration) → Sicherung `vor-update_*` → Umschalten → Prüfung des
Containers und über HTTPS. Bei jedem Fehler automatischer Rücksprung (Code, Container und – falls die Datenbank
schon migriert war – Daten). Sperre gegen Doppelstart, Protokoll in `update.log`.
Dauer: 1–3 Minuten; die HTTPS-Prüfung wartet bis zu 30 Sekunden. Strg+C löst ebenfalls einen Rücksprung aus.
Das Skript arbeitet mit einer Kopie von sich selbst, damit ein Update von `update.sh` den Lauf nicht stört.

Probe für die Abnahme (absichtlich fehlschlagend, erwartet: „Rücksprung abgeschlossen“):
```bash
REISEKOSTEN_URL=https://srv1454264.hstgr.cloud/gibt-es-nicht /opt/reisekosten/tools/update.sh --erzwingen
```

## Update aus der App (Seite „System“)
Die App startet nichts selbst: Sie legt nach erneuter Passworteingabe nur die leere Datei
`/srv/reisekosten/steuerung/anfrage/update` ab. systemd (`reisekosten-update.path`) startet daraufhin als root
`tools/anfrage.sh update`, das die Datei löscht und **dasselbe** `update.sh` wie oben ausführt (Tests, Prüfung,
Sicherung, Rücksprung). Fortschritt und Protokoll des Laufs schreibt `update.sh` nach
`/srv/reisekosten/steuerung/status/` (gehört root; im Container nur lesbar). „Update verfügbar“ ermittelt
`tools/pruefe-update.sh` (nur `git fetch`, kein Checkout) alle 6 Stunden (`reisekosten-pruefen.timer`) und auf
Knopfdruck („Jetzt nach Updates suchen“).

Einmalige Einrichtung, **in dieser Reihenfolge** (als root):
1. Neuen Stand wie bisher einspielen (bringt Skripte, systemd-Dateien und die neuen Mounts mit):
```bash
/opt/reisekosten/tools/update.sh
```
2. Ordner mit den richtigen Besitzern anlegen und systemd einrichten (wiederholbar, überschreibt keine Daten):
```bash
/opt/reisekosten/tools/einrichten.sh
```
3. Prüfen:
```bash
systemctl list-timers reisekosten-pruefen.timer --no-pager
```
```bash
systemctl status reisekosten-update.path reisekosten-pruefen.path --no-pager
```
```bash
ls -ld /srv/reisekosten/steuerung/anfrage /srv/reisekosten/steuerung/status
```
Erwartet: beide `.path` „active (waiting)“, Timer mit nächstem Termin, `anfrage` gehört 10001 (drwx------),
`status` gehört root (drwxr-xr-x). Danach in der App „System → Jetzt nach Updates suchen“; nach einigen Sekunden
neu laden – „zuletzt geprüft“ erscheint.

Wenn etwas hängt:
```bash
journalctl -u reisekosten-update.service -n 50 --no-pager
```
```bash
tail -n 30 /var/log/reisekosten/update.log
```
Abschalten (Update dann nur noch per Befehl):
```bash
systemctl disable --now reisekosten-update.path reisekosten-pruefen.path reisekosten-pruefen.timer
```

## Sicherung
Sofort sichern:
```bash
/opt/reisekosten/tools/sicherung.sh manuell
```
Täglich automatisch (03:17), 30 tägliche Stände werden behalten, Sicherungen vor Updates 90 Tage.
Zweiter Ort: ausführbares Skript `/etc/reisekosten-zweiter-ort.sh` bekommt den Pfad jeder neuen Sicherung
(wird eingerichtet, sobald der Ort feststeht).

## Sicherung prüfen (monatlich, automatisch am 1.)
Probe-Wiederherstellung in Testordner, ohne den Betrieb anzufassen:
```bash
/opt/reisekosten/tools/probe-wiederherstellung.sh
```

## Ernstfall: Wiederherstellen
1. Sicherung zuerst prüfen (Probe mit genau dieser Datei):
   ```bash
   ls -1t /srv/reisekosten/sicherungen/
   ```
   ```bash
   /opt/reisekosten/tools/probe-wiederherstellung.sh /srv/reisekosten/sicherungen/<DATEI>.tar.gz
   ```
2. Heutigen Stand trotzdem sichern:
   ```bash
   /opt/reisekosten/tools/sicherung.sh vor-ernstfall
   ```
3. bis 5. Dienst anhalten, Daten zurückspielen, Rechte setzen, prüfen und starten – ein Befehl
   (der bisherige Datenordner wird beiseitegelegt, nicht gelöscht):
   ```bash
   /opt/reisekosten/tools/wiederherstellen.sh /srv/reisekosten/sicherungen/<DATEI>.tar.gz
   ```
   ```bash
   curl -fsS https://srv1454264.hstgr.cloud/reisekosten/gesundheit
   ```

Neuer Server: Ersteinrichtung wiederholen, Sicherung vom zweiten Ort nach `/srv/reisekosten/sicherungen/`
kopieren, dann Schritt 3 oben. `/etc/reisekosten.env` aus `.env.beispiel` neu anlegen (enthält keine Geheimnisse).

## Jährlich: Steuersätze prüfen
Sobald das BMF-Schreiben zu den Reisekosten für das neue Jahr erscheint (meist Ende des Vorjahres):
1. Jede Regel in `docs/steuerregeln.md` gegen die aktuelle Quelle prüfen, Datum und Status aktualisieren.
2. Neue Sätze als neues Steuerjahr in die Tabelle der App eintragen (alte Jahre bleiben unverändert).
3. Tests laufen lassen; Abweichungen bewusst prüfen.
