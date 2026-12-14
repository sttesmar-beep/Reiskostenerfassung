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
meldung "Einrichtung fertig. Weiter mit: $PROGRAMM/tools/update.sh --erzwingen"
