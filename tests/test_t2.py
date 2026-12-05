"""T2: 1/f-Hintergrund, Ausreisser, Kamerakompensation, Rauschboden (synthetisch, kein Video)."""
import numpy as np
import pytest

import analyse as an
from kamera import kompensiere, pfad_aus_matrizen

FS = 120.0


def _t(dauer=20.0, fs=FS):
    return np.arange(int(dauer * fs)) / fs


def _xy(y, winkel=0.6):
    return np.column_stack([np.cos(winkel) * y, np.sin(winkel) * y]) + [300.0, 500.0]


def _kenn(t, y, **kw):
    return an.analysiere_signal(t, _xy(y), **kw)["kennwerte"]


def _farbig(n, exponent, rms, rng, fs=FS):
    """Rauschen mit Leistungsspektrum ~ 1/f^exponent (0 = weiss, 1 = rosa, 2 = braun), Effektivwert rms."""
    spek = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / fs)
    f[0] = f[1]
    x = np.fft.irfft(spek / f ** (exponent / 2), n)
    return x * rms / x.std()


# --- A: 1/f-Hintergrund --------------------------------------------------------
@pytest.mark.parametrize("exponent,amplitude", [(1.0, 5.0), (2.0, 1.5)])
def test_sinus_in_grossem_1f_rauschen_wird_gefunden(exponent, amplitude):
    """Rosa/braunes Rauschen mit Effektivwert 15 px, darin ein kleiner 7,8-Hz-Sinus."""
    t = _t()
    rng = np.random.default_rng(11)
    y = _farbig(len(t), exponent, 15.0, rng) + amplitude * np.sin(2 * np.pi * 7.8 * t)
    k = _kenn(t, y)
    assert k["f0_hz"] == pytest.approx(7.8, abs=0.1)
    assert k["ueberhoehung_db"] > an.UEBERHOEHUNG_MIN_DB
    assert k["hintergrund_exponent"] == pytest.approx(exponent, abs=0.5)
    assert not any("kein klarer Tremorgipfel" in w for w in k["warnungen"])


@pytest.mark.parametrize("seed", [11, 13])
def test_schmalbandiger_tremor_im_braunen_rauschen_alter_argmax_falsch(seed):
    """Nachweis der Verbesserung: Tremor mit ~1 Hz Bandbreite (7,2-8,4 Hz) im braunen Rauschen.
    Der alte Argmax (f0_roh) landet im Auslaeufer bei ~4 Hz, der neue im Tremor."""
    from scipy import signal
    t = _t()
    rng = np.random.default_rng(seed)
    sos = signal.butter(4, [7.2, 8.4], btype="band", fs=FS, output="sos")
    tremor = signal.sosfiltfilt(sos, rng.standard_normal(len(t)))
    tremor *= 0.8 / tremor.std()
    k = _kenn(t, _farbig(len(t), 2.0, 15.0, rng) + tremor)
    assert 7.2 <= k["f0_hz"] <= 8.4
    assert k["ueberhoehung_db"] > an.UEBERHOEHUNG_MIN_DB
    assert k["f0_roh_hz"] < 5.0


@pytest.mark.parametrize("exponent", [1.0, 2.0])
def test_reines_1f_rauschen_meldet_keinen_gipfel(exponent):
    """Einzelne Zufallsspitzen koennen > 6 dB erreichen; die Mehrzahl der Laeufe muss warnen."""
    t = _t()
    warnt = 0
    n = 12
    for seed in range(n):
        y = _farbig(len(t), exponent, 15.0, np.random.default_rng(seed))
        k = _kenn(t, y)
        warnt += any("kein klarer Tremorgipfel" in w for w in k["warnungen"])
        if "kein klarer Tremorgipfel" in " ".join(k["warnungen"]):
            assert k["nebenfrequenzen"] == []
    assert warnt >= 0.8 * n


