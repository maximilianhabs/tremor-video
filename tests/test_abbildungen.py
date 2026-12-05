"""README-Abbildungen: Figurfunktionen mit synthetischen Handpunkten (kein ~/Tremor, kein Video)."""
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import abbildungen as ab  # noqa: E402
import analyse  # noqa: E402
import befundbericht as bb  # noqa: E402

FS = 120.0


def _aufnahme(monkeypatch, bedingung="halte", f=8.0, dauer=10.0):
    """Zwei Haende mit f-Hz-Tremor an den Fingerspitzen (Pixel), sonst feste Lage."""
    t = np.arange(int(dauer * FS)) / FS
    rng = np.random.default_rng(1)
    punkte = np.zeros((len(t), 2, 21, 2))
    for h in range(2):
        basis = np.zeros((21, 2))
        basis[0] = (500 + 700 * h, 800)
        for finger in range(5):
            for glied in range(1, 5):
                basis[1 + 4 * finger + glied - 1] = basis[0] + (60 * finger - 120, -70 * glied)
        punkte[:, h] = basis
        for spitze in bb.FINGERSPITZEN:
            punkte[:, h, spitze, 1] += 3.0 * np.sin(2 * np.pi * f * t + h)
        punkte[:, h] += 0.15 * rng.standard_normal((len(t), 21, 2))
    kenn = {"video": {"fps_median": FS, "analyse_breite": 1920, "analyse_hoehe": 1080},
            "kamera_bewegung": {}, "name": {"seite": "beide", "bedingung": bedingung},
            "haende": {s: analyse.analysiere_hand(t, punkte[:, i], None)["kennwerte"]
                       for i, s in enumerate(analyse.HAENDE)}}
    monkeypatch.setattr(bb, "lade_landmarken", lambda ordner: (t, punkte, np.zeros((len(t), 2))))
    a = bb.Aufnahme("A", Path("x"), Path("x"), kenn, bedingung, "unbekannt", None, None, t, punkte)
    bb.werte_aufnahme(a)
    return a


def test_figuren_und_ausgabe(monkeypatch, tmp_path):
    ab.stil()
    a = _aufnahme(monkeypatch)
    ruhe = _aufnahme(monkeypatch, "ruhe", f=8.5)
    ruhe.kenn["name"]["seite"] = "beide"
    k, lead = ab.bestes_signal([a, ruhe])
    assert k.aufnahme is a and lead.f0 == pytest.approx(8.0, abs=0.3)
    reihen = ab.kachel_reihen(ab.waehle([a, ruhe]))
    assert len(reihen) == 4
    dateien = []
    for name, fig in (("hero", ab.fig_hero(a, k, lead)), ("halten", ab.fig_haende(a, "t", "u")),
                      ("spektrum", ab.fig_spektrum(k, lead)), ("karte", ab.fig_karte(reihen))):
        dateien += ab.speichere(fig, tmp_path, name, dpi=40)
    assert all(p.stat().st_size > 1000 for p in dateien)
    png = (tmp_path / "hero.png").read_bytes()
    assert png.startswith(b"\x89PNG") and b"Software" not in png and b"tEXt" not in png
    svg = (tmp_path / "karte.svg").read_text()
    assert "<text" not in svg                      # Text als Pfade: schriftunabhaengig
    assert str(tmp_path) not in svg


def test_social_preview_ist_1280_mal_640(monkeypatch, tmp_path):
    from PIL import Image
    ab.stil()
    a = _aufnahme(monkeypatch)
    k, lead = ab.bestes_signal([a])
    ab.speichere(ab.fig_social(a, k, lead), tmp_path, "social", dpi=200, svg=False, transparent=False)
    with Image.open(tmp_path / "social.png") as im:
        assert im.size == (1280, 640)


def test_formbeschriftungen_folgen_den_baendern():
    for f in bb.FORMEN:
        label = ab.form_label(f)
        assert f"{f.kern[0]:g}–{f.kern[1]:g}" in label
        if f.rand:
            assert f"lit. {f.rand[0]:g}–{f.rand[1]:g}" in label
    assert all(f.name in ab.FORM_EN for f in bb.FORMEN)


def test_finde_video_vergleicht_umlaute_normalisiert(tmp_path):
    import unicodedata
    nfd = unicodedata.normalize("NFD", "Halten beide Hände.MOV")
    (tmp_path / nfd).write_bytes(b"")
    assert ab.finde_video(tmp_path, unicodedata.normalize("NFC", "Halten beide Hände.MOV")).name == nfd
    with pytest.raises(SystemExit):
        ab.finde_video(tmp_path, "fehlt.MOV")


def test_foto_braucht_eingang():
    with pytest.raises(SystemExit):
        ab.main(["--ergebnisse", ".", "--foto"])
