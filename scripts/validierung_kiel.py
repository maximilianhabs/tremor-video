"""Frequenzvergleich tremor-video gegen die Kieler Referenzdaten (OMC, IMU).

Quelle: Wolke R, Welzel J, Maetzler W, Deuschl G, Becktepe J (2025). Validity of tremor
analysis using smartphone compatible computer vision frameworks. Sci Rep 15.
doi:10.1038/s41598-025-97252-4. Daten: github.com/JuliusWelzel/TremorComputerVision
(keine Lizenzdatei; Daten werden hier nur gelesen, nicht weitergegeben).

Erwartet die Dateien unter DATEN (Standard ~/Tremor/validierung/kiel/):
  rawdata/human/{mp_norm,mocap,imu}/0NN.pkl, figdata/hum_patient_info.csv,
  figdata/human_peaks_table.csv

Die .pkl-Dateien sind Python-Pickles. Geladen wird nur mit einer Allowlist
(numpy-Arrays/-Skalare), alles andere bricht ab.

Unser Schaetzer (analyse.py, unveraendert) bekommt die veroeffentlichten
MediaPipe-Bahnen (mp_norm, x/y normiert, hier auf 1920x1080 px skaliert):
  - "Spitze absolut": Mittelfingerspitze (Punkt 12) im Bild
  - "Finger relativ": unser regulaeres Signal, Spitze minus Handmitte
  - "Handmitte": Mittel der Punkte 0,5,9,13,17
Referenz (methodisch neutral, nicht unser Schaetzer): Welch-Summenspektrum
ueber alle Achsen, 4-s-Hann-Fenster, Gipfel 3-12 Hz nach Bandpass 1-30 Hz,
  - OMC: Marker Mittelfingerspitze (absolut) bzw. Spitze minus Mittel(Handgelenk,
    Mittelfingergrundgelenk) (relativ)
  - IMU: Beschleunigung x/y/z auf dem Handruecken/-flaeche

Aufruf: .venv/bin/python scripts/validierung_kiel.py [DATEN] [--csv AUSGABE.csv]
"""
from __future__ import annotations

import argparse
import csv
import pickle
import sys
from pathlib import Path

import numpy as np
from scipy import signal

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import analyse  # noqa: E402

BILD_PX = (1920.0, 1080.0)      # iPhone 12 mini, HD laut Paper
REF_BAND = (3.0, 12.0)          # Hz, Gipfelsuche der Referenz
REF_FENSTER_S = 4.0
REF_NFFT_S = 20.0               # Nullauffuellung -> 0,05-Hz-Raster
TOLERANZ_HZ = 0.5

_ERLAUBT = {("numpy.core.multiarray", "scalar"), ("numpy", "dtype"),
            ("numpy.core.numeric", "_frombuffer"), ("numpy.core.multiarray", "_reconstruct"),
            ("numpy", "ndarray")}


class _NurNumpy(pickle.Unpickler):
    def find_class(self, modul, name):
        if (modul, name) not in _ERLAUBT:
            raise pickle.UnpicklingError(f"nicht erlaubt: {modul}.{name}")
        return super().find_class(modul.replace("numpy.core", "numpy._core"), name)


def lade(pfad: Path) -> dict:
    with open(pfad, "rb") as f:
        return _NurNumpy(f).load()


def referenz_frequenz(x: np.ndarray, fs: float) -> tuple[float, float]:
    """x (n, k): Gipfel des Summen-Welch-Spektrums in REF_BAND, dazu Gipfel/Median in dB."""
    x = np.asarray(x, float)
    for j in range(x.shape[1]):
        ok = ~np.isnan(x[:, j])
        x[:, j] = np.interp(np.arange(len(x)), np.flatnonzero(ok), x[ok, j])
    sos = signal.butter(4, [1.0, 30.0], btype="band", fs=fs, output="sos")
    y = signal.sosfiltfilt(sos, x, axis=0)
    nper = int(round(REF_FENSTER_S * fs))
    f, p = signal.welch(y, fs, window="hann", nperseg=nper, noverlap=nper // 2,
                        nfft=int(round(REF_NFFT_S * fs)), axis=0, detrend="constant")
    p = p.sum(axis=1)
    m = (f >= REF_BAND[0]) & (f <= REF_BAND[1])
    k = np.flatnonzero(m)[np.argmax(p[m])]
    return float(f[k]), float(10 * np.log10(p[k] / np.median(p[m])))


