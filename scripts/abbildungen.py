#!/usr/bin/env python3
"""Abbildungen fuer die README aus den Pipeline-Ergebnissen einer eingewilligten Beispielaufnahme.

Aufruf (aus dem Repo-Wurzelordner, mit der venv-Python):

    python scripts/abbildungen.py --ergebnisse ~/Tremor/ergebnisse --ziel docs/abbildungen

Ohne --foto werden nur die Ergebnisordner gelesen (kennwerte.json, landmarken.csv, kamerabahn.csv); die
Videos werden nicht geoeffnet, die Hand-Abbildungen zeigen nur das Skelett auf neutraler Flaeche.

Mit --foto --eingang <Videoordner> kommt ein Bild aus dem Video hinter das Skelett (Zusatzdateien *_foto.jpg).
Das Bild wird wie im Messbericht nur im Speicher dekodiert (dekodieren.bilder) und auf die Haende zugeschnitten;
es entstehen keine Einzelbilder auf der Platte und keine SVGs (die wuerden das Foto einbetten). Nur fuer
eingewilligte Aufnahmen verwenden und jedes Ergebnis vor der Veroeffentlichung ansehen. Geschrieben werden nur fertige Grafiken (PNG, teils SVG); Rohdaten, Dateinamen der
Videos, Geraete- und Pfadangaben gelangen nicht in die Bilder. Die Gestaltung folgt dem Messbericht
(befundbericht.py): gleiche Farben (links blau, rechts orange), gleiche Berechnungen, gleiche Referenzbaender.

Karten: weisser Grund mit abgerundetem, hellgrauem Rand und transparenten Ecken, damit die Bilder im hellen
wie im dunklen GitHub-Theme gleich lesbar sind.
"""
from __future__ import annotations

import argparse
import json
import itertools
import sys
import unicodedata
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import patheffects as pe  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Circle, FancyBboxPatch, Rectangle  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import analyse  # noqa: E402
import befundbericht as bb  # noqa: E402

# --- Gestaltung -------------------------------------------------------------------------------
SEITE = bb.FARBE_SEITE                       # links blau, rechts orange (farbenblind-tauglich)
TEXT, LEISE, GITTER, RAND = "#1f2328", "#59636e", "#e6e9ed", "#d0d7de"
PANEL_OBEN, PANEL_UNTEN = "#545a61", "#3d4247"
SEITE_EN = {"links": "left", "rechts": "right"}
SIGNAL_EN = {"Hand": "Hand", "Daumen": "Thumb", "Zeigefinger": "Index", "Mittelfinger": "Middle",
             "Ringfinger": "Ring", "Kleiner Finger": "Little"}
FORM_EN = {"Parkinson": "Parkinson", "Essentiell": "Essential", "Funktionell": "Functional",
           "Gesteigert physiologisch": "Enhanced physiological", "Medikamentös/toxisch": "Drug-induced",
           "Lithium (Beispiel einer Substanz)": "Lithium", "Dyston": "Dystonic", "Neuropathisch": "Neuropathic",
           "Zerebellär": "Cerebellar", "Holmes": "Holmes", "Orthostatisch": "Orthostatic"}
FORM_ZUSATZ_EN = {"Funktionell": "variable", "Medikamentös/toxisch": "substance-dependent",
                  "Orthostatisch": "standing only"}
DPI = 300
BREITE_IN = 8.0                              # 8 in * 300 dpi = 2400 px
MAX_BYTES = 1_500_000


def stil() -> None:
    bb.stil_setzen()
    plt.rcParams.update({
        "svg.fonttype": "path", "svg.hashsalt": "tremor-video", "font.size": 8, "axes.labelsize": 8,
        "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "axes.edgecolor": "#8c959f", "axes.linewidth": 0.7,
        "axes.labelcolor": LEISE, "xtick.color": LEISE, "ytick.color": LEISE, "axes.titlesize": 8.5,
        "axes.titlecolor": TEXT, "axes.titleweight": "bold", "axes.titlepad": 7,
    })


def zahl(x: float, n: int = 1) -> str:
    """Englische Zahl mit Dezimalpunkt und echtem Minuszeichen."""
    return f"{x:.{n}f}".replace("-", "−")


# --- Laden (nur Ergebnisordner, kein Video) ----------------------------------------------------------
def lade_ergebnisse(ergebnisse: Path) -> list[bb.Aufnahme]:
    aufnahmen = []
    for pfad in sorted(Path(ergebnisse).glob("*/kennwerte.json"), key=lambda p: p.parent.name.lower()):
        ordner = pfad.parent
        kenn = json.loads(pfad.read_text())
        name = kenn.get("name") or {}
        if name.get("referenz") or name.get("bedingung") == "rauschboden":
            continue
        if not (ordner / "landmarken.csv").exists():
            continue
        t, punkte, _ = bb.lade_landmarken(ordner)
        a = bb.Aufnahme(buchstabe=bb.buchstabe(len(aufnahmen)), pfad_video=Path(kenn.get("datei", "")),
                        ordner=ordner, kenn=kenn, bedingung=name.get("bedingung", "unbekannt"),
                        ansicht=name.get("ansicht", "unbekannt"), datum=None, modell=None, t=t, punkte=punkte)
        bb.werte_aufnahme(a)
        aufnahmen.append(a)
    return aufnahmen


def finde_video(eingang: Path, datei: str) -> Path:
    """Video zum Ergebnis; Dateinamen werden NFC-normalisiert verglichen (macOS liefert Umlaute teils als NFD)."""
    soll = unicodedata.normalize("NFC", datei)
    for v in Path(eingang).iterdir():
        if v.is_file() and unicodedata.normalize("NFC", v.name) == soll:
            return v
    raise SystemExit(f"Video zum Ergebnis nicht gefunden: {soll}")


