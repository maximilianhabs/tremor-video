#!/bin/sh
# Im Container: synthetischer 10-s-Clip 1080p/120, dann Zeit und Spitzen-RAM fuer tremor.py und den PDF-Druck.
#   docker compose -f web/deploy/compose.yml run --rm --no-deps trm sh web/deploy/messen.sh
# Der Clip enthaelt keine Hand: MediaPipe laeuft dann ohne das Handpunktmodell, die echte Rechenzeit ist
# hoeher. Der PDF-Schritt nutzt synthetische Handpunkte (voller Bericht mit Diagrammen).
set -eu
cd "$(dirname "$0")/../.."
exec python web/deploy/messen_bericht.py "$@"
