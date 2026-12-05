"""Tests der Spektralanalyse mit synthetischen Bahnen (kein Video noetig)."""
import numpy as np
import pytest

import analyse as an

FS = 120.0


def _t(dauer=10.0, fs=FS):
    return np.arange(int(dauer * fs)) / fs


def _xy(y, winkel=0.6):
    """Eindimensionales Signal als schraege 2D-Bahn (Hauptrichtung bekannt)."""
    return np.column_stack([np.cos(winkel) * y, np.sin(winkel) * y]) + [300.0, 500.0]


def _kenn(t, y, **kw):
    return an.analysiere_signal(t, _xy(y), **kw)["kennwerte"]


def test_f0_und_oberwelle_klassifiziert():
    rng = np.random.default_rng(1)
    t = _t()
    # Oberwelle mit 30 % der Leistung (Amplitude sqrt(0.3)); Rauschen schwach.
    y = 3 * (np.sin(2 * np.pi * 4.5 * t) + np.sqrt(0.3) * np.sin(2 * np.pi * 9.0 * t)) \
        + 0.3 * rng.standard_normal(len(t))
    k = _kenn(t, y)
    assert k["f0_hz"] == pytest.approx(4.5, abs=0.1)
    neben = k["nebenfrequenzen"]
    assert len(neben) == 1
    assert neben[0]["frequenz_hz"] == pytest.approx(9.0, abs=0.15)
    assert neben[0]["typ"] == "oberwelle"
    assert "2·f0" in neben[0]["art"]


def test_schwache_oberwelle_unter_schwelle():
    # Amplitude 30 % = Leistung 9 % < 10 %-Schwelle: wird nicht gelistet (dokumentiert).
    t = _t()
    y = 3 * (np.sin(2 * np.pi * 4.5 * t) + 0.3 * np.sin(2 * np.pi * 9.0 * t))
    assert _kenn(t, y)["nebenfrequenzen"] == []


def test_perfekte_eingabe_reiner_sinus():
    t = _t()
    k = _kenn(t, 2.0 * np.sin(2 * np.pi * 5.0 * t))
    assert abs(k["f0_hz"] - 5.0) < 0.02
    assert k["nebenfrequenzen"] == []
    assert k["konzentration_anteil"] > 0.9
    assert k["histogramm"]["median_hz"] == pytest.approx(5.0, abs=0.02)
    assert k["histogramm"]["iqr_hz"] < 0.02
    # RMS eines Sinus mit Amplitude 2 = 2/sqrt(2)
    assert k["amplitude"]["rms_px"] == pytest.approx(2 / np.sqrt(2), rel=0.03)


def test_eigenstaendige_nebenfrequenz():
    t = _t()
    y = 3 * np.sin(2 * np.pi * 5.0 * t) + 2 * np.sin(2 * np.pi * 11.3 * t)
    k = _kenn(t, y)
    assert k["f0_hz"] == pytest.approx(5.0, abs=0.1)
    typen = {round(n["frequenz_hz"], 1): n["typ"] for n in k["nebenfrequenzen"]}
    assert typen.get(11.3) == "eigenstaendig"


def test_subharmonische_markiert():
    t = _t()
    y = 3 * np.sin(2 * np.pi * 8.0 * t) + 1.5 * np.sin(2 * np.pi * 4.0 * t)
    k = _kenn(t, y)
    assert k["f0_hz"] == pytest.approx(8.0, abs=0.1)
    assert any(n["typ"] == "subharmonische" for n in k["nebenfrequenzen"])


def test_reines_rauschen_warnt():
    t = _t()
    y = np.random.default_rng(7).standard_normal(len(t))
    k = _kenn(t, y)
    assert any("kein klarer Tremorgipfel" in w for w in k["warnungen"])
    assert k["konzentration_anteil"] < an.KONZENTRATION_MIN
    assert k["nebenfrequenzen"] == []       # kein Gipfel -> keine Nebengipfel erfinden


def test_fps_warnung():
    t = _t(10, 60.0)
    k = _kenn(t, np.sin(2 * np.pi * 5 * t))
    assert any("Bildrate" in w for w in k["warnungen"])


