#!/usr/bin/env bash
# Sicherung: konsistente Kopie von Datenbank und Belegen als .tar.gz, geprüft, alte Stände aufgeräumt.
# Aufruf (root): /opt/reisekosten/tools/sicherung.sh [Präfix]   – gibt den Pfad der Sicherung aus.
source "$(dirname "$(readlink -f "$0")")/gemeinsam.sh"
exec 3>>"$PROTOKOLLE/sicherung.log"
praefix="${1:-taeglich}"
version="${REISEKOSTEN_VERSION:-$(laufende_version)}"
[[ -n "$version" ]] || { echo "Keine laufende Version gefunden" >&2; exit 1; }

mkdir -p "$SICHERUNGEN" && chmod 700 "$SICHERUNGEN"
zeit="$(date +%Y-%m-%d_%H%M%S)"
arbeit="$(mktemp -d "$SICHERUNGEN/.arbeit-XXXXXX")"
trap 'rm -rf "$arbeit"' EXIT
fehler() {
    meldung "FEHLER: $*" >&3
    echo "fehler $(date -Is) $*" >"$SICHERUNGEN/STATUS"
    benachrichtige "Sicherung fehlgeschlagen: $*"
    exit 1
}

chown "$APP_UID" "$arbeit"
docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
    -e REISEKOSTEN_DATENVERZEICHNIS=/daten -v "$DATEN:/daten" -v "$arbeit:/arbeit" \
    "reisekosten:$version" python -m reisekosten sichern /arbeit/daten 2>&3 || fehler "Kopie nicht möglich"
docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
    -e REISEKOSTEN_DATENVERZEICHNIS=/arbeit/daten -v "$arbeit:/arbeit" \
    "reisekosten:$version" python -m reisekosten pruefe-daten 2>&3 || fehler "Kopie nicht lesbar"

datei="$SICHERUNGEN/${praefix}_${zeit}.tar.gz"
tar -C "$arbeit" -czf "$datei.teil" daten && mv "$datei.teil" "$datei" || fehler "Archiv nicht erstellt"
chmod 600 "$datei"

# Aufräumen: nur tägliche Sicherungen rotieren; Sicherungen vor Updates 90 Tage behalten.
ls -1t "$SICHERUNGEN"/taeglich_*.tar.gz 2>/dev/null | tail -n +"$((SICHERUNGEN_BEHALTEN + 1))" | xargs -r rm -f
find "$SICHERUNGEN" -maxdepth 1 -name 'vor-update_*.tar.gz' -mtime +90 -delete

# Zweiter Ort (Kanal folgt): optionales Hook-Skript bekommt den Pfad der Sicherung.
if [[ -x /etc/reisekosten-zweiter-ort.sh ]]; then
    /etc/reisekosten-zweiter-ort.sh "$datei" 2>&3 || fehler "Kopie an zweiten Ort fehlgeschlagen"
    zweiter="ja"
else
    zweiter="nein (noch nicht eingerichtet)"
fi
echo "ok $(date -Is) $datei zweiter-ort=$zweiter" >"$SICHERUNGEN/STATUS"
meldung "Sicherung ok: $datei ($(du -h "$datei" | cut -f1)), zweiter Ort: $zweiter" >&3
echo "$datei"
