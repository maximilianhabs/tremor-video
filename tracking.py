"""Hand-Tracking mit dem MediaPipe Hand Landmarker (Tasks-API, VIDEO-Modus).

Liefert je Bild und Hand 21 Punkte in Pixeln. Fehlende Erkennung = NaN.

Links/Rechts: Laut alter Doku erwartet MediaPipe ein gespiegeltes Selfie-Bild.
Am 04.12.2026 an einem iPhone-Rueckkamera-Video mit bekannter Seite (nur linke
Hand) geprueft: die Tasks-API benennt das unverspiegelte Bild RICHTIG. Standard
`rueck` uebernimmt die Beschriftung deshalb unveraendert. `front` tauscht
(ungeprueft). Bei Einhand-Videos korrigiert tremor.py zusaetzlich nach dem
Dateinamen.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np

MODELL = Path(__file__).resolve().parent / "models" / "hand_landmarker.task"
HAENDE = ("links", "rechts")   # Index 0 = links, 1 = rechts
# Standard 0,5 verliert Haende in Seitenansicht (Ruhevideo 04.12.: 2 %).
SCHWELLEN = {"min_hand_detection_confidence": 0.3,
             "min_hand_presence_confidence": 0.3,
             "min_tracking_confidence": 0.3}


def _seiten_index(label: str, kamera: str) -> int:
    """MediaPipe-Beschriftung ('Left'/'Right') -> 0 = links, 1 = rechts."""
    idx = 0 if label.lower() == "left" else 1
    return idx if kamera == "rueck" else 1 - idx


def verfolge(bilder, zeiten, kamera: str = "rueck", modell: Path = MODELL,
             fortschritt: bool = True, je_bild=None) -> dict:
    """Bilder durch den Hand Landmarker schicken.

    bilder  : Iterator ueber uint8-Felder (h, b, 3), RGB
    zeiten  : Sekunden je Bild (echte pts); bestimmt die Zeitstempel in ms
    je_bild : optional, `je_bild(bild, punkte_bild)` nach der Erkennung jedes Bildes
              (punkte_bild: (2, 21, 2) Pixel, NaN = nicht erkannt). So laeuft die
              Kamerabewegung (kamera.py) im selben Dekodierdurchlauf mit.
    Rueckgabe: {"punkte": (n, 2, 21, 2) Pixel, "score": (n, 2), "n_bilder",
                "konflikte", "mehr_bilder_als_zeitstempel", "kamera", "dauer_s"}
    """
    if kamera not in ("rueck", "front"):
        raise ValueError("kamera muss 'rueck' oder 'front' sein")
    if not Path(modell).exists():
        raise FileNotFoundError(f"Modell fehlt: {modell}")
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    n_soll = len(zeiten)
    punkte = np.full((n_soll, 2, 21, 2), np.nan)
    score = np.full((n_soll, 2), np.nan)
    konflikte = 0
    mehr_bilder = False
    n = 0
    letzte_ms = -1
    start = time.time()
    maschinell = bool(os.environ.get("TREMOR_FORTSCHRITT"))     # fuer web/server.py
    if maschinell:
        print(f"FORTSCHRITT 0 {n_soll}", flush=True)

    optionen = vision.HandLandmarkerOptions(
        base_options=mp_python.BaseOptions(model_asset_path=str(modell)),
        running_mode=vision.RunningMode.VIDEO,
        num_hands=2,
        **SCHWELLEN,
    )
    with vision.HandLandmarker.create_from_options(optionen) as erkenner:
        for bild in bilder:
            if n >= n_soll:
                mehr_bilder = True      # mehr Bilder als Zeitstempel
                break
            hoehe, breite = bild.shape[:2]
            # Zeitstempel in ms, streng monoton (bei 120 fps ~8,3 ms Abstand,
            # Rundung allein reicht; max() ist nur die Absicherung).
            ms = max(int(round(zeiten[n] * 1000)), letzte_ms + 1)
            letzte_ms = ms
            mp_bild = mp.Image(image_format=mp.ImageFormat.SRGB,
                               data=np.ascontiguousarray(bild))
            erg = erkenner.detect_for_video(mp_bild, ms)
            for lm, seite in zip(erg.hand_landmarks, erg.handedness):
                kat = seite[0]
                i = _seiten_index(kat.category_name, kamera)
                if not np.isnan(score[n, i]):
                    konflikte += 1          # zwei Haende mit gleicher Seite
                    if kat.score <= score[n, i]:
                        continue
                punkte[n, i, :, 0] = [p.x * breite for p in lm]
                punkte[n, i, :, 1] = [p.y * hoehe for p in lm]
                score[n, i] = kat.score
            if je_bild is not None:
                je_bild(bild, punkte[n])
            n += 1
            if maschinell and (n % 12 == 0 or n == n_soll):
                print(f"FORTSCHRITT {n} {n_soll}", flush=True)
            if fortschritt and (n % 60 == 0 or n == n_soll):
                print(f"\r  Tracking {n}/{n_soll} Bilder", end="", file=sys.stderr, flush=True)
    if fortschritt:
        print(file=sys.stderr)

    return {"punkte": punkte[:n], "score": score[:n], "n_bilder": n,
            "konflikte": konflikte, "kamera": kamera,
            "mehr_bilder_als_zeitstempel": mehr_bilder,
            "dauer_s": time.time() - start}