def unsere(t, xy, laenge) -> dict:
    k = analyse.analysiere_signal(t, xy, laenge)["kennwerte"]
    return {"f": k["f0_hz"], "klar": bool(k.get("klarer_gipfel", False)),
            "ue_db": k["ueberhoehung_db"], "snr_db": k["snr_db"], "verwertbar": k["verwertbar"]}


def hand_waehlen(d: dict, seite: str) -> int:
    """Index der untersuchten Hand: MediaPipe-Beschriftung unveraendert (Rueckkamera)."""
    namen = [str(h) for h in d["hand_label"]]
    return namen.index(seite) if seite in namen else 0


def auswerten(daten: Path) -> list[dict]:
    info = {}
    with open(daten / "figdata/hum_patient_info.csv") as f:
        for z in csv.DictReader(f, delimiter=";"):
            info[z["subject_number"]] = z
    kiel = {}
    with open(daten / "figdata/human_peaks_table.csv") as f:
        for z in csv.DictReader(f):
            kiel[z["id"].zfill(3)] = z

    zeilen = []
    for sid in sorted(info):
        mp = lade(daten / f"rawdata/human/mp_norm/{sid}.pkl")
        oc = lade(daten / f"rawdata/human/mocap/{sid}.pkl")
        im = lade(daten / f"rawdata/human/imu/{sid}.pkl")
        raw = np.asarray(mp["raw"], float)              # (63, n, 2 Haende)
        n = raw.shape[1]
        fs_meta = float(mp["srate"])
        fs_oc, fs_im = float(oc["srate"]), float(im["srate"])
        dauer_oc = np.asarray(oc["raw"]).shape[1] / fs_oc
        # Drei Dateien tragen srate=48; Bildzahl passt aber nur zu 120 fps (Dauer ~30 s
        # wie OMC/IMU und Paper). Daher immer 120 fps, Metadatum wird berichtet.
        fs = 120.0
        h = hand_waehlen(mp, info[sid]["Side"])
        lm = raw[:, :, h].reshape(21, 3, n)[:, :2, :].transpose(2, 0, 1).copy()  # (n,21,2)
        lm[..., 0] *= BILD_PX[0]
        lm[..., 1] *= BILD_PX[1]
        t = np.arange(n) / fs
        mitte = lm[:, analyse.HANDMITTE_PUNKTE, :].mean(axis=1)
        laenge = float(np.nanmedian(np.linalg.norm(lm[:, 0] - lm[:, 12], axis=1)))

        sp_abs = unsere(t, lm[:, 12], laenge)
        sp_rel = unsere(t, lm[:, 12] - mitte, laenge)
        hm = unsere(t, mitte, laenge)

        lab = [str(c) for c in oc["ch_label"]]
        ocr = np.asarray(oc["raw"], float).T
        ach = lambda p: ocr[:, [lab.index(f"{p}{a}") for a in "xyz"]]
        f_oc_abs, db_oc_abs = referenz_frequenz(ach(12), fs_oc)
        f_oc_rel, db_oc_rel = referenz_frequenz(ach(12) - (ach(0) + ach(9)) / 2, fs_oc)
        iml = [str(c) for c in im["ch_label"]]
        imr = np.asarray(im["raw"], float).T
        f_im, db_im = referenz_frequenz(imr[:, [iml.index(c) for c in ("accelx", "accely", "accelz")]], fs_im)

        zeilen.append({
            "id": sid, "zustand": "Ruhe" if info[sid]["tremor_condition"] == "rest" else "Halten",
            "diagnose": info[sid]["diagnosis"], "tetras": info[sid]["TETRAS"],
            "seite": info[sid]["Side"], "hand_label": str(mp["hand_label"][h]),
            "fs_meta": fs_meta, "dauer_video_s": n / fs, "dauer_omc_s": dauer_oc,
            "dauer_imu_s": imr.shape[0] / fs_im,
            "anteil_fehlend": float(np.isnan(lm).any(axis=(1, 2)).mean()),
            "ref_omc_abs": f_oc_abs, "ref_omc_abs_db": db_oc_abs,
            "ref_omc_rel": f_oc_rel, "ref_omc_rel_db": db_oc_rel,
            "ref_imu": f_im, "ref_imu_db": db_im,
            "kiel_omc": float(kiel[sid]["mocap_raw_freq"]), "kiel_imu": float(kiel[sid]["imu_raw_freq"]),
            "kiel_mp": float(kiel[sid]["mp_raw_freq"]),
            **{f"spitze_{k}": v for k, v in sp_abs.items()},
            **{f"finger_{k}": v for k, v in sp_rel.items()},
            **{f"mitte_{k}": v for k, v in hm.items()},
        })
    return zeilen