def lade_foto(a: bb.Aufnahme, sz: dict) -> np.ndarray:
    """Bild sz['i0'] aus dem ffmpeg-Bilderstrom (nur im Speicher, wie befundbericht.standbild), auf sz['box']
    zugeschnitten; RGB uint8."""
    import dekodieren
    v = a.kenn["video"]
    breite = int(v.get("analyse_breite") or v["breite"])
    erzeuger = dekodieren.bilder(dekodieren.untersuche(a.pfad_video), breite)
    try:
        bild = next(itertools.islice(erzeuger, sz["i0"], sz["i0"] + 1))
    finally:
        erzeuger.close()
    x0, y0, x1, y1 = (int(round(z)) for z in sz["box"])
    return np.ascontiguousarray(bild[y0:y1, x0:x1])


def waehle(aufnahmen: list[bb.Aufnahme]) -> dict:
    """Rollen: ruhe (beide Haende), halte_beide, halte_links (nur linke Hand aufgenommen)."""
    rollen = {}
    for a in aufnahmen:
        seite = (a.kenn.get("name") or {}).get("seite")
        if a.bedingung == "ruhe" and seite == "beide":
            rollen.setdefault("ruhe", a)
        elif a.bedingung == "halte" and seite == "beide":
            rollen.setdefault("halte_beide", a)
        elif a.bedingung == "halte" and seite == "links":
            rollen.setdefault("halte_links", a)
    return rollen


def bestes_signal(aufnahmen: list[bb.Aufnahme]):
    """Klarstes Signal im Halteversuch: groesste Ueberhoehung ueber dem 1/f-Hintergrund (Kachel mit Qualitaet
    nicht 'kritisch', Signal klar und verwertbar). Rueckgabe (Kachel, Signal) oder None."""
    best = None
    for a in aufnahmen:
        if a.bedingung != "halte":
            continue
        for k in a.kachel.values():
            if k.qualitaet == "kritisch" or not k.tremor:
                continue
            for s in k.signale.values():
                ue = s.kenn.get("ueberhoehung_db")
                if s.klar and s.verwertbar and s.verlauf and s.kurve is not None and ue is not None:
                    if best is None or ue > best[2]:
                        best = (k, s, ue)
    return None if best is None else best[:2]


# --- Karten-Rahmen -----------------------------------------------------------------------------------
def neue_karte(hoehe_in: float, breite_in: float = BREITE_IN, rund: bool = True):
    fig = plt.figure(figsize=(breite_in, hoehe_in))
    fig.patch.set_alpha(0.0)
    fig.add_artist(FancyBboxPatch((0.012, 0.012), breite_in - 0.024, hoehe_in - 0.024,
                                  boxstyle=f"round,pad=0,rounding_size={0.16 if rund else 0}",
                                  transform=fig.dpi_scale_trans, fc="white", ec=RAND, lw=1.0, zorder=-10))
    return fig


def achse(fig, x, y, b, h, **kw):
    """Achse in Zoll, y von oben gezaehlt."""
    hoehe = fig.get_figheight()
    return fig.add_axes([x / fig.get_figwidth(), 1 - (y + h) / hoehe, b / fig.get_figwidth(), h / hoehe], **kw)


def text(fig, x, y, s, **kw):
    """Text in Zoll von links oben."""
    fig.text(x / fig.get_figwidth(), 1 - y / fig.get_figheight(), s, **kw)


def kopf(fig, titel: str, untertitel: str, x: float = 0.34, y: float = 0.36) -> None:
    text(fig, x, y, titel, ha="left", va="center", fontsize=15, fontweight="bold", color=TEXT)
    text(fig, x, y + 0.27, untertitel, ha="left", va="center", fontsize=8.2, color=LEISE)


def fuss(fig, s: str, x: float = 0.34) -> None:
    text(fig, x, fig.get_figheight() - 0.22, s, ha="left", va="center", fontsize=6.8, color="#7d8590")