def test_rauschfreier_sinus_kein_fit_problem():
    t = _t(10)
    k = _kenn(t, 2.0 * np.sin(2 * np.pi * 5.0 * t))
    assert k["f0_hz"] == pytest.approx(5.0, abs=0.02)
    assert k["ueberhoehung_db"] > 40
    assert k["hintergrund_art"] in ("fit", "fallback")
    assert k["snr_db"] > 40


def test_hintergrund_fit_fallback_bei_zu_wenig_punkten():
    freq = np.linspace(0, 30, 15)
    bg, b, art = an.hintergrund_fit(freq, np.ones_like(freq))
    assert art == "fallback" and b == 0.0 and np.all(np.isfinite(bg))
    bg, b, art = an.hintergrund_fit(np.linspace(0, 30, 400), np.zeros(400))   # Nullspektrum
    assert np.all(np.isfinite(bg))


def test_hintergrund_fit_ignoriert_gipfel():
    freq = np.linspace(0.1, 30, 600)
    p = 100.0 / freq ** 1.5
    p[(freq > 7) & (freq < 9)] *= 30       # kraeftiger Gipfel darf den Fit nicht verbiegen
    bg, b, art = an.hintergrund_fit(freq, p)
    assert art == "fit" and b == pytest.approx(1.5, abs=0.05)


def test_nebenfrequenz_braucht_ueberhoehung():
    """Zweiter Gipfel 11,3 Hz auf 1/f-Rauschen: gelistet; blosses Rauschen: nicht."""
    t = _t()
    rng = np.random.default_rng(5)
    rausch = _farbig(len(t), 1.0, 5.0, rng)
    k = _kenn(t, rausch + 3 * np.sin(2 * np.pi * 6.0 * t) + 1.5 * np.sin(2 * np.pi * 11.3 * t))
    assert k["f0_hz"] == pytest.approx(6.0, abs=0.1)
    assert any(abs(n["frequenz_hz"] - 11.3) < 0.2 and n["ueberhoehung_db"] >= 6 for n in k["nebenfrequenzen"])


# --- C: Ausreisser -------------------------------------------------------------
def _spikes(y, positionen, hoehe=40.0, breite=1):
    y = y.copy()
    for i in positionen:
        y[i:i + breite] += hoehe
    return y


@pytest.mark.parametrize("handlaenge", [None, 200.0])
def test_spikes_werden_entfernt_f0_bleibt(handlaenge):
    t = _t(10)
    sauber = 2.0 * np.sin(2 * np.pi * 5.0 * t)
    y = _spikes(sauber, [100, 301, 520, 777, 1000], 40.0)
    y = _spikes(y, [640], -35.0, breite=3)          # breiterer Spike
    xy = _xy(y)
    r = an.analysiere_signal(t, xy, handlaenge_px=handlaenge)
    k = r["kennwerte"]
    assert k["f0_hz"] == pytest.approx(5.0, abs=0.05)
    assert k["ausreisser_entfernt_n"] >= 8            # 5 + 3 Bilder
    assert k["ausreisser_entfernt_anteil"] < 0.03
    assert np.nanmax(np.abs(r["kurven"]["y"])) < 4.0   # Spitzen von 40 px sind weg
    assert not any("Tracking-Sprung" in w for w in k["warnungen"])


def test_sprung_schwelle_und_resync():
    """Dauerhafter Versatz (Tracking springt auf anderen Punkt): kurze Strecke raus, danach weiter."""
    t = _t(10)
    y = 2.0 * np.sin(2 * np.pi * 5.0 * t)
    xy = _xy(y)
    xy[600:, 0] += 60.0                                # Versatz = 30 % Handlaenge
    neu, bad = an.ausreisser_entfernen(t, xy, 200.0)
    assert 1 <= bad.sum() <= 15
    assert not bad[700:].any()


def test_viele_ausreisser_warnen():
    t = _t(10)
    y = 2.0 * np.sin(2 * np.pi * 5.0 * t)
    pos = list(range(50, 1150, 12))                    # ~8 % der Bilder
    k = _kenn(t, _spikes(y, pos, 40.0))
    assert k["ausreisser_entfernt_anteil"] >= an.AUSREISSER_WARN
    assert any("Tracking-Sprung" in w for w in k["warnungen"])


