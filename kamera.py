"""Kamerabewegung aus dem Bildhintergrund (Etappe T2).

Laeuft im selben Dekodierdurchlauf wie das Hand-Tracking (je Bild ein
`schritt`-Aufruf), dekodiert also nichts doppelt.

Verfahren: Graubild auf KLEIN_BREITE verkleinern -> Merkmale
(goodFeaturesToTrack) nur ausserhalb der Handboxen (Rand RAND_ANTEIL der
Bildbreite) -> Lucas-Kanade zum naechsten Bild (mit Rueckwaertspruefung) ->
zwei Schaetzungen der Bild-zu-Bild-Bewegung:
  * Translation: Median der Punktverschiebungen,
  * Aehnlichkeitstransformation (Verschiebung, Drehung, Skalierung) mit
    cv2.estimateAffinePartial2D + RANSAC; je Bild nur, wenn plausibel
    (sonst faellt dieses Bild auf die Translation zurueck).
Beide werden zu Matrizen "Bild 0 -> Bild t" in Vollbild-Pixeln aufsummiert.
`ergebnis()` waehlt die Aehnlichkeitstransformation, wenn sie in >= 90 % der
Bilder stabil war, sonst die Translation.

Grenzen: Der Hintergrund kann den Koerper der Person enthalten (Schultern,
Rumpf, Kopf) -- dessen Eigenbewegung (Atmung, Tremor) landet dann in der
"Kamerabahn". Merkmale werden nur ausserhalb der Handboxen gesetzt, Arm und
Rumpf bleiben aber moeglicherweise drin.

Nur dieses Modul braucht cv2; `kompensiere` ist rein numerisch.
"""

from __future__ import annotations

import numpy as np

KLEIN_BREITE = 540          # Arbeitsbreite der Graubilder
RAND_ANTEIL = 0.15          # Rand um die Handbox, Anteil der Bildbreite
MIN_MERKMALE = 40           # darunter: Merkmale neu setzen
NEU_ALLE_S = 1.0            # spaetestens alle ... Sekunden neu setzen
MAX_ECKEN = 300
MIN_FUER_SCHAETZUNG = 8     # weniger gueltige Punkte: Bild ausgefallen (Bahn haelt)
RANSAC_SCHWELLE_PX = 1.0    # in Arbeitsbild-Pixeln
MAX_DREHUNG_RAD = 0.01      # je Bild plausibel (bei 120 fps = 1,2 rad/s)
MAX_SKALA_ABW = 0.01
AFFIN_STABIL_MIN = 0.90     # Anteil stabiler Bilder, ab dem die Aehnlichkeit gewaehlt wird
RUECKWAERTS_TOL_PX = 0.5


def _affin3(a23: np.ndarray, faktor: float = 1.0) -> np.ndarray:
    """2x3-Matrix (Arbeitsbild-Pixel) -> 3x3 in Vollbild-Pixeln (Translation / faktor)."""
    m = np.eye(3)
    m[:2, :] = a23
    m[:2, 2] /= faktor
    return m


def handboxen(punkte_bild: np.ndarray) -> list[tuple[float, float, float, float]]:
    """Boxen (x0, y0, x1, y1) aus MediaPipe-Punkten eines Bildes, Form (2, 21, 2); NaN-Haende entfallen."""
    boxen = []
    for h in np.asarray(punkte_bild, float):
        if np.isnan(h).any():
            continue
        boxen.append((h[:, 0].min(), h[:, 1].min(), h[:, 0].max(), h[:, 1].max()))
    return boxen


