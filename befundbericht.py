#!/usr/bin/env python3
"""Messbericht zur videobasierten Tremoranalyse (eine eigenstaendige HTML-Datei, A4-druckfaehig).

    befundbericht.py                       Standard: ~/Tremor/eingang + ~/Tremor/ergebnisse
    befundbericht.py --wurzel <ordner>     anderer Pipeline-Ordner (eingang/, ergebnisse/)
    befundbericht.py --ausgabe <datei>     Zieldatei statt Messbericht_Tremoranalyse_<Datum>.html

Liest je Video `kennwerte.json`, `landmarken.csv` und `kamerabahn.csv` aus
`ergebnisse/<video>/` und rechnet die Kurven mit den Funktionen aus `analyse.py` nach
(gleiche Pipeline, gleiche Parameter). Neu hinzu kommen nur die Frequenzvariabilitaet
(zeitaufgeloeste Frequenz, Halbwertsbreite, Stabilitaetskategorie) und der Bericht selbst.

Ein Bericht gehoert zu genau einer Person: verschiedene Kuerzel oder Aufnahmetage brechen ab
(--aufnahmen waehlt aus). Standardmaessig enthaelt er keine Fotopixel, nur das Handskelett;
--standbilder bettet auf die Haende zugeschnittene JPEG-Ausschnitte ein (vor Weitergabe ansehen).

Experimentell, kein Medizinprodukt.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import html
import io
import itertools
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

import analyse  # noqa: E402
import sitzung  # noqa: E402
from dateiname import BEDINGUNGEN, parse_dateiname  # noqa: E402

# --- Gestaltung ------------------------------------------------------------------
FARBE_SEITE = {"links": "#257de0", "rechts": "#f47230"}
TEXT, TEXT_LEISE = "#191919", "#666666"
GITTER = "#e6e6e6"
STATUS = {"gut": ("#008a17", "✔", "gut"), "warnung": ("#f2a600", "▲", "Warnung"),
          "kritisch": ("#ec4647", "✖", "kritisch")}
SCHRIFT = '-apple-system, "Helvetica Neue", Arial, sans-serif'
SCHRIFT_MPL = ["Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans"]

SIGNALE = ("Hand", "Daumen", "Zeigefinger", "Mittelfinger", "Ringfinger", "Kleiner Finger")
FINGER = SIGNALE[1:]
KURZ = {"Hand": "Hand", "Daumen": "Dau", "Zeigefinger": "Zei", "Mittelfinger": "Mit",
        "Ringfinger": "Rin", "Kleiner Finger": "Kle"}

# --- Parameter der Frequenzvariabilitaet (vorlaeufige Arbeitsgrenzen, keine Normdaten) ------
VERLAUF_FENSTER_S = 2.0         # gleitendes Fenster
VERLAUF_SCHRITT_S = 0.1
VERLAUF_BAND_HZ = 2.5           # Gipfelsuche f0 +- 2,5 Hz
VERLAUF_MIN_UEBERHOEHUNG_DB = 6.0   # je Fenster, gegen den 1/f-Hintergrund des Fensters
VERLAUF_MIN_FENSTER = 10        # darunter kein Verlauf
FWHM_GLAETTUNG_HZ = 0.25
STARR_SD_HZ, STARR_VK = 0.3, 0.10        # frequenzstarr: SD < 0,3 Hz UND VK < 10 %
VARIABEL_SD_HZ, VARIABEL_VK = 0.7, 0.20  # variabel: SD > 0,7 Hz ODER VK > 20 %
FINGER_UEBEREIN_HZ = 1.0        # klare Fingergipfel nur zusammenfassen, wenn so nah (vorlaeufige Arbeitsgrenze)
ERKENNUNG_WARN = 0.95           # Anteil erkannter Bilder, darunter Qualitaetswarnung
ERKENNUNG_KRITISCH = 0.80
MIN_FINGER_KRITISCH = 3         # weniger klare, verwertbare Fingersignale + keine Auswertbarkeit -> kritisch

# Referenzbaender der Tremorformen: eine Datenstruktur fuer Tremorkarte (bild_karte) und Referenztabelle (Anhang).
# Kern = Arbeitswert dieses Projekts (typische Frequenz, vorlaeufig, ohne Normdaten); Rand = in der Literatur
# beschriebene Streuung (Quellen: QUELLEN). Zitate vom Autor am Original zu pruefen.
@dataclass(frozen=True)
class Form:
    name: str                          # Tabellenname
    karte: str                         # Beschriftung in der Tremorkarte
    kern: tuple[float, float]          # Hz
    rand: tuple[float, float] | None   # Hz, Literaturbereich (None: kein eigener Randbereich)
    frequenz: str                      # Tabellenspalte Frequenz
    auftreten: str
    stabilitaet: str
    unscharf: bool = False             # schraffiert mit gestrichelter Kontur (substanzabhaengig)
    unterzeile: bool = False           # in der Karte eingerueckt unter der Vorzeile


FORMEN = [
    Form("Parkinson", "Parkinson 4–6 (Lit. 4–7)", (4, 6), (4, 7), "Kern 4–6 Hz (Literatur 4–7 Hz)",
         "Ruhe; Wiederauftreten beim Halten nach Latenz", "sehr stabil"),
    Form("Essentiell", "Essentiell 5–9 (Lit. 4–12)", (5, 9), (4, 12), "Kern 5–9 Hz (Literatur 4–12 Hz)",
         "Halten/Aktion, selten Ruhe", "relativ stabil"),
    # Rand nach Vial 2019 ("usually ... between 6 and 11 Hz"); umschliesst den Kern bewusst nicht
    Form("Funktionell", "Funktionell 4–7 (Lit. 6–11, variabel)", (4, 7), (6, 11),
         "Kern 4–7 Hz (Literatur 6–11 Hz), variabel",
         "Frequenz und Amplitude schwanken stark; Entrainment positiv, Distraktion reduziert", "variabel"),
    Form("Gesteigert physiologisch", "Gesteigert physiologisch 8–12", (8, 12), None, "Kern 8–12 Hz",
         "Halten/Aktion, feinschlägig, symmetrisch, kein Ruhetremor", "stabil"),
    Form("Medikamentös/toxisch", "Medikamentös 5–12 (substanzabhängig)", (5, 12), None,
         "Kern 5–12 Hz (substanzabhängig; Spanne nach Hedera et al. 2013)",
         "beidseitiger Haltetremor, oft wie verstärkt physiologisch; dosisabhängig, nicht progredient; "
         "auf die Einzelsubstanz schauen (Beispiel Lithium)",
         "mäßig, teils variabel; Abgrenzung zu gesteigert physiologisch und essentiell schwierig (Medikamentenanamnese)",
         unscharf=True),
    Form("Lithium (Beispiel einer Substanz)", "– Lithium 8–12", (8, 12), None,
         "Kern 8–12 Hz (mittlere Gipfelfrequenz 8,0 Hz, n = 10)",
         "Halte-/Aktionstremor, feinschlägig, oft dosisabhängig; unter Langzeittherapie niedrigere "
         "Gipfelfrequenz möglich (Tyrer et al. 1981)",
         "schwer abgrenzbar von gesteigert physiologischem und essentiellem Tremor; für den Verdacht auf eine "
         "Substanz die substanzspezifische Literatur prüfen (Morgan et al. 2017)", unterzeile=True),
    Form("Dyston", "Dyston 3–7", (3, 7), None, "Kern 3–7 Hz (Literaturrand ausstehend)",
         "positionsabhängig", "häufig unregelmäßig"),
    Form("Neuropathisch", "Neuropathisch 3–6 (Lit. 2,8–6,5)", (3, 6), (2.8, 6.5),
         "Kern 3–6 Hz (Literatur 2,8–6,5 Hz: Bain et al. 1996 2,8–5,5 Hz EMG; Saifee et al. 2013 im Mittel 6 Hz; "
         "Silsby et al. 2023 Zeigefinger 6,5 Hz)",
         "postural", "oft unregelmäßig"),
    # Rand: obere Grenze < 5 Hz nach Bhatia 2018 (ohne Untergrenze), Untergrenze 2 Hz nach Hedera 2013 (dort 2–7 Hz)
    Form("Zerebellär", "Zerebellär 3–4 (Lit. 2–5)", (3, 4), (2, 5),
         "Kern 3–4 Hz (Literatur < 5 Hz nach Bhatia et al. 2018; Untergrenze 2 Hz nach Hedera et al. 2013, "
         "dort 2–7 Hz)",
         "Intention", "stabil"),
    Form("Holmes", "Holmes 2–4 (Lit. 2–5)", (2, 4), (2, 5),
         "Kern 2–4 Hz (Literatur < 5 Hz nach Bhatia et al. 2018; 2–5 Hz nach Hess & Pullman 2012)",
         "Ruhe, Halten und Intention", "mäßig stabil"),
    Form("Orthostatisch", "Orthostatisch 13–18 (nur Stehen)", (13, 18), None, "Kern 13–18 Hz",
         "nur im Stehen (Beine)", "sehr stabil"),
]
KARTE_LEGENDE = "dunkel = Kernbereich (Arbeitswert), hell = Streuung in der Literatur, schraffiert = unscharf"
KARTE_TITEL = "Frequenzbereiche der Tremorformen (Orientierung, kein Befund)"
KARTE_HERKUNFT = ("Kernbereich: Arbeitswert dieses Projekts (typische Frequenz, vorläufig, ohne Normdaten). "
                  "Heller Rand: in der Literatur beschriebene Streuung nach Bhatia et al. 2018, Vial et al. 2019 und "
                  "Hess & Pullman 2012; zerebellär nach Hedera et al. 2013, "
                  "neuropathisch nach Bain et al. 1996, Saifee et al. 2013 und Silsby et al. 2023; medikamentös nach "
                  "Hedera et al. 2013 und Morgan et al. 2017, Lithium nach Çakmaklı et al. 2021 und Tyrer et al. 1981. "
                  "Bereiche überlappen; Orientierung, kein Befund.")
QUELLEN = [
    "Bhatia KP et al. Consensus statement on the classification of tremors. Mov Disord. 2018;33(1):75–87. "
    "doi:10.1002/mds.27121",
    "Vial F, Kassavetis P, Merchant S, Haubenberger D, Hallett M. How to do an electrophysiological study of tremor. "
    "Clin Neurophysiol Pract. 2019;4:134–142.",
    "Morgan JC, Kurek JA, Davis JL, Sethi KD. Insights into pathophysiology from medication-induced tremor. "
    "Tremor Other Hyperkinet Mov. 2017;7:442. doi:10.7916/D8FJ2V9Q",
    "Çakmaklı GY et al. Spectral analysis of lithium tremor. Noro Psikiyatr Ars. 2021;58(4):268–273. "
    "doi:10.29399/npa.27378",
    "Tyrer P, Lee I, Trotter C. Physiological characteristics of tremor after chronic lithium therapy. "
    "Br J Psychiatry. 1981;139:59–61. doi:10.1192/bjp.139.1.59",
    "Hess CW, Pullman SL. Tremor: clinical phenomenology and assessment techniques. Tremor Other Hyperkinet Mov. "
    "2012;2:02. doi:10.5334/tohm.115",
    "Hedera P, Cibulčík F, Davis TL. Pharmacotherapy of essential tremor. J Cent Nerv Syst Dis. 2013;5. "
    "doi:10.4137/JCNSD.S6561",
    "Bain PG et al. Tremor associated with benign IgM paraproteinaemic neuropathy. Brain. 1996;119(Pt 3):789–799. "
    "doi:10.1093/brain/119.3.789",
    "Saifee TA et al. Tremor in inflammatory neuropathies. J Neurol Neurosurg Psychiatry. 2013;84(11):1282–1287. "
    "doi:10.1136/jnnp-2012-303013",
    "Silsby M et al. Chronic inflammatory demyelinating polyradiculoneuropathy-associated tremor: phenotype and "
    "pathogenesis. Eur J Neurol. 2023;30(4):1059–1068. doi:10.1111/ene.15693",
]
KERN_FARBE, RAND_FARBE, RAND_KONTUR = "#a3aab1", "#f4f5f7", "#bcc2c8"

HAND_VERBINDUNGEN = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10),
                     (10, 11), (11, 12), (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18),
                     (18, 19), (19, 20), (0, 17)]
FINGERSPITZEN = (4, 8, 12, 16, 20)


# --- Datenmodell -------------------------------------------------------------------
@dataclass
class Signal:
    name: str
    kenn: dict                       # kennwerte.json (maßgeblich fuer f0, Ueberhoehung, SNR ...)
    kurve: dict | None               # nachgerechnet (analyse.analysiere_hand)
    klar: bool = False
    verwertbar: bool = True
    f0: float | None = None
    verlauf: dict | None = None      # t, f (NaN = kein klarer Gipfel), db, Median, SD, P5, P95, Anteil
    fwhm: float | None = None
    zyklus_vk: float | None = None
    zyklus_median: float | None = None
    zyklus_iqr: float | None = None
    amplitude: float | None = None   # RMS in % Handlaenge
    kurzwarnungen: list[str] = field(default_factory=list)


@dataclass
class Kachel:
    """Eine Seite einer Aufnahme (z. B. Halten links in Aufnahme A)."""
    aufnahme: "Aufnahme"
    seite: str
    signale: dict[str, Signal]
    erkennung: float
    handlaenge_px: float
    peak: float | None = None        # Median f0 der klaren Fingersignale
    spanne: tuple[float, float] | None = None   # min/max f0 der klaren Finger
    sd: float | None = None
    vk: float | None = None
    p5: float | None = None
    p95: float | None = None
    fmed: float | None = None        # Median der Verlaufsmediane (f(t))
    kategorie: str | None = None
    snr: float | None = None
    amp: float | None = None
    n_klar: int = 0
    qualitaet: str = "gut"
    qualitaet_text: str = ""
    tremor: bool = False


@dataclass
class Aufnahme:
    buchstabe: str
    pfad_video: Path
    ordner: Path
    kenn: dict
    bedingung: str                   # halte | ruhe
    ansicht: str
    datum: datetime | None
    modell: str | None
    t: np.ndarray
    punkte: np.ndarray               # (n, 2, 21, 2)
    kachel: dict[str, Kachel] = field(default_factory=dict)
    kuerzel: str = "unbekannt"
    sha: str = ""

    @property
    def bedingung_text(self) -> str:
        return {"halte": "Halten", "ruhe": "Ruhe"}.get(self.bedingung, self.bedingung)


# --- Laden -------------------------------------------------------------------------
def lade_landmarken(ordner: Path):
    """landmarken.csv -> (t, punkte (n, 2, 21, 2)); kamerabahn.csv -> (n, 2)."""
    spalten = [0, 1] + list(range(4, 46))
    roh = np.genfromtxt(ordner / "landmarken.csv", delimiter=",", skip_header=1, usecols=spalten)
    hand = np.genfromtxt(ordner / "landmarken.csv", delimiter=",", skip_header=1, usecols=[2], dtype=str)
    n = int(roh[:, 0].max()) + 1
    t = np.zeros(n)
    punkte = np.full((n, 2, 21, 2), np.nan)
    for zeile, h in zip(roh, hand):
        i, k = int(zeile[0]), (0 if h == "links" else 1)
        t[i] = zeile[1]
        punkte[i, k] = zeile[2:].reshape(21, 2)
    bahn = np.genfromtxt(ordner / "kamerabahn.csv", delimiter=",", skip_header=1)[:, 2:4]
    return t, punkte, bahn


def video_metadaten(pfad: Path) -> tuple[datetime | None, str | None]:
    """Aufnahmedatum (creationdate/creation_time, sonst Dateidatum) und Geraetemodell per ffprobe."""
    modell, datum = None, None
    try:
        lauf = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries", "format_tags",
                               "-of", "json", str(pfad)], capture_output=True, text=True, timeout=30)
        tags = json.loads(lauf.stdout).get("format", {}).get("tags", {})
        modell = tags.get("com.apple.quicktime.model")
        for schluessel in ("com.apple.quicktime.creationdate", "creation_time"):
            if tags.get(schluessel):
                text = tags[schluessel].replace("Z", "+00:00")
                text = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", text)
                datum = datetime.fromisoformat(text)
                break
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    if datum is None:
        datum = datetime.fromtimestamp(pfad.stat().st_mtime)
    if datum.tzinfo is not None:      # einheitlich Ortszeit ohne Zone, sonst nicht vergleichbar
        datum = datum.astimezone().replace(tzinfo=None)
    return datum, modell


# --- Frequenzvariabilitaet -----------------------------------------------------------
def frequenzverlauf(kurve: dict, f0: float) -> dict | None:
    """Zeitaufgeloeste Frequenz: gleitende Fenster, Gipfel im Band f0 +- 2,5 Hz.

    Je Fenster (2 s, Schritt 0,1 s; nur innerhalb zusammenhaengender Abschnitte): Hann-Periodogramm,
    0,5 Hz geglaettet, 1/f-Hintergrund des Fensters (analyse.hintergrund_fit), Gipfel mit der groessten
    Ueberhoehung (analyse.gipfel_ueberhoehung, Parabelverfeinerung). Unter 6 dB Ueberhoehung oder
    unter 10 dB SNR gegen 18-30 Hz (gleiche Regel wie `klarer_gipfel` der Pipeline): kein klarer Gipfel
    (f = NaN). Ohne den SNR-Zusatz liefern 2-s-Fenster im reinen Rauschen in ~70 % der Faelle einen
    "klaren" Gipfel (Zufallsspitzen). Rueckgabe None bei weniger als VERLAUF_MIN_FENSTER klaren Fenstern.
    """
    t, y, fs = kurve["t"], kurve["y"], kurve["fs"]
    breite = int(round(VERLAUF_FENSTER_S * fs))
    schritt = max(1, int(round(VERLAUF_SCHRITT_S * fs)))
    nfft = int(2 ** np.ceil(np.log2(8 * breite)))
    freq = np.fft.rfftfreq(nfft, 1.0 / fs)
    fenster = np.hanning(breite)
    lo = max(analyse.SUCH_BEREICH[0], f0 - VERLAUF_BAND_HZ)
    hi = min(analyse.HAUPT_BEREICH[1], f0 + VERLAUF_BAND_HZ)
    tm, fm, dbm = [], [], []
    for a, e in kurve["abschnitte"]:
        for s in range(a, e - breite + 1, schritt):
            teil = y[s:s + breite]
            if np.isnan(teil).any():
                continue
            teil = (teil - teil.mean()) * fenster
            p = np.abs(np.fft.rfft(teil, nfft)) ** 2
            pg = analyse.glaetten(freq, p)
            bg, _, _ = analyse.hintergrund_fit(freq, pg)
            f, k, db = analyse.gipfel_ueberhoehung(freq, pg, bg, bereich=(lo, hi))
            boden = float(np.mean(p[(freq >= analyse.RAUSCH_BEREICH[0]) & (freq <= analyse.RAUSCH_BEREICH[1])]))
            snr = 10 * np.log10(max(pg[k], 1e-300) / max(boden, 1e-300))
            tm.append(t[s] + VERLAUF_FENSTER_S / 2)
            fm.append(f if (db >= VERLAUF_MIN_UEBERHOEHUNG_DB and snr >= analyse.SNR_MIN_DB) else np.nan)
            dbm.append(db)
    if not tm:
        return None
    tm, fm, dbm = map(np.array, (tm, fm, dbm))
    ok = ~np.isnan(fm)
    if ok.sum() < VERLAUF_MIN_FENSTER:
        return None
    return {"t": tm, "f": fm, "db": dbm, "n": int(len(tm)), "n_klar": int(ok.sum()),
            "anteil_klar": float(ok.mean()), "median": float(np.median(fm[ok])),
            "sd": float(np.std(fm[ok], ddof=1)), "p5": float(np.percentile(fm[ok], 5)),
            "p95": float(np.percentile(fm[ok], 95))}


def halbwertsbreite(kurve: dict, f0: float) -> float | None:
    """FWHM des Spektralgipfels im Welch-Spektrum (4-s-Hann, 0,25 Hz geglaettet).

    Halbe Hoehe = Hintergrund + (Gipfel - Hintergrund) / 2 (linear); Flanken linear interpoliert.
    None, wenn eine Flanke das 1/f-Niveau nicht innerhalb +-4 Hz unterschreitet (Nachbargipfel).
    Untergrenze durch das 4-s-Fenster: ca. 0,4 Hz.
    """
    freq, psd = kurve["freq_welch"], kurve["psd_welch"]
    p = analyse.glaetten(freq, psd, FWHM_GLAETTUNG_HZ)
    bg = kurve["hintergrund_welch"]
    nah = np.flatnonzero(np.abs(freq - f0) <= 0.6)
    if len(nah) == 0:
        return None
    k = int(nah[np.argmax(p[nah])])
    halb = bg[k] + (p[k] - bg[k]) / 2.0
    if p[k] <= bg[k]:
        return None

    def flanke(richtung: int) -> float | None:
        i = k
        while 0 <= i + richtung < len(p) and abs(freq[i] - freq[k]) <= 4.0:
            j = i + richtung
            if p[j] < halb:
                return float(freq[i] + (p[i] - halb) / (p[i] - p[j]) * (freq[j] - freq[i]))
            i = j
        return None

    links, rechts = flanke(-1), flanke(+1)
    if links is None or rechts is None:
        return None
    return rechts - links


def kategorie(sd: float | None, vk: float | None) -> str | None:
    """Stabilitaetskategorie aus Zeitverlauf-SD (Hz) und Zyklus-VK (Anteil); vorlaeufige Grenzen."""
    if sd is None or vk is None:
        return None
    if sd > VARIABEL_SD_HZ or vk > VARIABEL_VK:
        return "variabel"
    if sd < STARR_SD_HZ and vk < STARR_VK:
        return "frequenzstarr"
    return "mäßig variabel"


def kurzwarnungen(kenn: dict) -> list[str]:
    """Kurztexte aus den strukturierten Kennwerten (statt der langen Pipeline-Warnungen)."""
    w = []
    if not kenn.get("verwertbar", True):
        w.append("nicht verwertbar")
    if kenn.get("ausreisser_entfernt_anteil", 0) >= analyse.AUSREISSER_WARN:
        w.append(f"{kenn['ausreisser_entfernt_anteil'] * 100:.1f} % Tracking-Sprünge".replace(".", ","))
    if kenn.get("anteil_fehlend_roh", 0) > 0.05:
        w.append(f"{kenn['anteil_fehlend_roh'] * 100:.0f} % ohne Erkennung")
    if not kenn.get("klarer_gipfel", False):
        w.append("kein klarer Gipfel")
    for text in kenn.get("warnungen", []):
        if text.startswith("Kamera nicht ruhig"):
            w.append("Kamera nicht ruhig")
    return w


def wert_oder_none(x):
    return None if x is None else float(x)


def median_oder_none(werte):
    werte = [w for w in werte if w is not None and np.isfinite(w)]
    return float(np.median(werte)) if werte else None


# --- Auswertung -----------------------------------------------------------------------
def werte_aufnahme(a: Aufnahme) -> None:
    """Je erkannter Hand: Kurven nachrechnen, Variabilitaet bestimmen, Kachel fuellen."""
    kam_kenn = a.kenn["kamera_bewegung"]
    # kamerabahn.csv enthaelt die Verschiebung der Bildmitte; daraus Translationsmatrizen.
    # Fingersignale (Spitze - Handmitte) sind kameraunabhaengig und damit identisch zur
    # Pipeline; das Hand-Signal weicht minimal ab (Aehnlichkeitstransformation nicht gespeichert).
    _, _, bahn = lade_landmarken(a.ordner)
    mat = np.tile(np.eye(3), (len(a.t), 1, 1))
    mat[:, 0, 2], mat[:, 1, 2] = bahn[:, 0], bahn[:, 1]
    kam = {"matrizen": mat, "kennwerte": kam_kenn}
    for i, seite in enumerate(analyse.HAENDE):
        hk = a.kenn["haende"][seite]
        if not hk["erkannt"]:
            continue
        neu = analyse.analysiere_hand(a.t, a.punkte[:, i], kam)
        signale = {}
        for name in SIGNALE:
            kenn = hk["signale"][name]
            s = Signal(name=name, kenn=kenn, kurve=neu["kurven"].get(name))
            s.verwertbar = bool(kenn.get("verwertbar", True)) and s.kurve is not None
            s.klar = bool(kenn.get("klarer_gipfel")) and s.verwertbar
            s.f0 = wert_oder_none(kenn.get("f0_hz"))
            s.amplitude = kenn["amplitude"].get("rms_prozent_handlaenge")
            h = kenn["histogramm"]
            s.zyklus_vk, s.zyklus_median, s.zyklus_iqr = (h.get("variationskoeffizient"),
                                                          h.get("median_hz"), h.get("iqr_hz"))
            s.kurzwarnungen = kurzwarnungen(kenn)
            if s.klar and s.f0 is not None:
                s.verlauf = frequenzverlauf(s.kurve, s.f0)
                s.fwhm = halbwertsbreite(s.kurve, s.f0)
            signale[name] = s
        a.kachel[seite] = baue_kachel(a, seite, signale, hk)


def baue_kachel(a: Aufnahme, seite: str, signale: dict[str, Signal], hk: dict) -> Kachel:
    k = Kachel(aufnahme=a, seite=seite, signale=signale, erkennung=hk["anteil_erkannt"],
               handlaenge_px=hk["handlaenge_px"])
    klar = uebereinstimmende([signale[n] for n in FINGER if signale[n].klar and signale[n].f0 is not None])
    k.n_klar = len(klar)
    k.tremor = len(klar) >= 2
    if k.tremor:
        k.peak = median_oder_none([s.f0 for s in klar])
        k.spanne = (min(s.f0 for s in klar), max(s.f0 for s in klar))
        mit_verlauf = [s for s in klar if s.verlauf]
        k.sd = median_oder_none([s.verlauf["sd"] for s in mit_verlauf])
        k.fmed = median_oder_none([s.verlauf["median"] for s in mit_verlauf])
        k.p5 = median_oder_none([s.verlauf["p5"] for s in mit_verlauf])
        k.p95 = median_oder_none([s.verlauf["p95"] for s in mit_verlauf])
        k.vk = median_oder_none([s.zyklus_vk for s in klar])
        k.kategorie = kategorie(k.sd, k.vk)
        k.snr = median_oder_none([s.kenn.get("snr_db") for s in klar])
        k.amp = median_oder_none([s.amplitude for s in klar])
    else:
        k.amp = median_oder_none([signale[n].amplitude for n in FINGER])
    # Qualitaetsampel: Erkennung, Verwertbarkeit, Tracking-Spruenge, Kamera
    gruende, stufe = [], "gut"
    nicht_verw = [n for n in SIGNALE if not signale[n].verwertbar]
    sprung = [n for n in SIGNALE if signale[n].kenn.get("ausreisser_entfernt_anteil", 0) >= analyse.AUSREISSER_WARN
              and signale[n].verwertbar]
    kam_warn = any("Kamera nicht ruhig" in w for w in signale["Hand"].kenn.get("warnungen", []))
    if k.erkennung < ERKENNUNG_WARN:
        gruende.append(f"{(1 - k.erkennung) * 100:.0f} % der Bilder ohne Handerkennung")
        stufe = "warnung"
    if sprung:
        gruende.append("Tracking-Sprünge ≥ 5 % an " + ", ".join(KURZ[n] for n in sprung))
        stufe = "warnung"
    if nicht_verw:
        gruende.append("nicht verwertbar: " + ", ".join(nicht_verw))
        stufe = "warnung"
    if kam_warn:
        gruende.append("Kamera nicht ruhig (Hand-Signal unsicher)")
        stufe = "warnung"
    fps = a.kenn.get("video", {}).get("fps_median") if hasattr(a, "kenn") else None
    n_verw = sum(signale[n].verwertbar for n in SIGNALE)
    if k.erkennung < ERKENNUNG_KRITISCH or n_verw < MIN_FINGER_KRITISCH:
        stufe = "kritisch"
    if fps is not None and fps < analyse.FPS_MIN:      # Ergebnisse aus aelteren Laeufen
        gruende.append(f"Bildrate nur {fps:.0f} fps")
        stufe = "kritisch"
    if not gruende:
        gruende.append("Erkennung und Tracking unauffällig")
    k.qualitaet, k.qualitaet_text = stufe, "; ".join(gruende)
    if stufe == "kritisch":      # technisch nicht beurteilbar: keine Gipfel, keine Kennwerte der Kachel
        k.tremor, k.n_klar, k.peak, k.spanne, k.kategorie = False, 0, None, None, None
        k.sd = k.fmed = k.p5 = k.p95 = k.vk = k.snr = None
        for s in signale.values():
            s.klar = False
    return k


def uebereinstimmende(signale: list) -> list:
    """Groesste Gruppe mit f0-Spanne <= FINGER_UEBEREIN_HZ; bei zwei verschiedenen gleich grossen: keine."""
    s = sorted(signale, key=lambda x: x.f0)
    gruppen = [[y for y in s[i:] if y.f0 - x.f0 <= FINGER_UEBEREIN_HZ] for i, x in enumerate(s)]
    if not gruppen:
        return []
    beste = max(gruppen, key=len)
    rivalen = [g for g in gruppen if len(g) == len(beste) and {id(x) for x in g} != {id(x) for x in beste}]
    return [] if rivalen else beste


def prozent(anteil):
    return None if anteil is None else anteil * 100


def kein_befund(k) -> str:
    if k.qualitaet == "kritisch":
        return "technisch nicht beurteilbar"
    return "kein übereinstimmender Gipfel"


class SitzungsFehler(RuntimeError):
    """Die Auswahl laesst sich nicht sicher einer Person und Sitzung zuordnen."""


def buchstabe(i: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA ..."""
    text = ""
    i += 1
    while i:
        i, rest = divmod(i - 1, 26)
        text = chr(65 + rest) + text
    return text