def test_luecken_fuellen_kurz_und_lang():
    t = _t(2)
    y = np.sin(2 * np.pi * 3 * t)
    y[20:26] = np.nan      # 6 Bilder = 50 ms -> gefuellt
    y[60:67] = np.nan      # 7 Bilder = 58 ms -> bleibt
    y[0:3] = np.nan        # Rand -> bleibt
    f, n = an.luecken_fuellen(t, y)
    assert n == 6
    assert not np.isnan(f[20:26]).any()
    assert np.isnan(f[60:67]).all() and np.isnan(f[0:3]).all()
    # Linear zwischen den Nachbarn
    assert f[22] == pytest.approx(np.interp(t[22], [t[19], t[26]], [y[19], y[26]]))


def test_lange_luecke_teilt_in_abschnitte_und_markiert_nicht_verwertbar():
    t = _t()
    y = 2 * np.sin(2 * np.pi * 6.0 * t)
    xy = _xy(y)
    xy[400:700] = np.nan                       # 25 % fehlen
    r = an.analysiere_signal(t, xy)
    k = r["kennwerte"]
    assert not k["verwertbar"]
    assert k["anteil_fehlend_roh"] == pytest.approx(0.25, abs=0.01)
    assert len(r["kurven"]["abschnitte"]) == 2
    assert k["f0_hz"] == pytest.approx(6.0, abs=0.1)     # trotzdem berechnet
    assert any("nicht verwertbar" in w for w in k["warnungen"])


def test_wenig_fehlend_bleibt_verwertbar():
    t = _t()
    xy = _xy(2 * np.sin(2 * np.pi * 6.0 * t))
    xy[400:410] = np.nan                       # 10 Bilder = 0,8 %
    k = an.analysiere_signal(t, xy)["kennwerte"]
    assert k["verwertbar"]
    assert k["f0_hz"] == pytest.approx(6.0, abs=0.1)


def test_ungleichmaessige_zeitstempel():
    rng = np.random.default_rng(3)
    t = np.sort(np.arange(0, 10, 1 / FS) + rng.uniform(-0.3, 0.3, 1200) / FS)
    t = np.unique(t)
    y = 3 * np.sin(2 * np.pi * 6.0 * t)        # Wahrheit auf echten Zeitpunkten
    k = _kenn(t, y)
    assert k["zeit"]["auf_raster_umgerechnet"]
    assert k["f0_hz"] == pytest.approx(6.0, abs=0.1)
    assert any("ungleichmäßig" in w for w in k["warnungen"])


def test_langsam_schwankende_abtastrate():
    # Abstand schwankt glatt um +-20 %: die Bildnummer als Zeit waere falsch.
    dt = (1 / FS) * (1 + 0.2 * np.sin(2 * np.pi * 0.3 * np.arange(1200) / FS))
    t = np.cumsum(dt)
    y = 3 * np.sin(2 * np.pi * 6.0 * t)
    k = _kenn(t, y)
    assert k["zeit"]["auf_raster_umgerechnet"]
    assert k["f0_hz"] == pytest.approx(6.0, abs=0.1)
    naiv = _kenn(np.arange(len(t)) / FS, y)["f0_hz"]
    assert abs(naiv - 6.0) > 0.1          # ohne echte Zeitstempel waere es falsch


def test_histogramm_robust_gegen_oberwelle_und_rauschen():
    rng = np.random.default_rng(1)
    t = _t()
    y = 3 * (np.sin(2 * np.pi * 4.5 * t) + np.sqrt(0.3) * np.sin(2 * np.pi * 9.0 * t)) \
        + 0.3 * rng.standard_normal(len(t))
    h = _kenn(t, y)["histogramm"]
    assert h["median_hz"] == pytest.approx(4.5, abs=0.15)
    assert h["iqr_hz"] < 0.5


def test_gleichmaessige_zeitstempel_nicht_umgerechnet():
    t = _t()
    k = _kenn(t, np.sin(2 * np.pi * 5 * t))
    assert not k["zeit"]["auf_raster_umgerechnet"]


def test_fehlende_bilder_zeitlich_korrekt():
    # Ein Bild fehlt (Abstand verdoppelt) -> Raster, Frequenz stimmt weiter.
    t = _t()
    t = np.delete(t, 600)
    y = 3 * np.sin(2 * np.pi * 7.0 * t)
    k = _kenn(t, y)
    assert k["f0_hz"] == pytest.approx(7.0, abs=0.1)


