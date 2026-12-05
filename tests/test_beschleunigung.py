"""Zwischenstand (tracking.npz) und Parallelbetrieb von tremor.py -- ohne Video und MediaPipe."""
import json
import os
import time

import numpy as np
import pytest

import dekodieren
import tracking
import tremor
import zwischenstand as zw

FS = 120.0


def _video(tmp_path, name="P01_halte_beide.mov", inhalt=b"x" * 1000):
    p = tmp_path / name
    p.write_bytes(inhalt)
    return p


def _modell(tmp_path):
    m = tmp_path / "modell.task"
    m.write_bytes(b"m" * 10)
    return m


def _tracking_ergebnis(n=600, f=6.0):
    """Zwei Haende, Fingerspitzen mit Sinus f Hz, ruhige Kamera."""
    t = np.arange(n) / FS
    rng = np.random.default_rng(0)
    base = np.zeros((21, 2))
    base[:, 0] = np.linspace(0, 100, 21)
    base[:, 1] = np.linspace(0, -200, 21)
    punkte = np.zeros((n, 2, 21, 2))
    for i in range(2):
        punkte[:, i] = base + 400 + 300 * i
        punkte[:, i, 4:21:4, 1] += 3 * np.sin(2 * np.pi * f * t)[:, None]
    punkte += rng.normal(0, 0.2, punkte.shape)
    mat = np.repeat(np.eye(3)[None], n, axis=0)
    erg = {"punkte": punkte, "score": np.full((n, 2), 0.9), "n_bilder": n, "konflikte": 0,
           "mehr_bilder_als_zeitstempel": False, "kamera": "rueck", "dauer_s": 1.0}
    kam = {"matrizen": mat, "pfad": np.zeros((n, 2)), "matrizen_translation": mat,
           "matrizen_affin": mat, "info": {"modus": "Translation (Median)", "anteil_affin_stabil": 1.0,
                                           "n_ausgefallen": 0, "anteil_ausgefallen": 0.0,
                                           "merkmale_median": 200.0}}
    return t, erg, kam


# --- Schluessel und Gueltigkeit ---------------------------------------------------
def test_speichern_und_laden_ist_verlustfrei(tmp_path):
    v, m = _video(tmp_path), _modell(tmp_path)
    _, erg, kam = _tracking_ergebnis()
    erg["punkte"][5, 1] = np.nan             # fehlende Erkennung bleibt NaN
    schl = zw.schluessel(v, "rueck", 1080, 1920, m)
    zw.speichere(tmp_path / "erg", schl, erg, kam)
    geladen = zw.lade(tmp_path / "erg", schl)
    assert geladen is not None
    e2, k2 = geladen
    np.testing.assert_array_equal(e2["punkte"], erg["punkte"])
    np.testing.assert_array_equal(e2["score"], erg["score"])
    np.testing.assert_array_equal(k2["matrizen_affin"], kam["matrizen_affin"])
    assert e2["n_bilder"] == erg["n_bilder"] and k2["info"] == kam["info"]
    assert not (tmp_path / "erg" / (zw.DATEI + ".tmp.npz")).exists()


def test_fehlender_zwischenstand(tmp_path):
    assert zw.lade(tmp_path, zw.schluessel(_video(tmp_path), "rueck", 1, 1, _modell(tmp_path))) is None


