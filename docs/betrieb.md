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
| Google-Drive-Schlüssel | `/srv/reisekosten/geheim/drive.json` (UID 10001, chmod 400; nicht in der Sicherung) |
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

1. Schlüsseldatei (JSON) **vom eigenen PC** auf den Server kopieren – nie per Chat oder E-Mail:
   ```bash
   scp ~/Downloads/<schluessel>.json root@srv1454264.hstgr.cloud:/root/drive.json
   ```
2. Auf dem Server ablegen (nur der Dienst darf lesen) und Kopie löschen:
   ```bash
   install -d -o 10001 -g 10001 -m 500 /srv/reisekosten/geheim && install -o 10001 -g 10001 -m 400 /root/drive.json /srv/reisekosten/geheim/drive.json && shred -u /root/drive.json
   ```
3. Einstellungen ergänzen (Ordner-ID aus der Drive-Adresse `…/folders/<ID>`):
   ```bash
   printf '%s\n' 'REISEKOSTEN_DRIVE_SCHLUESSEL=/geheim/drive.json' 'REISEKOSTEN_DRIVE_ORDNER=<ID>' >> /etc/reisekosten.env
   ```
4. Update ausführen (`/opt/reisekosten/tools/update.sh --erzwingen`), dann im Browser „Drive“ öffnen.

**Schlüssel tauschen** (z. B. wenn er in falsche Hände geraten sein könnte): in der Cloud Console beim Dienstkonto
unter „Schlüssel“ einen neuen JSON-Schlüssel erstellen, Schritte 1–2 wiederholen (`install` überschreibt), dann
`docker restart reisekosten` und den alten Schlüssel in der Console löschen.
Fehlermeldung „Anmeldung bei Google abgelehnt“ = Schlüssel gelöscht/gesperrt; „nicht gefunden … geteilt?“ =
Ordnerfreigabe fehlt.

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
