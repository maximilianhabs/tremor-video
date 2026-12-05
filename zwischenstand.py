"""Zwischenstand: Handpunkte und Kamerabahn eines Videos wiederverwenden.

Das Tracking (Dekodieren + MediaPipe + Lucas-Kanade) ist der teure Teil der
Pipeline. Sein Ergebnis landet verlustfrei in `ergebnisse/<video>/tracking.npz`
(volle Genauigkeit, inkl. der Kameramatrizen -- `landmarken.csv` ist auf 3
Nachkommastellen gerundet, `kamerabahn.csv` enthaelt nur die Verschiebung der
Bildmitte, beides reicht fuer eine identische Analyse nicht).

Gueltig ist der Zwischenstand nur, wenn der Schluessel exakt passt:
Videogroesse und mtime (ns), Auswertungsgroesse (aus --max-breite), Kamera-
Option, Modelldatei (Groesse + mtime), MediaPipe-Schwellen, Konstanten der
Kameraverfolgung und FORMAT_VERSION. Sonst wird neu getrackt.

Kein Bild, nur abgeleitete Zahlen.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

DATEI = "tracking.npz"
# Erhoehen, wenn sich Tracking- oder Kamera-Verfahren so aendern, dass alte
# Zwischenstaende nicht mehr gelten (Konstanten werden ohnehin verglichen).
FORMAT_VERSION = 1


def _datei_kennung(pfad: Path) -> dict:
    st = Path(pfad).stat()
    return {"groesse": st.st_size, "mtime_ns": st.st_mtime_ns}


def schluessel(video: Path, kamera: str, breite: int, hoehe: int, modell: Path | None = None) -> dict:
    """Alles, wovon das Tracking-Ergebnis abhaengt (JSON-faehig)."""
    import kamera as kamera_modul
    import tracking

    modell = Path(modell or tracking.MODELL)
    kam_konst = {k: getattr(kamera_modul, k) for k in sorted(dir(kamera_modul))
                 if k.isupper() and isinstance(getattr(kamera_modul, k), (int, float))}
    return {"format": FORMAT_VERSION,
            "video": _datei_kennung(video),
            "kamera_option": kamera,
            "auswertung": [int(breite), int(hoehe)],
            "modell": {"name": modell.name, **(_datei_kennung(modell) if modell.exists() else {})},
            "schwellen": dict(tracking.SCHWELLEN),
            "kamera_konstanten": kam_konst}


def speichere(ordner: Path, schl: dict, erg: dict, kam_erg: dict) -> Path:
    """Tracking-Ergebnis (tracking.verfolge) und Kamerabahn (KameraTracker.ergebnis) ablegen.

    Erst in eine temporaere Datei, dann umbenennen: ein abgebrochener Lauf
    hinterlaesst keinen halben Zwischenstand.
    """
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    meta = {"schluessel": schl,
            "tracking": {"n_bilder": int(erg["n_bilder"]), "konflikte": int(erg["konflikte"]),
                         "mehr_bilder_als_zeitstempel": bool(erg["mehr_bilder_als_zeitstempel"]),
                         "kamera": erg["kamera"], "dauer_s": float(erg["dauer_s"])},
            "kamera_info": kam_erg["info"]}
    ziel = ordner / DATEI
    tmp = ordner / (DATEI + ".tmp.npz")
    np.savez_compressed(tmp, meta=np.array(json.dumps(meta, ensure_ascii=False)),
                        punkte=erg["punkte"], score=erg["score"],
                        matrizen=kam_erg["matrizen"], pfad=kam_erg["pfad"],
                        matrizen_translation=kam_erg["matrizen_translation"],
                        matrizen_affin=kam_erg["matrizen_affin"])
    tmp.replace(ziel)
    return ziel


def lade(ordner: Path, schl: dict) -> tuple[dict, dict] | None:
    """(erg, kam_erg) wie beim frischen Tracking, oder None (fehlt/ungueltig/anderer Schluessel)."""
    pfad = Path(ordner) / DATEI
    if not pfad.is_file():
        return None
    try:
        with np.load(pfad, allow_pickle=False) as z:
            meta = json.loads(str(z["meta"]))
            if meta.get("schluessel") != json.loads(json.dumps(schl)):
                return None
            tr = meta["tracking"]
            erg = {"punkte": z["punkte"], "score": z["score"], **tr}
            kam_erg = {"matrizen": z["matrizen"], "pfad": z["pfad"],
                       "matrizen_translation": z["matrizen_translation"],
                       "matrizen_affin": z["matrizen_affin"], "info": meta["kamera_info"]}
    except (OSError, ValueError, KeyError, json.JSONDecodeError):
        return None          # beschaedigt -> neu tracken
    if len(erg["punkte"]) != erg["n_bilder"] or len(erg["score"]) != erg["n_bilder"]:
        return None
    return erg, kam_erg