def test_ausreisser_aendern_saubere_bahn_nicht():
    t = _t(10)
    rng = np.random.default_rng(2)
    xy = _xy(3 * np.sin(2 * np.pi * 8.0 * t)) + 0.3 * rng.standard_normal((len(t), 2))
    neu, bad = an.ausreisser_entfernen(t, xy, 200.0)
    assert bad.sum() == 0
    assert np.array_equal(neu, xy)


def test_starker_schneller_tremor_ist_kein_ausreisser():
    """Amplitude 8 px bei 10 Hz (Schritt 3,3 px/Bild, Handlaenge 300 px): nichts entfernen."""
    t = _t(10)
    rng = np.random.default_rng(6)
    xy = _xy(8 * np.sin(2 * np.pi * 10.0 * t)) + 0.2 * rng.standard_normal((len(t), 2))
    r = an.analysiere_signal(t, xy, handlaenge_px=300.0)
    assert r["kennwerte"]["ausreisser_entfernt_n"] == 0
    assert r["kennwerte"]["f0_hz"] == pytest.approx(10.0, abs=0.05)


# --- B: Kamerakompensation (numerisch) ----------------------------------------
def _translation(pfad):
    m = np.tile(np.eye(3), (len(pfad), 1, 1))
    m[:, :2, 2] = pfad
    return m


def test_kompensation_translation_entfernt_kamerabahn():
    t = _t(10)
    rng = np.random.default_rng(4)
    tremor = np.column_stack([1.5 * np.sin(2 * np.pi * 7.0 * t), np.zeros(len(t))])
    kamera = np.column_stack([np.cumsum(rng.standard_normal(len(t))) * 0.8,
                              20 * np.sin(2 * np.pi * 0.4 * t) + 2 * np.sin(2 * np.pi * 12 * t)])
    mitte = tremor + kamera + [500.0, 800.0]
    mat = _translation(kamera)
    erg = kompensiere(mitte, mat)
    assert np.allclose(erg, tremor + [500.0, 800.0], atol=1e-9)
    assert np.allclose(pfad_aus_matrizen(mat, 1080, 1920), kamera)


def test_kompensation_aehnlichkeit_mit_drehung():
    t = _t(5)
    n = len(t)
    winkel = 0.02 * np.sin(2 * np.pi * 1.5 * t)
    skala = 1 + 0.01 * np.sin(2 * np.pi * 0.7 * t)
    mat = np.zeros((n, 3, 3))
    mat[:, 0, 0], mat[:, 0, 1] = skala * np.cos(winkel), -skala * np.sin(winkel)
    mat[:, 1, 0], mat[:, 1, 1] = skala * np.sin(winkel), skala * np.cos(winkel)
    mat[:, 0, 2], mat[:, 1, 2] = 8 * np.sin(2 * np.pi * 9 * t), 5 * np.cos(2 * np.pi * 2 * t)
    mat[:, 2, 2] = 1
    p0 = np.column_stack([600 + 1.5 * np.sin(2 * np.pi * 7 * t), 900 + 0 * t])
    pt = np.einsum("nij,nj->ni", mat, np.concatenate([p0, np.ones((n, 1))], axis=1))[:, :2]
    assert np.allclose(kompensiere(pt, mat), p0, atol=1e-9)
    pt[10, :] = np.nan
    assert np.isnan(kompensiere(pt, mat)[10]).all()


def _hand(t, tremor_hz=5.0, kamera=None):
    n = len(t)
    lm = np.zeros((n, 21, 2))
    lm[:, :, 0] = np.linspace(0, 100, 21)
    lm[:, 12, 1] = -200
    lm[:, :, 0] += 3 * np.sin(2 * np.pi * tremor_hz * t)[:, None]
    lm += [500, 800]
    if kamera is not None:
        lm += kamera[:, None, :]
    return lm


