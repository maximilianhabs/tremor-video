"""Ergebnisse schreiben: kennwerte.json, landmarken.csv, bericht.html, uebersicht.csv.

Der Bericht ist eigenstaendig (Bilder als eingebettete PNG, base64) und
enthaelt nur abgeleitete Daten -- kein Videobild.
"""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import math
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

HINWEIS = "Experimentell, kein Medizinprodukt. Nicht zur Diagnose oder Therapieentscheidung verwenden."
SIGNALE = ("Hand", "Daumen", "Zeigefinger", "Mittelfinger", "Ringfinger", "Kleiner Finger")
BAENDER = [(4, 6, "Parkinson 4–6 Hz", "#c9a227"),
           (6, 12, "essentiell 6–12 Hz", "#3b7dd8"),
           (13, 18, "orthostatisch 13–18 Hz", "#2e9e6b")]
FARBE = "#2b2b2b"
UEBERSICHT_SPALTEN = [
    "video", "kuerzel", "bedingung", "referenz", "seite_name", "hand", "signal", "f0_hz",
    "f0_roh_hz", "ueberhoehung_db", "hintergrund_exponent", "rauschboden_psd", "snr_db",
    "ausreisser_prozent", "kamera_rms_px", "kamera_spannweite_px",
    "nebenfrequenzen_hz", "konzentration_prozent", "rms_px", "rms_prozent_handlaenge",
    "pp_px", "pp_prozent_handlaenge", "hist_median_hz", "hist_iqr_hz",
    "fehlend_prozent", "verwertbar", "bildrate_fps", "dauer_s", "kamera", "warnungen",
    "version", "schwelle_ueberhoehung_db", "schwelle_snr_db",
]
WURZEL = Path(__file__).resolve().parent


def _programmversion() -> str:
    try:
        import tomllib
        return tomllib.loads((WURZEL / "pyproject.toml").read_text())["project"]["version"]
    except (OSError, KeyError, ValueError):
        return "unbekannt"


