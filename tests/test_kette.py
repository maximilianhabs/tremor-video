"""Ganze Kette Import -> Ergebnisordner -> Bericht, ohne MediaPipe (synthetische Handpunkte)."""
import json
import shutil
import subprocess
from types import SimpleNamespace as NS

import numpy as np
import pytest

import befundbericht as bb
import dekodieren
import sitzung
import tremor
from test_beschleunigung import _tracking_ergebnis

FS = 120.0


@pytest.fixture
def attrappen(monkeypatch):
    """Dekodieren und Tracking ersetzen; `hand=False` im Dateiinhalt liefert ein Video ohne Hand."""
    t, erg, kam = _tracking_ergebnis()

    def untersuche(pfad):
        return dekodieren.VideoInfo(pfad=pfad, breite=1080, hoehe=1920, rotation=90, fps_nominal=FS,
                                    zeiten=t, fps_median=FS, jitter=0.0, ausreisser=0, konstant=True)

    def tracke(info, kamera, max_breite, fortschritt=True):
        e = {k: (v.copy() if isinstance(v, np.ndarray) else v) for k, v in erg.items()}
        if b"ohne" in info.pfad.read_bytes():
            e["punkte"][:], e["score"][:] = np.nan, np.nan
        return e, kam

    monkeypatch.setattr(dekodieren, "untersuche", untersuche)
    monkeypatch.setattr(tremor, "tracke", tracke)


def _lauf(wurzel, **videos):
    (wurzel / "eingang").mkdir(parents=True, exist_ok=True)
    for name, inhalt in videos.items():
        (wurzel / "eingang" / name.replace("__", ".")).write_bytes(inhalt)
    assert tremor.main([str(wurzel), "--prozesse", "1", "--ohne-befundbericht"]) == 0


def test_gleiche_namen_bleiben_getrennt(tmp_path, attrappen):
    _lauf(tmp_path, P07_halte_links__mov=b"eins", P07_halte_links__mp4=b"zwei")
    _lauf(tmp_path, P07_halte_links__mov=b"drei")      # erneuter Import unter gleichem Namen
    originale = sorted((tmp_path / "verarbeitet").iterdir())
    ordner = [sitzung.finde_ergebnis(tmp_path, v, sitzung.sha256_datei(v)) for v in originale]
    assert len(originale) == 3 and all(f and f[1] for f in ordner)
    assert len({f[0] for f in ordner}) == 3
    assert len(bb.lade_aufnahmen(tmp_path)) == 3
    zeilen = (tmp_path / "uebersicht.csv").read_text()
    assert all(n in zeilen for n in ("P07_halte_links.mov", "P07_halte_links_2.mp4", "P07_halte_links_3.mov"))


def test_verschiedene_kuerzel_brechen_ab(tmp_path, attrappen, capsys):
    _lauf(tmp_path, P07_halte_links__mov=b"eins", P08_halte_rechts__mov=b"zwei")
    assert bb.main(["--wurzel", str(tmp_path)]) == 5
    assert "Verschiedene Kürzel" in capsys.readouterr().err
    assert not list((tmp_path / "ergebnisse").glob("*.html"))
    assert bb.main(["--wurzel", str(tmp_path), "--aufnahmen", "P07_halte_links.mov"]) == 0
    html = next((tmp_path / "ergebnisse").glob("*P07*.html")).read_text()
    assert "<dd>P07</dd>" in html and "P08" not in html


def test_aufnahmeuebersicht_und_interne_fassung(tmp_path, attrappen, monkeypatch):
    _lauf(tmp_path, P07_halte_beide__mov=b"eins")
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    ohne = bb.erzeuge_html(aufnahmen, "P07")
    assert "Aufnahmeübersicht" in ohne and "Seite automatisch zugeordnet" in ohne
    assert "Interne Fassung" not in ohne
    monkeypatch.setattr(dekodieren, "bilder",
                        lambda info, b=None: (np.zeros((1920, 1080, 3), np.uint8) for _ in range(600)))
    mit = bb.erzeuge_html(aufnahmen, "P07", standbilder_foto=True)
    assert "Interne Fassung" in mit and 'class="aufnahmefoto"' in mit
    assert ">L</text>" in mit and ">R</text>" in mit


def test_standardbericht_ohne_fotopixel(tmp_path, attrappen):
    _lauf(tmp_path, P07_halte_beide__mov=b"eins")
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    for html in (bb.erzeuge_html(aufnahmen, "P07"), bb.erzeuge_kompakt_html(aufnahmen, "P07")):
        assert "<image" not in html and "data:image" not in html
        assert "Gerät unbekannt" in html


