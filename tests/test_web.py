"""Lokale Weboberflaeche: Pruefungen, Aufraeumen, Loeschen (Pipeline durch Stellvertreter ersetzt)."""

import http.client
import importlib.util
import json
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("tremor_web", Path(__file__).resolve().parents[1] / "web" / "server.py")
web = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(web)


class Stub:
    def __init__(self):
        self.modus = "ok"
        self.aufrufe = []
        self.weiter = threading.Event()
        self.weiter.set()

    def __call__(self, jobdir, rollen, kennung, standbilder, melder, prozesse):
        self.aufrufe.append((sorted(p.name for p in (jobdir / "eingang").iterdir()), rollen, kennung, standbilder))
        for d in ("verarbeitet", "ergebnisse/x", "tmp"):
            (jobdir / d).mkdir(parents=True)
        for f in ("verarbeitet/v.mov", "ergebnisse/x/tracking.npz", "uebersicht.csv"):
            (jobdir / f).write_text("geheim")
        (jobdir / "bericht.html").write_text("<!DOCTYPE html><p>Bericht</p>")
        (jobdir / "bericht.pdf").write_bytes(b"%PDF-stub")
        self.weiter.wait(10)
        if self.modus == "ausnahme":
            raise RuntimeError("/geheimer/pfad")
        return {"ergebnisse": [], "hinweise": [], "fehler": "Kein Bericht." if self.modus == "fehler" else None}


@pytest.fixture
def dienst(tmp_path):
    stub = Stub()
    server = web.Server(0, tmp_path / "basis", stub)
    faden = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    faden.start()
    yield server, stub
    stub.weiter.set()
    server.shutdown()
    server.server_close()


def ruf(server, methode, pfad, rumpf=None, kopf=None, schutz=True, host=None):
    port = server.server_address[1]
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.putrequest(methode, pfad, skip_host=True)
    c.putheader("Host", host or f"127.0.0.1:{port}")
    if schutz:
        c.putheader("X-Tremor", "1")
    kopf = dict(kopf or {})
    if rumpf is not None:
        kopf.setdefault("Content-Length", str(len(rumpf)))
    for k, v in kopf.items():
        c.putheader(k, v)
    c.endheaders(rumpf)
    r = c.getresponse()
    daten = r.read()
    c.close()
    return r.status, dict(r.getheaders()), daten


def neuer_job(server):
    status, _, daten = ruf(server, "POST", "/api/jobs")
    assert status == 201
    return json.loads(daten)["id"]


def hochladen(server, jid, rolle="ruhe", daten=b"video", fmt="mov", **kw):
    return ruf(server, "PUT", f"/api/jobs/{jid}/{rolle}", daten, {"X-Format": fmt}, **kw)[0]


def starten(server, jid, kennung="P07", standbilder=True):
    return ruf(server, "POST", f"/api/jobs/{jid}/start",
               json.dumps({"kennung": kennung, "standbilder": standbilder}).encode())[0]


def warte(server, jid):
    for _ in range(200):
        s = json.loads(ruf(server, "GET", f"/api/jobs/{jid}")[2])
        if s["zustand"] in ("fertig", "fehler"):
            return s
        time.sleep(0.02)
    raise AssertionError("nicht fertig geworden")


def test_nur_loopback_und_statische_seite(dienst):
    server, _ = dienst
    assert server.server_address[0] == "127.0.0.1"
    for pfad in set(web.STATIK) - {"/datenschutz"}:       # die Datenschutzseite gibt es nur im Netzbetrieb
        status, kopf, daten = ruf(server, "GET", pfad, schutz=False)
        assert status == 200 and daten and "Content-Security-Policy" in kopf
    assert "Tremoranalyse aus Handvideos" in ruf(server, "GET", "/")[2].decode()
    for pfad in ("/server.py", "/../server.py", "/%2e%2e/server.py", "/static/index.html"):
        assert ruf(server, "GET", pfad)[0] == 404


def test_host_und_schutzkopf(dienst):
    server, _ = dienst
    port = server.server_address[1]
    for host in ("evil.example", f"evil.example:{port}", "127.0.0.1", "localhost:1"):
        assert ruf(server, "GET", "/", host=host)[0] == 403
        assert ruf(server, "POST", "/api/jobs", host=host)[0] == 403
    assert ruf(server, "GET", "/", host=f"localhost:{port}")[0] == 200
    jid = neuer_job(server)
    assert ruf(server, "POST", "/api/jobs", schutz=False)[0] == 403
    assert hochladen(server, jid, schutz=False) == 403
    assert ruf(server, "DELETE", f"/api/jobs/{jid}", schutz=False)[0] == 403
    assert ruf(server, "GET", f"/api/jobs/{jid}")[0] == 200


def test_rolle_format_groesse(dienst):
    server, _ = dienst
    jid = neuer_job(server)
    ordner = server.verwaltung.jobs[jid].ordner
    assert hochladen(server, jid, rolle="zeige") == 404
    assert hochladen(server, jid, rolle="../ruhe") == 404
    assert hochladen(server, jid, fmt="avi") == 415
    assert hochladen(server, jid, fmt="../x") == 415
    assert hochladen(server, jid, daten=b"") == 400
    zu_gross = {"X-Format": "mov", "Content-Length": str(web.MAX_BYTES + 1)}
    assert ruf(server, "PUT", f"/api/jobs/{jid}/ruhe", kopf=zu_gross)[0] == 413
    assert ruf(server, "PUT", f"/api/jobs/{jid}/ruhe", kopf={"X-Format": "mov"})[0] == 411
    assert list((ordner / "eingang").iterdir()) == []
    assert hochladen(server, jid) == 201
    assert hochladen(server, jid, fmt="mp4") == 409
    assert hochladen(server, jid, rolle="halte", fmt="mp4") == 201
    assert sorted(p.name for p in (ordner / "eingang").iterdir()) == ["halte_beide.mp4", "ruhe_beide.mov"]


def test_unbekannter_job(dienst):
    server, _ = dienst
    for jid in ("0" * 24, "..", "%2e%2e", "x"):
        assert ruf(server, "GET", f"/api/jobs/{jid}")[0] == 404
        assert ruf(server, "DELETE", f"/api/jobs/{jid}")[0] == 404
        assert hochladen(server, jid) == 404


@pytest.mark.parametrize("kennung", ["a b", "ü", "x" * 21, "../x", "a\n", 7])
def test_kennung_ungueltig(dienst, kennung):
    server, stub = dienst
    jid = neuer_job(server)
    hochladen(server, jid)
    assert starten(server, jid, kennung) == 400
    assert stub.aufrufe == []


