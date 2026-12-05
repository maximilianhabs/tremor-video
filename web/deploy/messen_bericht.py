#!/usr/bin/env python3
"""Messung fuer messen.sh: nur synthetische Daten, alles unter /tmp, danach geloescht.

Spitzen-RAM: je Schritt der groesste Einzelprozess (ru_maxrss) und, wenn lesbar, die Spitze des ganzen
Containers (cgroup memory.peak, kumuliert ueber alle Schritte, inklusive tmpfs).
"""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

WURZEL = Path(__file__).resolve().parents[2]

SYNTHETISCH = r"""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, sys.argv[1])
import kamera, tremor

def tracke(info, kam, max_breite, fortschritt=True):
    n, t = info.n_bilder, info.zeiten
    p = np.zeros((n, 2, 21, 2))
    for h, x0 in enumerate((540.0, 1380.0)):
        p[:, h] = np.array([(x0, 900.0)] + [(x0 + (f - 2) * 75, 900 - 84 * g) for f in range(5) for g in range(1, 5)])
        for i in (4, 8, 12, 16, 20):
            p[:, h, i, 1] += 12 * np.sin(2 * np.pi * 8 * t)
    p += 0.6 * np.random.default_rng(1).standard_normal(p.shape)
    k = kamera.KameraTracker(640, 360, info.fps_median)
    for _ in range(n):
        k.schritt(np.zeros((360, 640, 3), np.uint8), [])
    return ({"punkte": p, "score": np.ones((n, 2)), "n_bilder": n, "konflikte": 0, "kamera": kam,
             "mehr_bilder_als_zeitstempel": False, "dauer_s": 0.0}, k.ergebnis())

tremor.tracke = tracke
tremor.verarbeite_video(Path(sys.argv[2]), Path(sys.argv[3]), neu=True, fortschritt=False)
"""


def spitze_container() -> str:
    try:
        return f"{int(Path('/sys/fs/cgroup/memory.peak').read_text()) / 2**20:.0f} MiB"
    except (OSError, ValueError):
        return "nicht lesbar"


def messe(name: str, befehl: list[str]) -> None:
    t0 = time.time()
    p = subprocess.Popen(befehl, cwd=WURZEL, stdout=subprocess.DEVNULL)
    _, status, nutzung = os.wait4(p.pid, 0)
    p.returncode = os.waitstatus_to_exitcode(status)
    teiler = 2**20 if sys.platform == "darwin" else 2**10
    print(f"{name}: Rückgabe {p.returncode}, {time.time() - t0:.1f} s, größter Prozess "
          f"{nutzung.ru_maxrss / teiler:.0f} MiB, Container-Spitze bisher {spitze_container()}", flush=True)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="messen-") as tmp:
        wurzel = Path(tmp)
        (wurzel / "verarbeitet").mkdir()
        video = wurzel / "verarbeitet" / "halte_beide.mp4"
        messe("Testclip erzeugen", ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                    "testsrc2=size=1920x1080:rate=120:duration=10", "-c:v", "libx264",
                                    "-preset", "veryfast", "-pix_fmt", "yuv420p", str(video)])
        print(f"Clipgröße {video.stat().st_size / 1e6:.1f} MB")
        messe("tremor.py (ohne Hand)", [sys.executable, "tremor.py", "--datei", str(video),
                                        "--ausgabe", str(wurzel / "leer"), "--neu"])
        messe("Analyse mit synthetischen Handpunkten",
              [sys.executable, "-c", SYNTHETISCH, str(WURZEL), str(video), str(wurzel)])
        pdf = wurzel / "bericht.pdf"
        messe("befundbericht.py mit PDF-Druck",
              [sys.executable, "befundbericht.py", "--wurzel", str(wurzel), "--aufnahmen", "verarbeitet/halte_beide.mp4",
               "--ausgabe", str(wurzel / "bericht.html"), "--pdf", str(pdf), "--standbilder"])
        print(f"PDF: {pdf.stat().st_size / 1024:.0f} KB" if pdf.is_file() else "PDF fehlt")
        return 0 if pdf.is_file() else 1


if __name__ == "__main__":
    sys.exit(main())