def _videos(wurzel: Path, auswahl: list[str] | None) -> list[Path]:
    alle = []
    for unter in ("eingang", "verarbeitet"):
        d = wurzel / unter
        if d.is_dir():
            alle += [p for p in d.iterdir() if p.suffix.lower() in (".mov", ".mp4") and not p.name.startswith(".")]
    if not auswahl:
        return alle
    gewaehlt = []
    for eintrag in auswahl:
        soll = sitzung.nfc(eintrag)
        treffer = [p for p in alle
                   if soll in (sitzung.nfc(x) for x in (p.name, p.relative_to(wurzel).as_posix(), str(p)))]
        if not treffer:
            raise SitzungsFehler(f"Aufnahme nicht gefunden: {eintrag}")
        if len(treffer) > 1:
            raise SitzungsFehler(f"„{eintrag}“ ist mehrdeutig; mit Ordner angeben (eingang/… oder verarbeitet/…)")
        gewaehlt += treffer
    return gewaehlt


def lade_aufnahmen(wurzel: Path, auswahl: list[str] | None = None) -> list[Aufnahme]:
    """Ausgewertete Videos (alle oder `auswahl`), alphabetisch (A, B, C ...). Referenzen bleiben aussen vor."""
    wurzel = Path(wurzel)
    aufnahmen, gesehen = [], set()
    for v in sorted(_videos(wurzel, auswahl), key=lambda p: (p.name.lower(), str(p))):
        sha = sitzung.sha256_datei(v)
        if sha in gesehen:
            continue
        gesehen.add(sha)
        fund = sitzung.finde_ergebnis(wurzel, v, sha)
        if fund is None:
            if auswahl:
                raise SitzungsFehler(f"Keine zu diesem Original passenden Ergebnisse: {v.name} (neu auswerten)")
            print(f"Übersprungen (keine passenden Ergebnisse): {v.name}", file=sys.stderr)
            continue
        ordner, geprueft = fund
        if not geprueft:
            print(f"Warnung: {v.name}: Ergebnisse ohne Prüfsumme, Zuordnung zum Original nur über den Namen",
                  file=sys.stderr)
        kenn = json.loads((ordner / "kennwerte.json").read_text())
        name = kenn.get("name") or parse_dateiname(v.name)
        if name.get("referenz") or name.get("bedingung") == "rauschboden":
            print(f"Nicht im Bericht (Rauschboden-Referenz): {v.name}", file=sys.stderr)
            continue
        datum, modell = video_metadaten(v)
        t, punkte, _ = lade_landmarken(ordner)
        aufnahmen.append(Aufnahme(
            buchstabe=buchstabe(len(aufnahmen)), pfad_video=v, ordner=ordner, kenn=kenn,
            bedingung=name["bedingung"] if name.get("bedingung") in BEDINGUNGEN else "unbekannt", ansicht=name.get("ansicht", "unbekannt"),
            datum=datum, modell=modell, t=t, punkte=punkte,
            kuerzel=name.get("kuerzel", "unbekannt"), sha=sha))
    for a in aufnahmen:
        werte_aufnahme(a)
    return aufnahmen


def pruefe_sitzung(aufnahmen: list[Aufnahme], kennung: str | None = None, tage: bool = False) -> str | None:
    """Eine Person, eine Sitzung. Rueckgabe: pseudonyme Kennung oder None; sonst SitzungsFehler."""
    kuerzel = {a.kuerzel for a in aufnahmen}
    bekannt = sorted(kuerzel - {"unbekannt"})
    liste = "; ".join(f"{a.pfad_video.name} ({a.kuerzel}, {a.datum:%d.%m.%Y})" for a in aufnahmen)
    hilfe = f" Mit --aufnahmen auswählen. Gefunden: {liste}"
    if len({b.casefold() for b in bekannt}) > 1:
        raise SitzungsFehler("Verschiedene Kürzel in einem Bericht." + hilfe)
    if kennung and bekannt and kennung.casefold() != bekannt[0].casefold():
        raise SitzungsFehler(f"--kennung {kennung} widerspricht dem Kürzel {bekannt[0]} im Dateinamen.")
    if bekannt and "unbekannt" in kuerzel and not kennung:
        raise SitzungsFehler("Aufnahmen mit und ohne Kürzel gemischt (mit --kennung bestätigen)." + hilfe)
    if len({a.datum.date() for a in aufnahmen}) > 1 and not tage:
        raise SitzungsFehler("Mehrere Aufnahmetage (--tage-zusammenfuehren, falls beabsichtigt)." + hilfe)
    return kennung or (bekannt[0] if bekannt else None)


def kennung_feld(aufnahmen: list[Aufnahme], kennung: str | None) -> str:
    if kennung:
        inhalt = esc(kennung)
    else:
        inhalt = '<span class="linie"></span>'
        if len(aufnahmen) > 1:
            inhalt += '<span class="klein leise">Zuordnung zu einer Person nicht geprüft (kein Kürzel)</span>'
    return f'<div class="feld"><dt>Name / Kennung</dt><dd>{inhalt}</dd></div>'


# =====================================================================================
# Abbildungen (matplotlib -> inline SVG)
# =====================================================================================
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402

BREITE_IN = 7.2          # Zeichenbreite = A4-Satzspiegel (182 mm); am Bildschirm skaliert das SVG mit
_svg_zaehler = itertools.count()


def de(x, n: int = 1) -> str:
    """Zahl mit deutschem Dezimalkomma und echtem Minuszeichen; None/NaN -> Gedankenstrich."""
    if x is None or not np.isfinite(x):
        return "–"
    return f"{x:.{n}f}".replace("-", "−").replace(".", ",")


def stil_setzen() -> None:
    plt.rcParams.update({
        "svg.fonttype": "none", "font.family": "sans-serif", "font.sans-serif": SCHRIFT_MPL,
        "font.size": 7.5, "text.color": TEXT, "axes.labelcolor": TEXT_LEISE,
        "axes.edgecolor": "#a8a8a8", "axes.linewidth": 0.6, "axes.spines.top": False,
        "axes.spines.right": False, "axes.titlesize": 7.5, "axes.titlecolor": TEXT_LEISE,
        "axes.titlelocation": "left", "axes.titlepad": 5, "axes.labelsize": 7,
        "xtick.color": TEXT_LEISE, "ytick.color": TEXT_LEISE, "xtick.labelsize": 7,
        "ytick.labelsize": 7, "xtick.major.size": 2.5, "ytick.major.size": 2.5,
        "xtick.major.width": 0.6, "ytick.major.width": 0.6, "axes.grid": False,
        "grid.color": GITTER, "grid.linewidth": 0.5, "legend.frameon": False,
        "legend.fontsize": 6.8, "lines.solid_capstyle": "round", "figure.dpi": 96,
        "axes.unicode_minus": True,
    })


def _de_achse(achse, n: int = 0) -> None:
    achse.set_major_formatter(FuncFormatter(lambda v, _p: de(v, n)))


def _svg(fig, beschreibung: str) -> str:
    """Figur als inline-SVG: Text bleibt Text, Groesse ueber CSS, Schrift = Seitenschrift."""
    plt.rcParams["svg.hashsalt"] = f"befund-{next(_svg_zaehler)}"     # eindeutige IDs je Figur
    puffer = io.StringIO()
    fig.savefig(puffer, format="svg", metadata={"Date": None, "Creator": "befundbericht.py"})
    plt.close(fig)
    svg = puffer.getvalue()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r"\s*<metadata>.*?</metadata>", "", svg, count=1, flags=re.S)
    svg = re.sub(r'(<svg[^>]*?)\swidth="[^"]*"\sheight="[^"]*"', r"\1", svg, count=1)
    svg = svg.replace("<svg", f'<svg role="img" aria-label="{html.escape(beschreibung, quote=True)}"', 1)
    svg = re.sub(r"font:\s*([\d.]+px)\s*'[^']*'", r"font-size: \1; font-family: var(--schrift)", svg)
    svg = re.sub(r"font-family:\s*'[^']*'", "font-family: var(--schrift)", svg)
    return svg