def test_start_ohne_datei_und_doppelt(dienst):
    server, stub = dienst
    jid = neuer_job(server)
    assert starten(server, jid) == 400
    hochladen(server, jid)
    stub.weiter.clear()
    assert starten(server, jid) == 202
    assert starten(server, jid) == 409
    assert hochladen(server, jid, rolle="halte") == 409
    assert ruf(server, "GET", f"/api/jobs/{jid}/bericht.pdf")[0] == 404
    stub.weiter.set()
    warte(server, jid)
    assert len(stub.aufrufe) == 1


def test_erfolg_raeumt_auf_und_liefert_bericht(dienst, capfd):
    server, stub = dienst
    jid = neuer_job(server)
    hochladen(server, jid)
    ordner = server.verwaltung.jobs[jid].ordner
    assert starten(server, jid, "-P07", False) == 202
    s = warte(server, jid)
    assert s["zustand"] == "fertig" and s["pdf"] and s["html"] and not s["fotos"]
    assert sorted(p.name for p in ordner.iterdir()) == ["bericht.html", "bericht.pdf"]
    assert stub.aufrufe[0] == (["ruhe_beide.mov"], {"ruhe": "mov"}, "-P07", False)
    status, kopf, _ = ruf(server, "GET", f"/api/jobs/{jid}/bericht.html")
    assert status == 200 and kopf["Content-Security-Policy"].startswith("sandbox;")
    status, kopf, daten = ruf(server, "GET", f"/api/jobs/{jid}/bericht.pdf")
    assert status == 200 and daten == b"%PDF-stub" and "Tremorbericht.pdf" in kopf["Content-Disposition"]
    assert ruf(server, "DELETE", f"/api/jobs/{jid}")[0] == 200
    assert not ordner.exists()
    assert ruf(server, "GET", f"/api/jobs/{jid}")[0] == 404
    aus = capfd.readouterr()
    assert "P07" not in aus.out + aus.err


def test_ohne_kennung_automatische_id(dienst):
    server, stub = dienst
    jid = neuer_job(server)
    hochladen(server, jid)
    starten(server, jid, "")
    warte(server, jid)
    assert stub.aufrufe[0][2].startswith("U-")


@pytest.mark.parametrize("modus", ["fehler", "ausnahme"])
def test_fehler_raeumt_alles_auf(dienst, capfd, modus):
    server, stub = dienst
    stub.modus = modus
    jid = neuer_job(server)
    hochladen(server, jid)
    ordner = server.verwaltung.jobs[jid].ordner
    starten(server, jid)
    s = warte(server, jid)
    assert s["zustand"] == "fehler" and "geheim" not in s["fehler"]
    assert list(ordner.iterdir()) == []
    assert ruf(server, "GET", f"/api/jobs/{jid}/bericht.pdf")[0] == 404
    assert "geheim" not in capfd.readouterr().err


def test_loeschen_waehrend_der_analyse(dienst):
    server, stub = dienst
    stub.weiter.clear()
    jid = neuer_job(server)
    hochladen(server, jid)
    ordner = server.verwaltung.jobs[jid].ordner
    starten(server, jid)
    for _ in range(200):
        if stub.aufrufe:
            break
        time.sleep(0.01)
    assert ruf(server, "DELETE", f"/api/jobs/{jid}")[0] == 202
    stub.weiter.set()
    for _ in range(200):
        if not ordner.exists():
            break
        time.sleep(0.01)
    assert not ordner.exists()


def test_ablauf_nach_einer_stunde(dienst):
    server, _ = dienst
    jid = neuer_job(server)
    job = server.verwaltung.jobs[jid]
    assert 3500 < job.ablauf - time.time() <= 3600
    job.ablauf = time.time() - 1
    assert ruf(server, "GET", f"/api/jobs/{jid}")[0] == 404
    assert not job.ordner.exists()


def test_start_und_ende_loeschen_auftragsordner(tmp_path):
    basis = tmp_path / "basis"
    rest = basis / ("a" * 24)
    rest.mkdir(parents=True)
    (rest / "bericht.pdf").write_text("alt")
    server = web.Server(0, basis, Stub())
    try:
        assert not rest.exists()
        job = server.verwaltung.neu()
        with pytest.raises(RuntimeError):          # zweite Instanz darf nichts wegraeumen
            web.Server(0, basis, Stub())
        assert job.ordner.exists()
    finally:
        server.server_close()
    assert not job.ordner.exists()


# ---- echte pipeline() mit ersetzten Unterprozessen ----------------------------------

class FalscheProzesse:
    def __init__(self, jobdir, rc_bericht=0, gescheitert=None, langsam=()):
        self.langsam = langsam
        self.jobdir, self.rc_bericht, self.gescheitert, self.befehle = jobdir, rc_bericht, gescheitert or {}, []

    def starte(self, befehl, tmp, je_zeile=None, zeitlimit=None):
        self.befehle.append(befehl)
        skript = Path(befehl[2]).name
        if skript == "qualitaet.py" and befehl[3] == "--pruefen":
            werte = {Path(p).stem.split("_")[0]: {"dauer": 10.08, "bilder": 1209, "fps": 119.9} for p in befehl[4:]}
            for r in self.langsam:
                if r in werte:
                    werte[r] = {"dauer": 4.0, "bilder": 120, "fps": 30.0, "abgelehnt": "Zeitbasis unpassend: = 30.0 fps"}
            return 0, "PRUEFUNG " + json.dumps(werte)
        if skript == "qualitaet.py":
            rolle = befehl[-1].split("/")[1].split("_")[0]
            hand = {"seite": "links", "stufe": "warnung", "text": "Kamera nicht ruhig"}
            return 0, "Warnung: x\nQUALITAET " + json.dumps({rolle: [hand]})
        if skript == "tremor.py":
            video = Path(befehl[4])
            assert video.is_file()
            rolle = video.stem.split("_")[0]
            if rolle in self.gescheitert:
                return 1, f"[1/1] {video.name}\n  FEHLER: {self.gescheitert[rolle]}"
            for z in ("FORTSCHRITT 0 1209", "FORTSCHRITT 480 1209", "FORTSCHRITT 1209 1209"):
                je_zeile(z)
            return 0, ""
        ziel = Path(befehl[befehl.index("--ausgabe") + 1])
        ziel.write_text("h")
        if ziel.name == "zwischen.html":
            return 0, ""
        if self.rc_bericht in (0, 4):
            (self.jobdir / "bericht.pdf").write_text("p")
        return self.rc_bericht, ""