def _git_stand() -> str | None:
    """Kurzer Commit, mit "+lokal" bei nicht eingecheckten Aenderungen; None ohne Git."""
    import subprocess
    try:
        rev = subprocess.run(["git", "-C", str(WURZEL), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=5)
        if rev.returncode != 0:
            return None
        lokal = subprocess.run(["git", "-C", str(WURZEL), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5).stdout.strip()
        return rev.stdout.strip() + ("+lokal" if lokal else "")
    except (OSError, subprocess.SubprocessError):
        return None


def _paketversion(name: str) -> str | None:
    from importlib import metadata
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def herkunft() -> dict:
    """Womit ein Ergebnis entstand: Programmstand, Bibliotheken und die damals gueltigen Schwellen."""
    import platform

    import analyse
    return {
        "programm": "tremor-video", "version": _programmversion(), "git": _git_stand(),
        "python": platform.python_version(),
        "pakete": {p: _paketversion(p) for p in ("mediapipe", "numpy", "scipy")},
        "schwellen": {"ueberhoehung_min_db": analyse.UEBERHOEHUNG_MIN_DB, "snr_min_db": analyse.SNR_MIN_DB,
                      "welch_fenster_s": analyse.WELCH_FENSTER_S, "bandpass_hz": list(analyse.BANDPASS)},
    }


# --- Hilfen ------------------------------------------------------------------
def _sicher(x):
    """numpy/NaN JSON-tauglich machen (NaN -> null)."""
    if isinstance(x, dict):
        return {str(k): _sicher(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_sicher(v) for v in x]
    if isinstance(x, np.ndarray):
        return _sicher(x.tolist())
    if isinstance(x, (np.floating, float)):
        return None if not math.isfinite(float(x)) else float(x)
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def _f(x, stellen=2, einheit=""):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "–"
    return f"{x:.{stellen}f}{einheit}"


def _png(fig) -> str:
    puffer = io.BytesIO()
    fig.savefig(puffer, format="png", dpi=80, bbox_inches="tight")
    plt.close(fig)
    return base64.b64encode(puffer.getvalue()).decode()


def _baender(ax, beschriften=False):
    for lo, hi, text, farbe in BAENDER:
        ax.axvspan(lo, hi, color=farbe, alpha=0.08, lw=0, label=text if beschriften else None)


def _legende_baender(fig):
    fig.legend(handles=[Patch(color=c, alpha=0.25, label=t) for _, _, t, c in BAENDER],
               loc="lower center", ncol=3, frameon=False, fontsize=8)


def _gitter(n_zeilen=2, n_spalten=3, hoehe=3.0):
    fig, achsen = plt.subplots(n_zeilen, n_spalten, figsize=(11, hoehe * n_zeilen),
                               squeeze=False)
    fig.subplots_adjust(hspace=0.45, wspace=0.28, bottom=0.12)
    return fig, achsen.ravel()


def _leer(ax, text="keine Auswertung"):
    ax.text(0.5, 0.5, text, ha="center", va="center", color="#888", transform=ax.transAxes)
    ax.set_xticks([])
    ax.set_yticks([])


# --- Abbildungen -------------------------------------------------------------
def bild_zeitverlauf(kurven: dict) -> str:
    fig, achsen = plt.subplots(len(SIGNALE), 1, figsize=(11, 1.5 * len(SIGNALE)),
                               sharex=True, squeeze=False)
    for ax, name in zip(achsen.ravel(), SIGNALE):
        k = kurven.get(name)
        if k is None:
            _leer(ax, f"{name}: keine Auswertung")
            continue
        ax.plot(k["t"], k["y"], color=FARBE, lw=0.7)
        ax.axhline(0, color="#bbb", lw=0.5)
        ax.set_ylabel(f"{name}\n[px]", fontsize=8)
        ax.tick_params(labelsize=8)
    achsen[-1, 0].set_xlabel("Zeit [s]", fontsize=9)
    fig.suptitle("Zeitverlauf (Bandpass 1–30 Hz, projiziert auf die Hauptrichtung im Band 3–25 Hz)", fontsize=10)
    fig.tight_layout()
    return _png(fig)


def bild_spektrum(kenn: dict, kurven: dict) -> str:
    fig, achsen = _gitter()
    for ax, name in zip(achsen, SIGNALE):
        k, kw = kurven.get(name), kenn["signale"].get(name)
        ax.set_title(name, fontsize=10)
        if k is None:
            _leer(ax)
            continue
        _baender(ax)
        m = (k["freq_welch"] >= 1) & (k["freq_welch"] <= 30)
        ax.plot(k["freq_welch"][m], k["psd_welch"][m], color=FARBE, lw=1.0)
        if "hintergrund_welch" in k:
            mb = (k["freq_welch"] >= 2) & (k["freq_welch"] <= 25)     # Fit-Bereich
            ax.plot(k["freq_welch"][mb], k["hintergrund_welch"][mb], color="#7a5ea8", lw=1.0,
                    ls="--", label="1/f-Hintergrund")
        ymax = float(np.max(k["psd_welch"][m]))
        ax.set_xlim(0, 30)
        ax.set_ylim(0, ymax * 1.25)
        ax.axvline(kw["f0_hz"], color="#c0392b", lw=0.8, ls="--")
        ue = kw.get("ueberhoehung_db")
        ax.text(kw["f0_hz"], ymax * 1.12,
                f" f0 {kw['f0_hz']:.2f} Hz" + (f" (+{ue:.0f} dB)" if ue is not None else ""),
                color="#c0392b", fontsize=8, va="center")
        for n in kw["nebenfrequenzen"]:
            f = n["frequenz_hz"]
            ax.plot(f, np.interp(f, k["freq_welch"], k["psd_welch"]), "o", ms=3, color="#555")
            ax.text(f, np.interp(f, k["freq_welch"], k["psd_welch"]) + ymax * 0.05,
                    f"{f:.1f}\n{n['art'].split(' ')[0]}", fontsize=6.5, ha="center", color="#444")
        ax.set_xlabel("Frequenz [Hz]", fontsize=8)
        ax.set_ylabel("Leistung [px²/Hz]", fontsize=8)
        ax.tick_params(labelsize=8)
    _legende_baender(fig)
    fig.suptitle("Welch-Spektrum (4-s-Fenster, 50 % Überlappung); gestrichelt: robust gefitteter "
                 "1/f-Hintergrund (2–25 Hz)", fontsize=10)
    return _png(fig)


def bild_histogramm(kenn: dict, kurven: dict) -> str:
    fig, achsen = _gitter()
    kanten = np.arange(2, 25.5, 0.5)
    for ax, name in zip(achsen, SIGNALE):
        k, kw = kurven.get(name), kenn["signale"].get(name)
        ax.set_title(name, fontsize=10)
        if k is None or len(k["zyklusfrequenzen"]) == 0:
            _leer(ax, "keine Zyklen")
            continue
        _baender(ax)
        ax.hist(k["zyklusfrequenzen"], bins=kanten, color="#777", edgecolor="white", lw=0.4)
        h = kw["histogramm"]
        if h["median_hz"] is not None:
            ax.axvline(h["median_hz"], color="#c0392b", lw=0.9)
            ax.set_title(f"{name}  (Median {h['median_hz']:.2f} Hz, IQR {h['iqr_hz']:.2f}, "
                         f"n={h['n_zyklen']})", fontsize=8.5)
        ax.set_xlim(2, 25)
        ax.set_xlabel("Zyklusfrequenz [Hz]", fontsize=8)
        ax.set_ylabel("Anzahl Zyklen", fontsize=8)
        ax.tick_params(labelsize=8)
    _legende_baender(fig)
    fig.suptitle("Frequenz je Einzelzyklus", fontsize=10)
    return _png(fig)


def bild_spektrogramm(kurven: dict) -> str:
    fig, achsen = _gitter()
    for ax, name in zip(achsen, SIGNALE):
        k = kurven.get(name)
        ax.set_title(name, fontsize=10)
        sp = k["spektrogramm"] if k else None
        if sp is None:
            _leer(ax, "Signal zu kurz" if k else "keine Auswertung")
            continue
        db = 10 * np.log10(sp["S"] + 1e-12)
        m = sp["freq"] <= 30
        ax.pcolormesh(sp["t"], sp["freq"][m], db[m], shading="auto", cmap="magma",
                      vmin=db[m].max() - 30, vmax=db[m].max())
        ax.set_ylim(0, 30)
        ax.set_xlabel("Zeit [s]", fontsize=8)
        ax.set_ylabel("Frequenz [Hz]", fontsize=8)
        ax.tick_params(labelsize=8)
    fig.suptitle("Spektrogramm (2-s-Fenster; Farbskala 30 dB unter Maximum)", fontsize=10)
    return _png(fig)


def bild_kohaerenz(koh: dict) -> str:
    fig, ax = plt.subplots(figsize=(6, 2.8))
    _baender(ax)
    ax.plot(koh["freq"], koh["koh"], color=FARBE, lw=1.0)
    ax.set_xlim(0, 30)
    ax.set_ylim(0, 1.02)
    ax.set_xlabel("Frequenz [Hz]", fontsize=8)
    ax.set_ylabel("Kohärenz", fontsize=8)
    ax.tick_params(labelsize=8)
    ax.set_title("Kohärenz Hand links – rechts", fontsize=9)
    fig.tight_layout()
    return _png(fig)


def bild_kamera(kurven: dict) -> str:
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 2.8))
    t, pf = kurven["t"], kurven["pfad"]
    a1.plot(t, pf[:, 0] - pf[0, 0], color="#2b6cb0", lw=0.8, label="x")
    a1.plot(t, pf[:, 1] - pf[0, 1], color="#c05621", lw=0.8, label="y")
    a1.set_xlabel("Zeit [s]", fontsize=8)
    a1.set_ylabel("Kameraverschiebung [px]", fontsize=8)
    a1.legend(fontsize=7, frameon=False)
    a1.tick_params(labelsize=8)
    a1.set_title("Kamerabahn (Bildmitte, Vollbild-Pixel)", fontsize=9)
    m = (kurven["freq_welch"] >= 1) & (kurven["freq_welch"] <= 30)
    mb = (kurven["freq_welch"] >= 2) & (kurven["freq_welch"] <= 25)
    _baender(a2)
    a2.semilogy(kurven["freq_welch"][m], np.maximum(kurven["psd_welch"][m], 1e-12), color=FARBE, lw=1.0)
    a2.semilogy(kurven["freq_welch"][mb], np.maximum(kurven["hintergrund_welch"][mb], 1e-12),
                color="#7a5ea8", lw=1.0, ls="--")
    a2.set_xlim(0, 30)
    a2.set_xlabel("Frequenz [Hz]", fontsize=8)
    a2.set_ylabel("Leistung [px²/Hz]", fontsize=8)
    a2.tick_params(labelsize=8)
    a2.set_title("Spektrum der Kamerabahn (log)", fontsize=9)
    fig.tight_layout()
    return _png(fig)


def _kamera_abschnitt(kam: dict) -> list[str]:
    kk, kurven = kam["kennwerte"], kam["kurven"]
    zeilen = [
        ("Verfahren", kk.get("modus", "–")),
        ("RMS 3–25 Hz", f"{_f(kk['rms_tremorband_px'], 3)} px"),
        ("Spannweite (max − min)", f"{_f(kk['spannweite_px'], 1)} px "
                                   f"(x {_f(kk['spannweite_x_px'], 1)}, y {_f(kk['spannweite_y_px'], 1)})"),
        ("Kamera-f0", f"{_f(kk['f0_hz'], 2)} Hz, Überhöhung {_f(kk['ueberhoehung_db'], 1)} dB"
                      + ("" if kk["f0_klar"] else " (kein klarer Gipfel)")),
        ("Verfolgung", f"Ähnlichkeitstransformation in {_f(kk.get('anteil_affin_stabil', 0) * 100, 0)} % "
                       f"der Bilder stabil, {_f(kk.get('anteil_ausgefallen', 0) * 100, 1)} % ausgefallen, "
                       f"Median {_f(kk.get('merkmale_median'), 0)} Merkmale"),
    ]
    t = "".join(f"<tr><th>{html.escape(a)}</th><td>{html.escape(str(b))}</td></tr>" for a, b in zeilen)
    teile = ["<h2>Kamerabewegung</h2>", f"<table>{t}</table>"]
    if kurven:
        teile.append(f"<img alt='Kamerabewegung' src='data:image/png;base64,{bild_kamera(kurven)}'>")
    teile.append('<p class="klein">Aus der Verschiebung von Hintergrundmerkmalen außerhalb der '
                 "Handboxen (Rand 15 % der Bildbreite), Lucas-Kanade auf verkleinertem Graubild. "
                 "Die Bahn wird vom „Hand“-Signal abgezogen; Fingersignale sind relativ und bleiben "
                 "unverändert. <b>Der Hintergrund kann den Körper der Person enthalten</b> (Schulter, "
                 "Rumpf, Atmung): deren Eigenbewegung steckt dann in der Kamerabahn. Warnung am "
                 "„Hand“-Signal, wenn der Kamera-RMS im Band 3–25 Hz mehr als 30 % des Hand-RMS "
                 "beträgt.</p>")
    return teile


# --- HTML --------------------------------------------------------------------
CSS = """
body{font:14px/1.45 -apple-system,Helvetica,Arial,sans-serif;max-width:1100px;margin:1.5em auto;padding:0 1em;color:#222}
h1{font-size:1.4em;margin-bottom:.2em} h2{font-size:1.15em;margin-top:2em;border-bottom:1px solid #ddd;padding-bottom:.2em}
table{border-collapse:collapse;margin:.6em 0;font-size:13px} th,td{border:1px solid #ddd;padding:3px 8px;text-align:left;vertical-align:top}
th{background:#f4f4f4} td.n{text-align:right;white-space:nowrap}
.hinweis{background:#fff4e0;border:1px solid #e8c27a;padding:.5em .8em;border-radius:4px}
.warn{background:#fdeaea;border:1px solid #e0a0a0;padding:.4em .8em;border-radius:4px;margin:.6em 0}
.klein{color:#666;font-size:12px} img{max-width:100%;margin:.4em 0}
"""


def _kopf(ctx: dict) -> str:
    v, n = ctx["video"], ctx["name"]
    zeilen = [
        ("Datei", ctx["datei"]),
        ("Kürzel", n["kuerzel"]),
        ("Bedingung", n["bedingung"]),
        ("Seite (laut Dateiname)", n["seite"]),
        ("Bildrate", f"{_f(v['fps_median'], 2)} fps gemessen (nominal {_f(v['fps_nominal'], 2)}), "
                     f"Jitter {_f(v['jitter'] * 100, 3)} %, {v['ausreisser']} Ausreißer"),
        ("Dauer / Bilder", f"{_f(v['dauer_s'], 2)} s / {v['n_bilder']}"),
        ("Bildgröße (Auswertung)", f"{v['analyse_breite']}×{v['analyse_hoehe']} px "
                                   f"(Original {v['breite']}×{v['hoehe']}, Drehung {v['rotation']}°)"),
        ("Kamera", ctx["kamera_text"]),
        ("Rauschboden-Referenz", "ja" if n.get("referenz") else "nein"),
        ("Erstellt", ctx["erstellt"]),
    ]
    t = "".join(f"<tr><th>{html.escape(a)}</th><td>{html.escape(str(b))}</td></tr>" for a, b in zeilen)
    return f"<table>{t}</table>"


def _tabelle(kenn: dict) -> str:
    kopf = ["Signal", "f0 [Hz] (roh)", "Überh. [dB]", "SNR [dB]", "Nebenfrequenzen", "Konz. [%]",
            "RMS [px] / [% HL]", "Spitze-Spitze [px] / [% HL]", "Histogramm Median [Hz] (IQR)",
            "Fehlend / Ausreißer [%]", "Warnungen"]
    z = []
    for name in SIGNALE:
        k = kenn["signale"].get(name)
        if k is None:
            continue
        neben = "<br>".join(f"{n['frequenz_hz']:.1f} Hz ({n['relative_leistung']*100:.0f} %, "
                            f"{html.escape(n['art'])})" for n in k["nebenfrequenzen"]) or "–"
        a, h = k["amplitude"], k["histogramm"]
        konz = k["konzentration_anteil"]
        warn = "<br>".join(html.escape(w) for w in k["warnungen"]) or "–"
        zeile = [html.escape(name) + ("" if k["verwertbar"] else " <b>(nicht verwertbar)</b>"),
                 f"{_f(k['f0_hz'])} ({_f(k['f0_roh_hz'], 1)})", _f(k["ueberhoehung_db"], 1),
                 _f(k["snr_db"], 1), neben, _f(None if konz is None else konz * 100, 0),
                 f"{_f(a['rms_px'])} / {_f(a['rms_prozent_handlaenge'])}",
                 f"{_f(a['pp_px'])} / {_f(a['pp_prozent_handlaenge'])}",
                 f"{_f(h['median_hz'])} ({_f(h['iqr_hz'])})",
                 f"{_f(k['anteil_fehlend_roh'] * 100, 1)} / {_f(k['ausreisser_entfernt_anteil'] * 100, 1)}",
                 warn]
        z.append("<tr>" + "".join(f"<td>{c}</td>" for c in zeile) + "</tr>")
    return ("<table><tr>" + "".join(f"<th>{k}</th>" for k in kopf) + "</tr>" + "".join(z) + "</table>"
            '<p class="klein">HL = Handlänge (Median Handgelenk → Mittelfingerspitze). '
            "f0 = Gipfel mit der größten Überhöhung über dem 1/f-Hintergrund (2–25 Hz, unter 3 Hz nur ab 6 dB); in Klammern der "
            "alte Wert (höchster Punkt des Periodogramms). Überh. = Gipfel / Hintergrund; unter 6 dB: "
            "kein klarer Tremorgipfel. SNR = Gipfel / mittlere PSD 18–30 Hz (Rauschboden-Proxy). "
            "Konz. = Leistungsanteil f0 ± 1 Hz an 3–25 Hz (bei f0 unter 4 Hz ab f0 − 1 Hz). Histogramm: Nulldurchgänge im Schmalband "
            "um f0. „Hand“ ist absolut, um die Kamerabahn bereinigt (Hintergrundverfolgung); "
            "Finger = Spitze minus Handmitte. Ausreißer = als Tracking-Sprung entfernte Bilder.</p>")


def erzeuge_html(ctx: dict) -> str:
    teile = [f"<h1>Tremoranalyse – {html.escape(ctx['datei'])}</h1>",
             f'<p class="hinweis">{html.escape(HINWEIS)}</p>', _kopf(ctx)]
    warn = ctx["warnungen"]
    if warn:
        teile.append('<div class="warn"><b>Warnungen</b><ul>' +
                     "".join(f"<li>{html.escape(w)}</li>" for w in warn) + "</ul></div>")
    analyse = ctx["analyse"]
    if analyse.get("kamera"):
        teile.extend(_kamera_abschnitt(analyse["kamera"]))
    for seite, hand in analyse["haende"].items():
        kenn, kurven = hand["kennwerte"], hand["kurven"]
        teile.append(f"<h2>Hand {seite}</h2>")
        if not kenn["erkannt"]:
            teile.append("<p>Nicht erkannt.</p>")
            continue
        teile.append(f"<p class='klein'>In {kenn['anteil_erkannt']*100:.0f} % der Bilder erkannt, "
                     f"Handlänge {kenn['handlaenge_px']:.0f} px.</p>")
        teile.append(_tabelle(kenn))
        for titel, b64 in (("Zeitverlauf", bild_zeitverlauf(kurven)),
                           ("Spektrum", bild_spektrum(kenn, kurven)),
                           ("Frequenzhistogramm", bild_histogramm(kenn, kurven)),
                           ("Spektrogramm", bild_spektrogramm(kurven))):
            teile.append(f"<h3>{titel}</h3><img alt='{titel}' src='data:image/png;base64,{b64}'>")
    koh = analyse["kohaerenz"]
    if koh:
        teile.append("<h2>Links gegen rechts</h2>")
        teile.append(f"<p>Hauptfrequenzen: links {koh['frequenz_a_hz']:.2f} Hz, rechts "
                     f"{koh['frequenz_b_hz']:.2f} Hz. Kohärenz der Hand-Signale bei der linken "
                     f"Hauptfrequenz {koh['kohaerenz_bei_a']:.2f}, bei der rechten "
                     f"{koh['kohaerenz_bei_b']:.2f} (Auflösung ~0,5 Hz, Auswertung über "
                     f"{koh['dauer_s']:.1f} s).</p>")
        teile.append(f"<img alt='Kohärenz' src='data:image/png;base64,{bild_kohaerenz(koh)}'>")
    elif all(h["kennwerte"]["erkannt"] for h in analyse["haende"].values()):
        teile.append("<h2>Links gegen rechts</h2><p>Kohärenz nicht berechenbar "
                     "(kein gemeinsamer zusammenhängender Abschnitt ≥ 2 s).</p>")
    teile.append(f'<p class="klein">{html.escape(HINWEIS)}</p>')
    return ("<!DOCTYPE html><html lang='de'><head><meta charset='utf-8'>"
            f"<title>Tremor {html.escape(ctx['datei'])}</title><style>{CSS}</style></head><body>"
            + "\n".join(teile) + "</body></html>")


# --- Dateien -----------------------------------------------------------------
def schreibe_landmarken(pfad: Path, t, punkte, score) -> None:
    """Tabelle je Bild x Hand: bild, t_s, hand, score, x0,y0 ... x20,y20 (Pixel, nan = fehlt)."""
    kopf = ["bild", "t_s", "hand", "score"] + [f"{a}{i}" for i in range(21) for a in "xy"]
    with open(pfad, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(kopf)
        for i in range(len(t)):
            for h, name in enumerate(("links", "rechts")):
                w.writerow([i, f"{t[i]:.6f}", name,
                            "nan" if np.isnan(score[i, h]) else f"{score[i, h]:.4f}"]
                           + [f"{v:.3f}" for v in punkte[i, h].ravel()])


def kennwerte_dict(ctx: dict) -> dict:
    v = {k: val for k, val in ctx["video"].items()}
    return _sicher({
        "datei": ctx["datei"], "quelle": ctx.get("quelle"), "name": ctx["name"], "video": v,
        "kamera": ctx["kamera"], "kamera_hinweis": ctx["kamera_text"],
        "tracking": ctx["tracking"], "hinweis": HINWEIS, "erstellt": ctx["erstellt"],
        "herkunft": ctx.get("herkunft") or herkunft(),
        "warnungen": ctx["warnungen"],
        "haende": {s: h["kennwerte"] for s, h in ctx["analyse"]["haende"].items()},
        "kamera_bewegung": (ctx["analyse"]["kamera"] or {}).get("kennwerte"),
        "kohaerenz": None if not ctx["analyse"]["kohaerenz"] else
        {k: val for k, val in ctx["analyse"]["kohaerenz"].items() if k not in ("freq", "koh")},
    })


def uebersicht_zeilen(ctx: dict) -> list[dict]:
    zeilen = []
    n, v = ctx["name"], ctx["video"]
    hk = ctx.get("herkunft") or herkunft()
    stand = {"version": hk["version"] + (f" ({hk['git']})" if hk["git"] else ""),
             "schwelle_ueberhoehung_db": f"{hk['schwellen']['ueberhoehung_min_db']:g}",
             "schwelle_snr_db": f"{hk['schwellen']['snr_min_db']:g}"}
    kk = (ctx["analyse"].get("kamera") or {}).get("kennwerte") or {}
    for seite, hand in ctx["analyse"]["haende"].items():
        kenn = hand["kennwerte"]
        if not kenn["erkannt"]:
            continue
        for name in SIGNALE:
            k = kenn["signale"][name]
            a, h = k["amplitude"], k["histogramm"]
            konz = k["konzentration_anteil"]
            zeilen.append({
                "video": ctx["datei"], "kuerzel": n["kuerzel"], "bedingung": n["bedingung"],
                "referenz": "ja" if n.get("referenz") else "nein",
                "seite_name": n["seite"], "hand": seite, "signal": name,
                "f0_hz": _f(k["f0_hz"], 3).replace("–", ""),
                "f0_roh_hz": _f(k["f0_roh_hz"], 3).replace("–", ""),
                "ueberhoehung_db": _f(k["ueberhoehung_db"], 2).replace("–", ""),
                "hintergrund_exponent": _f(k["hintergrund_exponent"], 2).replace("–", ""),
                "rauschboden_psd": "" if k["rauschboden_psd"] is None else f"{k['rauschboden_psd']:.4g}",
                "snr_db": _f(k["snr_db"], 2).replace("–", ""),
                "ausreisser_prozent": f"{k['ausreisser_entfernt_anteil']*100:.2f}",
                "kamera_rms_px": _f(kk.get("rms_tremorband_px"), 3).replace("–", ""),
                "kamera_spannweite_px": _f(kk.get("spannweite_px"), 1).replace("–", ""),
                "nebenfrequenzen_hz": " ".join(f"{x['frequenz_hz']:.2f}({x['typ']})"
                                               for x in k["nebenfrequenzen"]),
                "konzentration_prozent": "" if konz is None else f"{konz*100:.1f}",
                "rms_px": _f(a["rms_px"], 3).replace("–", ""),
                "rms_prozent_handlaenge": _f(a["rms_prozent_handlaenge"], 3).replace("–", ""),
                "pp_px": _f(a["pp_px"], 3).replace("–", ""),
                "pp_prozent_handlaenge": _f(a["pp_prozent_handlaenge"], 3).replace("–", ""),
                "hist_median_hz": _f(h["median_hz"], 3).replace("–", ""),
                "hist_iqr_hz": _f(h["iqr_hz"], 3).replace("–", ""),
                "fehlend_prozent": f"{k['anteil_fehlend_roh']*100:.1f}",
                "verwertbar": "ja" if k["verwertbar"] else "nein",
                "bildrate_fps": f"{v['fps_median']:.2f}", "dauer_s": f"{v['dauer_s']:.2f}",
                "kamera": ctx["kamera"], "warnungen": " | ".join(k["warnungen"]), **stand,
            })
    return zeilen


def aktualisiere_uebersicht(pfad: Path, zeilen: list[dict], video: str) -> None:
    """Zeilen dieses Videos ersetzen (statt doppelt anhaengen), Rest bleibt."""
    pfad = Path(pfad)
    alt = []
    if pfad.exists():
        with open(pfad, newline="") as fh:
            alt = [r for r in csv.DictReader(fh) if r.get("video") != video]
    with open(pfad, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=UEBERSICHT_SPALTEN, extrasaction="ignore")
        w.writeheader()
        w.writerows(alt + zeilen)


def schreibe_kamerabahn(pfad: Path, t, bahn) -> None:
    """Kamerabahn je Bild: bild, t_s, dx_px, dy_px (Bildmitte, relativ zu Bild 0, Vollbild-Pixel)."""
    with open(pfad, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["bild", "t_s", "dx_px", "dy_px"])
        for i in range(min(len(t), len(bahn))):
            w.writerow([i, f"{t[i]:.6f}", f"{bahn[i, 0]:.4f}", f"{bahn[i, 1]:.4f}"])


def schreibe_ergebnisse(ordner: Path, ctx: dict, t, punkte, score, kamera_pfad=None) -> dict:
    """Schreibt die Dateien ins Ergebnisverzeichnis dieses Videos."""
    ordner = Path(ordner)
    ordner.mkdir(parents=True, exist_ok=True)
    ctx = dict(ctx, erstellt=datetime.now().strftime("%Y-%m-%d %H:%M"), herkunft=ctx.get("herkunft") or herkunft())
    (ordner / "kennwerte.json").write_text(
        json.dumps(kennwerte_dict(ctx), indent=2, ensure_ascii=False, allow_nan=False))
    schreibe_landmarken(ordner / "landmarken.csv", t, punkte, score)
    if kamera_pfad is not None:
        schreibe_kamerabahn(ordner / "kamerabahn.csv", t, kamera_pfad)
    (ordner / "bericht.html").write_text(erzeuge_html(ctx), encoding="utf-8")
    return ctx
