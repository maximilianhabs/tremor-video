#!/usr/bin/env python3
"""Offline-Tremoranalyse aus iPhone-Videos (Etappen T1 und T2).

    tremor.py <pipeline-ordner>                 alle Videos in <ordner>/eingang/
    tremor.py --datei video.mov --ausgabe <ordner>   Einzeldatei, ohne Verschieben
    tremor.py ... --referenz                    Aufnahme gilt als Rauschboden-Referenz
    tremor.py ... --neu                         Tracking erzwingen (Zwischenstand ignorieren)
    tremor.py <ordner> --prozesse N             N Videos parallel (Standard: je 2 Kerne einer)

Ordnermodus erzeugt am Ende den Messbericht (befundbericht.py --wurzel <ordner>),
abschaltbar mit --ohne-befundbericht.

Pipeline-Ordner:
    eingang/      Videos hier ablegen (.mov/.mp4)
    verarbeitet/  Original wandert nach Erfolg hierher (unveraendert)
    ergebnisse/<video>/   kennwerte.json, landmarken.csv, bericht.html,
                          tracking.npz (Zwischenstand fuer Wiederholungslaeufe)
    uebersicht.csv        eine Zeile je Video x Hand x Signal

Experimentell, kein Medizinprodukt.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

import numpy as np

from dateiname import parse_dateiname

ENDUNGEN = {".mov", ".mp4"}


def kamera_text(kamera: str) -> str:
    if kamera == "rueck":
        return ("Rückkamera: MediaPipe-Beschriftung unverändert übernommen "
                "(an einem Video mit bekannter Seite geprüft)")
    return "Frontkamera: Links/Rechts gegenüber der MediaPipe-Beschriftung getauscht (ungeprüft)"


class _Nebenlaeufer:
    """Ruft `funktion(*args)` der Reihe nach in einem eigenen Thread auf.

    Die Kameraverfolgung (OpenCV, gibt das GIL frei) laeuft so parallel zu
    MediaPipe statt danach. Reihenfolge und Rechnung bleiben gleich, das
    Ergebnis ist identisch. Die Warteschlange ist begrenzt (Speicher).
    """

    def __init__(self, funktion, max_wartend: int = 32):
        import queue
        import threading
        self._f = funktion
        self._q = queue.Queue(maxsize=max_wartend)
        self._fehler: BaseException | None = None
        self._t = threading.Thread(target=self._lauf, daemon=True)
        self._t.start()

    def _lauf(self) -> None:
        while True:
            args = self._q.get()
            if args is None:
                return
            if self._fehler is None:
                try:
                    self._f(*args)
                except BaseException as exc:      # im Hauptthread erneut werfen
                    self._fehler = exc

    def __call__(self, *args) -> None:
        if self._fehler is not None:
            raise self._fehler
        self._q.put(args)

    def beenden(self) -> None:
        self._q.put(None)
        self._t.join()
        if self._fehler is not None:
            raise self._fehler


def tracke(info, kamera: str, max_breite: int | None, fortschritt: bool = True) -> tuple[dict, dict]:
    """Dekodieren + MediaPipe + Kamerabahn in einem Durchlauf -> (erg, kam_erg).

    ffmpeg dekodiert im eigenen Prozess, MediaPipe laeuft im Hauptthread, die
    Kameraverfolgung in einem Nebenthread (bekommt Bild und Handboxen je Bild).
    """
    import dekodieren
    import kamera as kamera_modul
    import tracking

    b, h = dekodieren.ausgabegroesse(info, max_breite)
    kam = kamera_modul.KameraTracker(b, h, info.fps_median)
    neben = _Nebenlaeufer(kam.schritt)
    try:
        erg = tracking.verfolge(
            dekodieren.bilder(info, max_breite), info.zeiten, kamera=kamera, fortschritt=fortschritt,
            je_bild=lambda bild, pk: neben(bild, kamera_modul.handboxen(pk)))
    finally:
        neben.beenden()
    return erg, kam.ergebnis()


def verarbeite_video(pfad: Path, ordner: Path, kamera: str = "rueck",
                     max_breite: int | None = None, referenz: bool = False,
                     neu: bool = False, uebersicht: bool = True,
                     praefix: str = "", fortschritt: bool = True,
                     ziel_name: str | None = None) -> dict:
    """Ein Video komplett auswerten. `ordner` ist der Pipeline-Ordner.

    Vorhandener Zwischenstand (`ergebnisse/<video>/tracking.npz`) wird genutzt,
    wenn Video und Tracking-Parameter unveraendert sind; `neu=True` erzwingt
    das Tracking. `uebersicht=False`: uebersicht.csv nicht selbst schreiben
    (Parallelbetrieb; der Aufrufer schreibt die zurueckgegebenen Zeilen).
    """
    # Schwere Importe erst hier, damit `--help` und Tests schnell bleiben.
    import analyse
    import bericht
    import dekodieren
    import sitzung
    import zwischenstand

    def melde(text: str) -> None:
        print(f"{praefix}{text}", flush=True)

    pfad = Path(pfad)
    sha = sitzung.sha256_datei(pfad)
    ziel = Path(ordner) / "ergebnisse" / (ziel_name or sitzung.ergebnis_name(Path(ordner), pfad, sha))
    # in uebersicht.csv darf ein zweites gleichnamiges Original die erste Zeile nicht ersetzen
    zeilen_name = pfad.name if ziel.name == pfad.stem else f"{ziel.name}{pfad.suffix}"
    t0 = time.time()
    info = dekodieren.untersuche(pfad)
    if info.fps_median < analyse.FPS_MIN:
        raise dekodieren.DekodierFehler(
            f"Zeitbasis unpassend: {info.n_bilder} Bilder in {info.dauer_s:.1f} s = {info.fps_median:.1f} fps "
            f"(mindestens {analyse.FPS_MIN:.0f}). Nicht ausgewertet. Mit 120 fps aufnehmen und das unbearbeitete "
            "Original übertragen (verlangsamt exportierte Zeitlupe liefert falsche Frequenzen).")
    b, h = dekodieren.ausgabegroesse(info, max_breite)
    melde(f"  {info.n_bilder} Bilder, {info.dauer_s:.2f} s, {info.fps_median:.1f} fps, "
          f"{info.breite}x{info.hoehe} (Drehung {info.rotation}°), Auswertung {b}x{h}")

    schl = zwischenstand.schluessel(pfad, kamera, b, h)
    gespeichert = None if neu else zwischenstand.lade(ziel, schl)
    if gespeichert is not None:
        erg, kam_erg = gespeichert
        melde(f"  Handpunkte aus {zwischenstand.DATEI} übernommen (Video und Parameter unverändert)")
    else:
        erg, kam_erg = tracke(info, kamera, max_breite, fortschritt)
        zwischenstand.speichere(ziel, schl, erg, kam_erg)
        melde(f"  Tracking {erg['dauer_s']:.1f} s")
    zeiten = {"probe_tracking_s": time.time() - t0}
    t1 = time.time()
    n = erg["n_bilder"]
    t = info.zeiten[:n]
    punkte, score = erg["punkte"], erg["score"]

    warn = list(info.warnungen)
    if n < info.n_bilder:
        warn.append(f"Nur {n} von {info.n_bilder} Zeitstempeln hatten ein dekodiertes Bild; "
                    "Auswertung auf die gemeinsamen Bilder gekürzt")
    if erg["mehr_bilder_als_zeitstempel"]:
        warn.append("Mehr dekodierte Bilder als Zeitstempel; überzählige Bilder verworfen")
    if erg["konflikte"]:
        warn.append(f"{erg['konflikte']}× zwei Hände mit gleicher Seitenbeschriftung in einem Bild "
                    "(die mit dem niedrigeren Score wurde verworfen)")

    ergebnis = analyse.analysiere_video(t, punkte[:n], kam_erg if len(kam_erg["pfad"]) == n else None)
    if ergebnis["kamera"] is None:
        warn.append("Kamerabahn und Bilderzahl passen nicht zusammen: keine Kamerakompensation")
    erkannt = {s: h["kennwerte"]["erkannt"] for s, h in ergebnis["haende"].items()}
    name = parse_dateiname(pfad.name)
    if referenz:
        name["bedingung"] = "rauschboden"
    name["referenz"] = name["bedingung"] == "rauschboden"
    if name["referenz"]:
        warn.append("Rauschboden-Referenz (ruhig aufgelegte Hand): RMS in px = Messrauschen "
                    "von Kamera, Kompression und Tracking, keine Bewegung der Hand")
    if ergebnis["kamera"] is not None:
        kk = ergebnis["kamera"]["kennwerte"]
        if kk["anteil_ausgefallen"] > 0.05:
            warn.append(f"Kameraverfolgung in {kk['anteil_ausgefallen']*100:.0f} % der Bilder ausgefallen "
                        "(zu wenige Hintergrundmerkmale)")
    if not any(erkannt.values()):
        warn.append("Keine Hand erkannt")
    elif name["seite"] in ("links", "rechts") and not erkannt[name["seite"]]:
        warn.append(f"Dateiname sagt „{name['seite']}“, erkannt wurde nur die andere Seite "
                    "(Kamera-Option --kamera prüfen)")
    elif name["seite"] == "beide" and not all(erkannt.values()):
        warn.append("Dateiname sagt „beide“, erkannt wurde nur eine Hand")
    elif name["seite"] in ("links", "rechts") and erkannt[("rechts" if name["seite"] == "links" else "links")]:
        warn.append(f"Dateiname sagt „{name['seite']}“, es wurde auch die andere Hand erkannt")
    if not name["vollstaendig"] and "ansicht" not in name:
        warn.append("Dateiname folgt nicht dem Muster <Kürzel>_<ruhe|halte|zeige|rauschboden>_<links|rechts|beide>: "
                    "fehlende Angaben als „unbekannt“ geführt")

    video = {"fps_median": info.fps_median, "fps_nominal": info.fps_nominal,
             "jitter": info.jitter, "ausreisser": info.ausreisser,
             "zeitstempel_konstant": info.konstant, "dauer_s": info.dauer_s,
             "n_bilder": info.n_bilder, "n_bilder_verfolgt": n,
             "breite": info.breite, "hoehe": info.hoehe, "rotation": info.rotation,
             "analyse_breite": b, "analyse_hoehe": h, "codec": info.codec,
             "pix_fmt": info.pix_fmt, "farbraum": info.farbraum,
             "farbtransfer": info.farbtransfer}
    ctx = {"datei": pfad.name, "quelle": {"sha256": sha}, "name": name, "video": video, "kamera": kamera,
           "kamera_text": kamera_text(kamera),
           "tracking": {"dauer_s": erg["dauer_s"], "konflikte": erg["konflikte"],
                        "modell": "MediaPipe Hand Landmarker, VIDEO-Modus, 2 Hände",
                        "aus_zwischenstand": gespeichert is not None},
           "warnungen": warn, "analyse": ergebnis}

    ctx = bericht.schreibe_ergebnisse(ziel, ctx, t, punkte, score, kam_erg["pfad"])
    zeilen = [dict(z, video=zeilen_name) for z in bericht.uebersicht_zeilen(ctx)]
    if uebersicht:
        bericht.aktualisiere_uebersicht(Path(ordner) / "uebersicht.csv", zeilen, zeilen_name)
    zeiten["analyse_bericht_s"] = time.time() - t1
    melde(f"  fertig in {time.time() - t0:.1f} s -> {ziel}")
    for w in warn:
        melde(f"  Warnung: {w}")
    return {"ziel": ziel, "warnungen": warn, "erkannt": erkannt, "zeilen": zeilen,
            "datei": pfad.name, "zeilen_name": zeilen_name, "aus_zwischenstand": gespeichert is not None, "zeiten": zeiten}


def video_liste(eingang: Path) -> list[Path]:
    return sorted(p for p in eingang.iterdir()
                  if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in ENDUNGEN)


def nach_verarbeitet(pfad: Path, ziel_ordner: Path) -> Path:
    """Original verschieben (Inhalt unveraendert); bei Namensgleichheit nummerieren."""
    ziel = ziel_ordner / pfad.name
    i = 1
    while ziel.exists():
        ziel = ziel_ordner / f"{pfad.stem}_{i}{pfad.suffix}"
        i += 1
    shutil.move(str(pfad), str(ziel))
    return ziel


def _arbeit(auftrag: dict) -> dict:
    """Ein Video im Arbeitsprozess (eigene MediaPipe-Instanz je Prozess)."""
    return verarbeite_video(**auftrag)


def standard_prozesse(n_videos: int) -> int:
    """MediaPipe nutzt selbst mehrere Threads; je 2 Kerne ein Prozess, hoechstens 4."""
    return max(1, min(n_videos, 4, (os.cpu_count() or 2) // 2))


def verarbeite_alle(auftraege: list[dict], prozesse: int, arbeit=None):
    """Auftraege (Argumente fuer verarbeite_video) abarbeiten, Ergebnisse in Eingabereihenfolge.

    Je Auftrag (auftrag, ergebnis | None, fehlertext | None). Ein fehlschlagendes
    Video stoppt die anderen nicht. prozesse > 1: ProcessPoolExecutor mit
    spawn (MediaPipe verträgt fork nicht zuverlaessig).
    """
    arbeit = arbeit or _arbeit
    aus: list = [None] * len(auftraege)
    if prozesse <= 1 or len(auftraege) <= 1:
        for i, a in enumerate(auftraege):
            print(f"[{i + 1}/{len(auftraege)}] {Path(a['pfad']).name}", flush=True)
            try:
                aus[i] = (a, arbeit(a), None)
            except Exception as exc:     # ein Video darf die anderen nicht stoppen
                print(f"  FEHLER: {exc}", file=sys.stderr)
                traceback.print_exc()
                aus[i] = (a, None, str(exc))
        return aus

    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor
    print(f"{len(auftraege)} Videos in {prozesse} Prozessen", flush=True)
    with ProcessPoolExecutor(max_workers=prozesse,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = {}
        for i, a in enumerate(auftraege):
            a = dict(a, praefix=f"[{chr(65 + i) if i < 26 else i + 1}] ", fortschritt=False)
            print(f"[{chr(65 + i) if i < 26 else i + 1}] {Path(a['pfad']).name}", flush=True)
            futures[pool.submit(arbeit, a)] = i
        for f, i in futures.items():
            try:
                aus[i] = (auftraege[i], f.result(), None)
            except Exception as exc:
                print(f"  FEHLER bei {Path(auftraege[i]['pfad']).name}: {exc}", file=sys.stderr)
                aus[i] = (auftraege[i], None, str(exc))
    return aus


def befundbericht_erzeugen(wurzel: Path, aufnahmen=(), standbilder: bool = False) -> int:
    """befundbericht.py fuer den Pipeline-Ordner aufrufen (eigener Prozess)."""
    import subprocess
    skript = Path(__file__).resolve().parent / "befundbericht.py"
    print(f"\nMessbericht für {wurzel} ...", flush=True)
    befehl = [sys.executable, str(skript), "--wurzel", str(wurzel)]
    if aufnahmen:
        befehl += ["--aufnahmen", *[str(a) for a in aufnahmen]]
    if standbilder:
        befehl.append("--standbilder")
    return subprocess.run(befehl).returncode


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Offline-Tremoranalyse aus iPhone-Videos")
    ap.add_argument("ordner", nargs="?", help="Pipeline-Ordner mit eingang/")
    ap.add_argument("--datei", help="einzelnes Video (ohne Verschieben)")
    ap.add_argument("--ausgabe", help="Pipeline-Ordner für --datei")
    ap.add_argument("--kamera", choices=("rueck", "front"), default="rueck",
                    help="rueck (Standard): MediaPipe-Beschriftung übernehmen; front: tauschen (ungeprüft)")
    ap.add_argument("--max-breite", type=int, default=None,
                    help="Bildbreite zum Verkleinern (Standard: volle Auflösung)")
    ap.add_argument("--referenz", action="store_true",
                    help="Aufnahme als Rauschboden-Referenz markieren (Hand ruhig aufgelegt); "
                         "alternativ „rauschboden“ im Dateinamen")
    ap.add_argument("--neu", action="store_true",
                    help="Tracking erzwingen, vorhandenen Zwischenstand (tracking.npz) ignorieren")
    ap.add_argument("--prozesse", type=int, default=None,
                    help="Videos parallel in N Prozessen (Ordnermodus; Standard: je 2 Kerne einer, max. 4)")
    ap.add_argument("--ohne-befundbericht", action="store_true",
                    help="Ordnermodus: am Ende keinen Messbericht (befundbericht.py) erzeugen")
    ap.add_argument("--standbilder", action="store_true",
                    help="Messbericht: Fotoausschnitte einbetten (Standard: nur Handskelett)")
    a = ap.parse_args(argv)
    gemeinsam = dict(kamera=a.kamera, max_breite=a.max_breite, referenz=a.referenz, neu=a.neu)

    if a.datei:
        if not a.ausgabe or a.ordner:
            ap.error("--datei braucht --ausgabe <ordner> und keinen Pipeline-Ordner")
        video = Path(a.datei)
        if not video.is_file():
            print(f"Datei nicht gefunden: {video}", file=sys.stderr)
            return 1
        print(f"[1/1] {video.name}")
        try:
            verarbeite_video(video, Path(a.ausgabe), **gemeinsam)
        except Exception as exc:
            print(f"  FEHLER: {exc}", file=sys.stderr)
            traceback.print_exc()
            return 1
        return 0

    if not a.ordner or a.ausgabe:
        ap.error("Pipeline-Ordner angeben oder --datei <video> --ausgabe <ordner>")
    wurzel = Path(a.ordner).expanduser()
    eingang, verarbeitet = wurzel / "eingang", wurzel / "verarbeitet"
    for d in (eingang, verarbeitet, wurzel / "ergebnisse"):
        d.mkdir(parents=True, exist_ok=True)
    videos = video_liste(eingang)
    if not videos:
        print(f"Keine Videos (.mov/.mp4) in {eingang}. Bericht aus verarbeiteten Aufnahmen: "
              "befundbericht.py --wurzel <ordner> --aufnahmen <datei> ...")
        return 0
    start = time.time()
    prozesse = a.prozesse if a.prozesse is not None else standard_prozesse(len(videos))
    auftraege = [dict(pfad=v, ordner=wurzel, uebersicht=False, **gemeinsam) for v in videos]
    import bericht
    import sitzung
    # Ergebnisordner vorab vergeben: parallele Prozesse duerfen nicht denselben waehlen
    belegt: list[str] = []
    for auftrag in auftraege:
        v = Path(auftrag["pfad"])
        auftrag["ziel_name"] = sitzung.ergebnis_name(wurzel, v, sitzung.sha256_datei(v), belegt)
        belegt.append(auftrag["ziel_name"])
    fehler = []
    fertig: list[Path] = []
    # uebersicht.csv und das Verschieben nur hier im Hauptprozess (keine Schreibkonflikte).
    for auftrag, erg, fehltext in verarbeite_alle(auftraege, prozesse):
        v = Path(auftrag["pfad"])
        if erg is None:
            fehler.append(v.name)
            continue
        bericht.aktualisiere_uebersicht(wurzel / "uebersicht.csv", erg["zeilen"], erg["zeilen_name"])
        neu_pfad = nach_verarbeitet(v, verarbeitet)
        fertig.append(neu_pfad)
        print(f"  {v.name}: Original -> {neu_pfad}")
    print(f"\n{len(videos) - len(fehler)} von {len(videos)} Videos fertig in {time.time() - start:.1f} s."
          + (f" Fehlgeschlagen: {', '.join(fehler)}" if fehler else ""))
    if not a.ohne_befundbericht and len(fehler) < len(videos):
        if befundbericht_erzeugen(wurzel, [p.relative_to(wurzel) for p in fertig], a.standbilder) != 0:
            print("Messbericht fehlgeschlagen (Einzelergebnisse sind vollständig)", file=sys.stderr)
            fehler.append("befundbericht")
        print(f"Gesamt {time.time() - start:.1f} s")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())
