#!/usr/bin/env bash
# Update in einem Befehl (root): holen → Image mit Tests bauen → Tests im Container als Dienst-Benutzer →
# Prüfung mit Kopie der echten Daten → Sicherung → Umschalten → Gesundheitsprüfung über HTTPS.
# Bei jedem Fehler automatischer Rücksprung auf den alten Stand. Protokoll: /var/log/reisekosten/update.log
# Aufruf: /opt/reisekosten/tools/update.sh [--erzwingen]

# Mit einer Kopie arbeiten: das Update holt einen neuen Stand in den Ordner, aus dem dieses Skript stammt.
if [[ -z "${REISEKOSTEN_UPDATE_KOPIE:-}" ]]; then
    kopie="$(mktemp -d)"
    cp "$(dirname "$(readlink -f "$0")")"/{update.sh,gemeinsam.sh} "$kopie/"
    REISEKOSTEN_UPDATE_KOPIE="$kopie" exec bash "$kopie/update.sh" "$@"
fi
source "$REISEKOSTEN_UPDATE_KOPIE/gemeinsam.sh"

exec 9>"${REISEKOSTEN_SPERRE:-/run/reisekosten-update.lock}"
flock -n 9 || { echo "Ein Update läuft bereits." >&2; exit 1; }
# tee ignoriert Strg+C, damit der Rücksprung noch protokolliert werden kann. Sollte die Ausgabe trotzdem
# wegbrechen, darf das den Rücksprung nicht abbrechen (SIGPIPE ignorieren, Meldungen fehlertolerant).
exec > >(trap '' INT TERM; exec tee -i -a "$PROTOKOLLE/update.log") 2>&1
trap '' PIPE
https_versuche="${REISEKOSTEN_HTTPS_VERSUCHE:-15}"

erzwingen="${1:-}"
cd "$PROGRAMM"
alt_commit="$(git rev-parse HEAD)"
alt_version="$(laufende_version)"
phase="vorbereitung"
sicherung=""

ruecksprung() {
    local grund="$1"
    trap - ERR INT TERM
    meldung "FEHLER in Phase '$phase': $grund – Rücksprung"
    cd "$PROGRAMM"
    git checkout --quiet --detach "$alt_commit" || meldung "WARNUNG: git-Rücksprung fehlgeschlagen"
    if [[ "$phase" == "umschalten" ]]; then
        if [[ -n "$alt_version" ]]; then
            if [[ -n "$sicherung" && "$(schema_version "$alt_version" "$DATEN")" != "$alt_schema" ]]; then
                meldung "Datenbank wurde migriert – Stand vor dem Update wird zurückgespielt"
                "${COMPOSE[@]}" down || true
                REISEKOSTEN_SICHERUNG="$sicherung" "$PROGRAMM/tools/wiederherstellen.sh" --ohne-start \
                    "$sicherung" || meldung "WARNUNG: Zurückspielen fehlgeschlagen – siehe docs/betrieb.md"
            fi
            REISEKOSTEN_VERSION="$alt_version" "${COMPOSE[@]}" up -d \
                || meldung "WARNUNG: alter Container startet nicht – siehe docs/betrieb.md, Ernstfall"
        else
            "${COMPOSE[@]}" down || true
        fi
    fi
    benachrichtige "Update fehlgeschlagen ($grund), alter Stand ${alt_version:-keiner} läuft"
    meldung "Rücksprung abgeschlossen. Laufende Version: $(laufende_version)"
    rm -rf "$REISEKOSTEN_UPDATE_KOPIE"
    exit 1
}
trap 'ruecksprung "Befehl in Zeile $LINENO fehlgeschlagen"' ERR
trap 'ruecksprung "abgebrochen (Strg+C oder Signal)"' INT TERM

meldung "=== Update startet (läuft: ${alt_version:-nichts}, Commit $alt_commit)"
git fetch --quiet origin "$BRANCH"
neu="$(git rev-parse FETCH_HEAD)"
if [[ "$neu" == "$alt_version" && "$erzwingen" != "--erzwingen" ]]; then
    meldung "Schon aktuell ($neu). Nichts zu tun."
    rm -rf "$REISEKOSTEN_UPDATE_KOPIE"
    exit 0
fi
git checkout --quiet --detach "$neu"
meldung "Neuer Stand: $(git log -1 --format='%h %s')"

phase="tests"
docker build --quiet --target pruefung -t "reisekosten-pruefung:$neu" .
docker run --rm --network none --read-only --tmpfs /tmp "reisekosten-pruefung:$neu"
docker build --quiet --target app -t "reisekosten:$neu" .
meldung "Tests im Container bestanden"

phase="pruefung-mit-echten-daten"
alt_schema=0
if [[ -f "$DATEN/reisekosten.sqlite3" ]]; then
    alt_schema="$(schema_version "$neu" "$DATEN")"
    probe="$(mktemp -d)"
    trap 'rm -rf "$probe"' EXIT
    chown "$APP_UID" "$probe"
    docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
        -e REISEKOSTEN_DATENVERZEICHNIS=/daten -v "$DATEN:/daten" -v "$probe:/probe" \
        "reisekosten:$neu" python -m reisekosten sichern /probe/daten
    docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
        -e REISEKOSTEN_DATENVERZEICHNIS=/probe/daten -v "$probe:/probe" \
        "reisekosten:$neu" python -m reisekosten pruefe-daten --migrieren
    meldung "Neue Version liest eine Kopie der echten Daten (inkl. Migration)"

    phase="sicherung"
    sicherung="$(REISEKOSTEN_VERSION="${alt_version:-$neu}" "$PROGRAMM/tools/sicherung.sh" vor-update | tail -1)"
    meldung "Sicherung vor dem Update: $sicherung"
else
    meldung "Noch keine Daten vorhanden (Erstinstallation) – Datenprüfung entfällt"
fi

phase="umschalten"
REISEKOSTEN_VERSION="$neu" "${COMPOSE[@]}" up -d
for _ in $(seq 1 30); do
    [[ "$(docker inspect --format '{{.State.Health.Status}}' "$CONTAINER")" == "healthy" ]] && break
    sleep 2
done
[[ "$(docker inspect --format '{{.State.Health.Status}}' "$CONTAINER")" == "healthy" ]] \
    || ruecksprung "Container wird nicht gesund"
meldung "Container gesund, warte auf Erreichbarkeit über HTTPS (bis $((https_versuche * 2)) s) ..."
for _ in $(seq 1 "$https_versuche"); do curl -fs --max-time 5 "$URL/gesundheit" >/dev/null && break; sleep 2; done
curl -fsS --max-time 5 "$URL/gesundheit" >/dev/null || ruecksprung "über HTTPS nicht erreichbar ($URL)"
trap - ERR INT TERM

docker image ls --format '{{.Repository}}:{{.Tag}} {{.CreatedAt}}' \
    | grep -E '^reisekosten(-pruefung)?:' | sort -k2 -r | awk 'NR>6 {print $1}' \
    | grep -v -e ":$neu\$" -e ":${alt_version:-none}\$" | xargs -r docker image rm >/dev/null || true
rm -rf "$REISEKOSTEN_UPDATE_KOPIE"
meldung "=== Update erfolgreich: $(git log -1 --format='%h %s') läuft unter $URL"