def test_hand_signal_mit_kamerabahn_kompensiert_und_warnt():
    t = _t(10)
    kam = np.column_stack([2.0 * np.sin(2 * np.pi * 12.0 * t), 0 * t])     # Kamerawackeln 12 Hz
    lm = _hand(t, 5.0, kam)
    mat = _translation(kam)
    info = an.analysiere_kamera(t, kam)
    assert info["kennwerte"]["rms_tremorband_px"] == pytest.approx(2 / np.sqrt(2), rel=0.05)
    assert info["kennwerte"]["f0_hz"] == pytest.approx(12.0, abs=0.1)
    assert info["kennwerte"]["spannweite_px"] == pytest.approx(3.8, abs=0.25)      # abgetastet: Spitzen von 12 Hz bei 120 fps
    ohne = an.analysiere_hand(t, lm)["kennwerte"]["signale"]["Hand"]
    mit = an.analysiere_hand(t, lm, {"matrizen": mat, "kennwerte": info["kennwerte"]})["kennwerte"]["signale"]["Hand"]
    assert mit["f0_hz"] == pytest.approx(5.0, abs=0.1)
    assert mit["kamera_kompensiert"] and not ohne["kamera_kompensiert"]
    # Kamera-RMS 1,4 px gegen Hand-RMS 2,1 px: deutlich ueber 30 %
    assert mit["kamera_rms_verhaeltnis"] > an.KAMERA_WARN_VERHAELTNIS
    assert any("Kamera nicht ruhig" in w for w in mit["warnungen"])
    # Das Kamerawackeln steckt vollstaendig im unkompensierten Signal
    assert ohne["amplitude"]["rms_px"] > mit["amplitude"]["rms_px"]


def test_ruhige_kamera_keine_warnung():
    t = _t(10)
    kam = 0.02 * np.column_stack([np.sin(2 * np.pi * 12.0 * t), 0 * t])
    info = an.analysiere_kamera(t, kam)
    r = an.analysiere_hand(t, _hand(t, 5.0, kam),
                           {"matrizen": _translation(kam), "kennwerte": info["kennwerte"]})
    hand = r["kennwerte"]["signale"]["Hand"]
    assert hand["kamera_rms_verhaeltnis"] < 0.05
    assert not any("Kamera nicht ruhig" in w for w in hand["warnungen"])


def test_video_mit_kamera_liefert_kamerakennwerte():
    t = _t(12)
    n = len(t)
    pts = np.zeros((n, 2, 21, 2))
    base = np.zeros((21, 2))
    base[:, 0] = np.linspace(0, 100, 21)
    base[12, 1] = -200
    for i in range(2):
        pts[:, i] = base + 400
    kam = np.column_stack([np.zeros(n), np.zeros(n)])
    r = an.analysiere_video(t, pts, {"matrizen": _translation(kam), "pfad": kam,
                                     "info": {"modus": "Translation (Median)"}})
    assert r["kamera"]["kennwerte"]["modus"] == "Translation (Median)"
    assert r["kamera"]["kennwerte"]["spannweite_px"] == 0.0
    assert an.analysiere_video(t, pts)["kamera"] is None


# --- D: Rauschboden --------------------------------------------------------------
def test_rauschboden_und_snr():
    """Weisses Rauschen 0,5 px/Achse + Sinus: Boden = PSD des Rauschens, SNR plausibel."""
    t = _t(20)
    rng = np.random.default_rng(9)
    sig = 3.0 * np.sin(2 * np.pi * 8.0 * t)
    xy = _xy(sig) + 0.5 * rng.standard_normal((len(t), 2))
    k = an.analysiere_signal(t, xy)["kennwerte"]
    # Rauschen in der Hauptrichtung: sigma 0,5 px, einseitige PSD = 2 sigma^2 / fs  (Bandpass daempft ~1,5 dB)
    erwartet = 2 * 0.5 ** 2 / FS
    assert k["rauschboden_psd"] == pytest.approx(erwartet, rel=0.5)
    assert k["snr_db"] > 30
    stiller = an.analysiere_signal(t, _xy(0 * t) + 0.5 * rng.standard_normal((len(t), 2)))["kennwerte"]
    assert stiller["snr_db"] < 12
