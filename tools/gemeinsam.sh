# Gemeinsame Einstellungen und Hilfen für die Betriebsskripte (wird mit "source" geladen, läuft als root).
# Alle Pfade per Umgebungsvariable umlenkbar (für Proben ohne den echten Betrieb anzufassen).
set -euo pipefail

PROGRAMM="${REISEKOSTEN_PROGRAMM:-/opt/reisekosten}"
DATEN="${REISEKOSTEN_DATEN:-/srv/reisekosten/daten}"
SICHERUNGEN="${REISEKOSTEN_SICHERUNGEN:-/srv/reisekosten/sicherungen}"
PROTOKOLLE="${REISEKOSTEN_PROTOKOLLE:-/var/log/reisekosten}"
URL="${REISEKOSTEN_URL:-https://srv1454264.hstgr.cloud/reisekosten}"
BRANCH="${REISEKOSTEN_BRANCH:-claude/bold-galileo-o7494y}"
CONTAINER="reisekosten"
APP_UID="${REISEKOSTEN_APP_UID:-10001}"
SICHERUNGEN_BEHALTEN="${REISEKOSTEN_SICHERUNGEN_BEHALTEN:-30}"
COMPOSE=(docker compose -f "$PROGRAMM/deploy/docker-compose.yml")

mkdir -p "$PROTOKOLLE"

meldung() { echo "$(date '+%F %T') $*" 2>/dev/null || true; }

# Benachrichtigung bei Fehlern. Kanal (E-Mail o. ä.) folgt; bis dahin Systemprotokoll + optionales Hook-Skript.
benachrichtige() {
    logger -t reisekosten "$*" || true
    if [[ -x /etc/reisekosten-benachrichtigung.sh ]]; then
        /etc/reisekosten-benachrichtigung.sh "$*" || meldung "WARNUNG: Benachrichtigung fehlgeschlagen"
    fi
}

# Version (= Commit) des laufenden Containers, leer wenn keiner läuft.
laufende_version() {
    local bild
    bild="$(docker inspect --format '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)"
    echo "${bild#reisekosten:}"
}

# Schema-Version der Datenbank in einem Datenordner (0, wenn keine Datenbank).
schema_version() {
    local version="$1" daten="$2"
    [[ -f "$daten/reisekosten.sqlite3" ]] || { echo 0; return; }
    docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp -v "$daten:/daten" \
        "reisekosten:$version" python -c \
        "import sqlite3; print(sqlite3.connect('/daten/reisekosten.sqlite3').execute('PRAGMA user_version').fetchone()[0])"
}

