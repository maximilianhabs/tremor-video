#!/usr/bin/env bash
# Lädt das MediaPipe-Modell hand_landmarker.task nach models/ und prüft die SHA-256-Summe.
# Existiert die Datei schon mit korrekter Summe, passiert nichts.
set -euo pipefail

URL="https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
SOLL="fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"

WURZEL="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ZIEL="$WURZEL/models/hand_landmarker.task"

if command -v shasum >/dev/null 2>&1; then
    summe() { shasum -a 256 "$1" | awk '{print $1}'; }
elif command -v sha256sum >/dev/null 2>&1; then
    summe() { sha256sum "$1" | awk '{print $1}'; }
else
    echo "Fehler: weder shasum noch sha256sum gefunden." >&2
    exit 1
fi

if [ -f "$ZIEL" ] && [ "$(summe "$ZIEL")" = "$SOLL" ]; then
    echo "Modell vorhanden, Prüfsumme stimmt: $ZIEL"
    exit 0
fi

mkdir -p "$WURZEL/models"
TMP="$(mktemp "$WURZEL/models/.hand_landmarker.XXXXXX")"
trap 'rm -f "$TMP"' EXIT

echo "Lade $URL"
curl -fL --retry 2 -o "$TMP" "$URL"

IST="$(summe "$TMP")"
if [ "$IST" != "$SOLL" ]; then
    echo "Fehler: Prüfsumme weicht ab (erwartet $SOLL, erhalten $IST). Datei verworfen." >&2
    exit 1
fi

mv "$TMP" "$ZIEL"
trap - EXIT
echo "Modell geladen und geprüft: $ZIEL"