def test_kohaerenz_gleiches_signal_hoch_unabhaengiges_niedrig():
    rng = np.random.default_rng(5)
    t = _t(30)
    s = np.sin(2 * np.pi * 5 * t) + 0.5 * rng.standard_normal(len(t))
    a = an.analysiere_signal(t, _xy(s))
    b = an.analysiere_signal(t, _xy(s))
    koh = an.kohaerenz(a["kurven"], b["kurven"], 5.0, 5.0)
    assert koh["kohaerenz_bei_a"] > 0.99

    r1, r2 = rng.standard_normal(len(t)), rng.standard_normal(len(t))
    a = an.analysiere_signal(t, _xy(r1))
    b = an.analysiere_signal(t, _xy(r2))
    koh = an.kohaerenz(a["kurven"], b["kurven"], 5.0, 5.0)
    assert koh["kohaerenz_bei_a"] < 0.4


def test_hand_und_finger_trennung():
    """Gemeinsame Handbewegung steckt in 'Hand', nicht im Finger (Spitze - Mitte)."""
    t = _t()
    n = len(t)
    lm = np.zeros((n, 21, 2))
    lm[:, :, 0] = np.linspace(0, 100, 21)           # feste Form
    lm[:, 12, 1] = -200                              # Handlaenge 0->12 ~ 200+
    wackel = 3 * np.sin(2 * np.pi * 5.0 * t)
    lm[:, :, 0] += wackel[:, None]                   # ganze Hand wackelt
    lm[:, 8, 1] += 4 * np.sin(2 * np.pi * 9.0 * t)   # Zeigefinger zusaetzlich
    lm += [500, 800]
    r = an.analysiere_hand(t, lm)["kennwerte"]["signale"]
    assert r["Hand"]["f0_hz"] == pytest.approx(5.0, abs=0.1)
    assert r["Zeigefinger"]["f0_hz"] == pytest.approx(9.0, abs=0.1)
    assert r["Daumen"]["amplitude"]["rms_px"] < 0.05     # Spitze relativ zur Mitte ruhig
    assert r["Hand"]["amplitude"]["rms_prozent_handlaenge"] > 0


def test_hand_nicht_erkannt():
    t = _t(2)
    lm = np.full((len(t), 21, 2), np.nan)
    r = an.analysiere_hand(t, lm)
    assert r["kennwerte"]["erkannt"] is False


def test_video_beide_haende_mit_kohaerenz():
    t = _t(12)
    n = len(t)
    pts = np.zeros((n, 2, 21, 2))
    base = np.zeros((21, 2))
    base[:, 0] = np.linspace(0, 100, 21)
    base[12, 1] = -200
    for i, f in enumerate((5.0, 5.0)):
        pts[:, i] = base + 400
        pts[:, i, :, 0] += 3 * np.sin(2 * np.pi * f * t)[:, None]
    r = an.analysiere_video(t, pts)
    assert r["kohaerenz"] is not None
    assert r["kohaerenz"]["kohaerenz_bei_a"] > 0.9


def test_armschwanken_ueberdeckt_tremor_nicht():
    """Echter Fall 04.12.2026: grosses Absinken/Schwanken 0,5-1,5 Hz in einer
    Richtung, kleiner 7,8-Hz-Tremor quer dazu. Erwartet: f0 = Tremor."""
    rng = np.random.default_rng(7)
    t = _t()
    drift = 40 * np.sin(2 * np.pi * 0.6 * t) + 15 * np.sin(2 * np.pi * 1.3 * t) + 20 * t
    trem = 1.5 * np.sin(2 * np.pi * 7.8 * t)
    xy = np.column_stack([drift + 0.2 * trem, trem]) + 0.3 * rng.standard_normal((len(t), 2))
    k = an.analysiere_signal(t, xy + [300.0, 500.0])["kennwerte"]
    assert k["f0_hz"] == pytest.approx(7.8, abs=0.1)
    assert all(n["frequenz_hz"] >= an.HAUPT_BEREICH[0] for n in k["nebenfrequenzen"])


def _wippen(t, f, rng):
    """Nicht-sinusfoermige Bewegung (Daumenwippen): Grundton mit 2. und 3. Oberwelle."""
    return (3 * np.sin(2 * np.pi * f * t) + 1.5 * np.sin(2 * np.pi * 2 * f * t + 0.4)
            + 0.8 * np.sin(2 * np.pi * 3 * f * t) + 0.3 * rng.standard_normal(len(t)))


