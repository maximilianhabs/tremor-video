#!/usr/bin/env python3
"""Dekodieren: echte Zeitstempel und Bilder aus einem iPhone-Video.

ffprobe liefert die Zeitstempel (pts_time) je Bild, die Bildgroesse nach der
Drehung (Hochformat steckt bei iPhones in der Displaymatrix) und die
Farb-Metadaten. ffmpeg streamt die Bilder als rgb24 durch eine Pipe -- es
landet kein Einzelbild auf der Platte.

Kein Tonemapping: HLG-Material (Dolby-Vision-Profil 8.4) ist als SDR gut genug
fuer die Handerkennung. Nur die Farbmatrix wird korrekt angegeben (bt2020),
sonst faerbt swscale falsch um.

    python3 dekodieren.py video.mov
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from analyse import JITTER_GRENZE, zeitraster_pruefen


class DekodierFehler(RuntimeError):
    pass


# Ressourcengrenzen: weit ueber den vorgesehenen Aufnahmen (ca. 10 s, 120 fps, 1080p)
MAX_DAUER_S = 120.0
MAX_PIXEL = 4096 * 2304
MAX_BILDER = 30_000
PROBE_ZEITLIMIT_S = 120
NUR_DATEI = ("-protocol_whitelist", "file")   # keine Netz- oder Verkettungsprotokolle


@dataclass
class VideoInfo:
    pfad: Path
    breite: int                  # nach Drehung
    hoehe: int                   # nach Drehung
    rotation: int                # Grad aus der Displaymatrix (0, 90, 180, 270)
    fps_nominal: float
    zeiten: np.ndarray           # Sekunden ab erstem Bild, aufsteigend
    fps_median: float
    jitter: float                # Streuung der Bildabstaende / Median
    ausreisser: int              # Abstaende, die > 25 % vom Median abweichen
    konstant: bool
    codec: str = ""
    pix_fmt: str = ""
    farbraum: str = ""
    farbtransfer: str = ""
    warnungen: list[str] = field(default_factory=list)

    @property
    def n_bilder(self) -> int:
        return len(self.zeiten)

    @property
    def dauer_s(self) -> float:
        return float(self.zeiten[-1] - self.zeiten[0]) if len(self.zeiten) > 1 else 0.0


def finde_programme() -> tuple[str, str]:
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise DekodierFehler("ffmpeg/ffprobe nicht im PATH gefunden")
    return ffmpeg, ffprobe


def _bruch(text: str) -> float:
    try:
        zaehler, _, nenner = text.partition("/")
        return float(zaehler) / float(nenner) if nenner else float(zaehler)
    except (ValueError, ZeroDivisionError):
        return float("nan")


def untersuche(pfad: str | Path) -> VideoInfo:
    """Metadaten und echte Zeitstempel je Bild lesen."""
    pfad = Path(pfad)
    _, ffprobe = finde_programme()

    def probe(*args: str) -> str:
        try:
            lauf = subprocess.run([ffprobe, "-v", "error", *NUR_DATEI, *args, str(pfad)],
                                  capture_output=True, text=True, timeout=PROBE_ZEITLIMIT_S)
        except subprocess.TimeoutExpired:
            raise DekodierFehler(f"ffprobe hat nach {PROBE_ZEITLIMIT_S} s nicht geantwortet") from None
        if lauf.returncode != 0:
            raise DekodierFehler(f"ffprobe fehlgeschlagen: {lauf.stderr.strip()[:300]}")
        return lauf.stdout

    stream = json.loads(probe(
        "-select_streams", "v:0", "-of", "json",
        "-show_entries",
        "stream=codec_name,width,height,pix_fmt,avg_frame_rate,r_frame_rate,"
        "color_space,color_transfer,duration:stream_tags=rotate:stream_side_data=rotation",
    ))["streams"]
    if not stream:
        raise DekodierFehler("keine Videospur gefunden")
    s = stream[0]

    rotation = 0
    for sd in s.get("side_data_list", []):
        if "rotation" in sd:
            rotation = int(round(float(sd["rotation"])))
    if rotation == 0 and "rotate" in s.get("tags", {}):
        rotation = int(float(s["tags"]["rotate"]))
    rotation %= 360
    breite, hoehe = int(s["width"]), int(s["height"])
    if rotation in (90, 270):
        breite, hoehe = hoehe, breite
    if breite * hoehe > MAX_PIXEL:
        raise DekodierFehler(f"Bild zu groß ({breite}x{hoehe})")
    dauer = _bruch(s.get("duration", "nan"))
    if dauer > MAX_DAUER_S:
        raise DekodierFehler(f"Video zu lang ({dauer:.0f} s, höchstens {MAX_DAUER_S:.0f} s)")

    # Zeitstempel ueber die Pakete (schnell); Anzeigereihenfolge = sortiert.
    # Die Bildzahl wird spaeter gegen die tatsaechlich dekodierten Bilder geprueft.
    roh = probe("-select_streams", "v:0", "-show_entries", "packet=pts_time",
                "-of", "csv=p=0").split()
    pts = []
    for zeile in roh:
        try:
            pts.append(float(zeile.strip().rstrip(",")))
        except ValueError:
            pass
    if len(pts) < 3:
        raise DekodierFehler(f"zu wenige Zeitstempel ({len(pts)})")
    t = np.sort(np.array(pts))
    t -= t[0]
    if len(t) > MAX_BILDER or t[-1] > MAX_DAUER_S:
        raise DekodierFehler(f"Video zu lang ({len(t)} Bilder, {t[-1]:.0f} s)")
    if np.any(np.diff(t) <= 0):
        raise DekodierFehler("Zeitstempel nicht streng aufsteigend (doppelte pts)")

    k = zeitraster_pruefen(t)
    fps_nominal = _bruch(s.get("avg_frame_rate", "0/1"))
    if not fps_nominal > 0:
        fps_nominal = _bruch(s.get("r_frame_rate", "0/1"))
    konstant = k["jitter"] < JITTER_GRENZE

    warn = []
    if not konstant:
        warn.append(f"Zeitstempel ungleichmaessig (Jitter {k['jitter']*100:.1f} %, "
                    f"{k['ausreisser']} Ausreisser) -- Analyse rechnet auf gleichmaessigem Raster")
    if fps_nominal > 0 and abs(k["fs"] - fps_nominal) / fps_nominal > 0.02:
        warn.append(f"Median-Bildrate {k['fs']:.1f} fps weicht von der "
                    f"nominalen ({fps_nominal:.1f}) ab")

    return VideoInfo(
        pfad=pfad, breite=breite, hoehe=hoehe, rotation=rotation,
        fps_nominal=fps_nominal, zeiten=t, fps_median=k["fs"],
        jitter=k["jitter"], ausreisser=k["ausreisser"], konstant=konstant,
        codec=s.get("codec_name", ""), pix_fmt=s.get("pix_fmt", ""),
        farbraum=s.get("color_space", ""), farbtransfer=s.get("color_transfer", ""),
        warnungen=warn,
    )


def ausgabegroesse(info: VideoInfo, max_breite: int | None) -> tuple[int, int]:
    """Bildgroesse der gestreamten Bilder (nach Drehung und optionalem Verkleinern)."""
    if max_breite and info.breite > max_breite:
        return int(max_breite), max(2, int(round(info.hoehe * max_breite / info.breite)))
    return info.breite, info.hoehe


def hw_standard() -> bool:
    """VideoToolbox-Dekodierung nutzen? macOS ja, abschaltbar mit TREMOR_HW_DEKODIERUNG=0.

    Am 04.12.2026 an drei iPhone-Videos (HEVC 10 bit, Dolby Vision 8.4) geprueft:
    der rgb24-Bildstrom ist bitgleich zur Software-Dekodierung (MD5 ueber alle
    Bilder), spart aber ~40 % CPU-Zeit beim Dekodieren -- die bekommt MediaPipe.
    """
    wert = os.environ.get("TREMOR_HW_DEKODIERUNG", "").strip().lower()
    if wert in ("0", "nein", "aus", "false"):
        return False
    return sys.platform == "darwin"


def ffmpeg_befehl(ffmpeg: str, info: VideoInfo, max_breite: int | None, hw: bool) -> list[str]:
    b, h = ausgabegroesse(info, max_breite)
    matrix = _MATRIX.get(info.farbraum)
    filt = []
    if (b, h) != (info.breite, info.hoehe) or matrix:
        teile = [f"w={b}", f"h={h}"]
        if matrix:
            teile.append(f"in_color_matrix={matrix}")
        filt = ["-vf", "scale=" + ":".join(teile)]
    # -hwaccel ohne -hwaccel_output_format: Bilder kommen in den Hauptspeicher
    # zurueck, Filter laufen wie bei Software; schlaegt die Hardware fehl,
    # dekodiert ffmpeg selbst in Software weiter.
    return [ffmpeg, "-v", "error", "-nostdin", *(["-hwaccel", "videotoolbox"] if hw else []),
            *NUR_DATEI, "-i", str(info.pfad),
            "-map", "0:v:0", "-an", "-sn", "-dn", "-fps_mode", "passthrough",
            *filt, "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]


_MATRIX = {"bt2020nc": "bt2020", "bt2020c": "bt2020", "bt709": "bt709",
           "smpte170m": "bt601", "bt470bg": "bt601"}


def bilder(info: VideoInfo, max_breite: int | None = None, hw: bool | None = None):
    """Generator: Bilder als uint8-Feld (hoehe, breite, 3), RGB, in Anzeigereihenfolge.

    `-fps_mode passthrough` verhindert, dass ffmpeg Bilder verdoppelt oder
    verwirft -- sonst passten die Zeitstempel nicht mehr zu den Bildern.
    Die Drehung wendet ffmpeg selbst an (autorotate).
    hw: Hardware-Dekodierung (VideoToolbox); None = hw_standard().
    """
    ffmpeg, _ = finde_programme()
    b, h = ausgabegroesse(info, max_breite)
    cmd = ffmpeg_befehl(ffmpeg, info, max_breite, hw_standard() if hw is None else hw)
    groesse = b * h * 3
    # Fehlerausgabe in eine Datei: eine volle stderr-Pipe wuerde ffmpeg blockieren
    protokoll = tempfile.TemporaryFile()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=protokoll,
                            bufsize=groesse * 2)
    try:
        while True:
            puffer = proc.stdout.read(groesse)
            if len(puffer) < groesse:
                break
            yield np.frombuffer(puffer, np.uint8).reshape(h, b, 3)
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        protokoll.seek(0)
        fehler = protokoll.read(4096).decode(errors="replace").strip()
        protokoll.close()
        if proc.returncode not in (0, None, -9) and fehler:
            raise DekodierFehler(f"ffmpeg: {fehler[:300]}")


def _hauptprogramm(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Aufruf: dekodieren.py <video>")
        return 2
    info = untersuche(argv[1])
    print(f"{info.pfad.name}: {info.breite}x{info.hoehe} (Drehung {info.rotation} Grad), "
          f"{info.codec} {info.pix_fmt}, Farbraum {info.farbraum or '?'}/{info.farbtransfer or '?'}")
    print(f"{info.n_bilder} Bilder, {info.dauer_s:.3f} s, nominal {info.fps_nominal:.2f} fps, "
          f"Median {info.fps_median:.2f} fps, Jitter {info.jitter*100:.3f} %, "
          f"{info.ausreisser} Ausreisser")
    for w in info.warnungen:
        print("Warnung:", w)
    return 0


if __name__ == "__main__":
    sys.exit(_hauptprogramm(sys.argv))
