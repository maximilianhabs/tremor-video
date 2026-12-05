"""Spektralanalyse der Handbahnen -- rein numerisch, ohne Video-Abhaengigkeit.

Eingabe sind Zeitstempel (Sekunden) und Bahnen in Pixeln, Ausgabe Kennwerte
(JSON-tauglich) und Kurven (Arrays fuer den Bericht).

Ablauf je Signal:
  kurze Luecken fuellen -> ggf. auf gleichmaessiges Raster -> Abschnitte ohne
  Luecke -> Bandpass 1-30 Hz -> Projektion auf die Hauptrichtung (aus 3-25 Hz) -> Welch und
  Periodogramm -> Gipfel -> Konzentration, Amplitude, Zyklushistogramm,
  Spektrogramm.

Reihenfolge Filter/Projektion: Beides ist linear und vertauschbar. Die
Hauptrichtung wird aus der *gefilterten* Bahn bestimmt (SVD), damit langsames
Wegdriften die Richtung nicht dominiert.
"""

from __future__ import annotations

import warnings

import numpy as np
from scipy import signal

from kamera import kompensiere

# --- Parameter ---------------------------------------------------------------
BANDPASS = (1.0, 30.0)          # Hz, Filter fuer Spektrum und Zeitverlauf
RICHTUNG_BAND = (3.0, 25.0)     # Hz, nur daraus wird die Hauptrichtung bestimmt
HAUPT_BEREICH = (3.0, 25.0)     # Hz, Tremorband (Kamera-RMS, Nebengipfel, Konzentration)
SUCH_BEREICH = (2.0, 25.0)      # Hz, Suche des Hauptgipfels; unter HAUPT_BEREICH[0] zaehlt ein
                                # Gipfel nur mit Ueberhoehung >= UEBERHOEHUNG_MIN_DB.
                                # 05.12.2026: Suche erst ab 3,0 Hz meldete einen 3,0-Hz-Tremor
                                # (Metronom-Video, Tonspur 3,00 Hz) als Oberwelle 6,0 Hz, weil der
                                # Gipfel auf dem Randpunkt lag; dort 11,8-15,4 dB Ueberhoehung.
                                # Armschwanken der drei Videos vom 04.12.2026 unter 3 Hz: hoechstens
                                # 5,2 dB (1,9 Hz), bleibt also abgewiesen. Unter 2 Hz kein 1/f-Fit.
LUECKE_MAX_S = 0.05             # kuerzere NaN-Luecken werden linear gefuellt
FEHLEND_GRENZE = 0.20           # darueber: nicht verwertbar
MIN_ABSCHNITT_S = 1.0           # kuerzere zusammenhaengende Stuecke zaehlen nicht
WELCH_FENSTER_S = 4.0
NEBEN_SCHWELLE = 0.10           # Leistung relativ zum Hauptgipfel
NEBEN_ABSTAND_HZ = 0.5
FIT_BEREICH = (2.0, 25.0)       # Hz, Bereich des 1/f-Hintergrund-Fits
UEBERHOEHUNG_MIN_DB = 6.0       # darunter: "kein klarer Tremorgipfel"; auch Nebengipfel-Minimum
SNR_MIN_DB = 10.0               # Gipfel ueber Rauschboden 18-30 Hz; darunter ebenfalls "kein klarer Gipfel".
                                # 04.12.2026: echte Tremorgipfel 12,8-29,8 dB, Scheingipfel 19-24 Hz bei 3-6 dB
GLAETTUNG_HZ = 0.5              # Boxcar auf dem Welch-Spektrum fuer Hintergrund/Ueberhoehung
UEBERHOEHUNG_DECKEL_DB = 40.0   # darueber zaehlt nur noch die Leistung (Hintergrund bedeutungslos)
GIPFEL_VERFEINERUNG_HZ = 0.6    # Periodogramm-Gipfel nur nahe dem Welch-Gipfel suchen
EXPONENT_GRENZEN = (-2.0, 8.0)  # plausibler Hintergrund-Exponent b, sonst Fallback konstant
RAUSCH_BEREICH = (18.0, 30.0)   # Hz, mittlere PSD = Rauschboden-Proxy
SPRUNG_ANTEIL = 0.03            # Bild-zu-Bild-Sprung in Handlaengen -> Ausreisser
MEDIAN_FENSTER_S = 0.05         # gleitender Median fuer die Abweichungspruefung
MAD_FAKTOR = 6.0
AUSREISSER_MIN_PX = 0.5         # Untergrenze der Abweichungsschwelle (px)
AUSREISSER_WARN = 0.05          # Anteil entfernter Bilder, ab dem gewarnt wird
KAMERA_WARN_VERHAELTNIS = 0.30  # Kamera-RMS / Hand-RMS im Tremorband
OBERWELLE_TOL_HZ = 0.3
KONZENTRATION_MIN = 0.20        # darunter: "kein klarer Tremorgipfel"
JITTER_GRENZE = 0.01
FPS_MIN = 100.0
BAND_RAND_HZ = 0.5              # Hauptgipfel naeher als das an SUCH_BEREICH: Warnung

HANDMITTE_PUNKTE = (0, 5, 9, 13, 17)
FINGER = {"Daumen": 4, "Zeigefinger": 8, "Mittelfinger": 12,
          "Ringfinger": 16, "Kleiner Finger": 20}
HAENDE = ("links", "rechts")


