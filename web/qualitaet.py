#!/usr/bin/env python3
"""Messqualitaet je Clip und Hand als eine JSON-Zeile (dieselbe Ampel wie im Messbericht).

    qualitaet.py <pipeline-ordner> verarbeitet/<video> ...
    qualitaet.py --pruefen <video> ...     Dauer, Bildzahl, Bildrate vor dem Tracking

Eigener Prozess, damit server.py ohne NumPy/Matplotlib auskommt.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

STUFEN = {"gut": "gut", "warnung": "warnung", "kritisch": "kritisch"}


def pruefen(dateien: list[str]) -> int:
    import analyse
    import dekodieren
    aus = {}
    for datei in dateien:
        try:
            i = dekodieren.untersuche(datei)
            werte = {"dauer": i.dauer_s, "bilder": i.n_bilder, "fps": i.fps_median}
            if i.fps_median < analyse.FPS_MIN:          # dieselbe Regel wie in tremor.py
                werte["abgelehnt"] = f"Zeitbasis unpassend: = {i.fps_median:.1f} fps"
            aus[Path(datei).stem.split("_")[0]] = werte
        except Exception as exc:        # den Grund nennt gleich danach auch tremor.py
            aus[Path(datei).stem.split("_")[0]] = {"fehler": str(exc)}
    print("PRUEFUNG " + json.dumps(aus))
    return 0


def main() -> int:
    if sys.argv[1] == "--pruefen":
        return pruefen(sys.argv[2:])
    import analyse
    import befundbericht
    aus = {}
    for a in befundbericht.lade_aufnahmen(Path(sys.argv[1]), sys.argv[2:]):
        haende = []
        for seite in analyse.HAENDE:
            k = a.kachel.get(seite)
            if k is None:
                text = "diese Hand wurde nicht erkannt" if a.kachel else "keine Hand erkannt"
                haende.append({"seite": seite, "stufe": "kritisch", "text": text})
            else:
                haende.append({"seite": seite, "stufe": STUFEN[k.qualitaet], "text": k.qualitaet_text})
        aus[a.bedingung] = haende
    print("QUALITAET " + json.dumps(aus))
    return 0


if __name__ == "__main__":
    sys.exit(main())