def _zonen(achse, hoehe: bool = True) -> None:
    """Orientierungsstreifen: 5-8 Hz (mittel) dunkler, > 8 Hz (hoch) heller; kein Befund."""
    achse.axvspan(5, 8, color="#f1f1f1", lw=0, zorder=0)


def lead_signal(k: Kachel) -> Signal | None:
    """Fuehrendes Signal einer Kachel: unter den Fingern mit klarem Gipfel (nicht "Hand") der mit der groessten
    Amplitude (RMS in % Handlaenge, fehlend = 0); bei Gleichstand der mit dem hoeheren SNR. Sonst None."""
    kandidaten = [k.signale[n] for n in FINGER if k.signale[n].klar and k.signale[n].verlauf]
    if not kandidaten:
        return None
    return max(kandidaten, key=lambda s: (s.amplitude or 0.0, s.kenn.get("snr_db") if s.kenn.get("snr_db") is not None
                                          else float("-inf")))


def amplitude_rangfolge(k: Kachel) -> str:
    """Finger mit klarem Gipfel nach Amplitude (% Handlaenge, RMS) absteigend, z. B. "Daumen 1,2 > Zeigefinger 0,6"."""
    fin = sorted((k.signale[n] for n in FINGER if k.signale[n].klar and k.signale[n].amplitude is not None),
                 key=lambda s: -s.amplitude)
    return " > ".join(f"{s.name} {de(s.amplitude, 2)}" for s in fin)


def lead_finger(k: Kachel | None) -> str:
    """Name des fuehrenden Fingers; ohne klaren Finger der Zeigefinger als Platzhalter."""
    lead = lead_signal(k) if k is not None else None
    return lead.name if lead is not None else "Zeigefinger"


# --- Tremorkarte -------------------------------------------------------------------
def bild_karte(kacheln: list[Kachel], kompakt: bool = False) -> str:
    stil_setzen()
    n, nb = len(kacheln), len(FORMEN)
    h_zeile, h_band = (0.32, 0.085) if kompakt else (0.84, 0.165)
    oben, gap, unten = (0.53, 0.07, 0.30) if kompakt else (0.72, 0.12, 0.42)
    msk = 0.82 if kompakt else 1.0      # Markergroesse
    h1, h2 = n * h_zeile, nb * h_band + 0.08
    hoehe = oben + h1 + gap + h2 + unten
    links, rechts = 1.75, 0.12
    fig = plt.figure(figsize=(BREITE_IN, hoehe))

    def rect(y_unten, h):
        return [links / BREITE_IN, y_unten / hoehe, (BREITE_IN - links - rechts) / BREITE_IN, h / hoehe]

    ax = fig.add_axes(rect(unten + h2 + gap, h1))
    ax2 = fig.add_axes(rect(unten, h2), sharex=ax)
    ax.set_xlim(0, 25)
    ax.set_ylim(n - 0.5, -0.5)
    versatz = np.linspace(-0.37, 0.37, 6)
    for a in (ax, ax2):
        _zonen(a)
        a.grid(axis="x")
        a.set_axisbelow(True)
    ax.tick_params(bottom=False, labelbottom=False, left=False, labelleft=False)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    for i in range(1, n):
        ax.axhline(i - 0.5, color="#ececec", lw=0.7, zorder=1)
    for x, text, ha in ((4.0, "niedrig\n3–5 Hz", "center"), (6.5, "mittel\n5–8 Hz", "center"),
                        (8.2, "hoch\n> 8 Hz", "left")):
        ax.text(x, 1.012, text, transform=ax.get_xaxis_transform(), ha=ha, va="bottom",
                fontsize=6.4, color=TEXT_LEISE, linespacing=1.1)

    for i, k in enumerate(kacheln):
        farbe = FARBE_SEITE[k.seite]
        a = k.aufnahme
        if kompakt:
            _karte_zeile(ax, i, k)
            continue
        ax.scatter([-0.318], [i - 0.17], marker="s", s=34, color=farbe, clip_on=False,
                   transform=ax.get_yaxis_transform(), zorder=4, linewidths=0)
        ax.text(-0.29, i - 0.17, f"{a.bedingung_text} · {k.seite}", transform=ax.get_yaxis_transform(),
                ha="left", va="center", fontsize=8.2, color=TEXT)
        ax.text(-0.29, i + 0.04, f"Aufnahme {a.buchstabe} · {a.ansicht}",
                transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=6.6, color=TEXT_LEISE)
        if k.tremor:
            ax.text(-0.29, i + 0.23, f"Peak {de(k.peak)} Hz · {k.kategorie or '–'}",
                    transform=ax.get_yaxis_transform(), ha="left", va="center", fontsize=6.6, color=TEXT_LEISE)
        else:
            ax.text(-0.29, i + 0.23, kein_befund(k), transform=ax.get_yaxis_transform(),
                    ha="left", va="center", fontsize=6.6, color=TEXT_LEISE)
        for j, name in enumerate(SIGNALE):
            s = k.signale[name]
            y = i + versatz[j]
            ax.text(0.25, y, KURZ[name], ha="left", va="center", fontsize=6, color="#9a9a9a", zorder=2)
            if s.f0 is None:
                continue
            klar = s.klar and s.verwertbar
            if klar and s.verlauf:
                ax.plot([s.verlauf["p5"], s.verlauf["p95"]], [y, y], color=farbe, alpha=0.32, lw=3.4,
                        solid_capstyle="butt", zorder=2)
            marker = "D" if name == "Hand" else "o"
            ms = (5.6 if name == "Hand" else 6.2) * msk
            if klar:
                ax.plot([s.f0], [y], marker=marker, ms=ms, mfc=farbe, mec="white", mew=0.6, ls="none", zorder=3)
            else:
                ax.plot([s.f0], [y], marker=marker, ms=ms, mfc="white", mec="#a6a6a6", mew=0.9, ls="none", zorder=3)
    ax.set_xlim(0, 25)

    ax2.set_ylim(nb - 0.5, -0.5)
    for j, f in enumerate(FORMEN):
        lo, hi = f.kern
        rlo, rhi = f.rand or f.kern
        if f.rand:         # Randbereich: derselbe Balken verlaengert, sehr helles Grau mit feiner Kontur
            ax2.add_patch(Rectangle((rlo, j - 0.26), rhi - rlo, 0.52, fc=RAND_FARBE, ec=RAND_KONTUR, lw=0.5, zorder=1))
        if f.unscharf:     # Unschaerfe: helle Schraffur, gestrichelte Kontur
            plt.rcParams["hatch.linewidth"] = 0.5
            ax2.add_patch(Rectangle((lo, j - 0.26), hi - lo, 0.52, fc="#f1f2f4", ec="#9aa1a8", lw=0.7,
                                    ls=(0, (3, 2)), hatch="//////", zorder=2))
        else:
            ax2.add_patch(Rectangle((lo, j - 0.26), hi - lo, 0.52, color=KERN_FARBE, lw=0, zorder=2))
        ax2.text(rhi + 0.25, j, f.karte, ha="left", va="center", fontsize=6.6, color=TEXT_LEISE, zorder=3)
    ax2.set_yticks([])
    ax2.spines["left"].set_visible(False)
    ax2.set_xticks(range(0, 26, 5))
    ax2.set_xlabel("Frequenz [Hz]", labelpad=1 if kompakt else 4)
    ax2.tick_params(axis="x", pad=1.5 if kompakt else 3.5)
    if kompakt:       # Titel im freien Raum links neben den Baendern (spart Hoehe)
        fig.text(0.0, (unten + h2 - 0.04) / hoehe, "Frequenzbereiche der Tremorformen\n(Orientierung, kein Befund)\n"
                 "dunkel = Kernbereich (Arbeitswert),\nhell = Streuung in der Literatur,\nschraffiert = unscharf",
                 ha="left", va="top", fontsize=6.6, color=TEXT_LEISE, linespacing=1.25)
    else:
        ax2.set_title(f"{KARTE_TITEL} · {KARTE_LEGENDE}", fontsize=6.4, pad=3)

    griff = [Line2D([], [], marker="D", ms=5.6, ls="none", mfc="#555", mec="white", label="Hand"),
             Line2D([], [], marker="o", ms=6.2, ls="none", mfc="#555", mec="white",
                    label="Finger (Dau, Zei, Mit, Rin, Kle)"),
             Line2D([], [], marker="o", ms=6.2, ls="none", mfc="white", mec="#a6a6a6", mew=0.9,
                    label="kein klarer Gipfel / nicht verwertbar"),
             Line2D([], [], color="#555", alpha=0.35, lw=3.4, solid_capstyle="butt",
                    label="Streuung P5–P95 von f(t)"),
             Line2D([], [], marker="s", ms=6, ls="none", mfc=FARBE_SEITE["links"], mec="none", label="links"),
             Line2D([], [], marker="s", ms=6, ls="none", mfc=FARBE_SEITE["rechts"], mec="none", label="rechts")]
    if kompakt:      # eine Zeile ueber die ganze Breite
        griff[1].set_label("Finger")
        griff[3].set_label("Streuung P5–P95 von f(t)")
        del griff[2]            # ohne klaren Gipfel gibt es keine Punkte
        fig.legend(handles=griff, loc="upper left", bbox_to_anchor=(0.0, 1 - 0.03 / hoehe), ncol=5,
                   columnspacing=1.3, handletextpad=0.3, fontsize=6.8)
    else:
        fig.legend(handles=griff, loc="upper left", bbox_to_anchor=(links / BREITE_IN - 0.002, 1 - 0.04 / hoehe),
                   ncol=3, columnspacing=1.2, handletextpad=0.3, labelspacing=0.35, fontsize=6.8)
    return _svg(fig, "Tremorkarte: Peakfrequenz je Signal, Bedingung und Seite mit Referenzbereichen")


def _karte_zeile(ax, i: int, k: Kachel) -> None:
    """Kompakte Tremorkarte: eine Zeile; nur klare, verwertbare Gipfel werden gezeichnet."""
    farbe = FARBE_SEITE[k.seite]
    quer = ax.get_yaxis_transform()
    ax.scatter([-0.318], [i - 0.14], marker="s", s=28, color=farbe, clip_on=False, transform=quer, zorder=4,
               linewidths=0)
    ax.text(-0.29, i - 0.14, f"{k.aufnahme.bedingung_text} · {k.seite} ({k.aufnahme.buchstabe})", transform=quer,
            ha="left", va="center", fontsize=8, color=TEXT)
    ax.text(-0.29, i + 0.22, f"Peak {de(k.peak)} Hz · {k.kategorie or '–'}" if k.tremor else kein_befund(k),
            transform=quer, ha="left", va="center", fontsize=6.6, color=TEXT_LEISE)
    if not k.tremor:
        return
    if k.p5 is not None and k.p95 is not None:
        ax.plot([k.p5, k.p95], [i, i], color=farbe, alpha=0.32, lw=6, solid_capstyle="butt", zorder=2)
    for name in SIGNALE:
        s = k.signale[name]
        if s.klar and s.verwertbar and s.f0 is not None:
            ax.plot([s.f0], [i], marker="D" if name == "Hand" else "o", ms=4.6, mfc=farbe, mec="white", mew=0.6,
                    ls="none", zorder=3)


# --- Detailgrafiken je Bedingung x Seite ------------------------------------------------
def zeit_ausschnitt(s: Signal, dauer: float = 2.0):
    """Repraesentativer 2-s-Ausschnitt: im laengsten Abschnitt das Fenster (Schritt 0,5 s), dessen RMS
    dem Median aller Fenster am naechsten liegt (kein Ausreisser-, kein Ruhefenster). (t, y in px)."""
    k = s.kurve
    a, e = max(k["abschnitte"], key=lambda ab: ab[1] - ab[0])
    fs = k["fs"]
    n, schritt = int(round(dauer * fs)), max(1, int(round(0.5 * fs)))
    starts = list(range(a, max(a + 1, e - n + 1), schritt))
    rms = np.array([np.sqrt(np.mean(k["y"][i:i + n] ** 2)) for i in starts])
    i0 = starts[int(np.argmin(np.abs(rms - np.median(rms))))]
    return k["t"][i0:i0 + n], k["y"][i0:i0 + n]


def detail_global(kacheln: list[Kachel]) -> dict:
    """Gemeinsame Achsen aller Small Multiples (damit die Zeilen vergleichbar bleiben)."""
    fs_alle, amp = [], 0.0
    for k in kacheln:
        for s in k.signale.values():
            if s.verlauf:
                fs_alle += list(s.verlauf["f"][~np.isnan(s.verlauf["f"])])
        ls = k.signale[lead_finger(k)]
        if ls.kurve is not None:
            _, y = zeit_ausschnitt(ls)
            amp = max(amp, float(np.nanmax(np.abs(y))) / k.handlaenge_px * 100)
    lo = float(np.floor(min(fs_alle) - 0.5)) if fs_alle else 4.0
    hi = float(np.ceil(max(fs_alle) + 0.5)) if fs_alle else 12.0
    if hi - lo < 5:
        hi = lo + 5
    return {"f": (lo, hi), "amp": float(np.ceil(amp * 1.15 * 2) / 2) or 1.0,
            "dauer": max((k.aufnahme.t[-1] for k in kacheln), default=1.0)}


def bild_detail(k: Kachel, g: dict, kompakt: bool = False) -> str:
    """Detailgrafik; kompakt: nur Spektrum und Frequenzverlauf (kleiner)."""
    stil_setzen()
    farbe = FARBE_SEITE[k.seite]
    if kompakt:
        fig, axs = plt.subplots(1, 2, figsize=(BREITE_IN, 0.88), gridspec_kw={"wspace": 0.2})
        fig.subplots_adjust(left=0.065, right=0.99, top=0.84, bottom=0.45)
        ax_s, ax_f = axs
        ax_h = ax_z = None
    else:
        fig, axs = plt.subplots(1, 4, figsize=(BREITE_IN, 2.2), gridspec_kw={"wspace": 0.52})
        fig.subplots_adjust(left=0.065, right=0.975, top=0.78, bottom=0.19)
        ax_s, ax_f, ax_h, ax_z = axs
    lead = lead_signal(k)
    zei = k.signale[lead_finger(k)]
    flo, fhi = g["f"]

    # (1) Spektrum, je Signal auf das eigene Maximum (3-25 Hz) normiert, log-y
    for a in (ax_s, ax_f, ax_h):
        if a is not None:
            a.set_axisbelow(True)
    ax_s.axvspan(5, 8, color="#f1f1f1", lw=0, zorder=0)
    ax_s.axvspan(8, 12, color="#f8f8f8", lw=0, zorder=0)
    bg_gezeichnet = False
    for name in reversed(SIGNALE):
        s = k.signale[name]
        if s.kurve is None:
            continue
        fr, psd = s.kurve["freq_welch"], s.kurve["psd_welch"]
        pg = analyse.glaetten(fr, psd, FWHM_GLAETTUNG_HZ)
        if s.klar and s.f0 is not None:       # klare Signale: Gipfel = 1
            m = float(pg[np.abs(fr - s.f0) <= 0.4].max())
        else:                                 # sonst Median 3-25 Hz = 1
            m = float(np.median(pg[(fr >= 3) & (fr <= 25)]))
        zeige = (fr >= 2) & (fr <= 25)
        hand = name == "Hand"
        ax_s.plot(fr[zeige], pg[zeige] / m, color=farbe, lw=1.9 if hand else 0.9,
                  alpha=1.0 if hand else 0.55, zorder=4 if hand else 3)
        if name == zei.name:
            bg = s.kurve["hintergrund_welch"]
            ax_s.plot(fr[zeige], bg[zeige] / m, color="#555", lw=0.9, ls=(0, (4, 3)), zorder=5)
            bg_gezeichnet = True
    ax_s.set_yscale("log")
    ax_s.set_xlim(2, 25)
    ax_s.set_ylim(1e-3, 40)
    ax_s.set_xticks([5, 10, 15, 20, 25])
    ax_s.set_xlabel("Frequenz [Hz]")
    ax_s.set_ylabel("Leistung (log)" if kompakt else "Leistung, normiert (log)")
    ax_s.set_title("Spektrum")
    if k.tremor and lead is not None:
        ax_s.axvline(k.peak, color=TEXT, lw=0.7, ls=(0, (1, 2)), zorder=2)
        ax_s.text(k.peak + 0.5, 1.5e-3, f"{de(k.peak)} Hz", ha="left", va="bottom", fontsize=7.2, color=TEXT,
                  fontweight="bold", bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 0.8}, zorder=7)
    h = [Line2D([], [], color=farbe, lw=1.9, label="Hand"),
         Line2D([], [], color=farbe, lw=0.9, alpha=0.55, label="Finger"),
         Line2D([], [], color="#555", lw=0.9, ls=(0, (4, 3)), label="1/f-Hintergrund")]
    if not kompakt:       # kompakt: Legende steht im Text darueber
        fig.legend(handles=h, loc="upper left", bbox_to_anchor=(0.06, 1.0), ncol=3,
                   fontsize=6.6, handlelength=2.0, columnspacing=1.4, handletextpad=0.5, borderaxespad=0.2)

    # (2) Frequenzverlauf f(t) -- das zentrale Variabilitaetsbild
    ax_f.set_title("Frequenzverlauf f(t)")
    ax_f.set_ylim(flo, fhi)
    ax_f.set_xlim(0, g["dauer"])
    ax_f.set_xlabel("Zeit [s]")
    ax_f.set_ylabel("Frequenz [Hz]")
    ax_f.yaxis.set_major_locator(MaxNLocator(nbins=3 if kompakt else "auto", integer=True))
    _de_achse(ax_f.yaxis, 0)
    ax_f.grid(axis="y")
    if k.tremor and lead is not None:
        v = lead["verlauf"] if isinstance(lead, dict) else lead.verlauf
        for name in FINGER:
            s = k.signale[name]
            if s.klar and s.verlauf and s is not lead:
                ax_f.plot(s.verlauf["t"], s.verlauf["f"], color=farbe, lw=0.7, alpha=0.28, zorder=2)
        ax_f.fill_between([0, g["dauer"]], v["median"] - v["sd"], v["median"] + v["sd"], color=farbe,
                          alpha=0.14, lw=0, zorder=1)
        ax_f.axhline(v["median"], color=farbe, lw=0.8, ls=(0, (3, 2)), alpha=0.8, zorder=2)
        ax_f.plot(v["t"], v["f"], color=farbe, lw=1.8, zorder=4)
        kein = np.isnan(v["f"])
        if kein.any():
            ax_f.plot(v["t"][kein], np.full(kein.sum(), flo + 0.12 * (fhi - flo) * 0.5), "|", color="#999",
                      ms=4, mew=0.8, zorder=3)
        ax_f.text(0.03, 0.97, f"{lead.name}: Median {de(v['median'])} Hz\nSD {de(v['sd'], 2)} Hz · "
                  f"P5–P95 {de(v['p5'])}–{de(v['p95'])} Hz", transform=ax_f.transAxes, ha="left", va="top",
                  fontsize=6.3, color=TEXT, bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 1.2},
                  zorder=6)
    else:
        ax_f.set_axis_off()
        ax_f.text(0.5, 0.5, "kein klarer Gipfel:\nVerlauf nicht ausgewertet", transform=ax_f.transAxes,
                  ha="center", va="center", fontsize=7, color=TEXT_LEISE)

    if ax_h is not None:
        # (3) Zyklusfrequenz-Histogramm
        ax_h.set_title("Zyklusfrequenzen")
        ax_h.set_xlabel("Zyklusfrequenz [Hz]")
        ax_h.set_ylabel("Anzahl Zyklen")
        ax_h.set_xlim(flo, fhi)
        ax_h.xaxis.set_major_locator(MaxNLocator(integer=True))
        _de_achse(ax_h.xaxis, 0)
        ax_h.grid(axis="y")
        if k.tremor and lead is not None and lead.kurve["zyklusfrequenzen"].size:
            zy = lead.kurve["zyklusfrequenzen"]
            zaehl, _, _ = ax_h.hist(zy, bins=np.arange(flo, fhi + 0.01, 0.5), color=farbe, alpha=0.7, lw=0.6,
                                    ec="white", zorder=3)
            ax_h.set_ylim(0, max(zaehl.max(), 1) * 1.75)
            ax_h.axvline(np.median(zy), color=TEXT, lw=0.8, ls=(0, (3, 2)), zorder=4)
            ax_h.text(0.03, 0.97, f"{lead.name}\nMedian {de(lead.zyklus_median)} Hz\nIQR {de(lead.zyklus_iqr)} Hz\n"
                      f"VK {de(lead.zyklus_vk * 100, 0)} % · n = {len(zy)}", transform=ax_h.transAxes, ha="left",
                      va="top", fontsize=6.3, color=TEXT, bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 1.2},
                      zorder=6)
        else:
            ax_h.set_axis_off()
            ax_h.text(0.5, 0.5, "kein klarer Gipfel:\nnicht ausgewertet", transform=ax_h.transAxes,
                      ha="center", va="center", fontsize=7, color=TEXT_LEISE)

        # (4) Exemplarischer Zeitverlauf des fuehrenden Fingers (2 s, gefiltert, % Handlaenge)
        ax_z.set_title(f"{zei.name}, 2 s")
        ax_z.set_ylabel("Auslenkung [% Handlänge]")
        ax_z.set_xlabel("Zeit [s]")
        ax_z.grid(axis="y")
        if zei.kurve is not None:
            t, y = zeit_ausschnitt(zei)
            ax_z.axhline(0, color="#bdbdbd", lw=0.6, zorder=1)
            ax_z.plot(t, y / k.handlaenge_px * 100, color=farbe, lw=1.3, zorder=3)
            ax_z.set_xlim(t[0], t[0] + 2.0)
            ax_z.set_xticks([t[0], t[0] + 1, t[0] + 2])
            _de_achse(ax_z.xaxis, 1)
            ax_z.set_ylim(-g["amp"], g["amp"])
            _de_achse(ax_z.yaxis, 1)
    return _svg(fig, f"Detailgrafiken {k.aufnahme.bedingung_text} {k.seite}: Spektrum und Frequenzverlauf"
                     + ("" if kompakt else ", Zyklusfrequenzen, Zeitverlauf"))


