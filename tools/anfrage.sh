#!/usr/bin/env bash
# Von systemd gestartet (deploy/systemd), wenn die App eine Anfrage-Datei ablegt. Der Inhalt der Datei wird
# nie gelesen; es gibt nur feste Befehle. rm entfernt bei einem untergeschobenen Link nur den Link.
# Aufruf (root): tools/anfrage.sh update|pruefen
set -euo pipefail

haupt() {
    local hier anfrage
    hier="$(dirname "$(readlink -f "$0")")"
    anfrage="${REISEKOSTEN_STEUERUNG:-/srv/reisekosten/steuerung}/anfrage"
    case "${1:-}" in
        update)
            rm -f -- "$anfrage/update"
            bash "$hier/update.sh"
            ;;
        pruefen)
            rm -f -- "$anfrage/pruefen"
            bash "$hier/pruefe-update.sh"
            ;;
        *)
            echo "Aufruf: anfrage.sh update|pruefen" >&2
            return 2
            ;;
    esac
}
# Ganz einlesen, bevor etwas läuft: das Update kann diese Datei austauschen.
haupt "$@"
exit
