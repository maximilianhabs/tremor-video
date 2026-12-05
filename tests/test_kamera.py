"""kamera.py: Lucas-Kanade-Verfolgung an synthetischen, um bekannte Pixel verschobenen Rauschbildern."""
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")

from kamera import KameraTracker, handboxen, kompensiere  # noqa: E402

B, H = 540, 960


def _basis(seed=0):
    rng = np.random.default_rng(seed)
    rausch = rng.random((H + 200, B + 200)).astype(np.float32)
    rausch = cv2.GaussianBlur(rausch, (0, 0), 2.0)
    rausch = (255 * (rausch - rausch.min()) / (rausch.max() - rausch.min())).astype(np.uint8)
    return rausch


def _verschieben(bild, m23):
    return cv2.warpAffine(bild, np.asarray(m23, np.float32), (B, H), flags=cv2.INTER_CUBIC,
                          borderMode=cv2.BORDER_REFLECT)


def test_translation_bekannte_pixel():
    basis = _basis()[100:100 + H, 100:100 + B]
    rng = np.random.default_rng(1)
    pfad = np.cumsum(rng.normal(0, 0.4, (40, 2)), axis=0)
    pfad[0] = 0
    tr = KameraTracker(B, H, fps=20)
    for d in pfad:
        tr.schritt(_verschieben(basis, [[1, 0, d[0]], [0, 1, d[1]]]))
    for modus in ("translation", "affin", "auto"):
        erg = tr.ergebnis(modus)
        assert len(erg["pfad"]) == 40
        fehler = np.abs(erg["pfad"] - pfad)
        assert fehler.max() < 0.25, (modus, fehler.max())
    assert tr.n_ausgefallen == 0


def test_hand_im_bild_wird_per_maske_ignoriert():
    basis = _basis(3)[100:100 + H, 100:100 + B]
    hand = np.random.default_rng(5).integers(0, 255, (160, 120)).astype(np.uint8)
    hand = cv2.GaussianBlur(hand, (0, 0), 1.5)
    boxen = [(200.0, 400.0, 320.0, 560.0)]       # Hand-Position; Rand 15 % der Breite = 81 px
    tr = KameraTracker(B, H, fps=20)
    rng = np.random.default_rng(2)
    pfad = np.cumsum(rng.normal(0, 0.3, (30, 2)), axis=0)
    pfad[0] = 0
    for i, d in enumerate(pfad):
        bild = _verschieben(basis, [[1, 0, d[0]], [0, 1, d[1]]])
        dx, dy = int(40 * np.sin(i / 3.0)), int(30 * np.cos(i / 4.0))   # Hand bewegt sich ganz anders
        bild[400 + dy:560 + dy, 200 + dx:320 + dx] = hand
        tr.schritt(bild, boxen)
    erg = tr.ergebnis("translation")
    assert np.abs(erg["pfad"] - pfad).max() < 0.35


def test_drehung_und_skalierung_ueber_aehnlichkeit():
    basis = _basis(7)[100:100 + H, 100:100 + B]
    zentrum = (B / 2, H / 2)
    winkel = np.linspace(0, 0.03, 30)             # +0,001 rad je Bild (< Grenze 0,01)
    skala = np.linspace(1.0, 1.02, 30)
    tr = KameraTracker(B, H, fps=20)
    wahr = []
    for w, s in zip(winkel, skala):
        m = cv2.getRotationMatrix2D(zentrum, -np.degrees(w), s)   # Drehung um das Bildzentrum
        wahr.append(m)
        tr.schritt(_verschieben(basis, m))
    erg = tr.ergebnis("auto")
    assert erg["info"]["modus"].startswith("Ähnlichkeit")
    assert erg["info"]["anteil_affin_stabil"] > 0.9
    # Rueckrechnung eines Punktes ausserhalb der Mitte: Bild 0 -> Bild t laut Wahrheit
    p0 = np.array([100.0, 200.0, 1.0])
    for i in (10, 29):
        soll = np.vstack([wahr[i], [0, 0, 1]]) @ p0
        ist = erg["matrizen"][i] @ p0
        assert np.abs(soll[:2] - ist[:2]).max() < 0.6
    # Kompensation: Punkt im Bild t zurueck auf Bild 0
    pt = (erg["matrizen"][29] @ p0)[:2][None, :]
    assert np.allclose(kompensiere(pt, erg["matrizen"][29:30]), p0[:2], atol=1e-6)


def test_bild_ohne_merkmale_faellt_aus_ohne_absturz():
    leer = np.full((H, B), 128, np.uint8)
    tr = KameraTracker(B, H, fps=20)
    for _ in range(5):
        tr.schritt(leer)
    erg = tr.ergebnis()
    assert erg["info"]["anteil_ausgefallen"] == 1.0
    assert np.allclose(erg["pfad"], 0)


def test_rgb_und_skalierung_und_boxen():
    """Grosses RGB-Bild (wie vom Dekodieren) wird auf 540 Breite verkleinert, Pfad in Vollbild-Pixeln."""
    basis = cv2.resize(_basis(9)[100:100 + H, 100:100 + B], (2 * B, 2 * H))
    rgb = np.repeat(basis[:, :, None], 3, axis=2)
    tr = KameraTracker(2 * B, 2 * H, fps=20)
    assert tr.faktor == pytest.approx(0.5)
    for dx in (0.0, 2.0, 4.0, 6.0):
        m = np.float32([[1, 0, dx], [0, 1, 0]])
        tr.schritt(cv2.warpAffine(rgb, m, (2 * B, 2 * H), flags=cv2.INTER_CUBIC,
                                  borderMode=cv2.BORDER_REFLECT))
    pfad = tr.ergebnis("translation")["pfad"]
    assert pfad[-1, 0] == pytest.approx(6.0, abs=0.3)
    assert abs(pfad[-1, 1]) < 0.3


def test_handboxen_aus_punkten():
    p = np.full((2, 21, 2), np.nan)
    p[1, :, 0] = np.linspace(100, 200, 21)
    p[1, :, 1] = np.linspace(300, 500, 21)
    assert handboxen(p) == [(100.0, 300.0, 200.0, 500.0)]
