# Mitwirken

## Die eine Regel, die vor allen anderen steht

**Niemals Patientenvideos, Standbilder daraus, `landmarken.csv` oder Namen einreichen, auch nicht in einem Issue, auch nicht als Screenshot.**

Landmarken und Kennwerte sind Gesundheitsdaten. Was einmal in einem Issue steht, bleibt in der Historie. Für Fehlerberichte reichen synthetische Testsignale (siehe `tests/`).

## Fehler melden

Bitte nennen: Gerät, Bildrate, Betriebssystem, Python- und ffmpeg-Version, was erwartet wurde und was geschah, dazu die Meldung aus dem Terminal.

## Änderungen

- `make test` muss bestehen.
- Synthetische Testsignale mit bekannter Antwort bevorzugen.
- Grenzen und Schwellen nur mit Herkunftsangabe (Quelle oder Messung) ändern; ohne Beleg heißen sie Arbeitsgrenzen.
- Keine Diagnoseaussagen, keine Bilder speichern, keine Netzzugriffe zur Laufzeit.
