#!/usr/bin/env bash
# Prüft nur lesend, ob auf dem Branch ein neuerer Stand liegt (git fetch, kein Checkout), und legt das
# Ergebnis für die App ab: $STATUS/verfuegbar.txt (geprueft=, laufend=, neu=, je Änderung aenderung=).
# Aufruf (root): per systemd-Timer alle 6 Stunden und auf Anfrage aus der App (tools/anfrage.sh pruefen).
source "$(dirname "$(readlink -f "$0")")/gemeinsam.sh"

exec 9>"$SPERRE"
flock -n 9 || { meldung "Update läuft – Prüfung übersprungen"; exit 0; }

cd "$PROGRAMM"
git fetch --quiet origin "$BRANCH"
neu="$(git rev-parse FETCH_HEAD)"
laufend="$(laufende_version)"
{
    echo "geprueft=$(date -Iseconds)"
    echo "laufend=$laufend"
    echo "neu=$neu"
    if [[ "$laufend" != "$neu" ]]; then
        if [[ -n "$laufend" ]] && git cat-file -e "$laufend^{commit}" 2>/dev/null; then
            git log --no-merges -n 30 --format='aenderung=%h %s' "$laufend..$neu"
        else
            echo "aenderung=(laufende Version unbekannt – Änderungen nicht ermittelbar)"
        fi
    fi
} | status_datei verfuegbar.txt
meldung "Prüfung: läuft ${laufend:-nichts}, verfügbar $neu"
