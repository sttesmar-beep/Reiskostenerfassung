#!/usr/bin/env bash
# Monatliche Probe (root): neueste Sicherung in Testordner entpacken, Daten lesen, App damit starten,
# Gesundheitsprüfung, aufräumen. Der laufende Betrieb wird nicht angefasst.
source "$(dirname "$(readlink -f "$0")")/gemeinsam.sh"
exec > >(tee -a "$PROTOKOLLE/probe.log") 2>&1
neueste="$(find "$SICHERUNGEN" -maxdepth 1 -name '*.tar.gz' -printf '%T@ %p\n' 2>/dev/null \
    | sort -rn | head -1 | cut -d' ' -f2- || true)"
archiv="${1:-$neueste}"
[[ -n "$archiv" && -f "$archiv" ]] || { benachrichtige "Probe: keine Sicherung gefunden"; exit 1; }
version="${REISEKOSTEN_VERSION:-$(laufende_version)}"
arbeit="$(mktemp -d)"
probe="reisekosten-probe-$$"
aufraeumen() { docker rm -f "$probe" >/dev/null 2>&1 || true; rm -rf "$arbeit"; }
trap aufraeumen EXIT
trap 'benachrichtige "Probe-Wiederherstellung fehlgeschlagen ($archiv)"; meldung "Probe FEHLGESCHLAGEN"' ERR

meldung "Probe mit $archiv (Version $version)"
tar -C "$arbeit" -xzf "$archiv"
chown -R "$APP_UID" "$arbeit"
docker run --rm --network none --user "$APP_UID" --read-only --tmpfs /tmp \
    -e REISEKOSTEN_DATENVERZEICHNIS=/w/daten -v "$arbeit:/w" \
    "reisekosten:$version" python -m reisekosten pruefe-daten
docker run -d --name "$probe" --network none --user "$APP_UID" --read-only --tmpfs /tmp \
    -e REISEKOSTEN_DATENVERZEICHNIS=/w/daten -v "$arbeit:/w" "reisekosten:$version" >/dev/null
for _ in $(seq 1 20); do
    docker exec "$probe" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/reisekosten/gesundheit', timeout=3)" 2>/dev/null && break
    sleep 1
done
docker exec "$probe" python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/reisekosten/gesundheit', timeout=3)"
meldung "Probe erfolgreich: Sicherung lesbar, App startet damit"