# --- Seitenvergleich und Reproduzierbarkeit -------------------------------------------------
def bild_vergleich(kacheln: list[Kachel], paar: tuple[Kachel, Kachel] | None, hoehe: float = 2.5) -> str:
    """Links: Peakfrequenz je Kachel mit P5-P95-Balken. Rechts: Halten links A vs. B je Signal."""
    stil_setzen()
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(BREITE_IN, hoehe), sharey=True,
                                   gridspec_kw={"width_ratios": [5, 5.2], "wspace": 0.08})
    fig.subplots_adjust(left=0.075, right=0.995, top=1 - 0.4 / hoehe, bottom=0.675 / hoehe)
    werte = [w for k in kacheln if k.tremor for w in (k.peak, k.p5, k.p95) if w is not None]
    ymin = min([6.0] + [w - 0.5 for w in werte])
    ymax = max([10.5] + [w + 0.5 for w in werte])
    ax1.set_ylim(ymin, ymax)
    ax1.set_ylabel("Peakfrequenz [Hz]")
    ax1.set_title("Peakfrequenz je Aufnahme und Seite")
    na, nb = (paar[0].aufnahme.buchstabe, paar[1].aufnahme.buchstabe) if paar else ("A", "B")
    ax2.set_title(f"Halten links: Aufnahme {na} gegen {nb}")
    for a in (ax1, ax2):
        a.grid(axis="y")
        a.set_axisbelow(True)
        _de_achse(a.yaxis, 0)
    n = len(kacheln)
    gruppen = {}
    for i, k in enumerate(kacheln):
        farbe = FARBE_SEITE[k.seite]
        gruppen.setdefault(k.aufnahme.bedingung_text, []).append(i)
        if not k.tremor:
            ax1.text(i, ymin + 0.35, "nicht\nbeurteilbar" if k.qualitaet == "kritisch" else "kein klarer\nGipfel", ha="center", va="bottom", fontsize=6.4,
                     color=TEXT_LEISE)
            continue
        if k.fmed is not None:
            ax1.plot([i, i], [k.p5, k.p95], color=farbe, alpha=0.32, lw=5, solid_capstyle="butt", zorder=2)
            ax1.plot([i - 0.17, i + 0.17], [k.fmed, k.fmed], color=TEXT, lw=1.1, zorder=4)
        ax1.plot([i], [k.peak], "o", ms=6.5, mfc=farbe, mec="white", mew=0.6, zorder=5)
    ax1.set_xlim(-0.6, n - 0.4)
    ax1.set_xticks(range(n))
    ax1.set_xticklabels([f"{k.aufnahme.buchstabe} {k.seite}" for k in kacheln], fontsize=7)
    for name, idx in gruppen.items():
        ax1.annotate(name, xy=(np.mean(idx), 0), xycoords=("data", "axes fraction"), xytext=(0, -24),
                     textcoords="offset points", ha="center", fontsize=7.4, color=TEXT)
    # Seitendifferenz in der ersten Haltegruppe mit beiden Seiten
    for name, idx in gruppen.items():
        ks = [kacheln[i] for i in idx]
        a = next((k for k in ks if k.seite == "links" and k.tremor), None)
        b = next((k for k in ks if k.seite == "rechts" and k.tremor and a and k.aufnahme is a.aufnahme), None)
        if a and b and a.fmed is not None and b.fmed is not None:
            ax1.text(np.mean([kacheln.index(a), kacheln.index(b)]), ymax - 0.12,
                     f"Δ Peak links–rechts {de(abs(a.peak - b.peak))} Hz\n(Δ Median f(t) {de(abs(a.fmed - b.fmed))} Hz)",
                     ha="center", va="top", fontsize=6.4, color=TEXT)
    farbe = FARBE_SEITE["links"]
    if paar:
        ka, kb = paar
        for j, name in enumerate(SIGNALE):
            sa, sb = ka.signale[name], kb.signale[name]
            ok_a, ok_b = sa.klar and sa.verwertbar, sb.klar and sb.verwertbar
            if ok_a and ok_b:
                ax2.plot([j, j], [sa.f0, sb.f0], color="#9a9a9a", lw=0.9, zorder=2)
            if ok_a:
                ax2.plot([j - 0.06], [sa.f0], "o", ms=6.2, mfc=farbe, mec="white", mew=0.6, zorder=4)
            if ok_b:
                ax2.plot([j + 0.06], [sb.f0], "s", ms=5.6, mfc="white", mec=farbe, mew=1.4, zorder=4)
        diffs = [abs(ka.signale[n].f0 - kb.signale[n].f0) for n in SIGNALE
                 if all(s.klar and s.verwertbar for s in (ka.signale[n], kb.signale[n]))]
        ax2.set_xticks(range(len(SIGNALE)))
        ax2.set_xticklabels([KURZ[n] for n in SIGNALE])
        ax2.set_xlim(-0.6, len(SIGNALE) - 0.4)
        if diffs:
            ax2.text(0.5, 0.97, f"Median |Δf0| {de(float(np.median(diffs)), 2)} Hz · max. {de(max(diffs), 2)} Hz",
                     transform=ax2.transAxes, ha="center", va="top", fontsize=6.6, color=TEXT)
        ax2.legend(handles=[Line2D([], [], marker="o", ms=6, ls="none", mfc=farbe, mec="white", label=f"Aufnahme {na}"),
                            Line2D([], [], marker="s", ms=5.4, ls="none", mfc="white", mec=farbe, mew=1.4,
                                   label=f"Aufnahme {nb}")],
                   loc="lower center", ncol=2, fontsize=6.6, borderaxespad=0.2, columnspacing=1.5)
    else:
        ax2.text(0.5, 0.5, "keine zweite Haltemessung links", transform=ax2.transAxes, ha="center", va="center",
                 fontsize=7, color=TEXT_LEISE)
    ax2.set_xlabel("")
    # Legende der linken Grafik als Figurzeile
    fig.legend(handles=[Line2D([], [], marker="o", ms=6, ls="none", mfc="#555", mec="white", label="Peak (Median der Fingergipfel)"),
                        Line2D([], [], color=TEXT, lw=1.1, label="Median f(t)"),
                        Line2D([], [], color="#555", alpha=0.35, lw=5, solid_capstyle="butt", label="P5–P95 von f(t)")],
               loc="lower left", ncol=3, bbox_to_anchor=(0.06, -0.005), fontsize=6.4, columnspacing=1.2,
               handletextpad=0.4)
    return _svg(fig, "Seitenvergleich und Reproduzierbarkeit der Peakfrequenz")


# --- Pipeline-Schema ---------------------------------------------------------------------
def svg_pipeline() -> str:
    schritte = [("Video", "Smartphone", "Zeitstempel je Bild"),
                ("Handpunkte", "MediaPipe, 21 Punkte", "je Hand und Bild"),
                ("Bahnen", "Fingerspitze − Handmitte", "Hand − Kamerabewegung"),
                ("Filter, 1/f-Fit", "Bandpass 1–30 Hz", "Welch 4 s, 1/f-Hintergrund"),
                ("Spektrum, f(t)", "f0, SNR, Halbwertsbreite", "Zyklus-VK, Kategorie")]
    b, luecke, h = 130, 17.5, 66
    teile = ['<svg role="img" aria-label="Pipeline: Video, Handlandmarken, Bahnen, Filter, Spektrum und Variabilität" '
             'viewBox="0 0 730 92" xmlns="http://www.w3.org/2000/svg" class="pipeline">']
    for i, (titel, z1, z2) in enumerate(schritte):
        x = i * (b + luecke)
        teile.append(f'<rect x="{x:.1f}" y="10" width="{b}" height="{h}" rx="6" fill="#fafafa" stroke="#d2d2d2"/>')
        teile.append(f'<circle cx="{x + 13:.1f}" cy="24" r="7.5" fill="#191919"/>'
                     f'<text x="{x + 13:.1f}" y="27" text-anchor="middle" font-size="9" fill="#fff">{i + 1}</text>')
        teile.append(f'<text x="{x + 25:.1f}" y="27.5" font-size="10" font-weight="600" fill="#191919">'
                     f'{html.escape(titel)}</text>')
        teile.append(f'<text x="{x + 10:.1f}" y="48" font-size="8.2" fill="#666">{html.escape(z1)}</text>')
        teile.append(f'<text x="{x + 10:.1f}" y="62" font-size="8.2" fill="#666">{html.escape(z2)}</text>')
        if i < len(schritte) - 1:
            xa = x + b + 2
            teile.append(f'<path d="M{xa:.1f} 43 H{xa + luecke - 5:.1f}" stroke="#8a8a8a" stroke-width="1.2"/>'
                         f'<path d="M{xa + luecke - 5:.1f} 39.5 L{xa + luecke - 1:.1f} 43 L{xa + luecke - 5:.1f} 46.5" '
                         'fill="none" stroke="#8a8a8a" stroke-width="1.2"/>')
    teile.append("</svg>")
    return "".join(teile)


# --- Frequenzkarte je Aufnahme ---
def bild_fingerkarte(a: Aufnahme) -> str:
    """Frequenz je Finger, links gegen rechts; Handmitte (absolut) abgesetzt. Gleiche Achsen in allen Aufnahmen."""
    stil_setzen()
    zeilen = list(FINGER) + ["Hand"]
    y = [0, 1, 2, 3, 4, 5.5]
    fig, ax = plt.subplots(figsize=(BREITE_IN, 2.1))
    fig.subplots_adjust(left=0.17, right=0.985, top=0.86, bottom=0.2)
    ax.set_xlim(*analyse.HAUPT_BEREICH)
    ax.set_ylim(6.1, -0.6)
    ax.set_yticks(y)
    ax.set_yticklabels(list(FINGER) + ["Handmitte (absolut)"])
    ax.set_xlabel("Frequenz [Hz]")
    _de_achse(ax.xaxis, 0)
    ax.grid(axis="x")
    ax.axhline(4.75, color="#b0b0b0", lw=0.8)
    for seite, marker, versatz in (("links", "o", -0.17), ("rechts", "D", 0.17)):
        k, farbe = a.kachel.get(seite), FARBE_SEITE[seite]
        if k is None:
            continue
        if k.tremor and k.spanne:      # Band der Finger, die den Handbefund tragen
            lo, hi = k.spanne
            ax.add_patch(Rectangle((lo - 0.15, -0.45), hi - lo + 0.3, 4.9, color=farbe, alpha=0.1, lw=0, zorder=1))
        for name, zeile in zip(zeilen, y):
            s = k.signale[name]
            if not s.verwertbar or s.f0 is None:
                ax.text(analyse.HAUPT_BEREICH[1] - (1.0 if seite == "links" else 0.4), zeile, "–", color=farbe,
                        ha="center", va="center", fontsize=8)
                continue
            ax.plot([s.f0], [zeile + versatz], marker=marker, ms=5.6, ls="none", mfc=farbe if s.klar else "white",
                    mec=farbe, mew=1.1, zorder=3)
    fig.legend(handles=[Line2D([], [], marker="o", ls="none", color=FARBE_SEITE["links"], label="links"),
                        Line2D([], [], marker="D", ls="none", color=FARBE_SEITE["rechts"], label="rechts"),
                        Line2D([], [], marker="o", ls="none", mfc="white", mec="#777", label="offen: kein klarer Gipfel")],
               loc="upper left", ncol=3, fontsize=6.6)
    return _svg(fig, f"Frequenz je Finger, Aufnahme {a.buchstabe}")


def aufnahme_html(a: Aufnahme, r: dict | None) -> str:
    """Aufnahmeuebersicht: Foto (nur mit --standbilder), Kontrollskelett desselben Bildes, Fingerkarte."""
    kopf = f"{a.buchstabe} · {a.bedingung_text}, Ansicht {esc(a.ansicht)}"
    if r is None:
        return f'<section class="aufnahme"><h3>{kopf}</h3><p>Tracking nicht auswertbar: keine Hand erkannt.</p></section>'
    minuten, sekunden = divmod(r["t"], 60)
    unter = (f'{esc(a.kuerzel) + " · " if a.kuerzel != "unbekannt" else ""}Aufnahme {a.buchstabe} · '
             f'{int(minuten):02d}:{f"{sekunden:05.2f}".replace(".", ",")} · Bild {r["bild"]} · Seite automatisch zugeordnet. '
             f'Bahn der führenden Fingerspitze ({bahn_finger_text(r)}), '
             f'{de(BAHN_SEKUNDEN, 0)} s, {BAHN_FAKTOR}-fach (überall gleich).')
    bild = (f'<div class="paar"><div>{r["foto_svg"]}</div><div>{r["svg"]}</div></div>' if r["foto_svg"]
            else f'<div class="paar ohne-foto"><div>{r["svg"]}</div></div>')
    return (f'<section class="aufnahme"><h3>{kopf}</h3><figure>{bild}<figcaption>{unter}</figcaption></figure>'
            f'<figure>{bild_fingerkarte(a)}<figcaption>Schmales Band: Finger, die den Handbefund tragen. '
            "„–“: kein verwertbarer Wert.</figcaption></figure></section>")


# --- Standbilder mit Overlay ------------------------------------------------------------------
BILD_MAX_BREITE = 760     # JPEG-Breite im Bericht (px)
BAHN_SEKUNDEN = 1.0
BAHN_FAKTOR = 10          # fuer alle Haende und Aufnahmen gleich, sonst sind die Bahnen nicht vergleichbar


def _teilstuecke(punkte: np.ndarray) -> list[np.ndarray]:
    """Zusammenhaengende Stuecke ohne NaN (fuer Polylinien)."""
    ok = ~np.isnan(punkte).any(axis=1)
    d = np.diff(np.concatenate(([0], ok.astype(int), [0])))
    return [punkte[a:e] for a, e in zip(np.flatnonzero(d == 1), np.flatnonzero(d == -1)) if e - a >= 2]


def bahn_gefiltert(a: Aufnahme, sd: int, spitze: int = 8) -> np.ndarray:
    """Fingerspitze (Standard 8 = Zeigefinger) minus Handmitte (n, 2) wie in der Analyse aufbereitet: Tracking-Spruenge raus,
    kurze Luecken gefuellt, Bandpass 3-25 Hz (Tremorband) je zusammenhaengendem Abschnitt, sonst NaN."""
    lm = a.punkte[:, sd]
    xy = lm[:, spitze] - lm[:, analyse.HANDMITTE_PUNKTE, :].mean(axis=1)
    laenge = float(np.nanmedian(np.linalg.norm(lm[:, 0] - lm[:, 12], axis=1)))
    xy, _ = analyse.ausreisser_entfernen(a.t, xy, laenge)
    for j in range(2):
        xy[:, j], _ = analyse.luecken_fuellen(a.t, xy[:, j])
    fs = 1.0 / float(np.median(np.diff(a.t)))
    aus = np.full_like(xy, np.nan)
    for lo, hi in analyse.abschnitte(~np.isnan(xy).any(axis=1), 30):
        aus[lo:hi] = analyse.bandpass(xy[lo:hi], fs, *analyse.RICHTUNG_BAND)
    return aus