def zusammenfassung(zeilen, unser: str, ref: str, nur_klar: bool = False) -> str:
    teile = []
    for gruppe in ("Ruhe", "Halten", None):
        z = [r for r in zeilen if gruppe is None or r["zustand"] == gruppe]
        if nur_klar:
            z = [r for r in z if r[f"{unser}_klar"]]
        d = np.array([abs(r[f"{unser}_f"] - r[ref]) for r in z if r[f"{unser}_f"] is not None])
        name = gruppe or "alle"
        if len(d) == 0:
            teile.append(f"{name}: –")
            continue
        teile.append(f"{name} (n={len(d)}): Median {np.median(d):.2f} Hz, "
                     f"≤ {TOLERANZ_HZ} Hz {np.mean(d <= TOLERANZ_HZ) * 100:.0f} %")
    return "; ".join(teile)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("daten", nargs="?", default=str(Path.home() / "Tremor/validierung/kiel"))
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()
    zeilen = auswerten(Path(a.daten).expanduser())
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(zeilen[0]))
            w.writeheader()
            w.writerows(zeilen)
    ja = lambda b: "nein" if b else "**ja**"
    print("| ID | Zustand | Diag. | TETRAS | Ref. OMC Spitze | Ref. IMU | Kiel OMC | "
          "unsere Spitze abs. | Δ | kein klarer Gipfel | unser Finger rel. | Ref. OMC rel. | Δ | kein klarer Gipfel | Handmitte | fehlend |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in zeilen:
        d1 = abs(r["spitze_f"] - r["ref_omc_abs"])
        d2 = abs(r["finger_f"] - r["ref_omc_rel"])
        print(f"| {r['id']} | {r['zustand']} | {r['diagnose']} | {r['tetras']} | "
              f"{r['ref_omc_abs']:.2f} ({r['ref_omc_abs_db']:.0f} dB) | {r['ref_imu']:.2f} | {r['kiel_omc']:.1f} | "
              f"{r['spitze_f']:.2f} | {d1:.2f} | {ja(r['spitze_klar'])} | "
              f"{r['finger_f']:.2f} | {r['ref_omc_rel']:.2f} | {d2:.2f} | {ja(r['finger_klar'])} | "
              f"{r['mitte_f']:.2f}{'' if r['mitte_klar'] else '*'} | {r['anteil_fehlend'] * 100:.0f} % |")
    print()
    for unser, ref, txt in (("spitze", "ref_omc_abs", "Spitze abs. vs OMC Spitze"),
                            ("spitze", "ref_imu", "Spitze abs. vs IMU"),
                            ("finger", "ref_omc_rel", "Finger rel. vs OMC rel."),
                            ("finger", "ref_omc_abs", "Finger rel. vs OMC Spitze abs."),
                            ("mitte", "ref_imu", "Handmitte vs IMU")):
        print(f"- {txt}: {zusammenfassung(zeilen, unser, ref)}")
        print(f"  - nur klare Gipfel: {zusammenfassung(zeilen, unser, ref, True)}")
    d = np.array([abs(r["ref_omc_abs"] - r["kiel_omc"]) for r in zeilen])
    e = np.array([abs(r["ref_omc_abs"] - r["ref_imu"]) for r in zeilen])
    print(f"- Kontrolle Referenz: unsere OMC-Auswertung vs Kiel-OMC-Wert Median {np.median(d):.2f} Hz "
          f"(max {d.max():.2f}); OMC vs IMU Median {np.median(e):.2f} Hz (max {e.max():.2f})")
    print("- Metadaten fs≠120: " + ", ".join(f"{r['id']} ({r['fs_meta']:.0f})" for r in zeilen if r["fs_meta"] != 120)
          + "; Dauern Video/OMC/IMU [s]: " + ", ".join(
              f"{r['id']} {r['dauer_video_s']:.1f}/{r['dauer_omc_s']:.1f}/{r['dauer_imu_s']:.1f}" for r in zeilen))


if __name__ == "__main__":
    main()