@pytest.mark.parametrize("aenderung", ["inhalt", "mtime", "breite", "kamera", "modell", "schwelle"])
def test_aenderung_macht_zwischenstand_ungueltig(tmp_path, monkeypatch, aenderung):
    v, m = _video(tmp_path), _modell(tmp_path)
    _, erg, kam = _tracking_ergebnis(n=50)
    schl = zw.schluessel(v, "rueck", 1080, 1920, m)
    zw.speichere(tmp_path / "erg", schl, erg, kam)
    breite, kamera = 1080, "rueck"
    if aenderung == "inhalt":
        v.write_bytes(b"y" * 1001)
    elif aenderung == "mtime":
        st = v.stat()
        os.utime(v, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    elif aenderung == "breite":
        breite = 540
    elif aenderung == "kamera":
        kamera = "front"
    elif aenderung == "modell":
        m.write_bytes(b"n" * 11)
    elif aenderung == "schwelle":
        monkeypatch.setitem(tracking.SCHWELLEN, "min_tracking_confidence", 0.5)
    hoehe = 1920 if breite == 1080 else 960
    assert zw.lade(tmp_path / "erg", zw.schluessel(v, kamera, breite, hoehe, m)) is None


def test_unveraendert_bleibt_gueltig_auch_nach_verschieben(tmp_path):
    """Verschieben nach verarbeitet/ erhaelt Groesse und mtime -> Zwischenstand gilt weiter."""
    v, m = _video(tmp_path), _modell(tmp_path)
    _, erg, kam = _tracking_ergebnis(n=50)
    zw.speichere(tmp_path / "erg", zw.schluessel(v, "rueck", 1080, 1920, m), erg, kam)
    (tmp_path / "verarbeitet").mkdir()
    neu = tremor.nach_verarbeitet(v, tmp_path / "verarbeitet")
    assert zw.lade(tmp_path / "erg", zw.schluessel(neu, "rueck", 1080, 1920, m)) is not None


def test_beschaedigter_zwischenstand_wird_ignoriert(tmp_path):
    v, m = _video(tmp_path), _modell(tmp_path)
    (tmp_path / "erg").mkdir()
    (tmp_path / "erg" / zw.DATEI).write_bytes(b"kein npz")
    assert zw.lade(tmp_path / "erg", zw.schluessel(v, "rueck", 1, 1, m)) is None


# --- verarbeite_video mit Zwischenstand ---------------------------------------------
@pytest.fixture
def ohne_video(tmp_path, monkeypatch):
    """dekodieren.untersuche und tremor.tracke durch Attrappen ersetzen; zaehlt Tracking-Laeufe."""
    t, erg, kam = _tracking_ergebnis()
    aufrufe = []

    def untersuche(pfad):
        return dekodieren.VideoInfo(pfad=pfad, breite=1080, hoehe=1920, rotation=90,
                                    fps_nominal=FS, zeiten=t, fps_median=FS, jitter=0.0,
                                    ausreisser=0, konstant=True)

    def tracke(info, kamera, max_breite, fortschritt=True):
        aufrufe.append(max_breite)
        return {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in erg.items()}, kam

    monkeypatch.setattr(dekodieren, "untersuche", untersuche)
    monkeypatch.setattr(tremor, "tracke", tracke)
    return aufrufe


def test_zweiter_lauf_nutzt_zwischenstand_und_gleiche_kennwerte(tmp_path, ohne_video):
    v = _video(tmp_path)
    r1 = tremor.verarbeite_video(v, tmp_path / "pipe", fortschritt=False)
    k1 = json.loads((r1["ziel"] / "kennwerte.json").read_text())
    r2 = tremor.verarbeite_video(v, tmp_path / "pipe", fortschritt=False)
    k2 = json.loads((r2["ziel"] / "kennwerte.json").read_text())
    assert ohne_video == [None]
    assert not r1["aus_zwischenstand"] and r2["aus_zwischenstand"]
    assert k2["tracking"]["aus_zwischenstand"] is True
    assert k1["haende"] == k2["haende"]
    assert (r1["ziel"] / zw.DATEI).is_file()


def test_neu_erzwingt_tracking(tmp_path, ohne_video):
    v = _video(tmp_path)
    tremor.verarbeite_video(v, tmp_path / "pipe", fortschritt=False)
    r = tremor.verarbeite_video(v, tmp_path / "pipe", neu=True, fortschritt=False)
    assert len(ohne_video) == 2 and not r["aus_zwischenstand"]


def test_andere_max_breite_trackt_neu(tmp_path, ohne_video):
    v = _video(tmp_path)
    tremor.verarbeite_video(v, tmp_path / "pipe", fortschritt=False)
    tremor.verarbeite_video(v, tmp_path / "pipe", max_breite=540, fortschritt=False)
    tremor.verarbeite_video(v, tmp_path / "pipe", max_breite=540, fortschritt=False)
    assert ohne_video == [None, 540]


def test_ordnermodus_schreibt_uebersicht_und_verschiebt(tmp_path, ohne_video):
    wurzel = tmp_path / "pipe"
    (wurzel / "eingang").mkdir(parents=True)
    for n in ("P01_halte_beide.mov", "P02_ruhe_links.mov"):
        _video(wurzel / "eingang", n)
    rc = tremor.main([str(wurzel), "--prozesse", "1", "--ohne-befundbericht"])
    assert rc == 0
    assert sorted(p.name for p in (wurzel / "verarbeitet").iterdir()) == ["P01_halte_beide.mov",
                                                                         "P02_ruhe_links.mov"]
    zeilen = (wurzel / "uebersicht.csv").read_text().splitlines()
    assert any("P01_halte_beide.mov" in z for z in zeilen) and any("P02_ruhe_links.mov" in z for z in zeilen)


# --- Parallelbetrieb -----------------------------------------------------------------
def arbeit_attrappe(auftrag):
    """Modulebene, damit spawn-Prozesse sie importieren koennen."""
    if "kaputt" in str(auftrag["pfad"]):
        raise RuntimeError("absichtlich")
    time.sleep(0.2)
    return {"pid": os.getpid(), "datei": str(auftrag["pfad"]), "praefix": auftrag.get("praefix", "")}


def test_parallel_reihenfolge_fehler_und_eigene_prozesse():
    auftraege = [{"pfad": f"v{i}.mov"} for i in range(3)] + [{"pfad": "kaputt.mov"}]
    aus = tremor.verarbeite_alle(auftraege, 2, arbeit=arbeit_attrappe)
    assert [a["pfad"] for a, _, _ in aus] == [a["pfad"] for a in auftraege]
    assert [e["datei"] for _, e, _ in aus[:3]] == ["v0.mov", "v1.mov", "v2.mov"]
    assert aus[3][1] is None and "absichtlich" in aus[3][2]
    pids = {e["pid"] for _, e, _ in aus[:3]}
    assert os.getpid() not in pids
    assert aus[0][1]["praefix"] == "[A] "


def test_seriell_bei_einem_prozess():
    aus = tremor.verarbeite_alle([{"pfad": "v0.mov"}, {"pfad": "kaputt.mov"}], 1, arbeit=arbeit_attrappe)
    assert aus[0][1]["pid"] == os.getpid()
    assert aus[1][1] is None


def test_standard_prozesse(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    assert tremor.standard_prozesse(3) == 3
    assert tremor.standard_prozesse(10) == 4
    assert tremor.standard_prozesse(1) == 1
    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert tremor.standard_prozesse(3) == 1


# --- Kameraverfolgung im Nebenthread, Hardware-Dekodierung ---------------------------
def test_nebenlaeufer_haelt_reihenfolge():
    gesehen = []
    n = tremor._Nebenlaeufer(lambda i, x: gesehen.append((i, x)), max_wartend=4)
    for i in range(200):
        n(i, i * 2)
    n.beenden()
    assert gesehen == [(i, i * 2) for i in range(200)]


def test_nebenlaeufer_gibt_fehler_weiter():
    def f(i):
        if i == 3:
            raise ValueError("kaputt")
    n = tremor._Nebenlaeufer(f)
    for i in range(10):
        try:
            n(i)
        except ValueError:
            break
    with pytest.raises(ValueError, match="kaputt"):
        n.beenden()


def _info(tmp_path, farbraum="bt2020nc"):
    return dekodieren.VideoInfo(pfad=tmp_path / "v.mov", breite=1080, hoehe=1920, rotation=90,
                                fps_nominal=FS, zeiten=np.arange(10) / FS, fps_median=FS, jitter=0.0,
                                ausreisser=0, konstant=True, farbraum=farbraum)


def test_ffmpeg_befehl_hw_schalter(tmp_path):
    mit = dekodieren.ffmpeg_befehl("ffmpeg", _info(tmp_path), None, True)
    ohne = dekodieren.ffmpeg_befehl("ffmpeg", _info(tmp_path), None, False)
    assert mit[mit.index("-hwaccel") + 1] == "videotoolbox"
    assert "-hwaccel" not in ohne
    # sonst identisch: gleiche Filter (Farbmatrix), gleiches Ausgabeformat
    assert [a for a in mit if a not in ("-hwaccel", "videotoolbox")] == ohne
    assert "scale=w=1080:h=1920:in_color_matrix=bt2020" in ohne
    klein = dekodieren.ffmpeg_befehl("ffmpeg", _info(tmp_path), 540, False)
    assert "scale=w=540:h=960:in_color_matrix=bt2020" in klein


def test_hw_standard_abschaltbar(monkeypatch):
    monkeypatch.setattr(dekodieren.sys, "platform", "darwin")
    monkeypatch.delenv("TREMOR_HW_DEKODIERUNG", raising=False)
    assert dekodieren.hw_standard() is True
    monkeypatch.setenv("TREMOR_HW_DEKODIERUNG", "0")
    assert dekodieren.hw_standard() is False
    monkeypatch.delenv("TREMOR_HW_DEKODIERUNG")
    monkeypatch.setattr(dekodieren.sys, "platform", "linux")
    assert dekodieren.hw_standard() is False