# --- Zeit und Luecken --------------------------------------------------------
def zeitraster_pruefen(t: np.ndarray) -> dict:
    """Median-Abstand, Jitter (Streuung/Median) und Ausreisser der Zeitstempel."""
    dt = np.diff(np.asarray(t, float))
    med = float(np.median(dt))
    jitter = float(np.std(dt) / med)
    return {"dt_median": med, "fs": 1.0 / med, "jitter": jitter,
            "ausreisser": int(np.sum(np.abs(dt - med) > 0.25 * med)),
            "konstant": jitter < JITTER_GRENZE}


def luecken_fuellen(t: np.ndarray, y: np.ndarray, max_dauer: float = LUECKE_MAX_S):
    """Kurze NaN-Luecken (<= max_dauer s) linear fuellen.

    Randluecken (Anfang/Ende) bleiben NaN, ebenso laengere Luecken.
    Rueckgabe: (gefuelltes Feld, Anzahl gefuellter Werte).
    """
    t = np.asarray(t, float)
    y = np.array(y, float)
    nan = np.isnan(y)
    if not nan.any():
        return y, 0
    dt = float(np.median(np.diff(t)))
    d = np.diff(np.concatenate(([0], nan.astype(int), [0])))
    anfaenge, enden = np.flatnonzero(d == 1), np.flatnonzero(d == -1)  # Ende exklusiv
    gefuellt = 0
    for a, e in zip(anfaenge, enden):
        if a == 0 or e == len(y):
            continue
        if (e - a) * dt <= max_dauer + 1e-9:
            y[a:e] = np.interp(t[a:e], [t[a - 1], t[e]], [y[a - 1], y[e]])
            gefuellt += e - a
    return y, gefuellt


def auf_raster(t: np.ndarray, werte: np.ndarray, fs: float):
    """Auf gleichmaessiges Raster mit Rate fs umrechnen (lineare Interpolation).

    NaN bleibt erhalten: Rasterpunkte, deren Nachbarintervall ein NaN beruehrt,
    werden NaN. `werte` hat die Form (n, k).
    """
    n = int(np.floor((t[-1] - t[0]) * fs)) + 1
    tg = t[0] + np.arange(n) / fs
    aus = np.full((n, werte.shape[1]), np.nan)
    for j in range(werte.shape[1]):
        nan = np.isnan(werte[:, j])
        if (~nan).sum() < 2:
            continue
        aus[:, j] = np.interp(tg, t[~nan], werte[~nan, j])
        aus[np.interp(tg, t, nan.astype(float)) > 0, j] = np.nan
    return tg, aus


def abschnitte(gueltig: np.ndarray, min_laenge: int):
    """Zusammenhaengende True-Stuecke der Mindestlaenge als (start, ende exklusiv)."""
    d = np.diff(np.concatenate(([0], gueltig.astype(int), [0])))
    return [(int(a), int(e)) for a, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1))
            if e - a >= min_laenge]


def bandpass(y: np.ndarray, fs: float, lo: float = BANDPASS[0], hi: float = BANDPASS[1]):
    hi = min(hi, 0.45 * fs)
    if hi <= lo:
        raise ValueError(f"Abtastrate {fs:.1f} Hz zu niedrig fuer Bandpass")
    sos = signal.butter(4, [lo, hi], btype="band", fs=fs, output="sos")
    return signal.sosfiltfilt(sos, y, axis=0)


