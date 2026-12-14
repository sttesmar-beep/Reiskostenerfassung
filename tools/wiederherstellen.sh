#!/usr/bin/env bash
# Ernstfall: Daten aus einer Sicherung zurückspielen (root).
# Aufruf: /opt/reisekosten/tools/wiederherstellen.sh [--ohne-start] /srv/reisekosten/sicherungen/<datei>.tar.gz
# Der heutige Stand wird vorher als "vor-wiederherstellung_*" gesichert (verschoben, nicht gelöscht).
source "$(dirname "$(readlink -f "$0")")/gemeinsam.sh"
starten=1
if [[ "${1:-}" == "--ohne-start" ]]; then starten=0; shift; fi
archiv="${1:?Pfad zur Sicherung angeben}"
[[ -f "$archiv" ]] || { echo "Sicherung nicht gefunden: $archiv" >&2; exit 1; }
version="${REISEKOSTEN_VERSION:-$(laufende_version)}"
[[ -n "$version" ]] || version="$(docker image ls --format '{{.Tag}}' reisekosten | head -1)"

arbeit="$(mktemp -d)"
trap 'rm -rf "$arbeit"' EXIT
tar -C "$arbeit" -xzf "$archiv"
chown -R "$APP_UID" "$arbeit"
docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
    -e REISEKOSTEN_DATENVERZEICHNIS=/w/daten -v "$arbeit:/w" \
    "reisekosten:$version" python -m reisekosten pruefe-daten
meldung "Sicherung ist lesbar: $archiv"

"${COMPOSE[@]}" down 2>/dev/null || docker stop "$CONTAINER" 2>/dev/null || true
if [[ -d "$DATEN" ]]; then
    beiseite="$(dirname "$DATEN")/vor-wiederherstellung_$(date +%Y-%m-%d_%H%M%S)"
    mv "$DATEN" "$beiseite"
    meldung "Bisheriger Stand verschoben nach $beiseite"
fi
mv "$arbeit/daten" "$DATEN"
chown -R "$APP_UID:$APP_UID" "$DATEN"
chmod 700 "$DATEN"
meldung "Daten zurückgespielt nach $DATEN"
if [[ "$starten" == 1 ]]; then
    REISEKOSTEN_VERSION="$version" "${COMPOSE[@]}" up -d
    meldung "Container gestartet ($version). Prüfen: curl -fsS $URL/gesundheit"
fi