class KameraTracker:
    """Hintergrundbewegung ueber eine Bildfolge verfolgen.

    breite, hoehe: Groesse der Bilder in `schritt` (Koordinatensystem von
    MediaPipe-Punkten und Ausgabe). fps: nur fuer das Neusetzen der Merkmale.
    """

    def __init__(self, breite: int, hoehe: int, fps: float = 120.0):
        import cv2  # noqa: F401  (frueh scheitern, falls nicht installiert)
        self.breite, self.hoehe = int(breite), int(hoehe)
        self.faktor = min(1.0, KLEIN_BREITE / self.breite)
        self.kb = max(2, int(round(self.breite * self.faktor)))
        self.kh = max(2, int(round(self.hoehe * self.faktor)))
        self.neu_nach = max(2, int(round(NEU_ALLE_S * fps)))
        self.prev = None
        self.pts = None
        self.seit_neu = 0
        self.letzte_boxen: list = []
        self.c_t = np.eye(3)      # kumuliert: Translation
        self.c_a = np.eye(3)      # kumuliert: Aehnlichkeit
        self.mat_t = [np.eye(3)]
        self.mat_a = [np.eye(3)]
        self.n_ausgefallen = 0
        self.n_affin_ok = 0
        self.n_schritte = 0
        self.n_merkmale: list[int] = []

    # -- Bild vorbereiten ------------------------------------------------------
    def _grau(self, bild: np.ndarray) -> np.ndarray:
        import cv2
        if self.faktor < 1.0 or bild.shape[1] != self.kb:
            bild = cv2.resize(bild, (self.kb, self.kh), interpolation=cv2.INTER_AREA)
        if bild.ndim == 3:
            bild = cv2.cvtColor(bild, cv2.COLOR_RGB2GRAY)
        return np.ascontiguousarray(bild)

    def _maske(self, boxen) -> np.ndarray:
        """255 = Hintergrund (erlaubt), 0 = Handbox mit Rand."""
        maske = np.full((self.kh, self.kb), 255, np.uint8)
        rand = RAND_ANTEIL * self.breite
        for x0, y0, x1, y1 in boxen:
            a = int(max(0, np.floor((x0 - rand) * self.faktor)))
            b = int(max(0, np.floor((y0 - rand) * self.faktor)))
            c = int(min(self.kb, np.ceil((x1 + rand) * self.faktor)))
            d = int(min(self.kh, np.ceil((y1 + rand) * self.faktor)))
            maske[b:d, a:c] = 0
        return maske

    def _neue_merkmale(self, grau, maske):
        import cv2
        p = cv2.goodFeaturesToTrack(grau, maxCorners=MAX_ECKEN, qualityLevel=0.01,
                                    minDistance=7, mask=maske)
        self.seit_neu = 0
        return None if p is None else p.reshape(-1, 1, 2).astype(np.float32)

    # -- ein Bild --------------------------------------------------------------
    def schritt(self, bild: np.ndarray, boxen=None) -> None:
        """Naechstes Bild verarbeiten. boxen: Handboxen dieses Bildes (Vollbild-Pixel).

        Ohne Boxen (Hand nicht erkannt) gelten die zuletzt bekannten.
        """
        import cv2
        if boxen:
            self.letzte_boxen = list(boxen)
        grau = self._grau(bild)
        maske = self._maske(self.letzte_boxen)

        if self.prev is None:
            self.prev = grau
            self.pts = self._neue_merkmale(grau, maske)
            self.n_merkmale.append(0 if self.pts is None else len(self.pts))
            return

        self.n_schritte += 1
        p0 = p1 = None
        if self.pts is not None and len(self.pts) >= MIN_FUER_SCHAETZUNG:
            kw = dict(winSize=(21, 21), maxLevel=3,
                      criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 0.01))
            nxt, st, _ = cv2.calcOpticalFlowPyrLK(self.prev, grau, self.pts, None, **kw)
            zurueck, st2, _ = cv2.calcOpticalFlowPyrLK(grau, self.prev, nxt, None, **kw)
            ok = (st.ravel() == 1) & (st2.ravel() == 1)
            ok &= np.linalg.norm((zurueck - self.pts).reshape(-1, 2), axis=1) < RUECKWAERTS_TOL_PX
            q = nxt.reshape(-1, 2)
            ok &= (q[:, 0] >= 0) & (q[:, 0] < self.kb - 1) & (q[:, 1] >= 0) & (q[:, 1] < self.kh - 1)
            # Punkte, die inzwischen in einer Handbox liegen, nicht mehr verwenden
            qi = np.clip(np.round(q).astype(int), 0, [self.kb - 1, self.kh - 1])
            ok &= maske[qi[:, 1], qi[:, 0]] > 0
            p0, p1 = self.pts.reshape(-1, 2)[ok], q[ok]

        a_t = a_a = np.eye(3)
        if p0 is None or len(p0) < MIN_FUER_SCHAETZUNG:
            self.n_ausgefallen += 1
            keep = None
        else:
            d = np.median(p1 - p0, axis=0)
            a_t = _affin3(np.array([[1, 0, d[0]], [0, 1, d[1]]], float), self.faktor)
            a_a = a_t
            m, inl = cv2.estimateAffinePartial2D(p0, p1, method=cv2.RANSAC,
                                                 ransacReprojThreshold=RANSAC_SCHWELLE_PX,
                                                 maxIters=2000, confidence=0.99)
            if m is not None and inl is not None and inl.sum() >= max(MIN_FUER_SCHAETZUNG, 0.5 * len(p0)):
                skala = float(np.hypot(m[0, 0], m[1, 0]))
                winkel = float(np.arctan2(m[1, 0], m[0, 0]))
                if abs(winkel) <= MAX_DREHUNG_RAD and abs(skala - 1) <= MAX_SKALA_ABW:
                    a_a = _affin3(m, self.faktor)
                    self.n_affin_ok += 1
            keep = p1.reshape(-1, 1, 2).astype(np.float32)

        self.c_t = a_t @ self.c_t
        self.c_a = a_a @ self.c_a
        self.mat_t.append(self.c_t.copy())
        self.mat_a.append(self.c_a.copy())

        self.seit_neu += 1
        if keep is None or len(keep) < MIN_MERKMALE or self.seit_neu >= self.neu_nach:
            self.pts = self._neue_merkmale(grau, maske)
        else:
            self.pts = keep
        self.n_merkmale.append(0 if self.pts is None else len(self.pts))
        self.prev = grau

    # -- Ergebnis --------------------------------------------------------------
    def ergebnis(self, modus: str = "auto") -> dict:
        """{"matrizen": (n,3,3), "pfad": (n,2), "info": {...}}.

        pfad = Verschiebung des Bildmittelpunkts durch die Transformation
        (Vollbild-Pixel, relativ zu Bild 0). modus: "auto", "translation", "affin".
        """
        n_s = max(self.n_schritte, 1)
        anteil_affin = self.n_affin_ok / n_s
        if modus == "auto":
            modus = "affin" if anteil_affin >= AFFIN_STABIL_MIN else "translation"
        mat = np.array(self.mat_a if modus == "affin" else self.mat_t)
        info = {"modus": "Ähnlichkeitstransformation (RANSAC)" if modus == "affin"
                else "Translation (Median)",
                "anteil_affin_stabil": float(anteil_affin),
                "n_ausgefallen": int(self.n_ausgefallen),
                "anteil_ausgefallen": float(self.n_ausgefallen / n_s),
                "merkmale_median": float(np.median(self.n_merkmale)) if self.n_merkmale else 0.0}
        return {"matrizen": mat, "pfad": pfad_aus_matrizen(mat, self.breite, self.hoehe),
                "matrizen_translation": np.array(self.mat_t),
                "matrizen_affin": np.array(self.mat_a), "info": info}


def pfad_aus_matrizen(mat: np.ndarray, breite: int, hoehe: int) -> np.ndarray:
    """Verschiebung des Bildmittelpunkts durch die Matrizen Bild 0 -> Bild t, Form (n, 2)."""
    c = np.array([breite / 2.0, hoehe / 2.0, 1.0])
    bild = mat @ c
    return bild[:, :2] - c[:2]


def kompensiere(xy: np.ndarray, matrizen: np.ndarray) -> np.ndarray:
    """Punkte (n, 2) ins Koordinatensystem von Bild 0 zurueckrechnen (Kamerabahn abziehen).

    p0 = inv(C_t) @ p_t. NaN bleibt NaN. Bei reiner Translation ist das
    Punkt minus Kamerabahn.
    """
    xy = np.asarray(xy, float)
    n = min(len(xy), len(matrizen))
    aus = np.full(xy.shape, np.nan)
    homog = np.concatenate([xy[:n], np.ones((n, 1))], axis=1)
    inv = np.linalg.inv(matrizen[:n])
    aus[:n] = np.einsum("nij,nj->ni", inv, homog)[:, :2]
    return aus