@pytest.mark.parametrize("videos", [
    {"P07_halte_links__mov": b"ohne"},
    {"P07_halte_links__mov": b"ohne", "P07_halte_rechts__mov": b"mit"},
])
def test_ohne_hand_ist_ein_gueltiges_ergebnis(tmp_path, attrappen, videos):
    _lauf(tmp_path, **videos)
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    for html in (bb.erzeuge_html(aufnahmen), bb.erzeuge_kompakt_html(aufnahmen)):
        assert "keine Hand erkannt" in html


def test_gespeicherte_referenz_bleibt_referenz(tmp_path, attrappen):
    v = tmp_path / "eingang" / "P07_halte_links.mov"
    v.parent.mkdir()
    v.write_bytes(b"eins")
    tremor.verarbeite_video(v, tmp_path, referenz=True, fortschritt=False)
    assert bb.lade_aufnahmen(tmp_path) == []


def test_buchstaben_reichen_ueber_z_hinaus():
    assert [bb.buchstabe(i) for i in (0, 8, 25, 26, 27)] == ["A", "I", "Z", "AA", "AB"]


@pytest.mark.parametrize("f0,erwartet", [([5.0, 11.0], 0), ([8.0, 8.3], 2), ([5.0, 5.2, 11.0, 11.1], 0),
                                         ([8.6, 8.7, 8.7, 7.0], 3), ([5.0, 5.8, 6.6], 0)])
def test_nur_uebereinstimmende_finger(f0, erwartet):
    assert len(bb.uebereinstimmende([NS(f0=f) for f in f0])) == erwartet


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg fehlt")
def test_variable_bildrate_warnt_statt_abzustuerzen(tmp_path):
    ziel = tmp_path / "vfr.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=120",
                    "-vf", "setpts='if(lt(N,200),N/120,200/120+(N-200)/30)/TB'", "-fps_mode", "vfr",
                    "-t", "6", "-pix_fmt", "yuv420p", str(ziel)], check=True)
    info = dekodieren.untersuche(ziel)
    assert any("weicht von der" in w for w in info.warnungen)
    assert sum(1 for _ in dekodieren.bilder(info, hw=False)) == info.n_bilder


def test_altbestand_nur_bei_passendem_original(tmp_path, attrappen):
    _lauf(tmp_path, halte_links__mov=b"eins")
    v = tmp_path / "verarbeitet" / "halte_links.mov"
    datei = tmp_path / "ergebnisse" / "halte_links" / "kennwerte.json"
    kenn = json.loads(datei.read_text())
    del kenn["quelle"]
    datei.write_text(json.dumps(kenn))
    sha = sitzung.sha256_datei(v)
    assert sitzung.finde_ergebnis(tmp_path, v, sha) == (datei.parent, False)
    kenn["video"]["n_bilder"] += 1
    datei.write_text(json.dumps(kenn))
    assert sitzung.finde_ergebnis(tmp_path, v, sha) is None


def test_altbestand_mit_umlaut_in_zerlegter_form(tmp_path, attrappen):
    """macOS liefert Umlaute in Dateinamen teils als NFD, kennwerte.json speichert NFC."""
    import unicodedata
    nfc_name = "halte_beide_Hände.mov"
    _lauf(tmp_path, **{nfc_name.replace(".", "__"): b"eins"})
    v = tmp_path / "verarbeitet" / nfc_name
    datei = tmp_path / "ergebnisse" / "halte_beide_Hände" / "kennwerte.json"
    kenn = json.loads(datei.read_text())
    del kenn["quelle"]
    datei.write_text(json.dumps(kenn, ensure_ascii=False))
    nfd = v.with_name(unicodedata.normalize("NFD", v.name))
    assert sitzung.finde_ergebnis(tmp_path, nfd, sitzung.sha256_datei(v)) == (datei.parent, False)
    assert len(bb._videos(tmp_path, [unicodedata.normalize("NFD", nfc_name)])) == 1


def test_ergebnisse_nennen_version_und_schwellen(tmp_path, attrappen):
    import analyse
    import bericht
    _lauf(tmp_path, P07_halte_links__mov=b"eins")
    kenn = json.loads((tmp_path / "ergebnisse" / "P07_halte_links" / "kennwerte.json").read_text())
    hk = kenn["herkunft"]
    assert hk["programm"] == "tremor-video" and hk["version"] == bericht._programmversion() != "unbekannt"
    assert hk["schwellen"]["ueberhoehung_min_db"] == analyse.UEBERHOEHUNG_MIN_DB
    assert hk["schwellen"]["snr_min_db"] == analyse.SNR_MIN_DB
    with open(tmp_path / "uebersicht.csv", newline="") as fh:
        zeilen = list(__import__("csv").DictReader(fh))
    assert zeilen and all(z["version"].startswith(hk["version"]) for z in zeilen)
    assert {z["schwelle_snr_db"] for z in zeilen} == {f"{analyse.SNR_MIN_DB:g}"}