# --- Ausreisser --------------------------------------------------------------
def ausreisser_entfernen(t: np.ndarray, xy: np.ndarray, handlaenge_px: float | None = None):
    """Tracking-Spruenge in einer 2D-Bahn (n, 2) auf NaN setzen.

    1. Sprung: Verschiebung zum letzten guten Bild > SPRUNG_ANTEIL * Handlaenge
       (bei 120 fps physiologisch nicht moeglich). Die Schwelle waechst mit der
       Zahl der Bilder seit dem letzten guten, damit ein dauerhafter Versatz
       nach kurzer Zeit wieder aufsetzt und ein Einzelsprung nur das eine
       Bild kostet. Entfaellt ohne Handlaenge.
    2. Abweichung vom gleitenden Median (Fenster ~50 ms) > MAD_FAKTOR robuste
       Sigma (MAD*1,4826 je Achse), mindestens 3 x P90 der Abweichungen
       (glatte Bahnen) und AUSREISSER_MIN_PX.

    Rueckgabe: (neue Bahn, bool-Maske der entfernten Bilder). Schon fehlende
    Bilder zaehlen nicht als entfernt.
    """
    xy = np.array(xy, float)
    n = len(xy)
    gueltig0 = ~np.isnan(xy).any(axis=1)
    bad = np.zeros(n, bool)
    if gueltig0.sum() < 8:
        return xy, bad

    if handlaenge_px and handlaenge_px > 0:
        schritt = SPRUNG_ANTEIL * handlaenge_px
        letzte, seit = None, 1
        for i in range(n):
            if not gueltig0[i]:
                seit += 1
                continue
            if letzte is None:
                letzte, seit = xy[i], 1
                continue
            if np.hypot(*(xy[i] - letzte)) > schritt * seit:
                bad[i] = True
                seit += 1
            else:
                letzte, seit = xy[i], 1

    t = np.asarray(t, float)
    fs = 1.0 / float(np.median(np.diff(t)))
    w = max(5, int(round(MEDIAN_FENSTER_S * fs)) | 1)
    arr = xy.copy()
    arr[bad] = np.nan
    pad = np.pad(arr, ((w // 2, w // 2), (0, 0)), mode="edge")
    fenster = np.lib.stride_tricks.sliding_window_view(pad, w, axis=0)   # (n, 2, w)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(fenster, axis=2)
        dev = arr - med
        mad = 1.4826 * np.nanmedian(np.abs(dev), axis=0)
        p90 = np.nanpercentile(np.abs(dev), 90, axis=0)
    # Der MAD allein versagt bei glatten Bahnen: Auf monotonen Stuecken eines
    # Tremors ist der Median des Fensters der Mittelwert selbst, die Abweichung
    # also exakt 0, der MAD damit 0 und jeder echte Tremor "Ausreisser".
    # Deshalb zusaetzlich 3 x das 90-%-Perzentil (bei Rauschen < 6 x MAD, dort
    # gilt die MAD-Regel; traegt bis ~10 % Ausreisseranteil).
    schwelle = np.maximum.reduce([MAD_FAKTOR * np.nan_to_num(mad), 3.0 * np.nan_to_num(p90),
                                  np.full(2, AUSREISSER_MIN_PX)])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        bad |= (np.abs(dev) > schwelle).any(axis=1)
    bad &= gueltig0
    xy[bad] = np.nan
    return xy, bad


# --- Gipfel ------------------------------------------------------------------
def parabel_gipfel(freq: np.ndarray, p: np.ndarray, k: int) -> float:
    """Gipfelfrequenz mit Parabel durch drei Punkte (auf log-Leistung)."""
    a, b, c = np.log(np.maximum(p[k - 1:k + 2], 1e-300))
    nenner = a - 2 * b + c
    delta = 0.0 if nenner >= 0 else float(np.clip(0.5 * (a - c) / nenner, -1, 1))
    return float(freq[k] + delta * (freq[1] - freq[0]))


def hauptgipfel(freq: np.ndarray, p: np.ndarray, bereich=HAUPT_BEREICH):
    """(Frequenz verfeinert, Index) des hoechsten echten Gipfels im Bereich.

    Echter Gipfel = lokales Maximum innerhalb des Bereichs. Ein Maximum am
    Bereichsrand ist meist nur der Auslaeufer des Armschwankens unter 3 Hz
    (an echten Haltevideos am 04.12.2026 gesehen) und kein Tremor. Nur wenn es
    gar kein lokales Maximum gibt, zaehlt das Randmaximum.
    """
    idx = np.flatnonzero((freq >= bereich[0]) & (freq <= bereich[1]))
    innen = idx[1:-1]
    lokal = innen[(p[innen] >= p[innen - 1]) & (p[innen] >= p[innen + 1])]
    kandidaten = lokal if len(lokal) else idx
    k = int(kandidaten[np.argmax(p[kandidaten])])
    k = min(max(k, 1), len(p) - 2)
    return parabel_gipfel(freq, p, k), k


def hintergrund_fit(freq: np.ndarray, p: np.ndarray, bereich=FIT_BEREICH):
    """Aperiodischer Hintergrund log10 P = a - b*log10 f, robust gefittet.

    Iterativ: gewichtet fitten (Gewicht 1/f, damit jede Oktave gleich zaehlt,
    nicht jeder Rasterpunkt), Punkte deutlich ueber dem Fit (> 1,5 robuste
    Sigma, Sigma aus dem MAD *aller* Residuen) ausschliessen, neu fitten.
    Die Sigma-Schaetzung aus allen Punkten verhindert, dass die Schwelle bei
    jedem Durchlauf schrumpft.

    Fallback (konstanter Median-Hintergrund, b = 0), wenn zu wenige Punkte
    vorliegen, der Fit nicht endlich ist oder b ausserhalb EXPONENT_GRENZEN
    liegt (z. B. rauschfreier Sinus: nur Fensterausläufer im Spektrum).

    Rueckgabe: (Hintergrund als lineare Leistung auf dem ganzen freq-Raster,
    b, Art "fit" oder "fallback").
    """
    freq = np.asarray(freq, float)
    p = np.maximum(np.asarray(p, float), 1e-300)
    m = (freq >= bereich[0]) & (freq <= bereich[1])
    lf, lp = np.log10(freq[m]), np.log10(p[m])
    f_clip = np.maximum(freq, 1e-3)

    def konstant():
        niveau = float(np.median(lp)) if len(lp) else -300.0
        return np.full(len(freq), 10.0 ** niveau), 0.0, "fallback"

    if len(lp) < 20:
        return konstant()
    w = np.sqrt(1.0 / freq[m])
    keep = np.ones(len(lp), bool)
    koef = None
    for _ in range(12):
        if keep.sum() < max(10, int(0.3 * len(lp))):
            return konstant()
        koef = np.polyfit(lf[keep], lp[keep], 1, w=w[keep])
        res = lp - np.polyval(koef, lf)
        med = np.median(res)
        sigma = max(1.4826 * np.median(np.abs(res - med)), 0.02)   # Dekaden
        neu = res <= med + 1.5 * sigma
        if np.array_equal(neu, keep):
            break
        keep = neu
    if koef is None or not np.all(np.isfinite(koef)):
        return konstant()
    b = float(-koef[0])
    if not (EXPONENT_GRENZEN[0] <= b <= EXPONENT_GRENZEN[1]):
        return konstant()
    bg = 10.0 ** (koef[1] - b * np.log10(f_clip))
    return bg, b, "fit"


def _bester(p, bg, kand) -> int:
    """Index mit der groessten Ueberhoehung P/Hintergrund, die Ueberhoehung bei
    UEBERHOEHUNG_DECKEL_DB gedeckelt; unter den gedeckelten entscheidet die Leistung.

    Hintergrund: Bei rauschfreien Signalen besteht der "Hintergrund" nur aus
    Fensterauslaeufern der Gipfel selbst. Ohne Deckel haette dann der
    schwaechere, weiter entfernte Gipfel die groessere "Ueberhoehung".
    """
    ue_db = 10 * np.log10(np.maximum(p[kand], 1e-300) / np.maximum(bg[kand], 1e-300))
    schluessel = np.minimum(ue_db, UEBERHOEHUNG_DECKEL_DB)
    return int(kand[np.lexsort((p[kand], schluessel))[-1]])


def glaetten(freq: np.ndarray, p: np.ndarray, breite_hz: float = GLAETTUNG_HZ) -> np.ndarray:
    """Gleitender Mittelwert (Boxcar) ueber breite_hz; Rand durch Normierung korrigiert."""
    df = float(freq[1] - freq[0])
    w = max(1, int(round(breite_hz / df)) | 1)
    if w == 1:
        return np.asarray(p, float)
    k = np.ones(w)
    return np.convolve(p, k, mode="same") / np.convolve(np.ones(len(p)), k, mode="same")


def gipfel_ueberhoehung(freq: np.ndarray, p: np.ndarray, bg: np.ndarray, bereich=SUCH_BEREICH):
    """(Frequenz verfeinert, Index, Ueberhoehung in dB) des Gipfels mit der groessten Ueberhoehung P/Hintergrund.

    Kandidaten sind lokale Maxima innerhalb des Bereichs (ein Rand-Anstieg ist
    kein Gipfel). Unter HAUPT_BEREICH[0] (3 Hz) zaehlt ein lokales Maximum nur
    mit Ueberhoehung >= UEBERHOEHUNG_MIN_DB: Dort liegen die Auslaeufer des
    Armschwankens, die als Gipfel nicht in Frage kommen (Beleg bei SUCH_BEREICH).
    Gibt es keinen Kandidaten, zaehlen alle Punkte im Bereich ab 3 Hz.
    """
    idx = np.flatnonzero((freq >= bereich[0]) & (freq <= bereich[1]))
    innen = idx[1:-1]
    lokal = innen[(p[innen] >= p[innen - 1]) & (p[innen] >= p[innen + 1])]
    faktor = 10 ** (UEBERHOEHUNG_MIN_DB / 10)
    langsam = freq[lokal] < HAUPT_BEREICH[0]
    lokal = lokal[~langsam | (p[lokal] >= faktor * bg[lokal])]
    rest = idx[freq[idx] >= HAUPT_BEREICH[0]]
    kand = lokal if len(lokal) else (rest if len(rest) else idx)
    k = _bester(p, bg, kand)
    k = min(max(k, 1), len(p) - 2)
    db = float(10 * np.log10(max(p[k], 1e-300) / max(bg[k], 1e-300)))
    return parabel_gipfel(freq, p, k), k, db


def verfeinere_gipfel(freq, p, bg, f_ziel: float, halbbreite=GIPFEL_VERFEINERUNG_HZ,
                      bereich=SUCH_BEREICH) -> float:
    """Gipfel im feineren Periodogramm nahe f_ziel (groesste Ueberhoehung), sonst f_ziel."""
    idx = np.flatnonzero((np.abs(freq - f_ziel) <= halbbreite)
                         & (freq >= bereich[0]) & (freq <= bereich[1]))
    innen = idx[1:-1] if len(idx) > 2 else idx[:0]
    if len(innen) == 0:
        return float(f_ziel)
    lokal = innen[(p[innen] >= p[innen - 1]) & (p[innen] >= p[innen + 1])]
    if len(lokal) == 0:
        return float(f_ziel)
    return parabel_gipfel(freq, p, _bester(p, bg, lokal))


def klassifiziere(f: float, f0: float, tol: float = OBERWELLE_TOL_HZ) -> tuple[str, str]:
    """(Code, Text): Oberwelle 2f0/3f0, Subharmonische f0/2 oder eigenstaendig."""
    for n in (2, 3):
        if abs(f - n * f0) <= tol:
            return "oberwelle", f"Oberwelle ({n}·f0)"
    if abs(f - f0 / 2) <= tol:
        return "subharmonische", "Subharmonische (f0/2)"
    return "eigenstaendig", "eigenständig"


def nebengipfel(freq, p, bg, f0, f_haupt_welch, p_haupt, schwelle=NEBEN_SCHWELLE,
                min_abstand=NEBEN_ABSTAND_HZ) -> list[dict]:
    """Weitere Gipfel im Welch-Spektrum (3-25 Hz).

    Kriterien: Ueberhoehung ueber dem 1/f-Hintergrund >= UEBERHOEHUNG_MIN_DB
    (ersetzt den frueheren Median-Boden), Leistung >= schwelle * Hauptgipfel
    und 5 % des Hauptgipfels an Prominenz, damit Rauschwelligkeit und
    Bandrand nicht als Gipfel zaehlen.
    """
    df = freq[1] - freq[0]
    maske = (freq >= HAUPT_BEREICH[0]) & (freq <= HAUPT_BEREICH[1])
    ofs = int(np.flatnonzero(maske)[0])
    faktor = 10 ** (UEBERHOEHUNG_MIN_DB / 10)
    pk, _ = signal.find_peaks(p[maske], height=schwelle * p_haupt,
                              prominence=0.05 * p_haupt,
                              distance=max(1, int(round(min_abstand / df))))
    erg = []
    for k in pk + ofs:
        if k < 1 or k > len(p) - 2:
            continue
        if p[k] < faktor * bg[k]:
            continue
        f = parabel_gipfel(freq, p, k)
        if abs(f - f_haupt_welch) < min_abstand:
            continue
        code, text = klassifiziere(f, f0)
        erg.append({"frequenz_hz": f, "relative_leistung": float(p[k] / p_haupt),
                    "ueberhoehung_db": float(10 * np.log10(p[k] / bg[k])),
                    "typ": code, "art": text})
    return sorted(erg, key=lambda g: -g["relative_leistung"])


# --- Spektren ----------------------------------------------------------------
def _spektren(segmente: list[np.ndarray], fs: float):
    """Welch und Periodogramm ueber alle Abschnitte, nach Laenge gewichtet.

    Alle Abschnitte teilen sich dasselbe Frequenzraster (Zero-Padding), auch
    kuerzere als das 4-s-Fenster.
    """
    ziel = int(round(WELCH_FENSTER_S * fs))
    nfft_w = 4 * ziel
    nfft_p = int(2 ** np.ceil(np.log2(8 * max(len(s) for s in segmente))))
    gew = np.array([len(s) for s in segmente], float)
    gew /= gew.sum()
    pw = pp = 0.0
    for g, s in zip(gew, segmente):
        nper = min(ziel, len(s))
        fw, w = signal.welch(s, fs, window="hann", nperseg=nper,
                             noverlap=nper // 2, nfft=nfft_w, detrend="constant")
        fp, q = signal.periodogram(s, fs, window="hann", nfft=nfft_p, detrend="constant")
        pw = pw + g * w
        pp = pp + g * q
    return fw, pw, fp, pp


def zyklusfrequenzen(t: np.ndarray, y: np.ndarray, segs, bereich=SUCH_BEREICH) -> np.ndarray:
    """Frequenz je Zyklus aus aufsteigenden Nulldurchgaengen (linear interpoliert)."""
    out = []
    for a, e in segs:
        tt, yy = t[a:e], y[a:e]
        i = np.flatnonzero((yy[:-1] < 0) & (yy[1:] >= 0))
        if len(i) < 2:
            continue
        tc = tt[i] - yy[i] * (tt[i + 1] - tt[i]) / (yy[i + 1] - yy[i])
        out.append(1.0 / np.diff(tc))
    if not out:
        return np.array([])
    f = np.concatenate(out)
    return f[(f >= bereich[0]) & (f <= bereich[1])]


def _histogramm_kennwerte(f: np.ndarray) -> dict:
    if len(f) < 3:
        return {"n_zyklen": int(len(f)), "median_hz": None, "iqr_hz": None,
                "q25_hz": None, "q75_hz": None, "variationskoeffizient": None}
    q25, med, q75 = np.percentile(f, [25, 50, 75])
    return {"n_zyklen": int(len(f)), "median_hz": float(med), "iqr_hz": float(q75 - q25),
            "q25_hz": float(q25), "q75_hz": float(q75),
            "variationskoeffizient": float(np.std(f) / np.mean(f))}


# --- Ein Signal --------------------------------------------------------------
def analysiere_signal(t, xy, handlaenge_px: float | None = None) -> dict:
    """Ein 2D-Signal (n, 2) in Pixeln komplett auswerten.

    Rueckgabe {"kennwerte": {...JSON-tauglich...}, "kurven": {...Arrays...} oder None}.
    """
    t = np.asarray(t, float)
    xy = np.array(xy, float)
    zeit = zeitraster_pruefen(t)
    fs = zeit["fs"]
    warn: list[str] = []

    zeile_fehlt = np.isnan(xy).any(axis=1)
    xy[zeile_fehlt] = np.nan
    fehlend_roh = float(zeile_fehlt.mean())

    # Ausreisser (Tracking-Spruenge) raus, danach die uebliche Luckenfuellung.
    xy, ausreisser = ausreisser_entfernen(t, xy, handlaenge_px)
    n_gueltig_roh = int((~zeile_fehlt).sum())
    anteil_ausreisser = float(ausreisser.sum() / n_gueltig_roh) if n_gueltig_roh else 0.0

    gefuellt = 0
    for j in range(2):
        xy[:, j], g = luecken_fuellen(t, xy[:, j])
        gefuellt = max(gefuellt, g)
    if not zeit["konstant"]:
        t, xy = auf_raster(t, xy, fs)
        warn.append(f"Zeitstempel ungleichmäßig (Jitter {zeit['jitter']*100:.1f} %): "
                    f"auf gleichmäßiges Raster mit {fs:.1f} Hz umgerechnet")
    gueltig = ~np.isnan(xy).any(axis=1)
    fehlend = float(1 - gueltig.mean())

    kenn = {
        "verwertbar": True,
        "anteil_fehlend_roh": fehlend_roh,
        "anteil_fehlend": fehlend,
        "n_luecken_gefuellt": int(gefuellt),
        "ausreisser_entfernt_anteil": anteil_ausreisser,
        "ausreisser_entfernt_n": int(ausreisser.sum()),
        "zeit": {"fs_hz": fs, "jitter": zeit["jitter"], "ausreisser": zeit["ausreisser"],
                 "auf_raster_umgerechnet": not zeit["konstant"],
                 "dauer_s": float(t[-1] - t[0])},
        "f0_hz": None, "f0_welch_hz": None, "f0_roh_hz": None, "nebenfrequenzen": [],
        "ueberhoehung_db": None, "hintergrund_exponent": None, "hintergrund_art": None,
        "rauschboden_psd": None, "snr_db": None,
        "konzentration_anteil": None,
        "amplitude": {"rms_px": None, "pp_px": None,
                      "rms_prozent_handlaenge": None, "pp_prozent_handlaenge": None},
        "histogramm": _histogramm_kennwerte(np.array([])),
        "warnungen": warn,
    }

    if fs < FPS_MIN:
        warn.append(f"Bildrate nur {fs:.0f} fps (< {FPS_MIN:.0f}): Frequenzen oberhalb "
                    f"~{fs/4:.0f} Hz nicht belastbar")
    if anteil_ausreisser > FEHLEND_GRENZE:
        kenn["verwertbar"] = False
        warn.append(f"{anteil_ausreisser*100:.0f} % der Bilder als Tracking-Sprung entfernt "
                    "(> 20 %): nicht verwertbar")
    elif anteil_ausreisser >= AUSREISSER_WARN:
        warn.append(f"{anteil_ausreisser*100:.1f} % der Bilder als Tracking-Sprung entfernt "
                    f"(≥ {AUSREISSER_WARN*100:.0f} %): Signal unsicher")
    if fehlend_roh > FEHLEND_GRENZE:
        kenn["verwertbar"] = False
        warn.append(f"{fehlend_roh*100:.0f} % der Bilder ohne Erkennung (> 20 %): nicht verwertbar")
    elif fehlend_roh > 0.05:
        warn.append(f"{fehlend_roh*100:.0f} % der Bilder ohne Erkennung")

    segs = abschnitte(gueltig, max(int(round(MIN_ABSCHNITT_S * fs)), 30))
    if not segs:
        kenn["verwertbar"] = False
        warn.append("Kein zusammenhängender Abschnitt ≥ 1 s: keine Spektralanalyse möglich")
        return {"kennwerte": kenn, "kurven": None}

    # Bandpass je Abschnitt, dann gemeinsame Hauptrichtung.
    gef = np.full_like(xy, np.nan)
    for a, e in segs:
        gef[a:e] = bandpass(xy[a:e], fs)
    ok = ~np.isnan(gef).any(axis=1)
    # Richtung nur aus dem Tremorband: sonst bestimmt das langsame Absinken des
    # Arms (1-3 Hz, an Haltevideos dominant) die Projektionsachse. Ein harter
    # Hochpass bei 2,5 Hz statt dessen erzeugt kurz oberhalb einen Scheingipfel.
    trem = np.full_like(xy, np.nan)
    for a, e in segs:
        trem[a:e] = bandpass(xy[a:e], fs, *RICHTUNG_BAND)
    _, _, vt = np.linalg.svd(trem[ok] - trem[ok].mean(0), full_matrices=False)
    y = np.full(len(t), np.nan)
    y[ok] = gef[ok] @ vt[0]

    teile = [y[a:e] for a, e in segs]
    freq_w, psd_w, freq_p, psd_p = _spektren(teile, fs)

    # Hintergrund (1/f) in beiden Spektren, Gipfel nach Ueberhoehung. Der
    # Welch-Gipfel traegt die Ueberhoehung (stabil); das feinere Periodogramm
    # verfeinert nur die Frequenz nahe diesem Gipfel. f0_roh = alter Argmax.
    psd_g = glaetten(freq_w, psd_w)
    bg_w, b_w, art_w = hintergrund_fit(freq_w, psd_g)
    bg_p, _, _ = hintergrund_fit(freq_p, glaetten(freq_p, psd_p))
    f_w, k_w, ue_db = gipfel_ueberhoehung(freq_w, psd_g, bg_w)
    f0 = verfeinere_gipfel(freq_p, psd_p, bg_p, f_w)
    f0_roh, _ = hauptgipfel(freq_p, psd_p)
    kenn["f0_hz"], kenn["f0_welch_hz"], kenn["f0_roh_hz"] = f0, f_w, f0_roh
    kenn["ueberhoehung_db"], kenn["hintergrund_exponent"] = ue_db, b_w
    kenn["hintergrund_art"] = art_w
    boden = (freq_w >= RAUSCH_BEREICH[0]) & (freq_w <= RAUSCH_BEREICH[1])
    if boden.any():
        pb = float(np.mean(psd_w[boden]))
        kenn["rauschboden_psd"] = pb
        kenn["snr_db"] = float(10 * np.log10(max(psd_g[k_w], 1e-300) / max(pb, 1e-300)))
    # Bezug 3-25 Hz; liegt f0 - 1 Hz darunter, beginnt er bei f0 - 1 Hz (hoechstens ab 2 Hz).
    tot_lo = max(SUCH_BEREICH[0], min(HAUPT_BEREICH[0], f0 - 1))
    tot = (freq_w >= tot_lo) & (freq_w <= HAUPT_BEREICH[1])
    band = tot & (freq_w >= f0 - 1) & (freq_w <= f0 + 1)
    ges = float(psd_w[tot].sum())
    konz = float(psd_w[band].sum() / ges) if ges > 0 else 0.0
    kenn["konzentration_anteil"] = konz
    klar = ue_db >= UEBERHOEHUNG_MIN_DB
    snr = kenn.get("snr_db")
    if klar and snr is not None and snr < SNR_MIN_DB:
        klar = False
        warn.append(f"Gipfel {f0:.2f} Hz nur {snr:.1f} dB über dem Rauschboden 18–30 Hz "
                    f"(< {SNR_MIN_DB:.0f} dB): kein klarer Tremorgipfel")
    kenn["klarer_gipfel"] = bool(klar)
    if klar:      # ohne klaren Hauptgipfel sind Nebengipfel bedeutungslos
        kenn["nebenfrequenzen"] = nebengipfel(freq_w, psd_g, bg_w, f0, f_w, psd_g[k_w])
    elif ue_db < UEBERHOEHUNG_MIN_DB:
        warn.append(f"Hauptgipfel nur {ue_db:.1f} dB über dem 1/f-Hintergrund "
                    f"(< {UEBERHOEHUNG_MIN_DB:.0f} dB): kein klarer Tremorgipfel")
    if art_w == "fallback":
        warn.append("1/f-Hintergrund-Fit nicht möglich: konstanter Hintergrund (Median) verwendet")
    if min(abs(f0 - SUCH_BEREICH[0]), abs(f0 - SUCH_BEREICH[1])) < BAND_RAND_HZ:
        warn.append(f"Hauptgipfel {f0:.2f} Hz liegt nahe der Bandgrenze "
                    f"({SUCH_BEREICH[0]:.0f}-{SUCH_BEREICH[1]:.0f} Hz)")
    if f0 < HAUPT_BEREICH[0]:
        warn.append(f"Hauptgipfel {f0:.2f} Hz unter {HAUPT_BEREICH[0]:.0f} Hz: Abgrenzung von "
                    "willkürlicher Bewegung und Armschwanken unsicher")

    ys = np.concatenate(teile)
    rms = float(np.sqrt(np.mean(ys ** 2)))
    pp = float(np.percentile(ys, 95) - np.percentile(ys, 5))
    amp = kenn["amplitude"]
    amp["rms_px"], amp["pp_px"] = rms, pp
    if handlaenge_px and handlaenge_px > 0:
        amp["rms_prozent_handlaenge"] = rms / handlaenge_px * 100
        amp["pp_prozent_handlaenge"] = pp / handlaenge_px * 100

    # Zyklen aus einem Schmalband um f0 (f0 +- 2 Hz): Im 1-30-Hz-Signal erzeugen
    # Oberwellen und Rauschen Nulldurchgaenge mitten im Zyklus und verfaelschen
    # Median und Streuung (gemessen: 30 % Oberwelle -> Median 8,6 statt 4,5 Hz).
    y_schmal = np.full(len(t), np.nan)
    for a, e in segs:
        y_schmal[a:e] = bandpass(y[a:e], fs, max(BANDPASS[0], f0 - 2.0), f0 + 2.0)
    zyk = zyklusfrequenzen(t, y_schmal, segs)
    kenn["histogramm"] = _histogramm_kennwerte(zyk)
    kenn["histogramm"]["basis"] = f"Nulldurchgänge im Schmalband {max(BANDPASS[0], f0 - 2.0):.1f}–{f0 + 2.0:.1f} Hz"

    # Spektrogramm des laengsten Abschnitts (~2-s-Fenster).
    a, e = max(segs, key=lambda s: s[1] - s[0])
    spektro = None
    nper = int(round(2.0 * fs))
    if e - a >= nper:
        fsp, tsp, S = signal.spectrogram(y[a:e], fs, window="hann", nperseg=nper,
                                         noverlap=int(nper * 0.875), nfft=4 * nper,
                                         detrend="constant")
        spektro = {"freq": fsp, "t": tsp + t[a], "S": S}

    kurven = {"t": t, "y": y, "abschnitte": segs, "freq_welch": freq_w, "psd_welch": psd_w,
              "freq_periodogramm": freq_p, "psd_periodogramm": psd_p,
              "zyklusfrequenzen": zyk, "spektrogramm": spektro, "fs": fs,
              "hintergrund_welch": bg_w}
    return {"kennwerte": kenn, "kurven": kurven}


# --- Kamera ------------------------------------------------------------------
def rms_tremorband(t, xy, band=HAUPT_BEREICH) -> float | None:
    """RMS einer 2D-Bahn (n, 2) im Band (Betrag beider Achsen), None ohne brauchbaren Abschnitt."""
    t = np.asarray(t, float)
    xy = np.array(xy, float)
    zeit = zeitraster_pruefen(t)
    fs = zeit["fs"]
    if not zeit["konstant"]:
        t, xy = auf_raster(t, xy, fs)
    for j in range(2):
        xy[:, j], _ = luecken_fuellen(t, xy[:, j])
    segs = abschnitte(~np.isnan(xy).any(axis=1), max(int(round(MIN_ABSCHNITT_S * fs)), 30))
    if not segs:
        return None
    teile = [bandpass(xy[a:e], fs, *band) for a, e in segs]
    v = np.concatenate(teile)
    return float(np.sqrt(np.mean(np.sum(v ** 2, axis=1))))


def analysiere_kamera(t, pfad, info: dict | None = None) -> dict:
    """Kennwerte der Kamerabahn (n, 2) in Vollbild-Pixeln.

    RMS im Tremorband 3-25 Hz, Spannweite (max-min je Achse), Kamera-f0 und
    -Ueberhoehung (gleiche Spektralanalyse wie fuer die Hand). `info` (Modus,
    Ausfaelle) wird durchgereicht.
    """
    t = np.asarray(t, float)
    pfad = np.asarray(pfad, float)
    span = np.nanmax(pfad, axis=0) - np.nanmin(pfad, axis=0)
    r = analysiere_signal(t, pfad)
    kk = r["kennwerte"]
    kenn = {"rms_tremorband_px": rms_tremorband(t, pfad),
            "spannweite_px": float(np.max(span)),
            "spannweite_x_px": float(span[0]), "spannweite_y_px": float(span[1]),
            "f0_hz": kk["f0_hz"], "ueberhoehung_db": kk["ueberhoehung_db"],
            "f0_klar": bool(kk["ueberhoehung_db"] is not None
                            and kk["ueberhoehung_db"] >= UEBERHOEHUNG_MIN_DB)}
    kenn.update(info or {})
    kurven = None
    if r["kurven"] is not None:
        k = r["kurven"]
        kurven = {"t": t, "pfad": pfad, "freq_welch": k["freq_welch"],
                  "psd_welch": k["psd_welch"], "hintergrund_welch": k["hintergrund_welch"]}
    return {"kennwerte": kenn, "kurven": kurven}


# --- Hand und Video ----------------------------------------------------------
def analysiere_hand(t, lm, kamera: dict | None = None) -> dict:
    """Eine Hand: lm hat die Form (n, 21, 2) in Pixeln (NaN = nicht erkannt).

    Signale: 'Hand' = Mittel der Punkte 0,5,9,13,17 (absolut, bei Kamerabahn
    um deren Bewegung bereinigt); je Finger Spitze minus Handmitte (relativ,
    von der Kamera unabhaengig, unveraendert).
    `kamera`: {"matrizen": (n, 3, 3), "kennwerte": {...}} aus kamera.py oder None.
    """
    lm = np.asarray(lm, float)
    erkannt = ~np.isnan(lm).any(axis=(1, 2))
    if not erkannt.any():
        return {"kennwerte": {"erkannt": False, "anteil_erkannt": 0.0,
                              "warnungen": ["Hand in keinem Bild erkannt"]},
                "kurven": {}}
    mitte = lm[:, HANDMITTE_PUNKTE, :].mean(axis=1)
    laenge = float(np.nanmedian(np.linalg.norm(lm[:, 0] - lm[:, 12], axis=1)))
    mitte_komp = kompensiere(mitte, kamera["matrizen"]) if kamera else mitte
    ergebnisse = {"Hand": analysiere_signal(t, mitte_komp, laenge)}
    for name, i in FINGER.items():
        ergebnisse[name] = analysiere_signal(t, lm[:, i] - mitte, laenge)

    hk = ergebnisse["Hand"]["kennwerte"]
    hk["kamera_kompensiert"] = bool(kamera)
    if kamera:
        rms_hand = rms_tremorband(t, mitte_komp)
        rms_kam = kamera["kennwerte"].get("rms_tremorband_px")
        hk["kamera_rms_verhaeltnis"] = None
        if rms_hand and rms_kam is not None:
            hk["kamera_rms_verhaeltnis"] = float(rms_kam / rms_hand)
            if rms_kam / rms_hand > KAMERA_WARN_VERHAELTNIS:
                hk["warnungen"].append(
                    f"Kamera nicht ruhig (Kamera-RMS {rms_kam:.2f} px = "
                    f"{rms_kam / rms_hand * 100:.0f} % des Hand-RMS im Band 3–25 Hz, "
                    f"Grenze {KAMERA_WARN_VERHAELTNIS*100:.0f} %): Hand-Werte unsicher")
    return {"kennwerte": {"erkannt": True, "anteil_erkannt": float(erkannt.mean()),
                          "handlaenge_px": laenge,
                          "signale": {k: v["kennwerte"] for k, v in ergebnisse.items()}},
            "kurven": {k: v["kurven"] for k, v in ergebnisse.items()}}


def kohaerenz(kurve_a: dict, kurve_b: dict, f_a: float, f_b: float,
              fenster_s: float = 2.0) -> dict | None:
    """Kohaerenz zweier gefilterter Signale (laengster gemeinsamer Abschnitt >= 2 s).

    Ausgewertet beim naechstliegenden Frequenzpunkt der beiden Hauptfrequenzen.
    Aufloesung ~1/fenster_s (0,5 Hz); der Wert ist ein Mittel ueber mehrere
    Teilfenster, bei kurzen Signalen (10 s) also eine grobe Schaetzung.
    """
    if kurve_a is None or kurve_b is None:
        return None
    ta, ya = kurve_a["t"], kurve_a["y"]
    yb = kurve_b["y"]
    if len(kurve_b["t"]) != len(ta) or not np.allclose(kurve_b["t"], ta):
        nan = np.isnan(yb)
        yneu = np.interp(ta, kurve_b["t"][~nan], yb[~nan])
        yneu[np.interp(ta, kurve_b["t"], nan.astype(float)) > 0] = np.nan
        yb = yneu
    fs = kurve_a["fs"]
    segs = abschnitte(~np.isnan(ya) & ~np.isnan(yb), int(round(2 * fs)))
    if not segs:
        return None
    a, e = max(segs, key=lambda s: s[1] - s[0])
    nper = min(int(round(fenster_s * fs)), (e - a) // 3)
    f, c = signal.coherence(ya[a:e], yb[a:e], fs, window="hann", nperseg=nper,
                            noverlap=nper // 2)
    wert = lambda fx: float(c[np.argmin(np.abs(f - fx))])
    return {"frequenz_a_hz": f_a, "frequenz_b_hz": f_b,
            "kohaerenz_bei_a": wert(f_a), "kohaerenz_bei_b": wert(f_b),
            "dauer_s": float((e - a) / fs), "freq": f, "koh": c}


def analysiere_video(t, punkte, kamera: dict | None = None) -> dict:
    """Beide Haende: punkte hat die Form (n, 2, 21, 2), Index 0 = links, 1 = rechts.

    `kamera` (optional): {"matrizen": (n, 3, 3), "pfad": (n, 2), "info": {...}}
    aus kamera.py. Ohne Kamerabahn bleibt das Hand-Signal unkompensiert.
    """
    kam = None
    if kamera is not None:
        kam = analysiere_kamera(t, kamera["pfad"], kamera.get("info"))
        kam["matrizen"] = kamera["matrizen"]
    haende = {name: analysiere_hand(t, punkte[:, i], kam) for i, name in enumerate(HAENDE)}
    koh = None
    if all(h["kennwerte"]["erkannt"] for h in haende.values()):
        ks = [h["kennwerte"]["signale"]["Hand"] for h in haende.values()]
        if all(k["f0_hz"] is not None for k in ks):
            koh = kohaerenz(haende["links"]["kurven"]["Hand"], haende["rechts"]["kurven"]["Hand"],
                            ks[0]["f0_hz"], ks[1]["f0_hz"])
    return {"haende": haende, "kohaerenz": koh,
            "kamera": None if kam is None else {"kennwerte": kam["kennwerte"],
                                                "kurven": kam["kurven"]}}
