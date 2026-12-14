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