def test_fremde_bedingung_gelangt_nicht_ins_html(tmp_path, attrappen):
    _lauf(tmp_path, P07_halte_links__mov=b"eins")
    datei = tmp_path / "ergebnisse" / "P07_halte_links" / "kennwerte.json"
    kenn = json.loads(datei.read_text())
    kenn["name"]["bedingung"] = "<script>x</script>"
    datei.write_text(json.dumps(kenn))
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    assert aufnahmen[0].bedingung == "unbekannt"
    assert "<script>" not in bb.erzeuge_html(aufnahmen)


def test_datum_mit_und_ohne_zeitzone_ist_vergleichbar(tmp_path, monkeypatch):
    v = tmp_path / "v.mov"
    v.write_bytes(b"x")
    ohne, _ = bb.video_metadaten(v)
    tags = '{"format": {"tags": {"creation_time": "2026-12-05T10:00:00Z"}}}'
    monkeypatch.setattr(bb.subprocess, "run", lambda *a, **k: NS(stdout=tags))
    mit, _ = bb.video_metadaten(v)
    assert mit.tzinfo is None and min(mit, ohne)


def test_niedrige_bildrate_wird_nicht_ausgewertet(tmp_path, attrappen, monkeypatch):
    alt = dekodieren.untersuche

    def langsam(p):
        info = alt(p)
        info.fps_median = 30.0
        return info

    monkeypatch.setattr(dekodieren, "untersuche", langsam)
    v = tmp_path / "eingang" / "P07_ruhe_beide.mov"
    v.parent.mkdir()
    v.write_bytes(b"eins")
    assert tremor.main([str(tmp_path), "--prozesse", "1"]) == 1
    assert v.exists() and not list((tmp_path / "ergebnisse").rglob("kennwerte.json"))


def test_fehlendes_tracking_ist_nicht_nicht_aufgenommen(tmp_path, attrappen):
    _lauf(tmp_path, P07_ruhe_beide__mov=b"ohne", P07_halte_beide__mov=b"mit")
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    assert bb.fehlende_haende(aufnahmen)[("ruhe", "links")] == "technisch nicht auswertbar"
    matrix = bb.matrix_html(bb.haupt_kacheln(aufnahmen), bb.fehlende_haende(aufnahmen))
    assert "technisch nicht auswertbar" in matrix and "nicht aufgenommen" not in matrix


def test_nur_ruhe_vergleicht_links_und_rechts(tmp_path, attrappen):
    _lauf(tmp_path, P07_ruhe_beide__mov=b"eins")
    paare, _ = bb.vergleichs_paare(bb.haupt_kacheln(bb.lade_aufnahmen(tmp_path)))
    assert [p[0] for p in paare] == ["Ruhe: links gegen rechts (Aufnahme A)"]


def test_kompaktfassung_zeigt_foto_mit_seitenmarke(tmp_path, attrappen, monkeypatch):
    _lauf(tmp_path, P07_halte_beide__mov=b"eins")
    monkeypatch.setattr(dekodieren, "bilder",
                        lambda info, b=None: (np.zeros((1920, 1080, 3), np.uint8) for _ in range(600)))
    html = bb.erzeuge_kompakt_html(bb.lade_aufnahmen(tmp_path), "P07", standbilder_foto=True)
    assert ">L</text>" in html and ">R</text>" in html and "<polyline" in html
    assert "Geburtsdatum" not in html and ">Technik<" not in html


def test_kompakte_karte_ohne_punkte_ohne_klaren_gipfel(tmp_path, attrappen):
    _lauf(tmp_path, P07_halte_beide__mov=b"eins")
    kacheln = list(bb.lade_aufnahmen(tmp_path)[0].kachel.values())
    mit = bb.bild_karte(kacheln, kompakt=True)
    for k in kacheln:
        k.tremor = False
    ohne = bb.bild_karte(kacheln, kompakt=True)
    assert ohne.count("<use ") < mit.count("<use ")


def test_berichte_ohne_klinikbezug_mit_kern_und_rand(tmp_path, attrappen):
    _lauf(tmp_path, P07_halte_beide__mov=b"eins")
    aufnahmen = bb.lade_aufnahmen(tmp_path)
    for html in (bb.erzeuge_html(aufnahmen), bb.erzeuge_kompakt_html(aufnahmen, "P07")):
        assert "Verfahrensanweisung" not in html and "klinikintern" not in html and "Oberflächen-EMG" not in html
        assert "Messbericht" in html and "Befundbericht" not in html and "Kurzergebnis" in html
        assert "Forschung und Lehre, keine Diagnose" in html
        assert "Kernbereich: Arbeitswert dieses Projekts" in html and "Bhatia et al. 2018" in html
        assert bb.RAND_FARBE in html and bb.KERN_FARBE in html          # Rand und Kern im Kartenbild
    assert "Consensus statement on the classification of tremors" in bb.erzeuge_html(aufnahmen)