@pytest.mark.parametrize("f", [2.5, 2.75, 3.0, 3.2, 3.5])
def test_langsamer_tremor_mit_oberwellen(f):
    """05.12.2026: Ein 3,0-Hz-Tremor (Metronom-Video) wurde als Oberwelle 6,0 Hz gemeldet."""
    rng = np.random.default_rng(3)
    t = _t(30.0)
    k = _kenn(t, _wippen(t, f, rng))
    assert k["f0_hz"] == pytest.approx(f, abs=0.1)
    assert k["klarer_gipfel"]
    assert k["histogramm"]["median_hz"] == pytest.approx(f, abs=0.15)
    assert any(n["typ"] == "oberwelle" and n["frequenz_hz"] == pytest.approx(2 * f, abs=0.15)
               for n in k["nebenfrequenzen"])
    unter = [w for w in k["warnungen"] if "unter 3 Hz" in w]
    assert bool(unter) == (k["f0_hz"] < 3.0)


def test_ursache_randpunkt_bei_suche_ab_3_hz():
    """Ursache belegt: Mit Suche erst ab 3,0 Hz liegt der 3,0-Hz-Gipfel auf dem Randpunkt,
    zaehlt nicht als lokales Maximum, und die Oberwelle 6 Hz gewinnt."""
    rng = np.random.default_rng(3)
    t = _t(30.0)
    r = an.analysiere_signal(t, _xy(_wippen(t, 3.0, rng)))
    c = r["kurven"]
    pg = an.glaetten(c["freq_welch"], c["psd_welch"])
    f_alt, _, _ = an.gipfel_ueberhoehung(c["freq_welch"], pg, c["hintergrund_welch"],
                                         bereich=an.HAUPT_BEREICH)
    f_neu, _, _ = an.gipfel_ueberhoehung(c["freq_welch"], pg, c["hintergrund_welch"])
    assert f_alt == pytest.approx(6.0, abs=0.1)
    assert f_neu == pytest.approx(3.0, abs=0.1)


def _spektrum_mit_hoeckern(hoecker):
    """1/f-Hintergrund auf dem Welch-Raster (0,0625 Hz) plus Gaussgipfel {f: Ueberhoehung in dB}."""
    freq = np.arange(0, 60, 0.0625)
    bg = 1.0 / np.maximum(freq, 0.1)
    p = bg.copy()
    for f, db in hoecker.items():
        p += bg * (10 ** (db / 10) - 1) * np.exp(-0.5 * ((freq - f) / 0.15) ** 2)
    return freq, p, bg


def test_hoecker_unter_3_hz_nur_ab_schwelle():
    # Armschwanken-Auslaeufer bei 2,2 Hz mit 5 dB (Beispielvideos: hoechstens 5,2 dB) verdraengt
    # auch einen schwaecheren Tremor nicht; ohne Tremor wird er nicht zum Hauptgipfel.
    freq, p, bg = _spektrum_mit_hoeckern({2.2: 5.0, 8.0: 4.0})
    f, _, _ = an.gipfel_ueberhoehung(freq, p, bg)
    assert f == pytest.approx(8.0, abs=0.1)
    freq, p, bg = _spektrum_mit_hoeckern({2.2: 5.0})
    f, _, _ = an.gipfel_ueberhoehung(freq, p, bg)
    assert f >= an.HAUPT_BEREICH[0]
    # Ab UEBERHOEHUNG_MIN_DB zaehlt der Gipfel unter 3 Hz.
    freq, p, bg = _spektrum_mit_hoeckern({2.2: an.UEBERHOEHUNG_MIN_DB + 1, 8.0: 4.0})
    f, _, _ = an.gipfel_ueberhoehung(freq, p, bg)
    assert f == pytest.approx(2.2, abs=0.1)
    # Unter SUCH_BEREICH (2 Hz) nie, auch nicht deutlich ueberhoeht.
    freq, p, bg = _spektrum_mit_hoeckern({1.2: 20.0, 8.0: 7.0})
    f, _, _ = an.gipfel_ueberhoehung(freq, p, bg)
    assert f == pytest.approx(8.0, abs=0.1)