def standbild(a: Aufnahme, foto: bool = False) -> dict:
    """Ein Bild aus der Mitte (naechstes mit erkannten Haenden), auf die Haende zugeschnitten.

    foto=False (Standard): nur das Skelett auf grauer Flaeche, das Video wird nicht dekodiert.

    Das Bild kommt aus dem ffmpeg-Bilderstrom (dekodieren.bilder, nur im Speicher; gleiche Bilder
    und Farbbehandlung wie bei der Handerkennung). Rueckgabe: SVG-Text, Bildindex, Zeit, Vergroesserungsfaktor je Seite.
    """
    import cv2
    import dekodieren

    seiten = [analyse.HAENDE.index(sd) for sd in a.kachel]
    n = len(a.t)
    da = np.array([[not np.isnan(a.punkte[i, sd]).any() for sd in seiten] for i in range(n)])
    anzahl = da.sum(axis=1)
    i0 = min(np.flatnonzero(anzahl == anzahl.max()), key=lambda i: abs(i - n // 2))
    i0 = int(i0)
    seiten = [sd for sd, ok in zip(seiten, da[i0]) if ok]
    # Landmarken liegen in Auswertungskoordinaten (--max-breite): Bild in derselben Groesse
    v = a.kenn["video"]
    breite, hoehe = int(v.get("analyse_breite") or v["breite"]), int(v.get("analyse_hoehe") or v["hoehe"])
    if foto:
        info = dekodieren.untersuche(a.pfad_video)
        erzeuger = dekodieren.bilder(info, breite)
        try:
            bild = next(itertools.islice(erzeuger, i0, i0 + 1))
        finally:
            erzeuger.close()
        hoehe, breite = bild.shape[:2]

    # Bahn der Spitze des fuehrenden Fingers der Kachel (relativ zur Handmitte, gefiltert 3-25 Hz) ueber ~1 s
    fuehrend = {sd: lead_finger(a.kachel.get(analyse.HAENDE[sd])) for sd in seiten}
    halb = int(round(BAHN_SEKUNDEN * a.kenn["video"]["fps_median"] / 2))
    bahnen, alle = {}, []
    fenster = slice(max(0, i0 - halb), min(n, i0 + halb))
    for sd in seiten:
        spitzen_nr = analyse.FINGER[fuehrend[sd]]
        rel = bahn_gefiltert(a, sd, spitzen_nr)[fenster]
        abw = rel - np.nanmean(rel, axis=0)
        faktor = BAHN_FAKTOR
        spitze = a.punkte[i0, sd, spitzen_nr]
        pfad = spitze + faktor * abw
        bahnen[sd] = (pfad, faktor)
        alle.append(pfad[~np.isnan(pfad).any(axis=1)])
    punkte_alle = np.concatenate([a.punkte[i0, sd] for sd in seiten] + alle)
    x0, y0 = punkte_alle.min(axis=0)
    x1, y1 = punkte_alle.max(axis=0)
    rand = 0.14 * max(x1 - x0, y1 - y0) + 30
    cx0, cy0 = int(max(0, np.floor(x0 - rand))), int(max(0, np.floor(y0 - rand)))
    cx1, cy1 = int(min(breite, np.ceil(x1 + rand))), int(min(hoehe, np.ceil(y1 + rand)))
    cw, ch = cx1 - cx0, cy1 - cy0
    if foto:
        ausschnitt = bild[cy0:cy1, cx0:cx1]
        skal = min(1.0, BILD_MAX_BREITE / cw)
        klein = cv2.resize(ausschnitt, (int(round(cw * skal)), int(round(ch * skal))), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", klein[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, 82])
        if not ok:
            raise RuntimeError("JPEG-Kodierung fehlgeschlagen")
        daten = base64.b64encode(jpg.tobytes()).decode()
        grund = f'<image x="0" y="0" width="{cw}" height="{ch}" xlink:href="data:image/jpeg;base64,{daten}"/>'
    else:
        grund = f'<rect x="0" y="0" width="{cw}" height="{ch}" fill="#4a4a4a"/>'

    u = max(cw, ch) / 640.0     # Strichstaerke relativ zur Bildgroesse
    g = [f'<svg role="img" aria-label="Aufnahme {a.buchstabe}: Handskelett und vergrößerter Fingerbahn" '
         f'viewBox="0 0 {cw} {ch}" xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
         f'class="standbild">{grund}']
    versch = np.array([cx0, cy0])
    for sd in seiten:
        farbe = FARBE_SEITE[analyse.HAENDE[sd]]
        p = a.punkte[i0, sd] - versch
        # Skelett: weisser Saum + Seitenfarbe
        for lage, breite_s, f in (("saum", 3.6 * u, "#fff"), ("kern", 1.8 * u, farbe)):
            for v, w in HAND_VERBINDUNGEN:
                g.append(f'<line x1="{p[v, 0]:.1f}" y1="{p[v, 1]:.1f}" x2="{p[w, 0]:.1f}" y2="{p[w, 1]:.1f}" '
                         f'stroke="{f}" stroke-width="{breite_s:.2f}" stroke-linecap="round" '
                         f'opacity="{0.85 if lage == "saum" else 1}"/>')
        for j in range(21):
            if j in FINGERSPITZEN:
                continue
            g.append(f'<circle cx="{p[j, 0]:.1f}" cy="{p[j, 1]:.1f}" r="{2.1 * u:.2f}" fill="#fff" '
                     f'stroke="{farbe}" stroke-width="{1.2 * u:.2f}"/>')
        for j in FINGERSPITZEN:
            g.append(f'<circle cx="{p[j, 0]:.1f}" cy="{p[j, 1]:.1f}" r="{4.4 * u:.2f}" fill="{farbe}" '
                     f'stroke="#fff" stroke-width="{1.6 * u:.2f}"/>')
        m = a.punkte[i0, sd][list(analyse.HANDMITTE_PUNKTE)].mean(axis=0) - versch
        r = 5.6 * u
        g.append(f'<g stroke-linecap="round"><path d="M{m[0] - r:.1f} {m[1]:.1f}H{m[0] + r:.1f}M{m[0]:.1f} {m[1] - r:.1f}'
                 f'V{m[1] + r:.1f}" stroke="#fff" stroke-width="{4.2 * u:.2f}"/><path d="M{m[0] - r:.1f} {m[1]:.1f}'
                 f'H{m[0] + r:.1f}M{m[0]:.1f} {m[1] - r:.1f}V{m[1] + r:.1f}" stroke="{farbe}" '
                 f'stroke-width="{2 * u:.2f}"/></g>')
        pfad, faktor = bahnen[sd]
        for stueck in _teilstuecke(pfad - versch):
            pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in stueck)
            g.append(f'<polyline points="{pts}" fill="none" stroke="#fff" stroke-width="{4.4 * u:.2f}" '
                     f'stroke-linejoin="round" stroke-linecap="round" opacity="0.85"/>'
                     f'<polyline points="{pts}" fill="none" stroke="{farbe}" stroke-width="{2.2 * u:.2f}" '
                     f'stroke-linejoin="round" stroke-linecap="round"/>')
        sp = a.punkte[i0, sd, analyse.FINGER[fuehrend[sd]]] - versch
        g.append(f'<text x="{sp[0] + 8 * u:.1f}" y="{sp[1] - 8 * u:.1f}" font-size="{11 * u:.1f}" font-weight="600" '
                 f'fill="#fff" stroke="#000" stroke-opacity="0.55" stroke-width="{3 * u:.2f}" paint-order="stroke" '
                 f'style="font-family: var(--schrift)">×{faktor}</text>')
    g.append("</svg>")
    # Aufnahmeansicht: Foto ohne Skelett, nur R/L (anatomische Seite) am Handgelenk
    foto_svg = None
    if foto:
        m = [f'<svg role="img" aria-label="Aufnahme {a.buchstabe}: Originalbild" viewBox="0 0 {cw} {ch}" '
             f'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" class="aufnahmefoto">{grund}']
        r = 15 * u
        for sd in seiten:
            hand_p = a.punkte[i0, sd] - versch
            gelenk = hand_p[0]
            weg = gelenk - hand_p[9]                      # von der Hand weg, Richtung Unterarm
            weg = weg / max(float(np.linalg.norm(weg)), 1e-6)
            ziel = np.clip(gelenk + 3.2 * r * weg, r + 2, [cw - r - 2, ch - r - 2])
            farbe = FARBE_SEITE[analyse.HAENDE[sd]]
            m.append(f'<line x1="{gelenk[0]:.1f}" y1="{gelenk[1]:.1f}" x2="{ziel[0]:.1f}" y2="{ziel[1]:.1f}" '
                     f'stroke="#fff" stroke-width="{2 * u:.2f}"/><circle cx="{ziel[0]:.1f}" cy="{ziel[1]:.1f}" r="{r:.1f}" '
                     f'fill="{farbe}" stroke="#fff" stroke-width="{2 * u:.2f}"/><text x="{ziel[0]:.1f}" y="{ziel[1]:.1f}" '
                     f'text-anchor="middle" dominant-baseline="central" font-size="{18 * u:.1f}" font-weight="700" fill="#fff">'
                     f'{"L" if analyse.HAENDE[sd] == "links" else "R"}</text>')
        foto_svg = "".join(m) + "</svg>"
    return {"svg": "".join(g), "foto_svg": foto_svg, "bild": i0, "t": float(a.t[i0]), "hoch": ch > cw,
            "faktor": {analyse.HAENDE[sd]: f for sd, (_, f) in bahnen.items()},
            "finger": {analyse.HAENDE[sd]: n for sd, n in fuehrend.items()}}


def bahn_finger_text(r: dict) -> str:
    """Fuehrender Finger je Hand der Aufnahme, z. B. "links: Daumen, rechts: Zeigefinger"."""
    return ", ".join(f"{seite}: {n}" for seite, n in r["finger"].items())


_standbild_cache: dict = {}


def standbild_cached(a: Aufnahme, foto: bool = False) -> dict:
    """Je Aufnahme nur einmal erzeugen (volle und kompakte Fassung teilen es)."""
    schl = (a.sha, str(a.ordner), a.buchstabe, foto)
    if schl not in _standbild_cache:
        _standbild_cache[schl] = standbild(a, foto)
    return _standbild_cache[schl]


# =====================================================================================
# HTML
# =====================================================================================
CSS = """
:root{--schrift:-apple-system,"Helvetica Neue",Arial,sans-serif;--text:#191919;--leise:#666666;--linie:#e6e6e6;
--links:#257de0;--rechts:#f47230;--gut:#008a17;--warn:#f2a600;--krit:#ec4647}
*{box-sizing:border-box}
html{font-size:15px}
body{margin:0;background:#fff;color:var(--text);font-family:var(--schrift);line-height:1.5;
font-variant-numeric:tabular-nums;-webkit-font-smoothing:antialiased}
.seite{max-width:960px;margin:0 auto;padding:44px 32px 56px}
h1{font-size:1.9rem;font-weight:300;letter-spacing:-.01em;margin:.1rem 0 .2rem}
h2{font-size:1.05rem;font-weight:600;margin:2.6rem 0 .3rem;letter-spacing:.005em;break-after:avoid}
h2 .nr{color:var(--leise);font-weight:400;margin-right:.55rem}
h3{font-size:.95rem;font-weight:600;margin:0}
h4{font-size:.88rem;font-weight:600;margin:1.5rem 0 .25rem;break-after:avoid}
p{margin:.4rem 0}
.leise{color:var(--leise)}
.klein{font-size:.8rem}
.aufnahme{break-inside:avoid;margin-top:1.4rem}
.paar{display:grid;grid-template-columns:3fr 1fr;gap:.6rem;align-items:start}
.paar.ohne-foto{grid-template-columns:2fr 1fr}
.paar svg{width:100%;height:auto;max-height:100mm}
.intern{border:2px solid var(--krit);color:var(--krit);padding:.3rem .7rem;font-weight:600;font-size:.8rem;background:#fff}
.kopf{border-bottom:1px solid var(--linie);padding-bottom:1.4rem}
.kopf .hinweis{font-size:.78rem;color:var(--leise);letter-spacing:.04em;text-transform:uppercase}
.felder{display:grid;grid-template-columns:repeat(3,1fr);gap:.9rem 2rem;margin:1.5rem 0 0}
.feld dt{font-size:.7rem;color:var(--leise);text-transform:uppercase;letter-spacing:.06em}
.feld dd{margin:.1rem 0 0;font-size:.92rem;min-height:1.4rem}
.feld .linie{display:block;border-bottom:1px solid #b5b5b5;height:1.35rem}
.kurz{margin-top:1.6rem;background:#f6f8fa;border-left:3px solid var(--text);padding:1.1rem 1.4rem 1rem}
.kurz h2{margin:0 0 .5rem}
.kurz p{margin:.45rem 0;font-size:.95rem}
.kurz .vorbehalt{color:var(--leise);font-size:.82rem;margin-top:.7rem}
.matrix{display:grid;grid-template-columns:4.2rem 1fr 1fr;gap:.9rem;margin-top:.8rem;align-items:stretch}
.matrix .kopfzeile{font-size:.72rem;color:var(--leise);text-transform:uppercase;letter-spacing:.07em;align-self:end;padding-bottom:.1rem}
.matrix .zeilenkopf{font-size:.72rem;color:var(--leise);text-transform:uppercase;letter-spacing:.07em;align-self:center}
.kachel{border:1px solid var(--linie);border-radius:6px;padding:.85rem 1rem .8rem;break-inside:avoid;position:relative}
.kachel.s-links{border-left:4px solid var(--links)}
.kachel.s-rechts{border-left:4px solid var(--rechts)}
.kachel header{display:flex;align-items:baseline;gap:.5rem}
.kachel header .aufn{margin-left:auto;font-size:.72rem;color:var(--leise)}
.marke{display:inline-block;width:.62rem;height:.62rem;border-radius:2px;margin-right:.1rem;vertical-align:baseline}
.marke.links{background:var(--links)}.marke.rechts{background:var(--rechts)}
.hero{margin:.25rem 0 .4rem;line-height:1.05;display:flex;align-items:baseline;gap:.3rem}
.hero .zahl{font-size:2.9rem;font-weight:200;letter-spacing:-.02em}
.hero .einheit{font-size:1rem;color:var(--leise)}
.hero .unter{margin:0 0 0 .5rem;line-height:1.25}
.hero.kein{font-size:1.25rem;font-weight:300;color:var(--leise);line-height:1.2;padding:.35rem 0 .1rem;display:block}
.unter{font-size:.72rem;color:var(--leise);margin:.1rem 0 .5rem}
.werte{display:grid;grid-template-columns:auto 1fr;gap:.12rem .9rem;margin:0;font-size:.82rem}
.werte dt{color:var(--leise)}.werte dd{margin:0}
.qual{font-size:.8rem;margin:.65rem 0 0;padding-top:.5rem;border-top:1px solid var(--linie)}
.wdh{font-size:.76rem;color:var(--leise);margin:.35rem 0 0}
.st{white-space:nowrap}
.st i{font-style:normal;font-weight:700;margin-right:.25rem}
.st-gut i{color:var(--gut)}.st-warnung i{color:var(--warn)}.st-kritisch i{color:var(--krit)}.st-neutral i{color:#8a8a8a}
.schwellen{font-size:.74rem;color:var(--leise);margin-top:.6rem;line-height:1.4}
figure{margin:.7rem 0 0;break-inside:avoid}
figure svg{display:block;width:100%;height:auto}
figcaption{font-size:.76rem;color:var(--leise);margin-top:.2rem}
.pipeline{width:100%;height:auto;font-family:var(--schrift)}
.standbilder{display:grid;grid-template-columns:1fr 1fr;gap:1rem 1.2rem;margin-top:.6rem;align-items:start}
.standbilder figure{margin:0}
.standbilder .standbild{border-radius:4px}
table{border-collapse:collapse;width:100%;font-size:.78rem}
th{font-weight:600;text-align:left;color:var(--leise);font-size:.7rem;text-transform:uppercase;letter-spacing:.04em;
border-bottom:1px solid #b9b9b9;padding:.35rem .5rem .35rem 0;vertical-align:bottom}
td{padding:.28rem .5rem .28rem 0;border-bottom:1px solid var(--linie);vertical-align:top}
tr{break-inside:avoid}
td.z,th.z{text-align:right;white-space:nowrap}
td:first-child{white-space:nowrap}
tr.gruppe td{padding-top:.8rem;font-weight:600;border-bottom:1px solid #b9b9b9}
tr.leise td{color:#8a8a8a}
.messung td:first-child,.messung th:first-child{padding-left:0}
.liste{margin:.4rem 0;padding-left:1.1rem;font-size:.86rem}.liste li{margin:.3rem 0}
dl.glossar{display:grid;grid-template-columns:11rem 1fr;gap:.45rem 1.2rem;font-size:.84rem;margin:.5rem 0}
dl.glossar dt{font-weight:600}dl.glossar dd{margin:0;color:#333}
.fuss{margin-top:2.4rem;padding-top:.8rem;border-top:1px solid var(--linie);font-size:.74rem;color:var(--leise)}
.neue-seite{break-before:page}
@page{size:A4;margin:14mm}
@media print{
html{font-size:9.6pt}
.seite{max-width:none;padding:0}
.neue-seite{break-before:page;page-break-before:always}
h2{margin-top:1.6rem}
.neue-seite h2{margin-top:0}
.hero .zahl{font-size:2.3rem}
.kachel{padding:.6rem .85rem .55rem}
.kurz{padding:.8rem 1.1rem .75rem;margin-top:1rem}
.kurz p{font-size:.88rem;margin:.3rem 0}
.kopf{padding-bottom:.9rem}
.felder{margin-top:1rem;gap:.6rem 2rem}
.matrix{gap:.6rem;margin-top:.5rem}
h2{margin-top:1.2rem}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
@media (max-width:720px){.felder{grid-template-columns:1fr}.matrix{grid-template-columns:1fr}
.matrix .kopfzeile,.matrix .zeilenkopf{display:none}.standbilder{grid-template-columns:1fr}}
"""


def esc(x) -> str:
    return html.escape(str(x))


def status_html(stufe: str, text: str | None = None) -> str:
    farbe, symbol, wort = STATUS[stufe] if stufe in STATUS else ("#8a8a8a", "○", "")
    klasse = f"st-{stufe}" if stufe in STATUS else "st-neutral"
    return f'<span class="st {klasse}"><i aria-hidden="true">{symbol}</i>{esc(text or wort)}</span>'


def haupt_kacheln(aufnahmen: list[Aufnahme]) -> dict:
    """(Bedingung, Seite) -> Kacheln aller Aufnahmen in Buchstabenreihenfolge."""
    erg: dict = {}
    for a in aufnahmen:
        for seite, k in a.kachel.items():
            erg.setdefault((a.bedingung, seite), []).append(k)
    return erg


def bereich_text(werte, n: int = 1, einheit: str = "") -> str:
    werte = [w for w in werte if w is not None and np.isfinite(w)]
    if not werte:
        return "–"
    lo, hi = min(werte), max(werte)
    text = de(lo, n) if de(lo, n) == de(hi, n) else f"{de(lo, n)}–{de(hi, n)}"
    return text + einheit


def fehlende_haende(aufnahmen: list) -> dict:
    """(Bedingung, Seite) -> Text, wenn aufgenommen, die Hand aber in keiner Aufnahme auswertbar ist."""
    da = {(a.bedingung, seite) for a in aufnahmen for seite in a.kachel}
    erg = {}
    for a in aufnahmen:
        genannt = a.kenn.get("name", {}).get("seite", "unbekannt")
        for seite in analyse.HAENDE:
            if (a.bedingung, seite) not in da and genannt in (seite, "beide", "unbekannt"):
                # ohne Seitenangabe ist offen, ob die Hand im Bild sein sollte
                erg[(a.bedingung, seite)] = ("keine Hand dieser Seite erkannt" if genannt == "unbekannt" and a.kachel
                                             else "technisch nicht auswertbar")
    return erg


BEDINGUNG_NAME = {"ruhe": "Ruhe", "halte": "Halten"}


def luecken(aufnahmen: list, nicht_ausgewertet=(), ausstehend=()) -> tuple[dict, list[str]]:
    """Bedingungen ohne Auswertung: (Kacheltexte je (Bedingung, Seite), Saetze fuer den Kurzbefund).

    Eine fehlende Bedingung darf nicht wie ein unauffaelliger Befund wirken. „nicht aufgenommen“ steht nur,
    wenn jede vorhandene Aufnahme eine bekannte Bedingung hat.
    """
    da = {a.bedingung for a in aufnahmen}
    texte = {b: "aufgenommen, aber nicht auswertbar" for b in nicht_ausgewertet}
    texte.update({b: "noch nicht ausgewertet" for b in ausstehend})
    kacheln = {(b, s): t for b, t in texte.items() if b not in da for s in analyse.HAENDE}
    if da and da <= set(BEDINGUNG_NAME):
        for b in BEDINGUNG_NAME:
            if b not in da:
                texte.setdefault(b, "nicht aufgenommen")
    return kacheln, [f"{BEDINGUNG_NAME[b]}: {texte[b]}." for b in BEDINGUNG_NAME if b in texte and b not in da]


def kurzbefund(haupt: dict, kompakt: bool = False, ohne_hand: list[str] = (), fehlt: dict | None = None) -> list[str]:
    """Nur Beobachtetes: Bedingung, Seite, Frequenz, Amplitude, Messqualitaet. Keine Einordnung."""
    s: list[str] = []
    reihenfolge = sorted(haupt, key=lambda x: (x[0] != "halte", x[0], x[1] != "links"))
    for bed, seite in reihenfolge:
        for k in haupt[(bed, seite)]:
            kopf = f"{k.aufnahme.bedingung_text} {seite} (Aufnahme {k.aufnahme.buchstabe}): "
            if k.qualitaet == "kritisch":
                text = "technisch nicht beurteilbar" + ("" if kompakt else f" ({k.qualitaet_text})")
            else:
                if k.tremor:
                    text = f"Gipfel bei {de(k.peak)} Hz"
                else:
                    text = "kein übereinstimmender klarer Gipfel"
                text += f", Amplitude {de(k.amp, 1)} % Handlänge (RMS), Messqualität {STATUS[k.qualitaet][2]}"
                if k.qualitaet != "gut" and not kompakt:
                    text += f" ({k.qualitaet_text})"
            s.append(kopf + text + ".")
    s += [f"{ 'Halten' if bed == 'halte' else 'Ruhe' if bed == 'ruhe' else bed} {seite}: {text}."
          for (bed, seite), text in sorted((fehlt or {}).items())]
    s += [f"Aufnahme {b}: keine Hand erkannt, technisch nicht beurteilbar." for b in ohne_hand]
    return s


def kachel_html(bed_text: str, seite: str, liste: list[Kachel], fehlt: str | None = None,
                kompakt: bool = False) -> str:
    if not liste:
        return (f'<article class="kachel s-{seite}"><header><span class="marke {seite}"></span><h3>{bed_text} · {seite}</h3></header>'
                f'<p class="hero kein">{fehlt or "nicht aufgenommen"}</p></article>')
    k = liste[0]
    kopf = (f'<header><span class="marke {seite}"></span><h3>{bed_text} · {seite}</h3>'
            f'<span class="aufn">Aufnahme {k.aufnahme.buchstabe}</span></header>')
    if k.tremor:
        hero = (f'<p class="hero"><span class="zahl">{de(k.peak)}</span><span class="einheit">Hz</span>'
                f'<span class="unter">Peakfrequenz, Median der klaren<br>Fingersignale (n = {k.n_klar})</span></p>')
        werte = (f'<dl class="werte"><dt>Finger</dt><dd>{de(k.spanne[0])}–{de(k.spanne[1])} Hz</dd>'
                 f'<dt>Verlauf f(t)</dt><dd>Median {de(k.fmed)} Hz · SD {de(k.sd, 2)} Hz</dd>'
                 f'<dt>Stabilität</dt><dd><b>{esc(k.kategorie or "–")}</b> · Zyklus-VK {de(prozent(k.vk), 0)} %</dd>'
                 f'<dt>SNR · Amplitude</dt><dd>{de(k.snr, 0)} dB · {de(k.amp, 1)} % Handlänge (RMS)</dd></dl>')
        if kompakt:
            hero = (f'<p class="hero"><span class="zahl">{de(k.peak)}</span><span class="einheit">Hz</span>'
                    f'<span class="unter">Median aus {k.n_klar} Fingern<br>({de(k.spanne[0])}–{de(k.spanne[1])} Hz)</span></p>')
            werte = (f'<dl class="werte"><dt>Stabilität</dt><dd><b>{esc(k.kategorie or "–")}</b></dd>'
                     f'<dt>Amplitude</dt><dd>{de(k.amp, 1)} % Handlänge (RMS)</dd></dl>')
    else:
        rest = [k.signale[n].amplitude for n in FINGER if k.signale[n].amplitude is not None]
        hero = f'<p class="hero kein">{kein_befund(k)}</p>'
        werte = "" if k.qualitaet == "kritisch" else (
            f'<p class="unter">Keine zwei Finger mit übereinstimmendem klaren Gipfel (Abstand ≤ {de(FINGER_UEBEREIN_HZ)} Hz). '
            f'Bewegung der Finger {bereich_text(rest, 1)} % Handlänge (RMS 1–30 Hz).</p>')
    qual = f'<p class="qual">{status_html(k.qualitaet)} <span class="leise">· {esc(k.qualitaet_text)}</span></p>'
    wdh = ""
    for w in liste[1:]:
        if w.tremor:
            wdh += (f'<p class="wdh">Wiederholung {w.aufnahme.buchstabe}: {de(w.peak)} Hz, SD {de(w.sd, 2)} Hz, '
                    f'{esc(w.kategorie or "–")}; {status_html(w.qualitaet)}</p>')
        else:
            wdh += f'<p class="wdh">Wiederholung {w.aufnahme.buchstabe}: {kein_befund(w)}</p>'
    return f'<article class="kachel s-{seite}">{kopf}{hero}{werte}{qual}{wdh}</article>'


def matrix_html(haupt: dict, fehlt: dict | None = None, kompakt: bool = False) -> str:
    zeilen = [("ruhe", "Ruhe"), ("halte", "Halten")]
    teile = ['<div class="matrix" role="group" aria-label="Ergebnis-Matrix Ruhe und Halten nach Seite">'
             '<span></span><span class="kopfzeile">links</span><span class="kopfzeile">rechts</span>']
    for bed, text in zeilen:
        teile.append(f'<span class="zeilenkopf">{text}</span>')
        for seite in ("links", "rechts"):
            teile.append(kachel_html(text, seite, haupt.get((bed, seite), []), (fehlt or {}).get((bed, seite)), kompakt))
    teile.append("</div>")
    return "".join(teile)


def signal_status(s: Signal) -> tuple[str, str]:
    """(Stufe, Text) der Qualitaetsspalte eines Signals."""
    kn = s.kenn
    if not s.verwertbar:
        return "kritisch", "nicht verwertbar" + (f" ({kn['ausreisser_entfernt_anteil'] * 100:.0f} % Sprünge)"
                                                  if kn.get("ausreisser_entfernt_anteil", 0) > analyse.FEHLEND_GRENZE else "")
    extras = [w for w in s.kurzwarnungen if w != "kein klarer Gipfel"]
    if not s.klar:
        return "neutral", "kein klarer Gipfel" + ("; " + "; ".join(extras) if extras else "")
    if extras:
        return "warnung", "; ".join(extras)
    return "gut", ""


def kennwert_zeilen(a: Aufnahme, seite: str) -> str:
    k = a.kachel[seite]
    farbe = FARBE_SEITE[seite]
    zeilen = [f'<tr class="gruppe"><td colspan="9"><span class="marke {seite}"></span> '
              f'{a.bedingung_text} · {seite} <span class="leise" style="font-weight:400">· Aufnahme {a.buchstabe}, '
              f'Ansicht {esc(a.ansicht)}</span></td></tr>']
    for name in SIGNALE:
        s = k.signale[name]
        kn = s.kenn
        stufe, qual = signal_status(s)
        zeilenklasse = ' class="leise"' if not s.klar or not s.verwertbar else ""
        v = s.verlauf
        zelle = lambda x, n: de(x, n) if (s.klar and s.verwertbar) else "–"      # noqa: E731
        f0 = de(s.f0, 2) if s.verwertbar and s.f0 is not None else "–"
        zeilen.append(
            f"<tr{zeilenklasse}><td>{esc(name)}</td>"
            f'<td class="z">{f0}</td><td class="z">{de(kn.get("ueberhoehung_db"), 1) if s.verwertbar else "–"}</td>'
            f'<td class="z">{de(kn.get("snr_db"), 1) if s.verwertbar else "–"}</td>'
            f'<td class="z">{zelle(s.fwhm, 2)}</td><td class="z">{zelle(v["sd"] if v else None, 2)}</td>'
            f'<td class="z">{zelle(s.zyklus_vk * 100 if s.zyklus_vk is not None else None, 0)}</td>'
            f'<td class="z">{de(s.amplitude, 2) if s.verwertbar else "–"}</td>'
            f"<td>{status_html(stufe, qual or None)}</td></tr>")
    return "".join(zeilen)


def messbedingungen_html(aufnahmen: list[Aufnahme]) -> str:
    z = ['<table class="messung"><thead><tr><th>Aufnahme</th><th class="z">Bildrate</th><th class="z">Dauer</th>'
         '<th class="z">Kamera-RMS 3–25 Hz</th><th class="z">Erkannt L/R</th></tr></thead><tbody>']
    for a in aufnahmen:
        v = a.kenn["video"]
        kam = a.kenn["kamera_bewegung"]
        ver = max([k.signale["Hand"].kenn.get("kamera_rms_verhaeltnis") or 0 for k in a.kachel.values()] or [0])
        hk = a.kenn["haende"]
        erk = " / ".join(f"{hk[sd]['anteil_erkannt'] * 100:.0f} %" if hk[sd]["erkannt"] else "–" for sd in analyse.HAENDE)
        z.append(f"<tr><td><b>{a.buchstabe}</b> {a.bedingung_text}, {esc(a.ansicht)}</td>"
                 f'<td class="z">{de(v["fps_median"], 0)} /s</td><td class="z">{de(v["dauer_s"], 1)} s</td>'
                 f'<td class="z">{de(kam["rms_tremorband_px"], 2)} px ({de(ver * 100, 0)} %)</td><td class="z" style="white-space:nowrap">{erk}</td></tr>')
    z.append("</tbody></table>")
    return "".join(z)


GRENZEN = [
    "Kein EMG: Das Agonist/Antagonist-Muster (Alternation, Synchronie) ist mit diesem Verfahren nicht beurteilbar.",
    "Keine Provokationsmanöver aufgezeichnet (Gewicht, Dual-Task/Distraktion, Entrainment): Auslenkbarkeit ist nicht beurteilt.",
    "Kurze Aufnahmen (7–11 s): Frequenzauflösung ca. 0,25 Hz (4-s-Welch-Fenster), Frequenzvariabilität nur innerhalb der "
    "Aufnahme. Die 2-s-Fenster lösen nur ca. 0,5 Hz auf; die Verlaufs-SD enthält Schätzrauschen und ist eine obere Schranke der "
    "tatsächlichen Frequenzschwankung.",
    "Die Peakfrequenz f0 folgt dem Spektralgipfel; bei breiten Gipfeln (Halbwertsbreite ≥ 0,6 Hz) ist sie weniger stabil als "
    "der Median des Frequenzverlaufs. Beide Zahlen werden deshalb genannt.",
    "Amplitude nur relativ (% Handlänge, RMS 1–30 Hz), kein Millimetermaßstab; zwischen Aufnahmen mit anderem Blickwinkel "
    "nicht vergleichbar.",
    "Ruhe-Aufnahme in Seitenansicht: Die kamerafernere Hand ist kleiner im Bild, der Abbildungsmaßstab beider Hände unterscheidet sich. "
    "Links/rechts folgt der MediaPipe-Beschriftung (Rückkamera, an einem Video mit bekannter Seite geprüft).",
    "Tracking: Die Handpunkte stammen aus einem Bilderkennungsmodell (MediaPipe); dessen Eigenrauschen und Tracking-Sprünge sind "
    "erst mit Referenzaufnahmen belegbar. Die Validierung mit Rauschboden-Aufnahme (Hand ruhig aufgelegt) und Taktgeber-Test "
    "(Metronom, 3 und 4 Hz) steht aus.",
    "Stabilitätskategorien und Qualitätsschwellen sind vorläufige Arbeitsgrenzen ohne Normdaten.",
    "Das Hand-Signal (absolut) ist von Kamerabewegung und Haltedrift abhängiger als die Fingersignale (relativ zur Handmitte).",
]


def vergleichs_paare(haupt: dict) -> tuple[list, str]:
    """Vergleichspaare (Titel, Kachel, Kachel) und die Kernaussage zum Seitenvergleich."""
    hl, hr, rr, rl = (haupt.get(("halte", "links"), []), haupt.get(("halte", "rechts"), []),
                      haupt.get(("ruhe", "rechts"), []), haupt.get(("ruhe", "links"), []))
    paare = []

    def brauchbar(*kacheln) -> bool:        # je Paar: beide mit Gipfel und Frequenzverlauf
        return all(k.tremor and k.sd is not None and k.fmed is not None for k in kacheln)

    def seitenpaar(links, rechts):          # nur zwei Haende derselben Aufnahme
        return next(((li, re_) for li in links for re_ in rechts
                     if li.aufnahme is re_.aufnahme and brauchbar(li, re_)), None)

    if len(hl) > 1 and brauchbar(hl[0], hl[1]):
        paare.append((f"Halten links: Aufnahme {hl[0].aufnahme.buchstabe} gegen {hl[1].aufnahme.buchstabe} (Reproduzierbarkeit)", hl[0], hl[1]))
    for name, paar in (("Halten", seitenpaar(hl, hr)), ("Ruhe", seitenpaar(rl, rr))):
        if paar:
            paare.append((f"{name}: links gegen rechts (Aufnahme {paar[0].aufnahme.buchstabe})", *paar))
    if hr and rr and brauchbar(hr[0], rr[0]):
        paare.append(("Rechts: Halten gegen Ruhe", hr[0], rr[0]))
    if hl and rl and brauchbar(hl[0], rl[0]):
        paare.append(("Links: Halten gegen Ruhe", hl[0], rl[0]))
    if paare and all(abs(a.fmed - b.fmed) <= (a.sd + b.sd) / 2 for _, a, b in paare):
        arten = []
        if any(a.seite != b.seite for _, a, b in paare):
            arten.append("Seiten")
        if any(a.seite == b.seite and a.aufnahme.bedingung_text == b.aufnahme.bedingung_text for _, a, b in paare):
            arten.append("Aufnahmen")
        if any(a.aufnahme.bedingung_text != b.aufnahme.bedingung_text for _, a, b in paare):
            arten.append("Bedingungen")
        was = " und ".join([", ".join(arten[:-1]), arten[-1]] if len(arten) > 1 else arten)
        aussage = (f"Zwischen {was or 'den Vergleichspaaren'} unterscheidet sich der Median des Frequenzverlaufs um höchstens "
                   f"{de(max(abs(a.fmed - b.fmed) for _, a, b in paare), 2)} Hz, innerhalb der Frequenzstreuung der Aufnahmen; "
                   f"die Peakfrequenzen weichen bis {de(max(abs(a.peak - b.peak) for _, a, b in paare), 2)} Hz ab (breite Gipfel).")
    elif paare:
        aussage = "Mindestens ein Vergleich übersteigt die Frequenzstreuung innerhalb der Aufnahme (Tabelle)."
    else:
        aussage = "Es liegen keine vergleichbaren Aufnahmen vor."
    return paare, aussage


# Druck: @page-Randfeld setzt den Hinweis auf jede Seite, ohne Inhalt zu verdecken
# Der Bericht braucht weder Skripte noch Netz: nur Inline-Stil und eingebettete data:-Bilder (Standbilder).
CSP_META = ('<meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'">')
INTERN_HINWEIS = ('<style>@page{@top-right{content:"Interne Fassung – enthält Fotos";color:#c0262b;'
                  'font:600 7pt Helvetica,Arial,sans-serif}}</style>'
                  '<p class="intern">Interne Fassung – enthält Fotos der untersuchten Person</p>')


def erzeuge_leer(aufnahmen: list[Aufnahme], kennung: str | None, zusatz: list[str] = ()) -> str:
    """Bericht, wenn in keiner Aufnahme eine Hand erkannt wurde (gueltiges Ergebnis)."""
    saetze = "".join(f"<p>{esc(t)}</p>" for t in kurzbefund({}, ohne_hand=[a.buchstabe for a in aufnahmen]) + list(zusatz))
    return ('<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">'
            f'{CSP_META}<title>Videogestützte Tremoranalyse</title>'
            f'<style>{CSS}</style></head><body><main class="seite"><header class="kopf">'
            '<p class="hinweis">Experimentelles Messverfahren, kein Medizinprodukt · Forschung und Lehre, keine Diagnose</p><h1>Videogestützte Tremoranalyse</h1>'
            f'<dl class="felder">{kennung_feld(aufnahmen, kennung)}'
            f'<div class="feld"><dt>Aufnahmedatum</dt><dd>{min(a.datum for a in aufnahmen):%d.%m.%Y}</dd></div></dl></header>'
            f'<section class="kurz"><h2>Kurzergebnis</h2>{saetze}</section></main></body></html>')


def erzeuge_html(aufnahmen: list[Aufnahme], kennung: str | None = None, standbilder_foto: bool = False, nicht_ausgewertet=(), ausstehend=()) -> str:
    if not any(a.kachel for a in aufnahmen):
        return erzeuge_leer(aufnahmen, kennung, luecken(aufnahmen, nicht_ausgewertet, ausstehend)[1])
    stil_setzen()
    haupt = haupt_kacheln(aufnahmen)
    leer_kacheln, leer_saetze = luecken(aufnahmen, nicht_ausgewertet, ausstehend)
    kacheln = [k for a in sorted(aufnahmen, key=lambda x: (x.bedingung != "halte", x.buchstabe))
               for k in a.kachel.values()]
    # Reihenfolge der Zeilen in Karte, Details und Tabelle: Halten (A, B), danach Ruhe; links vor rechts
    kacheln = sorted(kacheln, key=lambda k: (k.aufnahme.bedingung != "halte", k.aufnahme.buchstabe,
                                              analyse.HAENDE.index(k.seite)))
    datum = min(a.datum for a in aufnahmen)
    datum_text = datum.strftime("%d.%m.%Y")
    modell = next((a.modell for a in aufnahmen if a.modell), "Gerät unbekannt")
    fps = np.median([a.kenn["video"]["fps_median"] for a in aufnahmen])
    dauern = [a.kenn["video"]["dauer_s"] for a in aufnahmen]
    rueck = all(a.kenn.get("kamera") == "rueck" for a in aufnahmen)

    g = detail_global(kacheln)
    karte = bild_karte(kacheln)
    details = [bild_detail(k, g) for k in kacheln]
    erste_links = haupt.get(("halte", "links"), [])
    paar = (erste_links[0], erste_links[1]) if len(erste_links) > 1 and all(k.tremor for k in erste_links[:2]) else None
    vergleich = bild_vergleich(kacheln, paar)
    mit_hand = [a for a in aufnahmen if a.kachel]
    standbilder = {a.buchstabe: standbild_cached(a, standbilder_foto) for a in mit_hand}

    klare = [(s.f0, k) for k in kacheln for s in k.signale.values() if s.klar and s.verwertbar and s.f0 is not None]
    ohne = [f"{k.aufnahme.bedingung_text} {k.seite}" for k in kacheln if not k.tremor]
    karte_aussage = ((f"Alle {len(klare)} klaren Gipfel liegen zwischen {de(min(f for f, _ in klare))} und "
                      f"{de(max(f for f, _ in klare))} Hz" if klare else "Keine klaren Gipfel")
                     + (f"; {', '.join(ohne)} ohne übereinstimmenden Gipfel oder nicht beurteilbar" if ohne else ""))

    o = [f'<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">{CSP_META}<meta name="viewport" content="width=device-width,initial-scale=1">'
         f"<title>Videogestützte Tremoranalyse – Messbericht {datum_text}</title><style>{CSS}</style></head>"
         '<body><main class="seite">']
    # Kopf
    o.append('<header class="kopf"><p class="hinweis">Experimentelles Messverfahren, kein Medizinprodukt · Forschung und Lehre, keine Diagnose</p>'
             "<h1>Videogestützte Tremoranalyse – Messbericht</h1>"
             '<dl class="felder">'
             f'{kennung_feld(aufnahmen, kennung)}'
             '<div class="feld"><dt>Geburtsdatum</dt><dd><span class="linie"></span></dd></div>'
             '<div class="feld"><dt>Untersucher</dt><dd><span class="linie"></span></dd></div>'
             f'<div class="feld"><dt>Aufnahmedatum</dt><dd>{datum_text}</dd></div>'
             f'<div class="feld"><dt>Gerät</dt><dd>{esc(modell)}, {"Rückkamera, " if rueck else ""}{de(fps, 0)} Bilder/s</dd></div>'
             f'<div class="feld"><dt>Aufnahmen</dt><dd>{len(aufnahmen)}, Gesamtdauer {de(sum(dauern), 1)} s '
             f'({" · ".join(de(d, 1) for d in dauern)} s)</dd></div>'
             "</dl></header>")
    # Aufnahmeuebersicht: was wurde aufgenommen, welche Hand, was gemessen
    if standbilder_foto:
        o.append(INTERN_HINWEIS)
    o.append('<section><h2>Aufnahmeübersicht</h2>'
             '<p class="klein leise">L/R meint die Seite der untersuchten Person, automatisch zugeordnet und nicht bestätigt. '
             "Skelett: 21 Punkte, Kreuz = Handmitte.</p>"
             + "".join(aufnahme_html(a, standbilder.get(a.buchstabe))
                       for a in sorted(aufnahmen, key=lambda x: (x.bedingung != "ruhe", x.buchstabe))) + "</section>")
    # 1 Kurzergebnis
    saetze = "".join(f"<p>{esc(t)}</p>" for t in kurzbefund(haupt, fehlt=fehlende_haende([x for x in aufnahmen if x.kachel]), ohne_hand=[a.buchstabe for a in aufnahmen if not a.kachel])
                     + leer_saetze)
    o.append(f'<section class="kurz" aria-labelledby="h-kurz"><h2 id="h-kurz"><span class="nr">1</span>Kurzergebnis</h2>{saetze}'
             '<p class="vorbehalt">Nur Messwerte, keine Einordnung. Die klinische Beurteilung obliegt dem Untersucher.</p></section>')
    # 2 Matrix
    o.append('<section><h2><span class="nr">2</span>Ergebnis-Matrix: Ruhe und Halten, links und rechts</h2>'
             + matrix_html(haupt, {**fehlende_haende(aufnahmen), **leer_kacheln}) +
             f'<p class="schwellen">Kachelwert = Median der klaren Fingersignale (Gipfel ≥ {de(analyse.UEBERHOEHUNG_MIN_DB, 0)} dB über dem 1/f-Hintergrund, SNR ≥ {de(analyse.SNR_MIN_DB, 0)} dB). '
             f"Stabilität (vorläufige Arbeitsgrenzen, keine Normdaten): <b>frequenzstarr</b> SD &lt; {de(STARR_SD_HZ)} Hz und VK &lt; {de(STARR_VK * 100, 0)} %; "
             f"<b>variabel</b> SD &gt; {de(VARIABEL_SD_HZ)} Hz oder VK &gt; {de(VARIABEL_VK * 100, 0)} %; sonst <b>mäßig variabel</b>. "
             "Qualität: ✔ gut, ▲ Warnung, ✖ kritisch (Kriterien im Anhang).</p></section>")
    # 3 Tremorkarte
    o.append('<section class="neue-seite"><h2><span class="nr">3</span>Tremorkarte</h2>'
             f"<p><b>{esc(karte_aussage)}.</b></p>"
             f'<figure>{karte}<figcaption>Lesart: Punkt = Spektralgipfel f0 des Signals, Balken = Streuung (P5–P95) des Frequenzverlaufs f(t); '
             "Hohlpunkt = kein klarer Gipfel (nur Maximum im Rauschen) oder nicht verwertbar. "
             f"{esc(KARTE_HERKUNFT)}</figcaption></figure></section>")
    # 4 Technik
    o.append('<section class="neue-seite"><h2><span class="nr">4</span>Technik und Methode</h2>'
             "<p><b>Aus Videobildern werden 21 Handpunkte je Bild, daraus Bahnen, Spektren und die Frequenzvariabilität.</b></p>"
             f"<figure>{svg_pipeline()}<figcaption>Verarbeitungskette; alle Schritte laufen lokal."
             + (" Dieser Bericht enthält Fotoausschnitte aus den Videos." if standbilder_foto else " Dieser Bericht enthält keine Fotos.")
             + "</figcaption></figure>"
             "<h3 style='margin-top:1.4rem'>Messbedingungen</h3>" + messbedingungen_html(aufnahmen) +
             '<p class="klein leise" style="margin-top:.5rem">Kamera-RMS: Bewegung des Hintergrunds im Tremorband, in Klammern '
             "als Anteil am RMS des Hand-Signals (Warnung ab 30 %). „Erkannt“: Anteil der Bilder mit Handerkennung.</p></section>")
    # 5 Details
    det = []
    for k, svg in zip(kacheln, details):
        if k.tremor:
            kopf = (f"Peak {de(k.peak)} Hz, Zeitverlauf-SD {de(k.sd, 2)} Hz, Zyklus-VK {de(prozent(k.vk), 0)} % – {esc(k.kategorie or '–')}")
        else:
            kopf = kein_befund(k)
        rang = amplitude_rangfolge(k)
        rang = (f'<p class="klein leise" style="margin:.1rem 0 0">Führend: {esc(lead_finger(k))}. Amplitude je Finger '
                f'mit klarem Gipfel, % Handlänge (RMS): {esc(rang)}</p>') if lead_signal(k) else ""
        det.append(f'<figure><h4><span class="marke {k.seite}"></span> {k.aufnahme.bedingung_text} · {k.seite} '
                   f'<span class="leise" style="font-weight:400">(Aufnahme {k.aufnahme.buchstabe})</span>: {kopf}</h4>{svg}{rang}'
                   '<figcaption>Spektrum: je Signal auf den Gipfel normiert (ohne klaren Gipfel: auf den Median), gestrichelt 1/f-Hintergrund des führenden Fingers · '
                   "f(t), Histogramm, Zeitverlauf: führender Finger (größte Amplitude unter den Fingern mit klarem Gipfel, "
                   "je Zeile im Diagramm genannt); Band = ±1 SD, Striche = Fenster ohne klaren Gipfel.</figcaption></figure>")
    o.append('<section class="neue-seite"><h2><span class="nr">5</span>Detailgrafiken je Bedingung und Seite</h2>'
             f"<p class=\"klein leise\">Einheitliche Achsen in allen Zeilen: Frequenz 2–25 Hz (Spektrum), {de(g['f'][0], 0)}–{de(g['f'][1], 0)} Hz "
             f"(Verlauf, Histogramm), Zeit 0–{de(g['dauer'], 0)} s, Auslenkung ±{de(g['amp'], 1)} % der Handlänge. Grau hinterlegt: 5–8 Hz (mittel), "
             "8–12 Hz (hoch).</p>" + "".join(det))
    # 6 Seitenvergleich (im selben Fluss, nach den Details)
    paare, aussage = vergleichs_paare(haupt)
    vergl_zeilen = []
    for titel, k1, k2 in paare:
        dp, dm = abs(k1.peak - k2.peak), abs(k1.fmed - k2.fmed)
        sd = (k1.sd + k2.sd) / 2
        vergl_zeilen.append(f"<tr><td>{esc(titel)}</td><td class=\"z\">{de(dp, 2)}</td><td class=\"z\">{de(dm, 2)}</td>"
                            f"<td class=\"z\">{de(dm / sd, 1)}</td><td>{'innerhalb der Streuung (≤ 1 SD)' if dm <= sd else 'größer als die Streuung'}</td></tr>")
    o.append(f'<h2 style="margin-top:2.4rem"><span class="nr">6</span>Seitenvergleich und Reproduzierbarkeit</h2><p><b>{esc(aussage)}</b></p>'
             f'<figure>{vergleich}<figcaption>Links: Punkt = Peakfrequenz (Median der klaren Fingergipfel), Strich = Median f(t), Balken = P5–P95 von f(t). '
             + ("Rechts: Gipfel je Signal in Aufnahme A (Kreis) und B (Quadrat)." if paar else "")
             + "</figcaption></figure>"
             '<table style="margin-top:.8rem"><thead><tr><th>Vergleich</th><th class="z">Δ Peak [Hz]</th><th class="z">Δ Median f(t) [Hz]</th>'
             '<th class="z">Δ in SD</th><th>Einordnung</th></tr></thead><tbody>' + "".join(vergl_zeilen) +
             "</tbody></table></section>")
    # 7 Tabelle
    tz = []
    for k in kacheln:
        tz.append(kennwert_zeilen(k.aufnahme, k.seite))
    o.append('<section class="neue-seite"><h2><span class="nr">7</span>Kennwerte aller Signale</h2>'
             '<table><thead><tr><th>Signal</th><th class="z">f0 [Hz]</th><th class="z">Überh. [dB]</th><th class="z">SNR [dB]</th>'
             '<th class="z">FWHM [Hz]</th><th class="z">SD f(t) [Hz]</th><th class="z">Zyklus-VK [%]</th><th class="z">Amplitude [% HL]</th>'
             "<th>Qualität</th></tr></thead><tbody>" + "".join(tz) + "</tbody></table>"
             f'<p class="klein leise" style="margin-top:.6rem">Amplitude = RMS 1–30 Hz in % Handlänge (HL). FWHM-Auflösungsgrenze ca. 0,4 Hz. '
             "„–“ = nicht bestimmt (kein klarer Gipfel oder nicht verwertbar); graue Zeilen ohne klaren Gipfel zeigen nur das Maximum im Rauschen. "
             "Hand = absolutes Signal (kamerabereinigt), Finger = Spitze minus Handmitte.</p></section>")
    # 8 Grenzen, 9 Anhang
    ref_zeilen = "".join(f"<tr><td>{esc(n)}</td><td>{esc(f)}</td><td>{esc(au)}</td><td>{esc(st)}</td></tr>" for n, f, au, st in ((x.name, x.frequenz, x.auftreten, x.stabilitaet) for x in FORMEN))
    o.append('<section class="neue-seite"><h2><span class="nr">8</span>Methodische Grenzen</h2><ul class="liste">'
             + "".join(f"<li>{esc(t)}</li>" for t in GRENZEN) + "</ul>"
             '</section><section class="neue-seite"><h2><span class="nr">9</span>Anhang</h2><h3 style="margin-top:.6rem">Referenz: Tremorformen</h3>'
             f"<p class=\"klein leise\">Frequenzbereiche: niedrig ca. 3–5 Hz, mittel 5–8 Hz, hoch &gt; 8 Hz. {esc(KARTE_HERKUNFT)} "
             "Keine Diagnosekriterien.</p>"
             '<table><thead><tr><th>Tremorform</th><th>Frequenz</th><th>Auftreten</th><th>Frequenzstabilität</th></tr></thead><tbody>'
             + ref_zeilen + "</tbody></table>"
             '<h3 style="margin-top:1.4rem">Quellen</h3><ul class="liste klein">'
             + "".join(f"<li>{esc(q)}</li>" for q in QUELLEN) + "</ul>"
             '<h3 style="margin-top:1.4rem">Glossar</h3><dl class="glossar">'
             "<dt>Peakfrequenz f0</dt><dd>Frequenz des Spektralgipfels mit der größten Überhöhung über dem 1/f-Hintergrund (3–25 Hz), per Parabel verfeinert. "
             "Kachelwert: Median der klaren Fingersignale.</dd>"
             "<dt>1/f-Hintergrund</dt><dd>Armschwanken und Haltungsdrift erzeugen ein zu höheren Frequenzen abfallendes Spektrum (Leistung ∝ 1/f<sup>b</sup>). "
             "Der Gipfel wird gegen diesen angepassten Verlauf gemessen, nicht gegen den höchsten Punkt.</dd>"
             f"<dt>Überhöhung</dt><dd>Gipfelleistung im Verhältnis zum 1/f-Hintergrund an derselben Frequenz in dB; ab {de(analyse.UEBERHOEHUNG_MIN_DB, 0)} dB gilt der Gipfel als klar.</dd>"
             f"<dt>SNR</dt><dd>Gipfelleistung im Verhältnis zur mittleren Leistung im Band 18–30 Hz (Rauschboden-Proxy) in dB; unter {de(analyse.SNR_MIN_DB, 0)} dB kein klarer Gipfel.</dd>"
             f"<dt>Frequenzverlauf f(t)</dt><dd>Gipfelfrequenz in gleitenden Fenstern ({de(VERLAUF_FENSTER_S, 0)} s, Schritt {de(VERLAUF_SCHRITT_S)} s) im Band f0 ± {de(VERLAUF_BAND_HZ)} Hz; "
             f"Fenster unter {de(VERLAUF_MIN_UEBERHOEHUNG_DB, 0)} dB Überhöhung bleiben unberücksichtigt. SD = Streuung, P5–P95 = mittlere 90 % der Werte.</dd>"
             "<dt>VK (Variationskoeffizient)</dt><dd>Standardabweichung durch Mittelwert der Zyklusfrequenzen aus Nulldurchgängen im Schmalband f0 ± 2 Hz; "
             "misst die Zyklus-zu-Zyklus-Schwankung.</dd>"
             "<dt>FWHM</dt><dd>Halbwertsbreite des Spektralgipfels (Breite auf halber Höhe über dem Hintergrund) im Welch-Spektrum; schmal = regelmäßige Schwingung, "
             "untere Grenze durch das 4-s-Fenster ca. 0,4 Hz.</dd>"
             f"<dt>Stabilitätskategorie</dt><dd>Frequenzstarr: SD &lt; {de(STARR_SD_HZ)} Hz und VK &lt; {de(STARR_VK * 100, 0)} %; variabel: SD &gt; {de(VARIABEL_SD_HZ)} Hz oder VK &gt; {de(VARIABEL_VK * 100, 0)} %; "
             "dazwischen mäßig variabel. Vorläufige Arbeitsgrenzen, keine Normdaten; Kachelwert aus dem Median der klaren Fingersignale.</dd>"
             "<dt>Qualitätsampel</dt><dd>✔ gut; ▲ Warnung bei ≥ 5 % Tracking-Sprüngen, &gt; 5 % Bildern ohne Erkennung oder nicht verwertbarem Signal; "
             "✖ kritisch bei &lt; 80 % Erkennung oder weniger als 3 verwertbaren Signalen.</dd>"
             "<dt>Amplitude</dt><dd>RMS der Fingerspitzenauslenkung entlang der Hauptrichtung in Prozent der Handlänge (Handgelenk bis Mittelfingerspitze); kein Millimetermaß.</dd>"
             "</dl>"
             f'<p class="fuss">Erstellt am {datetime.now().strftime("%d.%m.%Y")} mit befundbericht.py aus den Ergebnissen von tremor.py (analyse.py, kamera.py, tracking.py). '
             "Die Videodateien wurden nur gelesen. Experimentelles Messverfahren, kein Medizinprodukt; nicht zur Diagnose oder Therapieentscheidung verwenden.</p>"
             "</section></main></body></html>")
    return "".join(o)


# =====================================================================================
# Kompakte PDF-Fassung (hoechstens 2 Seiten A4)
# =====================================================================================
CHROME_PFADE = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary")
MAX_SEITEN_KOMPAKT = 2

CSS_KOMPAKT = """
@page{size:A4;margin:12mm}
html{font-size:8.5pt}
.k.seite{max-width:none;padding:0}
.k .pg{break-after:page;page-break-after:always}
.k .pg:last-child{break-after:auto;page-break-after:auto}
.k h1{font-size:1.55rem;margin:.05rem 0 .1rem}
.k h2{font-size:.98rem;margin:.6rem 0 .15rem}
.k .kopf{padding-bottom:.9rem}
.k .felder{gap:.7rem 1.6rem;margin-top:1rem}
.k .feld dd{font-size:.82rem;min-height:1.1rem}
.k .feld .linie{height:1.05rem}
.k .kurz{margin-top:1rem;padding:.9rem 1.2rem .8rem}
.k .kurz h2{margin:0 0 .3rem}
.k .kurz p{font-size:.95rem;margin:.2rem 0;line-height:1.45}
.k .kurz .vorbehalt{font-size:.72rem;margin-top:.45rem}
.k .matrix{gap:1rem;margin-top:.4rem;grid-template-columns:3.4rem 1fr 1fr}
.k .kachel{padding:1rem 1.1rem .9rem}
.k .hero{margin:.1rem 0 .2rem}
.k .hero .zahl{font-size:3.2rem}
.k .hero.kein{font-size:1.2rem;padding:.3rem 0 .1rem}
.k .werte{font-size:.9rem;gap:.2rem .8rem}
.k .qual{font-size:.82rem;margin:.55rem 0 0;padding-top:.4rem}
.k .wdh{font-size:.74rem;margin:.3rem 0 0}
.k .schwellen{font-size:.7rem;margin-top:.7rem}
.k figure{margin:.35rem 0 0}
.k figcaption{font-size:.7rem}
.k .detail{margin:.15rem 0 0;break-inside:avoid}
.k .detail h4{margin:0 0 .05rem;font-size:.8rem}
.k .detail.leer{border:1px solid var(--linie);border-radius:4px;padding:.3rem .6rem;font-size:.78rem}
.k .detail.leer .marke{margin-right:.35rem}
.k .standbilder{display:grid;grid-template-columns:repeat(2,1fr);gap:.4rem .8rem;margin-top:.3rem}
.k .standbilder .bilder{display:flex;gap:.3rem}
.k .standbild{flex:1;min-width:0;width:100%;height:40mm}
.k table{font-size:.72rem}
.k th{font-size:.64rem;padding:.2rem .4rem .2rem 0;text-transform:none;letter-spacing:0}
.k td{padding:.14rem .4rem .14rem 0}
.k tr.gruppe td{padding-top:.4rem}
.k .liste{font-size:.72rem;margin:.1rem 0;padding-left:1rem}
.k .liste li{margin:0}
.k .fuss{margin-top:.3rem;padding-top:.25rem;font-size:.7rem}
.k p{margin:.25rem 0}
"""


GRENZEN_KOMPAKT = [
    "Kein EMG, keine Provokationsmanöver (Gewicht, Ablenkung, Entrainment): Agonist/Antagonist-Muster und Auslenkbarkeit sind "
    "nicht beurteilbar.",
    "Kurze Aufnahmen (7–11 s): Frequenzauflösung ca. 0,25 Hz; die Verlaufs-SD enthält Schätzrauschen (obere Schranke); "
    "Variabilität nur innerhalb der Aufnahme.",
    "Amplitude nur relativ (% Handlänge); Handpunkte aus einem Bilderkennungsmodell (MediaPipe), Tracking-Sprünge möglich; "
    "Validierung mit Rauschboden und Taktgeber steht aus.",
    "Stabilitäts- und Qualitätsschwellen sind vorläufige Arbeitsgrenzen ohne Normdaten.",
]


def haende_kompakt_html(aufnahmen: list[Aufnahme], foto: bool) -> str:
    """Je Aufnahme Skelett mit vergroesserter Fingerbahn; mit --standbilder davor das Originalbild mit L/R."""
    teile = []
    for a in [x for x in aufnahmen if x.kachel]:
        r = standbild_cached(a, foto)
        fak = "/".join(str(f) for f in sorted(set(r["faktor"].values())))
        bilder = ([r["foto_svg"].replace('class="aufnahmefoto"', 'class="standbild"')] if r["foto_svg"] else []) + [r["svg"]]
        ansicht = "" if a.ansicht == "unbekannt" else f", {esc(a.ansicht)}"
        teile.append(f'<figure><div class="bilder">{"".join(bilder)}</div><figcaption><b>{a.buchstabe}</b> · '
                     f"{a.bedingung_text}{ansicht}; Bahn 1 s, ×{fak} ({bahn_finger_text(r)})</figcaption></figure>")
    return (f'<div class="standbilder">{"".join(teile)}</div><p class="klein leise" style="margin-top:.2rem">'
            "Linie = vergrößerte Bahn der Spitze des führenden Fingers (je Hand in der Bildunterschrift genannt); L/R automatisch zugeordnet, nicht bestätigt."
            + (" Originalausschnitte, vor der Weitergabe ansehen." if foto else "") + "</p>")


def erzeuge_kompakt_html(aufnahmen: list[Aufnahme], kennung: str | None = None,
                         standbilder_foto: bool = False, nicht_ausgewertet=(), ausstehend=()) -> str:
    """Gestraffte Fassung fuer den Druck (A4, 2 Seiten); gleiche Daten und Gestaltung wie die volle Fassung."""
    if not any(a.kachel for a in aufnahmen):
        return erzeuge_leer(aufnahmen, kennung, luecken(aufnahmen, nicht_ausgewertet, ausstehend)[1])
    stil_setzen()
    haupt = haupt_kacheln(aufnahmen)
    leer_kacheln, leer_saetze = luecken(aufnahmen, nicht_ausgewertet, ausstehend)
    kacheln = sorted((k for a in aufnahmen for k in a.kachel.values()),
                     key=lambda k: (k.aufnahme.bedingung != "halte", k.aufnahme.buchstabe, analyse.HAENDE.index(k.seite)))
    datum_text = min(a.datum for a in aufnahmen).strftime("%d.%m.%Y")
    modell = next((a.modell for a in aufnahmen if a.modell), "Gerät unbekannt")
    fps = np.median([a.kenn["video"]["fps_median"] for a in aufnahmen])
    rueck = all(a.kenn.get("kamera") == "rueck" for a in aufnahmen)
    g = detail_global(kacheln)
    paare, aussage = vergleichs_paare(haupt)

    klare = [s.f0 for k in kacheln if k.tremor for s in k.signale.values() if s.klar and s.verwertbar and s.f0 is not None]
    ohne = [f"{k.aufnahme.bedingung_text} {k.seite}" for k in kacheln if not k.tremor]
    karte_aussage = ((f"Alle {len(klare)} klaren Gipfel liegen zwischen {de(min(klare))} und {de(max(klare))} Hz"
                      if klare else "Keine klaren Gipfel")
                     + (f"; {', '.join(ohne)} ohne übereinstimmenden Gipfel oder nicht beurteilbar" if ohne else ""))

    o = [f'<!DOCTYPE html><html lang="de"><head><meta charset="utf-8">{CSP_META}'
         f"<title>Videogestützte Tremoranalyse – Messbericht (kompakt) {datum_text}</title>"
         f'<style>{CSS}{CSS_KOMPAKT}</style></head><body><main class="seite k">']
    # --- Seite 1: Kopf, Kurzbefund, Matrix
    if standbilder_foto:
        o.append(INTERN_HINWEIS)
    o.append('<div class="pg"><header class="kopf"><p class="hinweis">Experimentelles Messverfahren, kein Medizinprodukt · Forschung und Lehre, keine Diagnose</p>'
             "<h1>Videogestützte Tremoranalyse – Messbericht (Kurzfassung)</h1>"
             '<dl class="felder">'
             f'{kennung_feld(aufnahmen, kennung)}'
             f'<div class="feld"><dt>Aufnahmedatum</dt><dd>{datum_text}</dd></div>'
             f'<div class="feld"><dt>Gerät</dt><dd>{esc(modell)}, {"Rückkamera, " if rueck else ""}{de(fps, 0)} Bilder/s</dd></div>'
             f'<div class="feld"><dt>Aufnahmen</dt><dd>{len(aufnahmen)}, Gesamtdauer '
             f'{de(sum(a.kenn["video"]["dauer_s"] for a in aufnahmen), 1)} s</dd></div></dl></header>')
    saetze = "".join(f"<p>{esc(t)}</p>" for t in kurzbefund(haupt, kompakt=True, fehlt=fehlende_haende([x for x in aufnahmen if x.kachel]),
                                                              ohne_hand=[a.buchstabe for a in aufnahmen if not a.kachel])
                     + leer_saetze)
    o.append(f'<section class="kurz"><h2><span class="nr">1</span>Kurzergebnis</h2>{saetze}'
             '<p class="vorbehalt">Nur Messwerte, keine Einordnung. Die klinische Beurteilung obliegt dem Untersucher.</p></section>')
    o.append('<section><h2><span class="nr">2</span>Ergebnis-Matrix: Ruhe und Halten, links und rechts</h2>' + matrix_html(haupt, {**fehlende_haende(aufnahmen), **leer_kacheln},
                                                                                          kompakt=True) +
             f'<p class="schwellen">Kachelwert = Median der klaren Fingersignale (Gipfel ≥ {de(analyse.UEBERHOEHUNG_MIN_DB, 0)} dB '
             f"über dem 1/f-Hintergrund, SNR ≥ {de(analyse.SNR_MIN_DB, 0)} dB). Stabilität (vorläufig): <b>frequenzstarr</b> SD &lt; "
             f"{de(STARR_SD_HZ)} Hz und VK &lt; {de(STARR_VK * 100, 0)} %; <b>variabel</b> SD &gt; {de(VARIABEL_SD_HZ)} Hz oder VK &gt; "
             f"{de(VARIABEL_VK * 100, 0)} %; sonst <b>mäßig variabel</b>. Qualität: ✔ gut, ▲ Warnung, ✖ kritisch.</p></section>")
    o.append(f'<section><h2><span class="nr">3</span>Aufnahmen</h2>{haende_kompakt_html(aufnahmen, standbilder_foto)}</section></div>')
    # --- Seite 2: Tremorkarte, Detailgrafiken, Grenzen
    o.append(f'<div class="pg"><section><h2><span class="nr">4</span>Tremorkarte</h2><p><b>{esc(karte_aussage)}.</b></p>'
             f"<figure>{bild_karte(kacheln, kompakt=True)}<figcaption>"
             f"Ohne klaren Gipfel keine Punkte. {esc(KARTE_HERKUNFT)}</figcaption></figure></section>"
             f'<section><h2><span class="nr">5</span>Spektrum und Frequenzverlauf</h2>'
             f'<p class="klein leise" style="margin:0">Je Bedingung und Seite die erste Aufnahme, gleiche Achsen. '
             "Spektrum: dick = Hand, dünn = Finger (je auf den Gipfel normiert), gestrichelt = 1/f-Hintergrund, grau = 5–8 Hz. "
             "f(t): führender Finger (größte Amplitude unter den Fingern mit klarem Gipfel, je Zeile genannt), Band = ±1 SD.</p>")
    for bed in ("halte", "ruhe"):
        for seite in ("links", "rechts"):
            liste = haupt.get((bed, seite), [])
            if not liste:
                continue
            k = liste[0]
            titel = (f'<span class="marke {seite}"></span> {k.aufnahme.bedingung_text} · {seite} '
                     f'<span class="leise" style="font-weight:400">(Aufnahme {k.aufnahme.buchstabe})</span>')
            if not k.tremor:
                o.append(f'<div class="detail leer">{titel}: <b>{kein_befund(k)}</b></div>')
                continue
            o.append(f'<div class="detail"><h4>{titel}: Peak {de(k.peak)} Hz, SD f(t) {de(k.sd, 2)} Hz – '
                     f"{esc(k.kategorie or '–')}</h4>{bild_detail(k, g, kompakt=True)}</div>")
    o.append("</section>")
    if paare:
        o.append(f'<section><h2><span class="nr">6</span>Seitenvergleich</h2><p>{esc(aussage)}</p></section>')
    o.append(f'<section><h2><span class="nr">{7 if paare else 6}</span>Methodische Grenzen</h2><ul class="liste">'
             + "".join(f"<li>{esc(t)}</li>" for t in GRENZEN_KOMPAKT) + "</ul>"
             f'<p class="fuss">Erstellt am {datetime.now().strftime("%d.%m.%Y")} mit befundbericht.py. Alle Signale einzeln, '
             "Seitenvergleich und Glossar in der ausführlichen HTML-Fassung. Experimentelles Messverfahren, kein "
             "Medizinprodukt; nicht zur Diagnose oder Therapieentscheidung verwenden.</p></section></div></main></body></html>")
    return "".join(o)


def chrome_finden() -> str | None:
    import os
    import shutil
    kandidaten = [os.environ.get("CHROME_BIN", "")] + list(CHROME_PFADE) + \
        [shutil.which(n) or "" for n in ("google-chrome", "chromium", "chrome")]
    return next((p for p in kandidaten if p and Path(p).is_file()), None)


def seitenzahl_pdf(pfad: Path) -> int | None:
    """Seitenzahl ueber pdfinfo, sonst ueber die /Type /Page-Objekte (ohne /Pages)."""
    import shutil
    pdfinfo = shutil.which("pdfinfo") or ("/opt/homebrew/bin/pdfinfo" if Path("/opt/homebrew/bin/pdfinfo").is_file() else None)
    if pdfinfo:
        r = subprocess.run([pdfinfo, str(pfad)], capture_output=True, text=True)
        m = re.search(r"^Pages:\s+(\d+)", r.stdout, re.M)
        if m:
            return int(m.group(1))
    return len(re.findall(rb"/Type\s*/Page(?![s\w])", pfad.read_bytes())) or None


def html_zu_pdf(html_text: str, ziel: Path) -> int:
    """HTML mit Chrome headless zu PDF drucken (temporaere HTML-Datei, danach geloescht). 0 = ok."""
    import os
    import tempfile
    chrome = chrome_finden()
    if not chrome:
        print("Chrome nicht gefunden (gesucht: " + ", ".join(CHROME_PFADE) + "; Umgebungsvariable CHROME_BIN möglich). "
              "Kein PDF erzeugt.", file=sys.stderr)
        return 2
    ziel.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="befund-") as tmp:
        quelle = Path(tmp) / "kompakt.html"
        quelle.write_text(html_text, encoding="utf-8")
        cmd = [chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--user-data-dir={tmp}/profil",
               f"--print-to-pdf={ziel}", quelle.as_uri()]
        if os.environ.get("TREMOR_CHROME_OHNE_SANDBOX") == "1":     # nur im abgeschotteten Container (web/deploy/)
            cmd[1:1] = ["--no-sandbox", "--disable-dev-shm-usage"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            print("Chrome hat nach 180 s nicht geantwortet; kein PDF erzeugt.", file=sys.stderr)
            return 3
    if r.returncode != 0 or not ziel.is_file():
        print(f"Chrome-Druck fehlgeschlagen (Rückgabe {r.returncode}): {r.stderr.strip()[-400:]}", file=sys.stderr)
        return 3
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Messbericht (HTML, optional kompaktes PDF) zur videobasierten Tremoranalyse")
    ap.add_argument("--wurzel", default=str(Path.home() / "Tremor"),
                    help="Pipeline-Ordner mit eingang/ (oder verarbeitet/) und ergebnisse/ (Standard ~/Tremor)")
    ap.add_argument("--ausgabe", help="Zieldatei (Standard: <wurzel>/ergebnisse/Messbericht_Tremoranalyse_<Aufnahmedatum>.html)")
    ap.add_argument("--kompakt", action="store_true",
                    help=f"zusätzlich die kompakte PDF-Fassung (höchstens {MAX_SEITEN_KOMPAKT} Seiten A4, Chrome headless)")
    ap.add_argument("--pdf", help="Zieldatei der kompakten Fassung (impliziert --kompakt; Standard: "
                                  "<wurzel>/ergebnisse/Messbericht_Tremoranalyse_<Datum>_kompakt.pdf)")
    ap.add_argument("--nur-pdf", action="store_true", help="mit --kompakt: die vollständige HTML-Datei nicht neu schreiben")
    ap.add_argument("--aufnahmen", nargs="+", help="nur diese Videos (Dateiname oder verarbeitet/<name>)")
    ap.add_argument("--kennung", help="pseudonyme Kennung, wenn die Dateinamen kein Kürzel tragen")
    ap.add_argument("--tage-zusammenfuehren", action="store_true", help="Aufnahmen mehrerer Tage zulassen")
    for option, text in (("--nicht-ausgewertet", "aufgenommen, aber nicht auswertbar"), ("--ausstehend", "noch nicht ausgewertet")):
        ap.add_argument(option, nargs="+", default=[], choices=tuple(BEDINGUNG_NAME),
                        help=f"Bedingung ohne Ergebnis als „{text}“ ausweisen")
    ap.add_argument("--standbilder", action="store_true",
                    help="Fotoausschnitte einbetten (Standard: nur Handskelett)")
    a = ap.parse_args(argv)
    wurzel = Path(a.wurzel).expanduser()
    try:
        aufnahmen = lade_aufnahmen(wurzel, a.aufnahmen)
        if not aufnahmen:
            print(f"Keine ausgewerteten Videos unter {wurzel}", file=sys.stderr)
            return 1
        kennung = pruefe_sitzung(aufnahmen, a.kennung, a.tage_zusammenfuehren)
    except SitzungsFehler as exc:
        print(f"Kein Bericht: {exc}", file=sys.stderr)
        return 5
    for x in aufnahmen:
        if not x.kachel:
            print(f"Warnung: in {x.pfad_video.name} wurde keine Hand erkannt", file=sys.stderr)
    # Kennung und Kurzhash der Auswahl: Berichte verschiedener Faelle ueberschreiben sich nicht
    auswahl = hashlib.sha256("".join(sorted(x.sha for x in aufnahmen)).encode()).hexdigest()[:6]
    teil = re.sub(r"[^\w-]", "_", kennung) + "_" if kennung else ""
    stamm = f"Messbericht_Tremoranalyse_{teil}{min(x.datum for x in aufnahmen):%Y-%m-%d}_{auswahl}" + ("_intern-mit-Fotos" if a.standbilder else "")
    kompakt = a.kompakt or bool(a.pdf)
    if not (kompakt and a.nur_pdf):
        seite = erzeuge_html(aufnahmen, kennung, a.standbilder, a.nicht_ausgewertet, a.ausstehend)
        ziel = Path(a.ausgabe).expanduser() if a.ausgabe else wurzel / "ergebnisse" / f"{stamm}.html"
        ziel.write_text(seite, encoding="utf-8")
        print(f"{ziel} ({ziel.stat().st_size / 1024:.0f} KB)")
    if kompakt:
        pdf = Path(a.pdf).expanduser() if a.pdf else wurzel / "ergebnisse" / f"{stamm}_kompakt.pdf"
        rc = html_zu_pdf(erzeuge_kompakt_html(aufnahmen, kennung, a.standbilder, a.nicht_ausgewertet, a.ausstehend), pdf)
        if rc:
            return rc
        n = seitenzahl_pdf(pdf)
        print(f"{pdf} ({pdf.stat().st_size / 1024:.0f} KB, {n if n else '?'} Seiten)")
        if n is not None and n > MAX_SEITEN_KOMPAKT:
            print(f"Fehler: {n} Seiten, erlaubt sind höchstens {MAX_SEITEN_KOMPAKT}.", file=sys.stderr)
            return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())
