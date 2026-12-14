#!/usr/bin/env bash
# Einmalige Einrichtung auf dem Server (root). Wiederholbar: vorhandene Dateien werden nicht überschrieben.
# Voraussetzung: Repository liegt in /opt/reisekosten (siehe docs/betrieb.md), Docker und Traefik laufen.
source "$(dirname "$(readlink -f "$0")")/gemeinsam.sh"

[[ "$(id -u)" == 0 ]] || { echo "Bitte als root ausführen." >&2; exit 1; }
docker compose version >/dev/null

# Programmordner gehört root und ist für den Dienst nicht schreibbar.
chown -R root:root "$PROGRAMM"
chmod -R go-w "$PROGRAMM"

install -d -m 700 -o "$APP_UID" -g "$APP_UID" "$DATEN"
install -d -m 700 -o root -g root "$SICHERUNGEN" "$PROTOKOLLE"

# Schlüssel/Tokens aus der App (Drive-Schlüssel, Gmail): Ordner und Dateien gehören der App, nur für sie lesbar
install -d -m 700 -o "$APP_UID" -g "$APP_UID" "$GEHEIM"
chown -h "$APP_UID:$APP_UID" "$GEHEIM"/* 2>/dev/null || true
find "$GEHEIM" -mindepth 1 -maxdepth 1 -type f -exec chmod 600 {} +

# Update aus der App: anfrage/ schreibt nur die App (root löscht dort nur), status/ schreibt nur root
install -d -m 755 -o root -g root "$STEUERUNG" "$STATUS"
install -d -m 700 -o "$APP_UID" -g "$APP_UID" "$ANFRAGE"
for einheit in "$PROGRAMM"/deploy/systemd/reisekosten-*; do
    install -m 644 -o root -g root "$einheit" /etc/systemd/system/
done
systemctl daemon-reload
systemctl enable --now reisekosten-update.path reisekosten-pruefen.path reisekosten-pruefen.timer
meldung "Update aus der App eingerichtet (systemd: reisekosten-update.path, reisekosten-pruefen.path/.timer)"

if [[ ! -f /etc/reisekosten.env ]]; then
    install -m 600 -o root -g root "$PROGRAMM/.env.beispiel" /etc/reisekosten.env
    meldung "/etc/reisekosten.env angelegt (aus .env.beispiel)"
fi
chmod 600 /etc/reisekosten.env

cat >/etc/cron.d/reisekosten <<CRON
# Reisekosten: tägliche Sicherung 03:17, monatliche Probe-Wiederherstellung am 1. um 04:47
17 3 * * * root $PROGRAMM/tools/sicherung.sh taeglich >/dev/null
47 4 1 * * root $PROGRAMM/tools/probe-wiederherstellung.sh >/dev/null
CRON
chmod 644 /etc/cron.d/reisekosten
meldung "Zeitplan eingerichtet: /etc/cron.d/reisekosten"
meldung "Einrichtung fertig. Bei der Ersteinrichtung weiter mit: $PROGRAMM/tools/update.sh --erzwingen"