def lauf(tmp_path, rollen=("ruhe", "halte"), standbilder=True, **kw):
    (tmp_path / "eingang").mkdir()
    for r in rollen:
        (tmp_path / "eingang" / f"{r}_beide.mov").write_text("v" + r)
    job = web.Job("0" * 24, tmp_path, web.Raten(tmp_path / "raten.json"))
    job.rollen = {r: "mov" for r in rollen}
    job.plane()
    job.beende("warteschlange")
    p = FalscheProzesse(tmp_path, **kw)
    aus = web.pipeline(tmp_path, dict(job.rollen), "-x", standbilder, job, p)
    return aus, p.befehle, job


def skripte(befehle):
    return [Path(b[2]).name for b in befehle]


def test_pipeline_beide_nacheinander_mit_zwischenbericht(tmp_path):
    aus, befehle, job = lauf(tmp_path)
    assert aus["fehler"] is None and aus["hinweise"] == []
    assert skripte(befehle) == ["qualitaet.py", "tremor.py", "qualitaet.py", "befundbericht.py",
                               "tremor.py", "qualitaet.py", "befundbericht.py"]
    zwischen, bericht = befehle[3], befehle[-1]
    assert zwischen[zwischen.index("--ausstehend") + 1] == "halte" and "--kompakt" not in zwischen
    for arg in ("--kompakt", "--standbilder", "--kennung=-x", "--tage-zusammenfuehren",
                "verarbeitet/ruhe_beide.mov", "verarbeitet/halte_beide.mov"):
        assert arg in bericht
    assert job.zwischen == "ruhe"
    s = job.status()
    assert "10,1 s · 1.209 Bilder · 119,9 Bilder/s" in s["schritte"][1]["text"]
    assert [x["status"] for x in s["schritte"]] == ["fertig"] * 5 + ["wartet"] and s["anteil"] == 1


@pytest.mark.parametrize("rolle", web.ROLLEN)
def test_pipeline_ein_video_genuegt(tmp_path, rolle):
    aus, befehle, job = lauf(tmp_path, rollen=(rolle,))
    assert aus["fehler"] is None and aus["hinweise"] == [] and [e["rolle"] for e in aus["ergebnisse"]] == [rolle]
    assert skripte(befehle) == ["qualitaet.py", "tremor.py", "qualitaet.py", "befundbericht.py"]
    assert [s["id"] for s in job.schritte] == ["warteschlange", "pruefen", f"analyse_{rolle}", "bericht", "loeschen"]
    assert "--nicht-ausgewertet" not in befehle[-1] and job.zwischen is None


@pytest.mark.parametrize("kaputt", web.ROLLEN)
def test_pipeline_einer_scheitert_der_andere_laeuft(tmp_path, kaputt):
    fehler = {kaputt: f"Zeitbasis unpassend: 300 Bilder in 10.0 s = 30.0 fps. {tmp_path}"}
    aus, befehle, job = lauf(tmp_path, standbilder=False, gescheitert=fehler, rc_bericht=4)
    assert aus["fehler"] is None and "--standbilder" not in befehle[-1]
    assert befehle[-1][befehle[-1].index("--nicht-ausgewertet") + 1] == kaputt
    assert not (tmp_path / "eingang" / f"{kaputt}_beide.mov").exists()       # sofort geloescht
    e = next(e for e in aus["ergebnisse"] if e["rolle"] == kaputt)
    assert not e["ok"] and "30,0 Bilder/s" in e["text"] and str(tmp_path) not in e["text"]
    assert any("Teilbericht" in h for h in aus["hinweise"]) and any("zwei Seiten" in h for h in aus["hinweise"])


@pytest.mark.parametrize("rc,fehlt", [(2, False), (3, False), (1, True), (5, True), (None, True)])
def test_pipeline_rueckgabecodes(tmp_path, rc, fehlt):
    aus, _, _ = lauf(tmp_path, rc_bericht=rc)
    assert bool(aus["fehler"]) is fehlt


def test_pipeline_alle_scheitern(tmp_path):
    aus, befehle, _ = lauf(tmp_path, gescheitert={r: f"ffprobe fehlgeschlagen: {tmp_path}" for r in web.ROLLEN})
    assert aus["fehler"] and "befundbericht.py" not in skripte(befehle)
    assert all(str(tmp_path) not in e["text"] for e in aus["ergebnisse"])


def test_restzeit(tmp_path, monkeypatch):
    jetzt = [1000.0]
    monkeypatch.setattr(web.time, "time", lambda: jetzt[0])
    job = web.Job("0" * 24, tmp_path, web.Raten(tmp_path / "raten.json"))
    job.rollen = {"halte": "mov"}
    job.plane()
    job.zustand = "laeuft"
    job.beende("warteschlange")
    job.bildzahl("halte", 1200)
    job.beginne("analyse_halte")
    assert job.restzeit() is None                       # noch nichts gemessen
    job.bilder("halte", 0, 1200)
    jetzt[0] += 10
    job.bilder("halte", 300, 1200)                      # 30 Bilder/s
    assert job.restzeit() == pytest.approx(30 + web.FEST_NACH_S + web.FEST_BERICHT_S)
    jetzt[0] += 30
    job.bilder("halte", 1200, 1200)
    assert job.raten.werte["fps"] == pytest.approx(30)
    assert web.Raten(tmp_path / "raten.json").werte == job.raten.werte
    jetzt[0] += 100
    assert job.restzeit() < 0                           # laenger als geschaetzt
    job.bildzahl("halte", 0)                            # nicht lesbares Video
    assert job.restzeit() == pytest.approx(web.FEST_BERICHT_S)


def test_warteschlange_position_und_gleiche_datei(dienst):
    server, stub = dienst
    stub.weiter.clear()
    a, b = neuer_job(server), neuer_job(server)
    for j in (a, b):
        hochladen(server, j)
        assert starten(server, j) == 202
    s = json.loads(ruf(server, "GET", f"/api/jobs/{b}")[2])
    assert s["zustand"] == "wartet" and s["schritte"][0]["text"] == "Position 2"
    c = neuer_job(server)
    hochladen(server, c, "ruhe")
    hochladen(server, c, "halte")
    assert starten(server, c) == 400


@pytest.mark.parametrize("rolle", web.ROLLEN)
def test_nur_eine_rolle_ueber_http(dienst, rolle):
    server, stub = dienst
    jid = neuer_job(server)
    assert hochladen(server, jid, rolle) == 201 and starten(server, jid) == 202
    assert warte(server, jid)["zustand"] == "fertig" and list(stub.aufrufe[0][1]) == [rolle]