# --- Handbild: Skelett und vergroesserte Bahn (Geometrie wie befundbericht.standbild) ----------------
def szene(a: bb.Aufnahme) -> dict:
    """Zuschnitt, Bahnen und gezeigte Haende. Gleiche Wahl und Rechnung wie `befundbericht.standbild`
    (Bild aus der Mitte mit den meisten erkannten Haenden, Zeigefingerbahn 1 s, gefiltert, x BAHN_FAKTOR)."""
    seiten = [analyse.HAENDE.index(sd) for sd in a.kachel]
    n = len(a.t)
    da = np.array([[not np.isnan(a.punkte[i, sd]).any() for sd in seiten] for i in range(n)])
    i0 = int(min(np.flatnonzero(da.sum(axis=1) == da.sum(axis=1).max()), key=lambda i: abs(i - n // 2)))
    seiten = [sd for sd, ok in zip(seiten, da[i0]) if ok]
    v = a.kenn["video"]
    breite, hoehe = int(v.get("analyse_breite") or v["breite"]), int(v.get("analyse_hoehe") or v["hoehe"])
    halb = int(round(bb.BAHN_SEKUNDEN * v["fps_median"] / 2))
    fenster = slice(max(0, i0 - halb), min(n, i0 + halb))
    bahnen, alle = {}, []
    for sd in seiten:
        rel = bb.bahn_gefiltert(a, sd)[fenster]
        pfad = a.punkte[i0, sd, 8] + bb.BAHN_FAKTOR * (rel - np.nanmean(rel, axis=0))
        bahnen[sd] = pfad
        alle.append(pfad[~np.isnan(pfad).any(axis=1)])
    pa = np.concatenate([a.punkte[i0, sd] for sd in seiten] + alle)
    x0, y0 = pa.min(axis=0)
    x1, y1 = pa.max(axis=0)
    rand = 0.14 * max(x1 - x0, y1 - y0) + 30
    cx0, cy0 = max(0.0, np.floor(x0 - rand)), max(0.0, np.floor(y0 - rand))
    cx1, cy1 = min(float(breite), np.ceil(x1 + rand)), min(float(hoehe), np.ceil(y1 + rand))
    return {"i0": i0, "seiten": seiten, "bahnen": bahnen, "box": (cx0, cy0, cx1, cy1)}


def seitenverhaeltnis(sz: dict) -> float:
    x0, y0, x1, y1 = sz["box"]
    return (x1 - x0) / (y1 - y0)


def zeichne_haende(ax, a: bb.Aufnahme, sz: dict, beschriftung: bool = True, staerke: float = 1.0,
                   foto: np.ndarray | None = None) -> None:
    """Skelett (21 Punkte, Verbindungen), Fingerspitzen, Handmitte und vergroesserte Zeigefingerbahn auf
    neutralem, abgerundetem Grund. Optik wie Abbildung A im Messbericht, hochaufgeloest."""
    cx0, cy0, cx1, cy1 = sz["box"]
    cw, ch = cx1 - cx0, cy1 - cy0
    ax.set_xlim(0, cw)
    ax.set_ylim(ch, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.figure.canvas.draw_idle()
    breite_pt = ax.get_position().width * ax.figure.get_figwidth() * 72
    ppu = breite_pt / cw                         # Punkt je Datenpixel
    u = max(cw, ch) / 640.0
    lw = lambda f: f * u * ppu * staerke                   # noqa: E731  Strichstaerke wie im Bericht (f in Berichtseinheiten)
    grund = FancyBboxPatch((0, 0), cw, ch, boxstyle=f"round,pad=0,rounding_size={0.045 * min(cw, ch)}",
                           fc="none", ec="none")
    ax.add_patch(grund)
    verlauf = np.linspace(0, 1, 64)[:, None] * np.ones((1, 2))
    from matplotlib.colors import LinearSegmentedColormap
    if foto is not None:                         # Videobild als Grund (nur mit --foto)
        bild = ax.imshow(foto, extent=(0, cw, ch, 0), aspect="auto", zorder=0, interpolation="lanczos")
    else:
        bild = ax.imshow(verlauf, extent=(0, cw, ch, 0), aspect="auto", zorder=0,
                         cmap=LinearSegmentedColormap.from_list("p", [PANEL_OBEN, PANEL_UNTEN]))
    bild.set_clip_path(grund)
    v = np.array([cx0, cy0])

    def clip(*kuenstler):
        for k in kuenstler:
            k.set_clip_path(grund)

    for sd in sz["seiten"]:
        farbe = SEITE[analyse.HAENDE[sd]]
        p = a.punkte[sz["i0"], sd] - v
        for breite_s, f, alpha in ((3.6, "white", 0.85), (1.8, farbe, 1.0)):
            for i, j in bb.HAND_VERBINDUNGEN:
                clip(ax.plot([p[i, 0], p[j, 0]], [p[i, 1], p[j, 1]], color=f, lw=lw(breite_s), alpha=alpha,
                             solid_capstyle="round", zorder=2)[0])
        for j in range(21):
            if j in bb.FINGERSPITZEN:
                continue
            c = Circle(p[j], 2.1 * u, fc="white", ec=farbe, lw=lw(1.2), zorder=3)
            ax.add_patch(c)
            clip(c)
        for j in bb.FINGERSPITZEN:
            c = Circle(p[j], 4.4 * u, fc=farbe, ec="white", lw=lw(1.6), zorder=4)
            ax.add_patch(c)
            clip(c)
        m = a.punkte[sz["i0"], sd][list(analyse.HANDMITTE_PUNKTE)].mean(axis=0) - v
        r = 5.6 * u
        for breite_s, f in ((4.2, "white"), (2.0, farbe)):
            for xs, ys in (([m[0] - r, m[0] + r], [m[1], m[1]]), ([m[0], m[0]], [m[1] - r, m[1] + r])):
                clip(ax.plot(xs, ys, color=f, lw=lw(breite_s), solid_capstyle="round", zorder=5)[0])
        pfad = sz["bahnen"][sd] - v
        for stueck in bb._teilstuecke(pfad):
            for breite_s, f, alpha in ((4.4, "white", 0.85), (2.2, farbe, 1.0)):
                clip(ax.plot(stueck[:, 0], stueck[:, 1], color=f, lw=lw(breite_s), alpha=alpha,
                             solid_capstyle="round", solid_joinstyle="round", zorder=6)[0])
        sp = a.punkte[sz["i0"], sd, 8] - v
        t = ax.text(sp[0] + 8 * u, sp[1] - 8 * u, f"×{bb.BAHN_FAKTOR}", color="white", fontsize=11 * u * ppu,
                    fontweight="bold", zorder=8, ha="left", va="bottom")
        t.set_path_effects([pe.withStroke(linewidth=lw(3), foreground=(0, 0, 0, 0.55))])
        if beschriftung:                          # L/R-Marke am Handgelenk (anatomische Seite)
            r = 15 * u
            gelenk = a.punkte[sz["i0"], sd, 0] - v
            weg = gelenk - (a.punkte[sz["i0"], sd, 9] - v)
            weg = weg / max(float(np.linalg.norm(weg)), 1e-6)
            ziel = np.clip(gelenk + 3.2 * r * weg, [r + 2, r + 2], [cw - r - 2, ch - r - 2])
            clip(ax.plot([gelenk[0], ziel[0]], [gelenk[1], ziel[1]], color="white", lw=lw(2), zorder=5)[0])
            c = Circle(ziel, r, fc=farbe, ec="white", lw=lw(2), zorder=7)
            ax.add_patch(c)
            ax.text(ziel[0], ziel[1], "L" if analyse.HAENDE[sd] == "links" else "R", color="white",
                    fontsize=18 * u * ppu, fontweight="bold", ha="center", va="center", zorder=8)


def legende_haende(fig, x, y, seiten: list[int], faktor: bool = True, **kw) -> None:
    h = [Line2D([], [], marker="o", ms=6, ls="none", mfc=SEITE[analyse.HAENDE[sd]], mec="white",
                label=f"{SEITE_EN[analyse.HAENDE[sd]]} hand") for sd in seiten]
    h.append(Line2D([], [], color="#7d8590", lw=1.8, label=f"index fingertip path, 1 s, ×{bb.BAHN_FAKTOR}"))
    fig.legend(handles=h, loc="upper left", bbox_to_anchor=(x / fig.get_figwidth(), 1 - y / fig.get_figheight()),
               ncol=len(h), frameon=False, fontsize=7.2, labelcolor=LEISE, handletextpad=0.4,
               columnspacing=1.5, **kw)


def fig_haende(a: bb.Aufnahme, titel: str, untertitel: str, mit_foto: bool = False) -> plt.Figure:
    sz = szene(a)
    foto = lade_foto(a, sz) if mit_foto else None
    pb = BREITE_IN - 0.68
    ph = pb / seitenverhaeltnis(sz)
    hoehe = 0.98 + ph + 0.62
    fig = neue_karte(hoehe)
    kopf(fig, titel, untertitel)
    ax = achse(fig, 0.34, 0.86, pb, ph)
    zeichne_haende(ax, a, sz, foto=foto)
    legende_haende(fig, 0.34, 0.86 + ph + 0.12, sz["seiten"])
    fuss(fig, ("Video frame with skeleton from 21 hand landmarks per hand" if mit_foto else
               "Skeleton drawn from 21 hand landmarks per hand") + " · own sample recording, with consent")
    return fig


# --- Spektrum, Frequenzverlauf, Zeitverlauf -------------------------------------------------------------
def zeichne_spektrum(ax, k: bb.Kachel, lead: bb.Signal, farbe: str, gross: bool = True, nur_gipfel: bool = False) -> None:
    """Welch-Spektren der Signale einer Hand, je auf den eigenen Gipfel normiert (log); das gewaehlte Signal
    kraeftig, 1/f-Hintergrund gestrichelt, Ueberhoehung markiert."""
    ax.axvspan(2, 25, color="white", lw=0)
    for name in reversed(bb.SIGNALE):
        s = k.signale[name]
        if s.kurve is None or s is lead:
            continue
        fr, psd = s.kurve["freq_welch"], s.kurve["psd_welch"]
        pg = analyse.glaetten(fr, psd, bb.FWHM_GLAETTUNG_HZ)
        m = float(pg[np.abs(fr - s.f0) <= 0.4].max()) if (s.klar and s.f0 is not None) else \
            float(np.median(pg[(fr >= 3) & (fr <= 25)]))
        z = (fr >= 3) & (fr <= 25)
        ax.plot(fr[z], pg[z] / m, color=farbe, lw=0.7, alpha=0.2, zorder=2)
    fr, psd = lead.kurve["freq_welch"], lead.kurve["psd_welch"]
    pg = analyse.glaetten(fr, psd, bb.FWHM_GLAETTUNG_HZ)
    f0 = lead.f0
    m = float(pg[np.abs(fr - f0) <= 0.4].max())
    z = (fr >= 3) & (fr <= 25)
    bg = lead.kurve["hintergrund_welch"] / m
    ax.fill_between(fr[z], 1e-5, pg[z] / m, color=farbe, alpha=0.12, lw=0, zorder=2)
    ax.plot(fr[z], pg[z] / m, color=farbe, lw=1.9, zorder=4, solid_joinstyle="round")
    ax.plot(fr[z], bg[z], color="#57606a", lw=1.0, ls=(0, (4, 3)), zorder=3)
    ax.set_yscale("log")
    ax.set_xlim(3, 25)
    ax.set_ylim(5e-4, 8)
    ax.set_xticks([5, 10, 15, 20, 25])
    ax.set_yticks([])
    ax.minorticks_off()
    ax.set_xlabel("Frequency [Hz]")
    ax.set_ylabel("Power (normalised, log)")
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", color=GITTER, lw=0.6)
    ax.set_axisbelow(True)
    # Gipfel: Punkt, Beschriftung, Ueberhoehung
    kk = int(np.argmin(np.abs(fr - f0)))
    ax.plot([f0], [1.0], "o", ms=5.5, mfc=farbe, mec="white", mew=1.0, zorder=6)
    ax.annotate(f"{zahl(f0)} Hz", xy=(f0, 1.0), xytext=(f0 + 0.6, 1.5), ha="left", va="bottom",
                fontsize=15 if gross else 11, fontweight="bold", color=TEXT, zorder=7)
    if nur_gipfel:
        return
    ue = lead.kenn.get("ueberhoehung_db")
    xa = f0 + 1.7
    ax.plot([f0 + 0.5, xa + 0.35], [bg[kk]] * 2, color="#57606a", lw=0.7, zorder=3)
    ax.annotate("", xy=(xa, 1.0), xytext=(xa, bg[kk]),
                arrowprops={"arrowstyle": "<->", "color": TEXT, "lw": 0.9, "shrinkA": 0, "shrinkB": 0}, zorder=6)
    if ue is not None:
        ax.text(xa + 0.45, np.sqrt(bg[kk]), f"+{zahl(ue)} dB\nabove 1/f", fontsize=7.4 if gross else 6.2, color=TEXT,
                ha="left", va="center", linespacing=1.2, zorder=7)


def zeichne_verlauf(ax, k: bb.Kachel, lead: bb.Signal, farbe: str) -> None:
    v = lead.verlauf
    dauer = k.aufnahme.t[-1]
    f_alle = np.concatenate([s.verlauf["f"][~np.isnan(s.verlauf["f"])] for s in k.signale.values() if s.klar and s.verlauf])
    lo, hi = np.floor(f_alle.min() - 0.5), np.ceil(f_alle.max() + 0.5)
    if hi - lo < 4:
        lo, hi = lo - 1, hi + 1
    for name in bb.FINGER:
        s = k.signale[name]
        if s.klar and s.verlauf and s is not lead:
            ax.plot(s.verlauf["t"], s.verlauf["f"], color=farbe, lw=0.7, alpha=0.25, zorder=2)
    ax.fill_between([0, dauer], v["median"] - v["sd"], v["median"] + v["sd"], color=farbe, alpha=0.13, lw=0)
    ax.axhline(v["median"], color=farbe, lw=0.8, ls=(0, (3, 2)), alpha=0.8, zorder=2)
    ax.plot(v["t"], v["f"], color=farbe, lw=1.7, zorder=4, solid_joinstyle="round")
    ax.set_xlim(0, dauer)
    ax.set_ylim(lo, hi)
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Frequency [Hz]")
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(nbins=4, integer=True))
    ax.grid(axis="y", color=GITTER, lw=0.6)
    ax.set_axisbelow(True)
    ax.text(0.02, 0.96, f"f(t) median {zahl(v['median'])} Hz · SD {zahl(v['sd'], 2)} Hz", transform=ax.transAxes,
            ha="left", va="top", fontsize=7, color=TEXT,
            bbox={"fc": "white", "ec": "none", "alpha": 0.85, "pad": 1.2})


def zeichne_zeitverlauf(ax, k: bb.Kachel, lead: bb.Signal, farbe: str) -> None:
    t, y = bb.zeit_ausschnitt(lead)
    ax.axhline(0, color="#c3c9d0", lw=0.6)
    ax.plot(t - t[0], y / k.handlaenge_px * 100, color=farbe, lw=1.3, solid_joinstyle="round")
    ax.set_xlim(0, 2.0)
    ax.set_xticks([0, 0.5, 1.0, 1.5, 2.0])
    ax.set_xlabel("Time [s]")
    ax.set_ylabel("Displacement [% hand length]")
    lim = max(0.5, float(np.ceil(np.nanmax(np.abs(y / k.handlaenge_px * 100)) * 1.2 * 2) / 2))
    ax.set_ylim(-lim, lim)
    ax.grid(axis="y", color=GITTER, lw=0.6)
    ax.set_axisbelow(True)


def beschreibung(k: bb.Kachel, lead: bb.Signal) -> str:
    return (f"{SEITE_EN[k.seite]} hand, {SIGNAL_EN[lead.name].lower()} fingertip, hold test")


def fig_spektrum(k: bb.Kachel, lead: bb.Signal) -> plt.Figure:
    farbe = SEITE[k.seite]
    fig = neue_karte(4.9)
    kopf(fig, "Spectrum and frequency over time",
         f"Hold test, {beschreibung(k, lead).split(', ')[0]}, {beschreibung(k, lead).split(', ')[1]} · "
         f"120 fps smartphone video")
    ax1 = achse(fig, 0.62, 1.12, 3.9, 2.75)
    ax1.set_title("Power spectrum", loc="left")
    zeichne_spektrum(ax1, k, lead, farbe)
    ax2 = achse(fig, 5.2, 1.12, 2.45, 1.12)
    ax2.set_title("Frequency over time", loc="left")
    zeichne_verlauf(ax2, k, lead, farbe)
    ax3 = achse(fig, 5.2, 2.97, 2.45, 0.9)
    ax3.set_title("Fingertip motion, 2 s", loc="left")
    zeichne_zeitverlauf(ax3, k, lead, farbe)
    h = [Line2D([], [], color=farbe, lw=1.9, label=f"{SIGNAL_EN[lead.name].lower()} fingertip"),
         Line2D([], [], color=farbe, lw=0.8, alpha=0.4, label="other signals of the hand"),
         Line2D([], [], color="#57606a", lw=1.0, ls=(0, (4, 3)), label="1/f background")]
    fig.legend(handles=h, loc="upper left", bbox_to_anchor=(0.62 / BREITE_IN, 1 - 4.38 / fig.get_figheight()),
               ncol=3, frameon=False, fontsize=7.2, labelcolor=LEISE, columnspacing=1.6, handletextpad=0.5)
    fuss(fig, "Own sample recording, with consent · peak frequency, 1/f background and overshoot from the pipeline "
              "(analyse.py) · each curve normalised to its own peak")
    return fig


# --- Tremorkarte -----------------------------------------------------------------------------------------
def form_label(f: bb.Form) -> str:
    name = FORM_EN.get(f.name, f.name)
    lo, hi = f.kern
    s = f"{name} {lo:g}–{hi:g}"
    zusatz = [t for t in (f"lit. {f.rand[0]:g}–{f.rand[1]:g}" if f.rand else None, FORM_ZUSATZ_EN.get(f.name)) if t]
    if f.name == "Medikamentös/toxisch":
        return s + f" ({zusatz[0]})" if zusatz else s
    if zusatz:
        s += f" ({', '.join(zusatz)})"
    return s


def kachel_reihen(rollen: dict) -> list[bb.Kachel]:
    reihen = []
    for rolle in ("ruhe", "halte_beide", "halte_links"):
        a = rollen.get(rolle)
        if a is not None:
            reihen += [a.kachel[s] for s in analyse.HAENDE if s in a.kachel]
    return reihen


def fig_karte(reihen: list[bb.Kachel]) -> plt.Figure:
    n, nb = len(reihen), len(bb.FORMEN)
    h_z, h_b = 0.52, 0.215
    oben, unten = 1.38, 0.78
    h1, h2 = n * h_z, nb * h_b + 0.06
    gap = 0.3
    hoehe = oben + h1 + gap + h2 + unten
    fig = neue_karte(hoehe)
    kopf(fig, "Tremor map: measured peaks and reference bands",
         "Orientation, not a finding. Bands: core = working value, light = literature "
         "(Bhatia 2018, Vial 2019, Morgan 2017)")
    x0, bw = 2.15, BREITE_IN - 2.15 - 0.3
    ax = achse(fig, x0, oben, bw, h1)
    ax2 = achse(fig, x0, oben + h1 + gap, bw, h2, sharex=ax)
    ax.set_xlim(0, 26)
    ax.set_ylim(n - 0.5, -0.5)
    for a in (ax, ax2):
        a.grid(axis="x", color=GITTER, lw=0.6)
        a.set_axisbelow(True)
    ax.tick_params(bottom=False, labelbottom=False, left=False, labelleft=False)
    for s in ("left", "bottom"):
        ax.spines[s].set_visible(False)
    for i in range(1, n):
        ax.axhline(i - 0.5, color="#eceff2", lw=0.8, zorder=1)
    quer = ax.get_yaxis_transform()
    lx = -(x0 - 0.34) / bw          # linker Rand der Beschriftung (Achsenbruchteil)
    versatz = np.linspace(-0.25, 0.25, 6)
    peaks = []
    for i, k in enumerate(reihen):
        farbe = SEITE[k.seite]
        a = k.aufnahme
        bed = "Rest" if a.bedingung == "ruhe" else "Hold"
        beide = (a.kenn.get("name") or {}).get("seite") == "beide"
        ax.scatter([lx + 0.012], [i - 0.17], marker="s", s=28, color=farbe, clip_on=False, transform=quer,
                   zorder=4, linewidths=0)
        ax.text(lx + 0.04, i - 0.17, f"{bed} · {SEITE_EN[k.seite]} hand", transform=quer, ha="left", va="center",
                fontsize=8.4, color=TEXT)
        ax.text(lx + 0.04, i + 0.12, "both hands recorded" if beide else "left hand recorded", transform=quer,
                ha="left", va="center", fontsize=6.6, color=LEISE)
        if not k.tremor:
            ax.text(0.5, i, "no clear peak", ha="left", va="center", fontsize=7.4, color=LEISE, style="italic")
            continue
        peaks.append(k.peak)
        if k.p5 is not None and k.p95 is not None:
            ax.plot([k.p5, k.p95], [i, i], color=farbe, alpha=0.3, lw=9, solid_capstyle="butt", zorder=2)
        xs = []
        for j, name in enumerate(bb.SIGNALE):
            s = k.signale[name]
            if s.klar and s.verwertbar and s.f0 is not None:
                xs.append(s.f0)
                ax.plot([s.f0], [i + versatz[j]], marker="D" if name == "Hand" else "o",
                        ms=4.6 if name == "Hand" else 5.2, mfc=farbe, mec="white", mew=0.6, ls="none", zorder=3)
        ax.text(max(xs + [k.p95 or 0]) + 0.55, i, f"{zahl(k.peak)} Hz", ha="left", va="center", fontsize=8.6,
                fontweight="bold", color=TEXT)
    ax.set_xlim(0, 26)
    ax2.set_ylim(nb - 0.5, -0.5)
    plt.rcParams["hatch.linewidth"] = 0.5
    for j, f in enumerate(bb.FORMEN):
        lo, hi = f.kern
        rlo, rhi = f.rand or f.kern
        ein = 0.6 if f.unterzeile else 0.0
        if f.rand:
            ax2.add_patch(Rectangle((rlo, j - 0.27), rhi - rlo, 0.54, fc=bb.RAND_FARBE, ec=bb.RAND_KONTUR, lw=0.5, zorder=1))
        if f.unscharf:
            ax2.add_patch(Rectangle((lo, j - 0.27), hi - lo, 0.54, fc="#f1f2f4", ec="#9aa1a8", lw=0.7,
                                    ls=(0, (3, 2)), hatch="//////", zorder=2))
        else:
            ax2.add_patch(Rectangle((lo, j - 0.27), hi - lo, 0.54, color=bb.KERN_FARBE, lw=0, zorder=2))
        beschr = form_label(f)
        ax2.text(rhi + 0.3, j, ("– " if f.unterzeile else "") + beschr, ha="left", va="center", fontsize=7,
                 color="#7d8590" if f.unterzeile else LEISE, zorder=3)
    ax2.set_yticks([])
    ax2.spines["left"].set_visible(False)
    ax2.set_xticks(range(0, 26, 5))
    ax2.set_xlabel("Frequency [Hz]")
    if peaks:      # gemessener Bereich als zarter Streifen durch beide Teile
        lo, hi = min(peaks) - 0.15, max(peaks) + 0.15
        for a in (ax, ax2):
            a.axvspan(lo, hi, color="#f47230", alpha=0.07, lw=0, zorder=0)
    h = [Rectangle((0, 0), 1, 1, fc=bb.KERN_FARBE, lw=0), Rectangle((0, 0), 1, 1, fc=bb.RAND_FARBE, ec=bb.RAND_KONTUR, lw=0.5),
         Rectangle((0, 0), 1, 1, fc="#f1f2f4", ec="#9aa1a8", lw=0.7, ls=(0, (3, 2)), hatch="//////"),
         Line2D([], [], marker="D", ms=4.6, ls="none", mfc="#6e7781", mec="white"),
         Line2D([], [], marker="o", ms=5.2, ls="none", mfc="#6e7781", mec="white"),
         Line2D([], [], color="#6e7781", alpha=0.35, lw=7, solid_capstyle="butt"),
         Line2D([], [], marker="s", ms=6, ls="none", mfc=SEITE["links"], mec="none"),
         Line2D([], [], marker="s", ms=6, ls="none", mfc=SEITE["rechts"], mec="none")]
    t = ["core (working value)", "literature range", "unsharp (substance-dependent)", "hand", "fingers",
         "5–95 % of f(t)", "left", "right"]
    fig.legend(h[:3], t[:3], loc="upper left", bbox_to_anchor=(0.34 / BREITE_IN, 1 - 0.86 / hoehe * 1), ncol=3,
               frameon=False, fontsize=7, labelcolor=LEISE, columnspacing=1.6, handlelength=1.6, handletextpad=0.5)
    fig.legend(h[3:], t[3:], loc="upper left", bbox_to_anchor=(0.34 / BREITE_IN, 1 - 1.08 / hoehe), ncol=5,
               frameon=False, fontsize=7, labelcolor=LEISE, columnspacing=1.5, handletextpad=0.3)
    fuss(fig, "Core = working value of this project (preliminary, no normative data) · light = ranges described in the "
              "literature · bands overlap")
    return fig


# --- Titelbild und Social Preview --------------------------------------------------------------------------
def fig_hero(a: bb.Aufnahme, k: bb.Kachel, lead: bb.Signal, mit_foto: bool = False) -> plt.Figure:
    sz = szene(a)
    foto = lade_foto(a, sz) if mit_foto else None
    pb = 4.45
    ph = pb / seitenverhaeltnis(sz)
    hoehe = 1.0 + max(ph, 2.5) + 0.92
    fig = neue_karte(hoehe)
    kopf(fig, "Tremor frequency from smartphone video",
         "Hold test, arms outstretched · 120 fps video, hand landmarks, spectral analysis")
    y0 = 0.98 + (max(ph, 2.5) - ph) / 2
    ax = achse(fig, 0.34, y0, pb, ph)
    zeichne_haende(ax, a, sz, foto=foto)
    axs = achse(fig, 5.2, 1.18, 2.5, max(ph, 2.5) - 0.38)
    axs.set_title("Power spectrum, left index fingertip" if lead.name == "Zeigefinger" else
                  f"Power spectrum, {SEITE_EN[k.seite]} {SIGNAL_EN[lead.name].lower()} fingertip", loc="left", fontsize=7.6)
    zeichne_spektrum(axs, k, lead, SEITE[k.seite], gross=False)
    legende_haende(fig, 0.34, y0 + ph + 0.1, sz["seiten"])
    h = [Line2D([], [], color=SEITE[k.seite], lw=1.9, label=f"{SIGNAL_EN[lead.name].lower()} fingertip"),
         Line2D([], [], color="#57606a", lw=1.0, ls=(0, (4, 3)), label="1/f background")]
    fig.legend(handles=h, loc="upper left", bbox_to_anchor=(5.2 / BREITE_IN, 1 - (1.18 + max(ph, 2.5) - 0.38 + 0.52) / hoehe),
               ncol=2, frameon=False, fontsize=7, labelcolor=LEISE, columnspacing=1.2, handletextpad=0.5)
    fuss(fig, "Own sample recording, with consent · " + ("video frame with skeleton from hand landmarks" if mit_foto
                                                         else "skeleton drawn from hand landmarks"))
    return fig


def fig_social(a: bb.Aufnahme, k: bb.Kachel, lead: bb.Signal) -> plt.Figure:
    sz = szene(a)
    fig = plt.figure(figsize=(6.4, 3.2))
    fig.patch.set_facecolor("white")
    pb = 3.0
    ph = min(pb / seitenverhaeltnis(sz), 2.7)
    pb = ph * seitenverhaeltnis(sz)
    ax = achse(fig, 0.3, (3.2 - ph) / 2, pb, ph)
    zeichne_haende(ax, a, sz, beschriftung=False, staerke=1.9)
    x = 0.3 + pb + 0.38
    text(fig, x, 0.62, "tremor-video", ha="left", va="center", fontsize=27, fontweight="bold", color=TEXT)
    text(fig, x, 1.06, "Tremor frequency analysis\nfrom 120 fps smartphone video", ha="left", va="center",
         fontsize=10.2, color=LEISE, linespacing=1.35)
    axs = achse(fig, x, 1.55, 6.4 - x - 0.3, 1.12)
    zeichne_spektrum(axs, k, lead, SEITE[k.seite], gross=False, nur_gipfel=True)
    axs.set_xlabel("Frequency [Hz]", fontsize=7, labelpad=1)
    axs.set_ylabel("")
    return fig


# --- Ausgabe -----------------------------------------------------------------------------------------------
def speichere(fig: plt.Figure, ziel: Path, name: str, dpi: int = DPI, svg: bool = True,
              transparent: bool = True, jpg: bool = False) -> list[Path]:
    """PNG (ohne Textchunks wie 'Software') und optional SVG; PNG notfalls auf 256 Farben verkleinert.
    jpg=True (Fotovarianten): JPEG Qualitaet 90 auf Weiss, ohne EXIF, keine Farbreduktion."""
    ziel.mkdir(parents=True, exist_ok=True)
    erg = []
    if jpg:
        import io
        from PIL import Image
        puffer = io.BytesIO()
        fig.savefig(puffer, format="png", dpi=dpi, facecolor="white")
        plt.close(fig)
        puffer.seek(0)
        datei = ziel / f"{name}.jpg"
        with Image.open(puffer) as im:
            im.convert("RGB").save(datei, "JPEG", quality=90, optimize=True, progressive=True, subsampling=0)
        return [datei]
    png = ziel / f"{name}.png"
    fig.savefig(png, dpi=dpi, transparent=transparent, metadata={"Software": None})
    if png.stat().st_size > MAX_BYTES:
        from PIL import Image
        with Image.open(png) as im:
            im.convert("RGBA").quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(
                png, optimize=True)
    erg.append(png)
    if svg:
        s = ziel / f"{name}.svg"
        fig.savefig(s, format="svg", transparent=transparent, metadata={"Date": None, "Creator": None})
        erg.append(s)
    plt.close(fig)
    return erg


def erzeuge(ergebnisse: Path, ziel: Path, eingang: Path | None = None) -> list[Path]:
    """Ohne eingang: alle Grafiken (Skelett). Mit eingang: nur die Fotovarianten *_foto.png (ohne SVG)."""
    stil()
    aufnahmen = lade_ergebnisse(ergebnisse)
    if eingang is not None:
        for a in aufnahmen:
            a.pfad_video = finde_video(eingang, a.kenn.get("datei", ""))
    rollen = waehle(aufnahmen)
    auswahl = bestes_signal(aufnahmen)
    if auswahl is None or "halte_beide" not in rollen:
        raise SystemExit("Zu wenig Daten: Halteversuch (beide Hände) mit klarem Gipfel nötig.")
    k, lead = auswahl
    dateien = []
    hero_a = rollen["halte_beide"]
    if eingang is not None:
        dateien += speichere(fig_hero(hero_a, k, lead, mit_foto=True), ziel, "hand_bahn_foto", svg=False, jpg=True)
        dateien += speichere(fig_haende(hero_a, "Hold test, both hands", "Arms outstretched · fingertip path "
                                        "amplified ×10 so the tremor is visible", mit_foto=True),
                             ziel, "haende_halten_foto", svg=False, jpg=True)
        if "ruhe" in rollen:
            ohne = [f"{SEITE_EN[sd]} hand: no clear peak" for sd, kk in rollen["ruhe"].kachel.items() if not kk.tremor]
            dateien += speichere(fig_haende(rollen["ruhe"], "Rest, both hands",
                                            " · ".join(["Hands relaxed on the thighs", "path ×10"] + ohne), mit_foto=True),
                                 ziel, "haende_ruhe_foto", svg=False, jpg=True)
        return dateien
    dateien += speichere(fig_hero(hero_a, k, lead), ziel, "hand_bahn")
    dateien += speichere(fig_haende(hero_a, "Hold test, both hands",
                                    "Arms outstretched · fingertip path amplified ×10 so the tremor is visible"),
                         ziel, "haende_halten")
    if "ruhe" in rollen:
        ohne = [f"{SEITE_EN[sd]} hand: no clear peak" for sd, kk in rollen["ruhe"].kachel.items() if not kk.tremor]
        dateien += speichere(fig_haende(rollen["ruhe"], "Rest, both hands",
                                        " · ".join(["Hands relaxed on the thighs", "path ×10"] + ohne)),
                             ziel, "haende_ruhe")
    dateien += speichere(fig_spektrum(k, lead), ziel, "spektrum_verlauf")
    dateien += speichere(fig_karte(kachel_reihen(rollen)), ziel, "tremorkarte")
    dateien += speichere(fig_social(hero_a, k, lead), ziel, "social_preview", dpi=200, svg=False, transparent=False)
    print(f"Gewähltes Signal: {k.aufnahme.bedingung}/{k.aufnahme.ansicht}/{k.seite}/{lead.name}, f0 = {lead.f0:.2f} Hz, "
          f"Überhöhung {lead.kenn.get('ueberhoehung_db'):.1f} dB, SNR {lead.kenn.get('snr_db'):.1f} dB")
    return dateien


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="README-Abbildungen aus Pipeline-Ergebnissen erzeugen")
    ap.add_argument("--ergebnisse", required=True, type=Path, help="Ordner mit den Ergebnisordnern (kennwerte.json, landmarken.csv)")
    ap.add_argument("--foto", action="store_true", help="zusaetzlich Fotovarianten (*_foto.jpg); braucht --eingang")
    ap.add_argument("--eingang", type=Path, help="Videoordner (nur mit --foto)")
    ap.add_argument("--ziel", type=Path, default=Path("docs/abbildungen"), help="Zielordner (Standard docs/abbildungen)")
    a = ap.parse_args(argv)
    if a.foto and a.eingang is None:
        ap.error("--foto braucht --eingang")
    for d in erzeuge(a.ergebnisse.expanduser(), a.ziel, a.eingang.expanduser() if a.foto else None):
        print(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