def test_zeitlimit_beendet_prozessgruppe(tmp_path):
    t0 = time.time()
    rc, _ = web.Prozesse().starte([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, zeitlimit=0.3)
    assert rc is None and time.time() - t0 < 10


# ---- vier bestaetigte Fehler --------------------------------------------------------

def test_oberflaeche_ersetzen_und_loeschmeldung():
    if not shutil.which("node"):
        pytest.skip("node nicht vorhanden")
    hier = Path(__file__).resolve().parent
    r = subprocess.run(["node", str(hier / "web_ui_test.js"), str(hier.parent / "web" / "static" / "app.js")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr


def test_fehlgeschlagene_loeschung_wird_gemeldet_und_wiederholt(dienst, monkeypatch, capfd):
    server, _ = dienst
    jid = neuer_job(server)
    ordner = server.verwaltung.jobs[jid].ordner
    echt = web.shutil.rmtree

    def gesperrt(*a, **kw):
        raise PermissionError(str(ordner))

    monkeypatch.setattr(web.shutil, "rmtree", gesperrt)
    for _ in range(2):
        status, _, daten = ruf(server, "DELETE", f"/api/jobs/{jid}")
        assert status == 202 and json.loads(daten) == {"geloescht": False, "text": "Löschung angefordert."}
    assert json.loads(ruf(server, "GET", f"/api/jobs/{jid}")[2])["zustand"] == "loeschung_angefordert"
    assert ruf(server, "GET", f"/api/jobs/{jid}/bericht.pdf")[0] == 404 and ordner.exists()
    aus = capfd.readouterr()
    assert str(ordner) not in aus.err and jid not in aus.err
    monkeypatch.setattr(web.shutil, "rmtree", echt)
    server.verwaltung.wiederhole_loeschungen()              # wie im Waechter
    assert not ordner.exists() and ruf(server, "GET", f"/api/jobs/{jid}")[0] == 404


def test_loeschen_aktiver_auftrag_ist_erst_angefordert(dienst):
    server, stub = dienst
    stub.weiter.clear()
    jid = neuer_job(server)
    hochladen(server, jid)
    ordner = server.verwaltung.jobs[jid].ordner
    starten(server, jid)
    for _ in range(200):
        if stub.aufrufe:
            break
        time.sleep(0.01)
    status, _, daten = ruf(server, "DELETE", f"/api/jobs/{jid}")
    assert status == 202 and not json.loads(daten)["geloescht"] and ordner.exists()
    stub.weiter.set()
    for _ in range(200):
        if ruf(server, "GET", f"/api/jobs/{jid}")[0] == 404:
            break
        time.sleep(0.01)
    assert not ordner.exists()


def test_port_belegt_meldet_sauber(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(web, "standard_basis", lambda: tmp_path / "basis")
    with socket.socket() as belegt:
        belegt.bind(("127.0.0.1", 0))
        belegt.listen()
        assert web.main(["--port", str(belegt.getsockname()[1])]) == 1
    assert "Start nicht möglich:" in capsys.readouterr().err
    assert not (tmp_path / "basis").exists()


@pytest.mark.parametrize("langsam", web.ROLLEN)
def test_bildrate_wird_in_der_vorpruefung_abgelehnt(tmp_path, langsam):
    aus, befehle, job = lauf(tmp_path, langsam=(langsam,))
    anderes = next(r for r in web.ROLLEN if r != langsam)
    analysiert = [Path(b[4]).stem for b in befehle if Path(b[2]).name == "tremor.py"]
    assert analysiert == [f"{anderes}_beide"] and not (tmp_path / "eingang" / f"{langsam}_beide.mov").exists()
    schritte = {s["id"]: s for s in job.status()["schritte"]}
    assert schritte["pruefen"]["status"] == "warnung" and "Abgelehnt: Zeitbasis" in schritte["pruefen"]["text"]
    assert schritte[f"analyse_{langsam}"]["status"] == "fehler" and langsam not in job.fortschritt
    e = next(e for e in aus["ergebnisse"] if e["rolle"] == langsam)
    assert not e["ok"] and "30,0 Bilder/s" in e["text"] and aus["fehler"] is None
    assert [e["rolle"] for e in aus["ergebnisse"]] == list(web.ROLLEN)
    assert befehle[-1][befehle[-1].index("--nicht-ausgewertet") + 1] == langsam


def test_alle_abgelehnt(tmp_path):
    aus, befehle, job = lauf(tmp_path, langsam=web.ROLLEN)
    assert aus["fehler"] and skripte(befehle) == ["qualitaet.py"]
    assert job.status()["schritte"][1]["status"] == "fehler"
    job.zustand = "laeuft"
    assert job.restzeit() == pytest.approx(web.FEST_BERICHT_S)      # abgelehnte Videos zaehlen nicht


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg nicht vorhanden")
@pytest.mark.parametrize("fps,abgelehnt", [(30, True), (120, False)])
def test_vorpruefung_nutzt_fps_min(tmp_path, fps, abgelehnt):
    video = tmp_path / "ruhe_beide.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=160x90:rate={fps}:duration=1",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    skript = Path(__file__).resolve().parents[1] / "web" / "qualitaet.py"
    r = subprocess.run([sys.executable, str(skript), "--pruefen", str(video)], capture_output=True, text=True)
    assert ("abgelehnt" in web._json_zeile(r.stdout, "PRUEFUNG")["ruhe"]) is abgelehnt


def test_groessenlimit_und_hinweisblock_stimmen_ueberein():
    statisch = Path(__file__).resolve().parents[1] / "web" / "static"
    seite = (statisch / "index.html").read_text()
    assert web.MAX_BYTES == 50 * 1024 * 1024
    assert "const MAX_BYTES = 50 * 1024 * 1024;" in (statisch / "app.js").read_text()
    assert "maximal 50 MB pro Clip" in seite and "mindestens 100 Bilder/s" in seite
    assert seite.index('class="hinweisblock"') < seite.index('class="karten"')


def test_mobil_grundlagen():
    statisch = Path(__file__).resolve().parents[1] / "web" / "static"
    seite, stil = (statisch / "index.html").read_text(), (statisch / "app.css").read_text()
    assert "viewport-fit=cover" in seite and seite.count('class="ios-tipp" hidden') == 2
    assert seite.count('accept=".mov,.mp4,video/quicktime,video/mp4"') == 2 and "capture" not in seite
    assert "Bitte lassen Sie diese Seite geöffnet, bis der Bericht fertig ist." in seite
    assert "@media (max-width:639.98px)" in stil and "safe-area-inset-bottom" in stil


def test_loeschung_waehrend_upload_gilt_auch_bei_vollstaendiger_datei(dienst):
    server, _ = dienst
    v = server.verwaltung
    jid = neuer_job(server)
    job = v.jobs[jid]

    class LoeschtBeimEintragen(dict):
        def __setitem__(self, k, wert):         # genau nach dem Umbenennen, Upload noch aktiv
            super().__setitem__(k, wert)
            assert v.loesche(job) is False

    job.rollen = LoeschtBeimEintragen()
    assert hochladen(server, jid) == 404
    assert not job.ordner.exists() and jid not in v.offen


# ---- Netzbetrieb --------------------------------------------------------------------

NAME = "trm.example.org"
PASSWORT = "Testwort ü'$\\x 123"
HERKUNFT = {"Origin": f"https://{NAME}"}


def anmelden(server, passwort=PASSWORT, client="203.0.113.1", **kw):
    kopf = {**HERKUNFT, "X-Forwarded-For": client}
    return ruf(server, "POST", "/anmelden", json.dumps({"passwort": passwort}).encode(), kopf, host=NAME, **kw)


def sitzung(server):
    status, kopf, _ = anmelden(server)
    assert status == 200
    return kopf["Set-Cookie"].split(";")[0]


@pytest.fixture
def netz(tmp_path):
    server = web.Server(0, tmp_path / "netzbasis", Stub(), hostname=NAME, max_offen=2, passwort=PASSWORT,
                        impressum_url=IMPRESSUM)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_netzbetrieb_nur_ausdruecklich(tmp_path):
    for kw in ({"bind": "0.0.0.0"}, {"hostname": "https://x.org"}, {"hostname": "x.org:443"}):
        with pytest.raises(RuntimeError):
            web.Server(0, tmp_path / "b", Stub(), **kw)
    assert not (tmp_path / "b").exists()


def test_netzbetrieb_host_herkunft_und_schutzkopf(netz):
    gut = {**HERKUNFT, "Cookie": sitzung(netz)}
    assert ruf(netz, "POST", "/api/jobs", host=NAME, kopf=gut)[0] == 201
    for herkunft in ({}, {"Origin": "null"}, {"Origin": f"http://{NAME}"}, {"Origin": "https://evil.example"}):
        herkunft = {**herkunft, "Cookie": gut["Cookie"]}
        assert ruf(netz, "POST", "/api/jobs", host=NAME, kopf=herkunft)[0] == 403
    assert ruf(netz, "POST", "/api/jobs", host=NAME, kopf=gut, schutz=False)[0] == 403
    assert ruf(netz, "GET", "/", host="evil.example")[0] == 403
    assert ruf(netz, "GET", "/api/info")[0] == 200                       # Healthcheck ueber Loopback
    assert ruf(netz, "POST", "/api/jobs", kopf=gut)[0] == 403            # aber nur lesend
    assert ruf(netz, "POST", "/api/jobs", host=NAME, kopf=gut)[0] == 201
    assert ruf(netz, "POST", "/api/jobs", host=NAME, kopf=gut)[0] == 503  # hoechstens zwei mit Videos


IMPRESSUM = "https://example.org/impressum.html"


def netzserver(tmp_path, **kw):
    kw = {"impressum_url": IMPRESSUM, **kw}
    server = web.Server(0, tmp_path / "nb", Stub(), hostname=NAME, passwort=PASSWORT, **kw)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    return server


def test_datenschutzseite_ohne_anmeldung(netz):
    status, kopf, daten = ruf(netz, "GET", "/datenschutz", host=NAME)
    seite = daten.decode()
    assert status == 200 and kopf["Content-Security-Policy"] == web.CSP_SEITE
    assert f'href="{IMPRESSUM}" rel="noopener noreferrer"' in seite and f"unter {NAME}." in seite
    assert "{" not in seite and "(EU) 2017/745" in seite and "__Host-tremor" in seite
    assert "bei " not in seite.split("<h2>Hosting</h2>")[1].split("</p>")[0]     # ohne TREMOR_HOSTER kein Satz
    assert ruf(netz, "GET", "/datenschutz", host="evil.example")[0] == 403


def test_impressum_link_im_netzbetrieb_in_beiden_seiten(netz):
    link = f'<a href="{IMPRESSUM}" rel="noopener noreferrer">Impressum</a>'
    anmeldung = ruf(netz, "GET", "/", host=NAME)[2].decode()
    haupt = ruf(netz, "GET", "/", host=NAME, kopf={"Cookie": sitzung(netz)})[2].decode()
    for seite in (anmeldung, haupt):
        assert link in seite and '<a href="/datenschutz">Datenschutz</a>' in seite
    assert 'id="anmeldung"' in anmeldung and "app.js" in haupt
    assert 'href="/datenschutz">Datenschutzerklärung</a>' in haupt


def test_lokal_kein_impressum_und_keine_datenschutzseite(dienst):
    for pfad in ("/", "/datenschutz"):
        status, _, daten = ruf(dienst[0], "GET", pfad)
        assert ("Impressum" not in daten.decode()) and (status == 200) == (pfad == "/")
    assert 'href="/datenschutz"' not in ruf(dienst[0], "GET", "/")[2].decode()


@pytest.mark.parametrize("url", [None, "", "http://example.org/i", "ftp://example.org", "example.org/i", "https://",
                                 'https://example.org/"x', "https://example.org/<b>", "https://example.org/a b",
                                 "https://example.org/it's", "https://example.org/\\x", "https://example.org/" + "a" * 500])
def test_netzbetrieb_ohne_oder_mit_ungueltigem_impressum_startet_nicht(tmp_path, monkeypatch, capsys, url):
    with pytest.raises(RuntimeError, match="TREMOR_IMPRESSUM_URL"):
        web.Server(0, tmp_path / "b", Stub(), hostname=NAME, passwort=PASSWORT, impressum_url=url)
    monkeypatch.setattr(web, "standard_basis", lambda: tmp_path / "b")
    monkeypatch.setenv("TREMOR_PASSWORT", PASSWORT)
    monkeypatch.delenv("TREMOR_IMPRESSUM_URL", raising=False)
    if url is not None:
        monkeypatch.setenv("TREMOR_IMPRESSUM_URL", url)
    assert web.main(["--port", "0", "--hostname", NAME]) == 1
    assert "TREMOR_IMPRESSUM_URL" in capsys.readouterr().err and not (tmp_path / "b").exists()


def test_lokal_braucht_keine_impressum_url(tmp_path):
    web.Server(0, tmp_path / "l", Stub(), impressum_url='"kaputt"').server_close()


def test_platzhalter_werden_escaped(tmp_path):
    server = netzserver(tmp_path, impressum_url="https://example.org/i?a=1&b=2", hoster="<script>x()</script> {host} & Co")
    try:
        seite = ruf(server, "GET", "/datenschutz", host=NAME)[2].decode()
        assert "<script>" not in seite and "&lt;script&gt;x()&lt;/script&gt; {host} &amp; Co" in seite
        assert 'href="https://example.org/i?a=1&amp;b=2"' in seite
        assert "bei &lt;script&gt;" in seite and "<!--hoster-->" not in seite
        assert 'href="https://example.org/i?a=1&amp;b=2"' in ruf(server, "GET", "/", host=NAME)[2].decode()
    finally:
        server.shutdown()
        server.server_close()


def test_unvollstaendige_vorlage_gibt_500(netz, monkeypatch):
    statisch = web.STATIC
    for datei, pfad, marke in (("index.html", "/", "<!--rechtliches-->"), ("anmeldung.html", "/", "<!--rechtliches-->"),
                               ("datenschutz.html", "/datenschutz", "{impressum}"),
                               ("datenschutz.html", "/datenschutz", "<!--hoster-->")):
        text = (statisch / datei).read_text().replace(marke, "")
        monkeypatch.setattr(web, "STATIC", type("S", (), {"__truediv__": lambda _, n, t=text, d=datei:
                            type("F", (), {"read_bytes": lambda __: t.encode()})() if n == d else statisch / n})())
        kopf = {"Cookie": sitzung(netz)} if datei == "index.html" else None
        assert ruf(netz, "GET", pfad, host=NAME, kopf=kopf)[0] == 500, (datei, marke)


def test_ungueltiger_hoster_startet_nicht(tmp_path):
    for hoster in ("a\nb", "x" * 201):
        with pytest.raises(RuntimeError, match="TREMOR_HOSTER"):
            web.Server(0, tmp_path / "b", Stub(), hostname=NAME, passwort=PASSWORT, impressum_url=IMPRESSUM, hoster=hoster)


def test_datenschutztext_je_betriebsart(netz, dienst):
    lokal = ruf(dienst[0], "GET", "/")[2].decode()
    fern = ruf(netz, "GET", "/", host=NAME, kopf={"Cookie": sitzung(netz)})[2].decode()
    assert "bleiben auf diesem Computer" in lokal
    assert "auf diesem Computer" not in fern and "lokal laufende" not in fern
    assert f"an den Server {NAME} übertragen" in fern and "gelöscht" in fern
    for seite in (lokal, fern):
        assert 'id="fotos" aria-describedby' in seite                    # nicht vorausgewaehlt


@pytest.mark.parametrize("wert,erwartet", [(None, False), ("0", False), ("1", True)])
def test_chromium_ohne_sandbox_nur_auf_wunsch(tmp_path, monkeypatch, wert, erwartet):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    import befundbericht as bb
    befehle = []

    def lauf_stub(cmd, **kw):
        befehle.append(cmd)
        return type("R", (), {"returncode": 1, "stderr": ""})()

    monkeypatch.delenv("TREMOR_CHROME_OHNE_SANDBOX", raising=False)
    if wert is not None:
        monkeypatch.setenv("TREMOR_CHROME_OHNE_SANDBOX", wert)
    monkeypatch.setattr(bb, "chrome_finden", lambda: "/bin/chromium")
    monkeypatch.setattr(bb.subprocess, "run", lauf_stub)
    bb.html_zu_pdf("<p>x</p>", tmp_path / "x.pdf")
    assert ("--no-sandbox" in befehle[0]) is erwartet


# ---- Anmeldung ----------------------------------------------------------------------

def test_anmeldeseite_und_sitzung(netz, capfd):
    status, kopf, daten = ruf(netz, "GET", "/", host=NAME)
    seite = daten.decode()
    assert status == 200 and 'id="anmeldung"' in seite and 'autocomplete="current-password"' in seite
    assert 'autocapitalize="off"' in seite and "kein Medizinprodukt" in seite and "app.js" not in seite
    assert kopf["Content-Security-Policy"] == web.CSP_SEITE
    for pfad in web.ANMELDESEITE:
        assert ruf(netz, "GET", pfad, host=NAME)[0] == 200
    status, kopf, _ = anmelden(netz)
    assert status == 200
    teile = kopf["Set-Cookie"].split("; ")
    assert teile[0].startswith(web.COOKIE + "=")
    assert {"HttpOnly", "Secure", "SameSite=Strict", "Path=/", "Max-Age=43200"} <= set(teile[1:])
    mit = {"Cookie": "anderes=1; " + teile[0]}
    for pfad in web.STATIK:
        assert ruf(netz, "GET", pfad, host=NAME, kopf=mit)[0] == 200
    assert "app.js" in ruf(netz, "GET", "/", host=NAME, kopf=mit)[2].decode()
    aus = capfd.readouterr()
    assert PASSWORT not in aus.out + aus.err


def test_ohne_sitzung_ueberall_401(netz):
    mit = {**HERKUNFT, "Cookie": sitzung(netz)}
    jid = json.loads(ruf(netz, "POST", "/api/jobs", host=NAME, kopf=mit)[2])["id"]
    pfade = ["/app.js", "/app.css", "/halten.webp", "/index.html", "/?x", "/anmelden", "/server.py", "/api/info",
             "/api/jobs", f"/api/jobs/{jid}", f"/api/jobs/{jid}/bericht.pdf", f"/api/jobs/{jid}/bericht.html",
             f"/api/jobs/{jid}/zwischen.html", f"/api/jobs/{'0' * 24}"]
    for pfad in pfade:
        assert ruf(netz, "GET", pfad, host=NAME)[0] == 401, pfad
    for methode, pfad in (("POST", "/api/jobs"), ("POST", f"/api/jobs/{jid}/start"),
                          ("PUT", f"/api/jobs/{jid}/ruhe"), ("DELETE", f"/api/jobs/{jid}")):
        assert ruf(netz, methode, pfad, host=NAME, kopf=HERKUNFT)[0] == 401, pfad
    assert netz.verwaltung.jobs[jid].rollen == {}
    assert ruf(netz, "GET", "/api/info")[0] == 200                       # Healthcheck ueber Loopback
    assert ruf(netz, "GET", f"/api/jobs/{jid}")[0] == 401                # aber nichts sonst


def test_gefaelschte_und_abgelaufene_sitzung(netz, monkeypatch):
    gut = sitzung(netz)
    name, wert = gut.split("=")
    ablauf, signatur = wert.split(".")
    for falsch in (f"{name}={int(ablauf) + 1}.{signatur}", f"{name}={ablauf}.{'0' * 64}", f"{name}=x",
                   f"anders={wert}", f"{name}={web.Zugang(PASSWORT).neue_sitzung()}"):
        assert ruf(netz, "GET", "/app.js", host=NAME, kopf={"Cookie": falsch})[0] == 401
    assert ruf(netz, "GET", "/app.js", host=NAME, kopf={"Cookie": gut})[0] == 200
    spaeter = time.time() + web.SITZUNG_S + 1
    monkeypatch.setattr(web.time, "time", lambda: spaeter)
    assert ruf(netz, "GET", "/app.js", host=NAME, kopf={"Cookie": gut})[0] == 401


def test_anmeldung_prueft_herkunft_und_rumpf(netz):
    rumpf = json.dumps({"passwort": PASSWORT}).encode()
    for kopf in ({}, {"Origin": "https://evil.example"}):
        assert ruf(netz, "POST", "/anmelden", rumpf, kopf, host=NAME)[0] == 403
    assert anmelden(netz, schutz=False)[0] == 403
    assert ruf(netz, "POST", "/anmelden", rumpf, HERKUNFT, host="evil.example")[0] == 403
    for kaputt in (b"x", b"{}", b"[]", b'{"passwort": 7}', b" " * (web.ANMELDUNG_MAX_BYTES + 1)):
        assert ruf(netz, "POST", "/anmelden", kaputt, HERKUNFT, host=NAME)[0] == 400
    assert anmelden(netz, "\ud800 falsch")[0] == 401


def test_bremse_je_client_und_gesamt(netz, monkeypatch):
    jetzt = [1000.0]
    schlaf = []
    monkeypatch.setattr(web.time, "monotonic", lambda: jetzt[0])
    monkeypatch.setattr(web.time, "sleep", schlaf.append)       # Verzoegerung aufzeichnen statt abwarten
    for i in range(web.FEHLVERSUCHE_JE_CLIENT):                 # erfundene Eintraege davor helfen nicht
        assert anmelden(netz, "falsch", f"10.0.0.{i}, 198.51.100.7")[0] == 401
    status, kopf, daten = anmelden(netz, client="198.51.100.7")
    assert status == 429 and "Set-Cookie" not in kopf and "warten" in json.loads(daten)["fehler"]
    assert anmelden(netz, client="198.51.100.8")[0] == 200
    assert schlaf == []
    for i in range(web.FEHLVERSUCHE_GESAMT - web.FEHLVERSUCHE_JE_CLIENT):
        assert anmelden(netz, "falsch", f"192.0.2.{i}")[0] == 401
    # Gesamtgrenze: kein Aussperren aller, aber gebremst; die Grenze je Client bleibt hart
    assert anmelden(netz, client="198.51.100.7")[0] == 429
    assert anmelden(netz, client="198.51.100.9")[0] == 200
    assert schlaf == [web.GLOBAL_VERZOEGERUNG_S]
    assert anmelden(netz, "falsch", "198.51.100.10")[0] == 401 and len(schlaf) == 2
    jetzt[0] += web.FENSTER_S + 1
    assert anmelden(netz, client="198.51.100.7")[0] == 200
    assert len(schlaf) == 2


def test_bremse_nach_30_fehlversuchen_laesst_neuen_client_mit_richtigem_passwort_ein(netz, monkeypatch):
    schlaf = []
    monkeypatch.setattr(web.time, "sleep", schlaf.append)
    for i in range(web.FEHLVERSUCHE_GESAMT):
        assert anmelden(netz, "falsch", f"192.0.2.{i}")[0] == 401
    assert anmelden(netz, client="203.0.113.99")[0] == 200
    assert 1 <= web.GLOBAL_VERZOEGERUNG_S <= 2 and schlaf == [web.GLOBAL_VERZOEGERUNG_S]


def test_bremse_fasst_ipv6_je_64er_praefix_zusammen(netz):
    for i in range(1, web.FEHLVERSUCHE_JE_CLIENT + 1):
        assert anmelden(netz, "falsch", f"2001:db8::{i}")[0] == 401
    assert anmelden(netz, client="2001:db8::6")[0] == 429
    assert anmelden(netz, client="2001:db8:0:0:ffff::1")[0] == 429            # gleiches /64
    assert anmelden(netz, client="2001:db8:0:1::1")[0] == 200                 # anderes /64
    # IPv4 und IPv4-mapped IPv6 sind dieselbe einzelne Adresse
    for _ in range(web.FEHLVERSUCHE_JE_CLIENT):
        assert anmelden(netz, "falsch", "198.51.100.7")[0] == 401
    assert anmelden(netz, client="::ffff:198.51.100.7")[0] == 429
    assert anmelden(netz, client="198.51.100.8")[0] == 200


def test_fehlversuche_hoechstens_eine_zaehlzeile_je_fenster(netz, monkeypatch, capfd):
    jetzt = [1000.0]
    monkeypatch.setattr(web.time, "monotonic", lambda: jetzt[0])
    netz.zugang._log_start = jetzt[0]
    for i in range(3):
        assert anmelden(netz, "falsch-geheim", f"192.0.2.{i}")[0] == 401
    assert capfd.readouterr().err == ""
    jetzt[0] += web.FENSTER_S + 1
    assert anmelden(netz, "falsch-geheim", "192.0.2.9")[0] == 401
    aus = capfd.readouterr().err
    assert aus.count("\n") == 1 and "3 Fehlversuche" in aus
    assert "192.0.2" not in aus and "falsch-geheim" not in aus


def test_abweisung_ohne_anmeldung_liest_keinen_rumpf(netz):
    port = netz.server_address[1]
    with socket.create_connection(("127.0.0.1", port), timeout=3) as c:
        c.sendall(f"POST /api/jobs HTTP/1.1\r\nHost: {NAME}\r\nOrigin: https://{NAME}\r\nX-Tremor: 1\r\n"
                  "Content-Length: 1000000\r\n\r\n".encode())
        start = time.monotonic()
        antwort = c.recv(4096)
        assert antwort.startswith(b"HTTP/1.0 401") or antwort.startswith(b"HTTP/1.1 401")
        assert time.monotonic() - start < 2
        c.settimeout(3)
        while c.recv(4096):                      # Server schliesst, ohne den Rumpf abzuwarten
            pass


def test_verbindungen_sind_begrenzt_und_upload_geht(netz, monkeypatch):
    assert web.MAX_VERBINDUNGEN == 64 and netz._verbindungen._value == web.MAX_VERBINDUNGEN
    cookie = sitzung(netz)
    mit = {**HERKUNFT, "Cookie": cookie}
    jid = json.loads(ruf(netz, "POST", "/api/jobs", host=NAME, kopf=mit)[2])["id"]
    assert ruf(netz, "PUT", f"/api/jobs/{jid}/ruhe", b"v" * 100_000, {**mit, "X-Format": "mov"}, host=NAME)[0] == 201
    port = netz.server_address[1]
    offen = [socket.create_connection(("127.0.0.1", port)) for _ in range(web.MAX_VERBINDUNGEN)]
    try:
        for _ in range(100):
            if netz._verbindungen._value == 0:
                break
            time.sleep(0.02)
        assert netz._verbindungen._value == 0
        with socket.create_connection(("127.0.0.1", port), timeout=3) as extra:      # Ueberlauf: sofort zu
            try:
                extra.sendall(b"GET / HTTP/1.1\r\n\r\n")
                assert extra.recv(100) == b""
            except ConnectionResetError:            # auch ein Reset heisst: ohne Antwort geschlossen
                pass
    finally:
        for c in offen:
            c.close()
    for _ in range(100):
        if netz._verbindungen._value == web.MAX_VERBINDUNGEN:
            break
        time.sleep(0.02)
    assert netz._verbindungen._value == web.MAX_VERBINDUNGEN
    assert ruf(netz, "GET", "/app.js", host=NAME, kopf={"Cookie": cookie})[0] == 200


def test_start_und_upload_nach_gleichzeitigem_loeschen_sind_404(dienst, monkeypatch):
    server, stub = dienst
    v = server.verwaltung
    jid = neuer_job(server)
    assert hochladen(server, jid) == 201
    job = v.jobs[jid]
    monkeypatch.setattr(v, "hole", lambda _: job)       # die Anfrage hatte den Auftrag schon in der Hand
    job.geloescht = True                                # ... als die Loeschung kam
    assert starten(server, jid) == 404
    assert hochladen(server, jid, "halte") == 404
    assert v.wartend == [] and job.zustand == "angelegt" and stub.aufrufe == []


def test_arbeiter_entfernt_uebersprungenen_geloeschten_auftrag_aus_wartend(dienst):
    server, _ = dienst
    v = server.verwaltung
    jid = neuer_job(server)
    job = v.jobs[jid]
    with v.lock:
        job.geloescht = True
        v.wartend.append(job.id)
    v.warteschlange.put(job)
    for _ in range(100):
        if not v.wartend:
            break
        time.sleep(0.02)
    assert v.wartend == []


def test_abmelden_loescht_das_cookie(netz):
    cookie = sitzung(netz)
    mit = {**HERKUNFT, "Cookie": cookie}
    assert ruf(netz, "GET", "/app.js", host=NAME, kopf={"Cookie": cookie})[0] == 200
    assert 'id="abmelden"' in ruf(netz, "GET", "/", host=NAME, kopf={"Cookie": cookie})[2].decode()
    assert ruf(netz, "POST", "/abmelden", host=NAME, kopf={"Cookie": cookie})[0] == 403       # ohne Herkunft
    assert ruf(netz, "POST", "/abmelden", host=NAME, kopf=mit, schutz=False)[0] == 403
    status, kopf, _ = ruf(netz, "POST", "/abmelden", host=NAME, kopf=mit)
    assert status == 200
    teile = kopf["Set-Cookie"].split("; ")
    assert teile[0] == f"{web.COOKIE}="
    assert {"Max-Age=0", "Path=/", "HttpOnly", "Secure", "SameSite=Strict"} <= set(teile[1:])
    assert ruf(netz, "GET", "/app.js", host=NAME)[0] == 401                  # Browser sendet kein Cookie mehr
    assert ruf(netz, "GET", "/api/jobs/" + "0" * 24, host=NAME)[0] == 401


def test_abmelden_nur_im_netzbetrieb_sichtbar(dienst):
    assert 'id="abmelden"' not in ruf(dienst[0], "GET", "/")[2].decode()
    assert ruf(dienst[0], "POST", "/abmelden")[0] == 404


def test_abmeldeknopf_ohne_inline_skript():
    statisch = Path(__file__).resolve().parents[1] / "web" / "static"
    assert "<script>" not in (statisch / "index.html").read_text() and "onclick" not in web.ABMELDEN_NETZ
    assert "innerHTML" not in (statisch / "app.js").read_text()


def test_bericht_html_kommt_mit_bericht_csp(dienst):
    server, _ = dienst
    jid = neuer_job(server)
    hochladen(server, jid)
    assert starten(server, jid) == 202
    assert warte(server, jid)["zustand"] == "fertig"
    kopf = ruf(server, "GET", f"/api/jobs/{jid}/bericht.html")[1]
    assert kopf["Content-Security-Policy"] == web.CSP_BERICHT


def test_passwort_mindestlaenge_8(tmp_path):
    assert web.PASSWORT_MIN == 8
    with pytest.raises(RuntimeError, match="8"):
        web.Server(0, tmp_path / "b", Stub(), hostname=NAME, passwort="a" * 7, impressum_url="https://example.org/i")
    web.Server(0, tmp_path / "b", Stub(), hostname=NAME, passwort="a" * 8,
               impressum_url="https://example.org/i").server_close()


@pytest.mark.parametrize("passwort", [None, "", "kurz123"])
def test_netzbetrieb_ohne_passwort_startet_nicht(tmp_path, monkeypatch, capsys, passwort):
    with pytest.raises(RuntimeError, match="TREMOR_PASSWORT"):
        web.Server(0, tmp_path / "b", Stub(), hostname=NAME, passwort=passwort)
    monkeypatch.setattr(web, "standard_basis", lambda: tmp_path / "b")
    monkeypatch.delenv("TREMOR_PASSWORT", raising=False)
    if passwort is not None:
        monkeypatch.setenv("TREMOR_PASSWORT", passwort)
    assert web.main(["--port", "0", "--hostname", NAME]) == 1
    assert "TREMOR_PASSWORT" in capsys.readouterr().err and not (tmp_path / "b").exists()


def test_lokal_ohne_anmeldung(tmp_path, dienst):
    server = web.Server(0, tmp_path / "l", Stub(), passwort=PASSWORT)       # gesetzte Variable aendert nichts
    try:
        assert server.zugang is None
    finally:
        server.server_close()
    assert "app.js" in ruf(dienst[0], "GET", "/")[2].decode()
    assert ruf(dienst[0], "GET", "/anmeldung.js")[0] == 404
    assert ruf(dienst[0], "POST", "/anmelden")[0] == 404


def test_anmeldeseite_nutzt_die_farben_der_anwendung():
    statisch = Path(__file__).resolve().parents[1] / "web" / "static"
    farben = (statisch / "app.css").read_text().splitlines()[0]
    assert (statisch / "anmeldung.css").read_text().splitlines()[0] == farben
