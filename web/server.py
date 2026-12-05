#!/usr/bin/env python3
"""Weboberflaeche fuer die Tremoranalyse (nur Standardbibliothek).

    .venv/bin/python web/server.py [--port 8765]                     lokal, nur 127.0.0.1 (Standard)
    server.py --hostname trm.example.org --bind 0.0.0.0              Netzbetrieb hinter einem Proxy

Netzbetrieb nur ausdruecklich (--hostname bzw. TREMOR_HOSTNAME): TLS macht der Proxy davor (web/deploy/).
Der Dienst prueft dann Host und Origin gegen diesen Namen und verlangt eine Anmeldung mit dem Passwort aus
TREMOR_PASSWORT (ohne Passwort kein Start). Lokal gibt es keine Anmeldung.
Ebenfalls Pflicht im Netzbetrieb: TREMOR_IMPRESSUM_URL (https-Link auf das Impressum des Betreibers). Optional:
TREMOR_HOSTER (Freitext, Name des Hosting-Anbieters). Beides erscheint nur in der Datenschutzerklaerung
(/datenschutz, auch ohne Anmeldung erreichbar) und im Seitenfuss; lokal gibt es diese Seite nicht.

Je Auftrag ein privates Arbeitsverzeichnis unter dem System-Temp. Nach der
Auswertung bleiben nur bericht.pdf und bericht.html, hoechstens eine Stunde.
Client-Dateinamen werden nie uebertragen oder verwendet; Fall-ID wird nicht
geloggt. Experimentell, kein Medizinprodukt.
"""

from __future__ import annotations

import argparse
import fcntl
import filecmp
import hashlib
import hmac
import html
import ipaddress
import json
import os
import queue
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJEKT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).resolve().parent / "static"

ROLLEN = ("ruhe", "halte")                     # geschlossene Werteliste, Ruhe zuerst
FORMATE = ("mov", "mp4")
MAX_BYTES = 50 * 1024 * 1024
MAX_JOBS = 20                                   # Auftraege samt fertiger Berichte
ANGELEGT_NETZ_S = 15 * 60                       # Netzbetrieb: nicht gestartete Uploads frueher verwerfen
HOSTNAME = re.compile(r"[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?")
DATENSCHUTZ = re.compile(r"<!--datenschutz-->.*?<!--/datenschutz-->", re.S)
DATENSCHUTZ_NETZ = (
    "<p><strong>Datenschutz:</strong> Beim Start werden Ihre Videos und die Fall-ID über eine verschlüsselte "
    "Verbindung an den Server {host} übertragen und dort vorübergehend verarbeitet. Die Videos und "
    "Arbeitsdateien werden nach der Verarbeitung automatisch gelöscht. Der Bericht, auf Wunsch mit Handfotos, "
    "steht 1 Stunde zum Abruf bereit und wird dann oder beim Neustart des Dienstes gelöscht. Heruntergeladene "
    "oder geteilte Berichte bleiben dort, wo Sie sie speichern. Einzelheiten stehen in der "
    '<a href="/datenschutz">Datenschutzerklärung</a>.</p>')
# Seitenfuss mit Links, nur im Netzbetrieb eingesetzt
RECHTLICHES = re.compile(r"<!--rechtliches-->.*?<!--/rechtliches-->", re.S)
RECHTLICHES_NETZ = ('<p class="links"><a href="{impressum}" rel="noopener noreferrer">Impressum</a> · '
                    '<a href="/datenschutz">Datenschutz</a></p>')
ABMELDEN = re.compile(r"<!--abmelden-->.*?<!--/abmelden-->", re.S)
ABMELDEN_NETZ = '<p class="links"><button type="button" id="abmelden">Abmelden</button></p>'
HOSTER_BLOCK = re.compile(r"<!--hoster-->(.*?)<!--/hoster-->", re.S)
PLATZHALTER = re.compile(r"\{(impressum|host|hoster)\}")
IMPRESSUM_URL = re.compile(r"https://[^\s\"'<>`\\]+")
IMPRESSUM_MAX = 500
HOSTER_MAX = 200
ABLAUF_S = 3600
SCHRITT_ZEITLIMIT_S = 15 * 60
BERICHTE = ("bericht.pdf", "bericht.html")
JOB_ID = re.compile(r"[0-9a-f]{24}")
KENNUNG = re.compile(r"[A-Za-z0-9_-]{0,20}")
ANTI_CSRF = "X-Tremor"                          # eigener Header: erzwingt bei Fremdseiten einen Preflight

PASSWORT_MIN = 8   # Betreiberentscheidung; zufaellige 32 Zeichen empfohlen (zugang_einrichten.sh)
SITZUNG_S = 12 * 3600
COOKIE = "__Host-tremor"                        # Praefix: nur mit Secure, Path=/ und ohne Domain annehmbar
ANMELDUNG_MAX_BYTES = 2048
FENSTER_S = 60
FEHLVERSUCHE_JE_CLIENT = 5                      # je Fenster
FEHLVERSUCHE_GESAMT = 30
GLOBAL_VERZOEGERUNG_S = 1.5                     # bei erreichter Gesamtgrenze: Antwort bremsen statt alle auszusperren
MAX_VERBINDUNGEN = 64
KLEINER_RUMPF = 64 * 1024                       # so viel Rumpf wird bei einer Abweisung noch gelesen

NAMEN = {"ruhe": "Ruheaufnahme", "halte": "Armhalteversuch"}
STATIK = {"/": ("index.html", "text/html; charset=utf-8"),
          "/datenschutz": ("datenschutz.html", "text/html; charset=utf-8"),
          "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/ruhe.webp": ("ruhe.webp", "image/webp"),
          "/halten.webp": ("halten.webp", "image/webp")}
# Netzbetrieb ohne Sitzung: genau das, was die Anmeldeseite braucht
ANMELDESEITE = {"/": ("anmeldung.html", "text/html; charset=utf-8"),
                "/anmeldung.css": ("anmeldung.css", "text/css; charset=utf-8"),
                "/anmeldung.js": ("anmeldung.js", "text/javascript; charset=utf-8"),
                "/datenschutz": STATIK["/datenschutz"],
                "/ruhe.webp": STATIK["/ruhe.webp"]}
CSP_SEITE = ("default-src 'self'; img-src 'self' blob: data:; media-src blob:; object-src 'none'; "
             "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
CSP_BERICHT = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'"


# ---------------------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------------------

class Abgebrochen(Exception):
    pass


class Prozesse:
    """Unterprozesse mit Zeitlimit; beim Abbruch faellt die ganze Prozessgruppe (ffmpeg, Chrome)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._laufend: subprocess.Popen | None = None
        self.abbruch = threading.Event()

    def starte(self, befehl: list[str], tmp: Path, je_zeile=None, zeitlimit: float = SCHRITT_ZEITLIMIT_S):
        """-> (Rueckgabecode | None bei Zeitlimit, Ausgabe). Die Ausgabe wird nie geloggt."""
        env = dict(os.environ, TMPDIR=str(tmp), PYTHONUNBUFFERED="1", TREMOR_FORTSCHRITT="1")
        with self._lock:
            if self.abbruch.is_set():
                raise Abgebrochen
            p = subprocess.Popen(befehl, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env,
                                 cwd=PROJEKT, text=True, errors="replace", start_new_session=True)
            self._laufend = p
        abgelaufen = threading.Event()

        def ende():
            abgelaufen.set()
            self._toete(p)

        uhr = threading.Timer(zeitlimit, ende)
        uhr.start()
        zeilen = []
        try:
            for zeile in p.stdout:
                zeilen.append(zeile.rstrip("\n"))
                if je_zeile:
                    je_zeile(zeilen[-1])
            p.wait()
        finally:
            uhr.cancel()
            self._toete(p)              # auch uebrig gebliebene Kindprozesse
            p.wait()
            p.stdout.close()
            with self._lock:
                self._laufend = None
        if self.abbruch.is_set():
            raise Abgebrochen
        return (None if abgelaufen.is_set() else p.returncode), "\n".join(zeilen)

    @staticmethod
    def _toete(p: subprocess.Popen) -> None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    def brich_ab(self) -> None:
        with self._lock:
            self.abbruch.set()
            if self._laufend is not None:
                self._toete(self._laufend)


def fehlergrund(text: str) -> str:
    """Fehlertext der Pipeline -> deutsche Erklaerung ohne Pfade und Dateinamen."""
    if "Zeitbasis unpassend" in text:
        m = re.search(r"= ([\d.]+) fps", text)
        rate = f" Gemessen: {m.group(1).replace('.', ',')} Bilder/s." if m else ""
        return ("Zeitbasis unpassend." + rate + " Bitte mit 120 Bildern/s aufnehmen und das unbearbeitete Original "
                "wählen (verlangsamt exportierte Zeitlupe liefert falsche Frequenzen).")
    if "Video zu lang" in text:
        return "Das Video ist zu lang. Bitte etwa 10 Sekunden aufnehmen."
    if "Bild zu groß" in text:
        return "Die Bildauflösung ist zu groß. Bitte in Full HD aufnehmen."
    if "Modell fehlt" in text:
        return "Das Handerkennungsmodell ist nicht eingerichtet (im Projekt: make modell)."
    if "ffmpeg/ffprobe nicht im PATH" in text:
        return "ffmpeg wurde auf diesem Computer nicht gefunden."
    if any(s in text for s in ("ffprobe", "keine Videospur", "Zeitstempel", "ffmpeg")):
        return "Die Datei konnte nicht als Video gelesen werden. Bitte das unbearbeitete Original wählen."
    return "Die Aufnahme konnte nicht verarbeitet werden."


def _fehlertext(ausgabe: str) -> str:
    """Text der FEHLER-Zeile aus der Ausgabe von tremor.py."""
    return next((z[len("  FEHLER: "):] for z in ausgabe.splitlines() if z.startswith("  FEHLER: ")), "")


def _zahl(x: float, stellen: int = 0) -> str:
    return f"{x:,.{stellen}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


def _json_zeile(ausgabe: str, marke: str) -> dict:
    for zeile in ausgabe.splitlines():
        if zeile.startswith(marke + " "):
            return json.loads(zeile[len(marke) + 1:])
    return {}


def _qualitaet(jobdir: Path, datei: str, rolle: str, tmp: Path, prozesse) -> list:
    """Qualitaet je Hand (qualitaet.py); leer, wenn nicht ermittelbar."""
    rc, ausgabe = prozesse.starte([sys.executable, "-u", str(PROJEKT / "web" / "qualitaet.py"), str(jobdir), datei], tmp)
    haende = _json_zeile(ausgabe, "QUALITAET").get(rolle, []) if rc == 0 else []
    if not haende:
        print(f"Qualitätsangaben nicht ermittelbar (Rückgabe {rc})", file=sys.stderr, flush=True)
    return haende


def _bericht_befehl(jobdir: Path, dateien: list[str], kennung: str, standbilder: bool, ziel: Path, **fehlt) -> list[str]:
    befehl = [sys.executable, "-u", str(PROJEKT / "befundbericht.py"), "--wurzel", str(jobdir),
              "--aufnahmen", *dateien, "--ausgabe", str(ziel), f"--kennung={kennung}", "--tage-zusammenfuehren"]
    for option, rollen in fehlt.items():
        if rollen:
            befehl += ["--" + option.replace("_", "-"), *rollen]
    if standbilder:
        befehl.append("--standbilder")
    return befehl


def pipeline(jobdir: Path, rollen: dict[str, str], kennung: str, standbilder: bool, melder, prozesse: Prozesse) -> dict:
    """Je gewaehlter Aufnahme einzeln: Tracking, Qualitaet; danach der Bericht. `rollen`: Rolle -> Format.

    `melder` (der Job) bekommt Schritte, Bildfortschritt und Zwischenergebnisse. Gescheiterte Videos werden
    sofort geloescht; die uebrigen braucht befundbericht.py bis zum Schluss (Pruefsumme, Bilder).
    """
    tmp = jobdir / "tmp"
    tmp.mkdir(exist_ok=True)
    (jobdir / "verarbeitet").mkdir(exist_ok=True)
    gewaehlt = [r for r in ROLLEN if r in rollen]
    dateien = {r: f"{r}_beide.{rollen[r]}" for r in gewaehlt}

    melder.beginne("pruefen")
    rc, ausgabe = prozesse.starte(
        [sys.executable, "-u", str(PROJEKT / "web" / "qualitaet.py"), "--pruefen",
         *[str(jobdir / "eingang" / dateien[r]) for r in gewaehlt]], tmp)
    pruefung = _json_zeile(ausgabe, "PRUEFUNG")
    texte, abgelehnt, eingeschraenkt = [], {}, 0
    for r in gewaehlt:
        p = pruefung.get(r, {})
        if "abgelehnt" in p or "bilder" not in p:
            eingeschraenkt += 1
        if "bilder" in p:
            melder.bildzahl(r, p["bilder"])
            texte.append(f"{NAMEN[r]}: {_zahl(p['dauer'], 1)} s · {_zahl(p['bilder'])} Bilder · {_zahl(p['fps'], 1)} Bilder/s")
            if "abgelehnt" in p:
                abgelehnt[r] = fehlergrund(p["abgelehnt"])
                texte[-1] += f". Abgelehnt: {abgelehnt[r]}"
        else:
            melder.bildzahl(r, 0)       # nicht lesbar: kostet in der Schaetzung keine Zeit
            texte.append(f"{NAMEN[r]}: " + (fehlergrund(p["fehler"]) if "fehler" in p else "Angaben nicht ermittelbar."))
    brauchbar = any("bilder" in p and "abgelehnt" not in p for p in pruefung.values())
    status = None if not eingeschraenkt else ("warnung" if brauchbar else "fehler")
    melder.beende("pruefen", brauchbar, " | ".join(texte), status)

    ergebnisse, fertige, gescheitert = [], {}, []
    aus = {"ergebnisse": ergebnisse, "hinweise": [], "fehler": None}
    for r, grund in abgelehnt.items():          # nicht analysieren, sofort loeschen und melden
        (jobdir / "eingang" / dateien[r]).unlink(missing_ok=True)
        gescheitert.append(r)
        ergebnisse.append({"rolle": r, "ok": False, "text": grund, "haende": []})
        melder.beginne(f"analyse_{r}")
        melder.beende(f"analyse_{r}", False, grund)
    melder.zwischenergebnis(list(ergebnisse))
    gewaehlt = [r for r in gewaehlt if r not in abgelehnt]
    for nr, r in enumerate(gewaehlt):
        schritt = f"analyse_{r}"
        melder.beginne(schritt)
        video = jobdir / "eingang" / dateien[r]

        def je_zeile(zeile: str, r=r) -> None:
            m = re.fullmatch(r"FORTSCHRITT (\d+) (\d+)", zeile)
            if m:
                melder.bilder(r, int(m.group(1)), int(m.group(2)))

        rc, ausgabe = prozesse.starte(
            [sys.executable, "-u", str(PROJEKT / "tremor.py"), "--datei", str(video), "--ausgabe", str(jobdir)],
            tmp, je_zeile)
        if rc == 0:
            video.rename(jobdir / "verarbeitet" / dateien[r])
            fertige[r] = f"verarbeitet/{dateien[r]}"
            haende = _qualitaet(jobdir, fertige[r], r, tmp, prozesse)
            text = "Ausgewertet." if haende else "Ausgewertet. Angaben zur Messqualität stehen nur im Bericht."
        else:
            video.unlink(missing_ok=True)
            gescheitert.append(r)
            haende = []
            text = "Die Analyse hat zu lange gedauert und wurde abgebrochen." if rc is None \
                else fehlergrund(_fehlertext(ausgabe))
        ergebnisse.append({"rolle": r, "ok": rc == 0, "text": text, "haende": haende})
        ok = rc == 0
        melder.zwischenergebnis(list(ergebnisse))

        offen = gewaehlt[nr + 1:]
        if offen and r in fertige:          # Zwischenbericht, waehrend die zweite Aufnahme laeuft
            rc, _ = prozesse.starte(_bericht_befehl(jobdir, [fertige[r]], kennung, standbilder,
                                                    jobdir / "zwischen.html", ausstehend=offen,
                                                    nicht_ausgewertet=list(gescheitert)), tmp)
            if rc == 0 and (jobdir / "zwischen.html").is_file():
                melder.zwischenbericht(r)
        melder.beende(schritt, ok, "" if ok else text)     # inkl. Zwischenbericht

    ergebnisse.sort(key=lambda e: ROLLEN.index(e["rolle"]))
    gescheitert.sort(key=ROLLEN.index)
    if not fertige:
        aus["fehler"] = "Es konnte kein Bericht erstellt werden."
        return aus
    if gescheitert:
        aus["hinweise"].append("Teilbericht: beruht nur auf dieser Aufnahme: "
                               + ", ".join(NAMEN[r] for r in fertige) + ". Nicht auswertbar: "
                               + ", ".join(NAMEN[r] for r in gescheitert) + ".")

    melder.beginne("bericht")
    befehl = _bericht_befehl(jobdir, list(fertige.values()), kennung, standbilder, jobdir / "bericht.html",
                             nicht_ausgewertet=gescheitert) + ["--pdf", str(jobdir / "bericht.pdf"), "--kompakt"]
    rc, _ = prozesse.starte(befehl, tmp)
    html_da, pdf_da = (jobdir / "bericht.html").is_file(), (jobdir / "bericht.pdf").is_file()
    # 0 = ok, 4 = PDF laenger als 2 Seiten (existiert), 2/3 = Chrome fehlt/scheitert (HTML existiert)
    if rc == 4 and pdf_da:
        aus["hinweise"].append("Die PDF-Kurzfassung ist länger als zwei Seiten.")
    elif rc in (2, 3) and html_da:
        (jobdir / "bericht.pdf").unlink(missing_ok=True)
        aus["hinweise"].append("Das PDF konnte nicht erzeugt werden (Google Chrome fehlt oder antwortet nicht). "
                               "Der Bericht lässt sich ansehen.")
    elif rc != 0 or not (html_da and pdf_da):
        print(f"befundbericht.py fehlgeschlagen (Rückgabe {rc})", file=sys.stderr, flush=True)
        aus["fehler"] = "Der Bericht konnte nicht erstellt werden."
    melder.beende("bericht", not aus["fehler"], aus["fehler"] or "")
    return aus


# ---------------------------------------------------------------------------------------
# Restzeit
# ---------------------------------------------------------------------------------------

class Raten:
    """Erfahrungswerte frueherer Laeufe: nur Zahlen (Bilder/s, Sekunden je Schritt)."""

    SCHLUESSEL = ("fps", "nach", "bericht")

    def __init__(self, datei: Path):
        self.datei = datei
        try:
            roh = json.loads(datei.read_text())
            self.werte = {k: float(roh[k]) for k in self.SCHLUESSEL if 0 < float(roh.get(k, 0)) < 1e5}
        except (OSError, ValueError, TypeError, AttributeError):
            self.werte = {}

    def merke(self, schluessel: str, wert: float) -> None:
        if not wert > 0:
            return
        alt = self.werte.get(schluessel)
        self.werte[schluessel] = wert if alt is None else (alt + wert) / 2
        try:
            self.datei.write_text(json.dumps(self.werte))
        except OSError:
            pass


# Startwerte fuer die kurzen festen Schritte, solange noch nichts gemessen wurde
FEST_NACH_S, FEST_BERICHT_S = 8.0, 15.0


# ---------------------------------------------------------------------------------------
# Auftraege
# ---------------------------------------------------------------------------------------

class Job:
    def __init__(self, jid: str, ordner: Path, raten: Raten):
        self.id, self.ordner, self.raten = jid, ordner, raten
        self.zustand = "angelegt"       # angelegt -> wartet -> laeuft -> fertig | fehler
        self.schritte: list[dict] = []
        self.rollen: dict[str, str] = {}
        self.im_upload: set[str] = set()
        self.kennung = ""
        self.standbilder = False
        self.ergebnisse: list = []
        self.hinweise: list = []
        self.fehler: str | None = None
        self.zwischen: str | None = None
        self.fortschritt: dict[str, dict] = {}     # Rolle -> n, i, i0, t0, t
        self.ablauf = time.time() + ABLAUF_S
        self.geloescht = False
        self.prozesse = Prozesse()

    # -- Schritte -------------------------------------------------------------
    def plane(self) -> None:
        rollen = [r for r in ROLLEN if r in self.rollen]
        namen = [("warteschlange", "Warteschlange"), ("pruefen", "Video prüfen"),
                 *[(f"analyse_{r}", f"{NAMEN[r]} analysieren") for r in rollen],
                 ("bericht", "Bericht erstellen"), ("loeschen", "Videos löschen")]
        self.schritte = [{"id": i, "name": n, "status": "wartet", "start": None, "ende": None, "text": ""}
                         for i, n in namen]
        self.beginne("warteschlange")

    def _schritt(self, sid: str) -> dict:
        return next(s for s in self.schritte if s["id"] == sid)

    def beginne(self, sid: str) -> None:
        self._schritt(sid).update(status="laeuft", start=time.time())

    def beende(self, sid: str, ok: bool = True, text: str = "", status: str | None = None) -> None:
        s = self._schritt(sid)
        s.update(status=status or ("fertig" if ok else "fehler"), ende=time.time(), text=text)
        if not ok and sid.startswith("analyse_"):       # zaehlt nicht mehr zum Gesamtfortschritt
            self.fortschritt.pop(sid.removeprefix("analyse_"), None)
        if not ok or s["start"] is None:
            return
        dauer = s["ende"] - s["start"]
        if sid == "bericht":
            self.raten.merke("bericht", dauer)
        elif sid.startswith("analyse_"):
            f = self.fortschritt.get(sid.removeprefix("analyse_"))
            if f and f["i"] >= f["n"] > f["i0"]:
                self.raten.merke("nach", s["ende"] - f["t"])

    def brich_schritte_ab(self) -> None:
        for s in self.schritte:
            if s["status"] == "laeuft":
                s.update(status="fehler", ende=time.time())

    # -- Meldungen der Pipeline -----------------------------------------------
    def bildzahl(self, rolle: str, n: int) -> None:
        self.fortschritt[rolle] = {"n": n, "i": 0, "i0": 0, "t0": None, "t": None}

    def bilder(self, rolle: str, i: int, n: int) -> None:
        f, jetzt = self.fortschritt.get(rolle), time.time()
        if f is None or f["t0"] is None:        # Messung ab der ersten Meldung (ohne Modell-Ladezeit)
            f = self.fortschritt[rolle] = {"n": n, "i": i, "i0": i, "t0": jetzt, "t": jetzt}
        f.update(n=n, i=i, t=jetzt)
        if i >= n and jetzt - f["t0"] > 1:
            self.raten.merke("fps", (i - f["i0"]) / (jetzt - f["t0"]))

    def zwischenergebnis(self, ergebnisse: list) -> None:
        self.ergebnisse = ergebnisse

    def zwischenbericht(self, rolle: str) -> None:
        self.zwischen = rolle

    # -- Restzeit -------------------------------------------------------------
    def _rate(self) -> float | None:
        """Bilder/s dieses Laufs; vor genuegend Messung die frueherer Laeufe."""
        bilder = zeit = 0.0
        for f in list(self.fortschritt.values()):
            if f["t0"] is not None:
                bilder += f["i"] - f["i0"]
                zeit += f["t"] - f["t0"]
        return bilder / zeit if zeit >= 2 and bilder >= 24 else self.raten.werte.get("fps")

    def restzeit(self) -> float | None:
        """Geschaetzte Sekunden bis fertig (kann <= 0 sein: laenger als geschaetzt); None = unbekannt."""
        if self.zustand != "laeuft":
            return None
        rate = self._rate()
        nach = self.raten.werte.get("nach", FEST_NACH_S)
        bericht = self.raten.werte.get("bericht", FEST_BERICHT_S)
        jetzt = time.time()
        rest = 0.0
        for s in self.schritte:
            if s["status"] not in ("wartet", "laeuft"):
                continue
            lief = jetzt - s["start"] if s["status"] == "laeuft" else 0.0
            if s["id"] == "bericht":
                rest += bericht - lief
            elif s["id"].startswith("analyse_"):
                f = self.fortschritt.get(s["id"].removeprefix("analyse_"))
                if rate is None or f is None:
                    return None
                if f["n"] == 0:
                    continue
                if f["i"] >= f["n"]:                   # Tracking fertig, Auswertung laeuft
                    rest += nach - (jetzt - f["t"])
                else:
                    seit = jetzt - f["t"] if s["status"] == "laeuft" and f["t"] else 0.0
                    rest += max((f["n"] - f["i"]) / rate - seit, 0) + nach
        return rest

    def status(self, position: int | None = None) -> dict:
        fertig = self.zustand == "fertig"
        jetzt = time.time()
        schritte = []
        for s in self.schritte:
            e = {k: s[k] for k in ("id", "name", "status", "text")}
            e["dauer"] = None if s["start"] is None else (s["ende"] or jetzt) - s["start"]
            f = self.fortschritt.get(s["id"].removeprefix("analyse_")) if s["id"].startswith("analyse_") else None
            if f and s["status"] == "laeuft" and f["t0"] is not None:
                e["bild"], e["bilder"] = f["i"], f["n"]
            if s["id"] == "warteschlange" and position is not None:
                e["text"] = f"Position {position}"
            schritte.append(e)
        stand = list(self.fortschritt.values())
        gesamt = sum(f["n"] for f in stand)
        return {"zustand": self.zustand, "schritte": schritte, "ergebnisse": self.ergebnisse,
                "hinweise": self.hinweise, "fehler": self.fehler, "fotos": self.standbilder,
                "rest_s": self.restzeit(),
                "anteil": sum(min(f["i"], f["n"]) for f in stand) / gesamt if gesamt else None,
                "zwischen": self.zwischen if self.zustand == "laeuft" else None,
                "pdf": fertig and (self.ordner / "bericht.pdf").is_file(),
                "html": fertig and (self.ordner / "bericht.html").is_file(),
                "laeuft_ab": self.ablauf if self.zustand in ("fertig", "fehler") else None}


def raeume_auf(ordner: Path, behalten=()) -> None:
    """Alles im Auftragsordner loeschen ausser den genannten regulaeren Dateien."""
    for p in ordner.iterdir():
        if p.name in behalten and p.is_file() and not p.is_symlink():
            continue
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()


def entferne(ordner: Path) -> bool:
    """Ordner loeschen; True nur, wenn er danach wirklich nicht mehr da ist."""
    try:
        shutil.rmtree(ordner)
    except OSError:
        pass
    return not os.path.lexists(ordner)


class Verwaltung:
    def __init__(self, basis: Path, schritt_funktion=pipeline, max_offen: int = MAX_JOBS,
                 angelegt_s: float = ABLAUF_S):
        self.max_offen, self.angelegt_s = max_offen, angelegt_s     # offen: Auftraege, die Videos halten
        self.basis = Path(basis)
        self.pipeline = schritt_funktion
        self.jobs: dict[str, Job] = {}
        self.offen: dict[str, Path] = {}        # Loeschung angefordert, Ordner noch da
        self.lock = threading.RLock()
        self.warteschlange: queue.Queue = queue.Queue()
        self.ende = threading.Event()
        self.aktiv: Job | None = None
        self._sperre = self._bereite_basis()
        self.loesche_reste()
        self.raten = Raten(self.basis / "raten.json")
        self.wartend: list[str] = []
        self.arbeiter = threading.Thread(target=self._arbeite, daemon=True)
        self.arbeiter.start()
        threading.Thread(target=self._waechter, daemon=True).start()

    def _bereite_basis(self):
        self.basis.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.basis.is_symlink() or self.basis.stat().st_uid != os.getuid():
            raise RuntimeError("Arbeitsverzeichnis gehört nicht diesem Benutzer")
        self.basis.chmod(0o700)
        sperre = open(self.basis / ".sperre", "w")
        try:
            fcntl.flock(sperre, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sperre.close()
            raise RuntimeError("Die Weboberfläche läuft bereits") from None
        return sperre

    def loesche_reste(self) -> None:
        for p in self.basis.iterdir():
            if JOB_ID.fullmatch(p.name) and p.is_dir() and not p.is_symlink():
                self.entferne_oder_merke(p.name, p)

    def entferne_oder_merke(self, jid: str, ordner: Path) -> bool:
        with self.lock:
            if entferne(ordner):
                self.offen.pop(jid, None)
                return True
            if jid not in self.offen:           # ohne Pfad und Kennung
                print("Löschen eines Arbeitsordners fehlgeschlagen; wird erneut versucht.", file=sys.stderr, flush=True)
            self.offen[jid] = ordner
            return False

    def wiederhole_loeschungen(self) -> None:
        with self.lock:
            for jid, ordner in list(self.offen.items()):
                job = self.aktiv
                if job is None or job.id != jid:     # den laufenden Auftrag raeumt der Arbeiter
                    self.entferne_oder_merke(jid, ordner)

    def neu(self) -> Job | None:
        self.verfalle()
        with self.lock:
            offen = sum(j.zustand in ("angelegt", "wartet", "laeuft") for j in self.jobs.values())
            if len(self.jobs) >= MAX_JOBS or offen >= self.max_offen or self.ende.is_set():
                return None
            jid = secrets.token_hex(12)
            ordner = self.basis / jid
            ordner.mkdir(mode=0o700)
            (ordner / "eingang").mkdir()
            job = self.jobs[jid] = Job(jid, ordner, self.raten)
            job.ablauf = time.time() + self.angelegt_s
            return job

    def hole(self, jid: str) -> Job | None:
        self.verfalle()
        with self.lock:
            return self.jobs.get(jid)

    def loesche(self, job: Job) -> bool:
        """True: Ordner ist weg. False: Loeschung angefordert (laeuft noch oder wird erneut versucht)."""
        with self.lock:
            self.jobs.pop(job.id, None)
            if job.id in self.wartend:
                self.wartend.remove(job.id)
            job.geloescht = True
            job.prozesse.brich_ab()
            if self.aktiv is job or job.im_upload:  # Arbeiter bzw. Upload raeumt nach dem Ende
                self.offen[job.id] = job.ordner
                return False
            return self.entferne_oder_merke(job.id, job.ordner)

    def verfalle(self) -> None:
        jetzt = time.time()
        with self.lock:
            for job in list(self.jobs.values()):
                if job.zustand not in ("wartet", "laeuft") and not job.im_upload and job.ablauf <= jetzt:
                    self.loesche(job)

    def starte(self, job: Job, kennung: str, standbilder: bool) -> None:
        job.kennung = kennung or "U-" + secrets.token_hex(3).upper()
        job.standbilder = standbilder
        job.zustand = "wartet"
        job.plane()
        self.wartend.append(job.id)
        self.warteschlange.put(job)

    def status(self, job: Job) -> dict:
        with self.lock:
            position = None
            if job.id in self.wartend:
                position = self.wartend.index(job.id) + 1 + (self.aktiv is not None)
            return job.status(position)

    def _waechter(self) -> None:
        while not self.ende.wait(30):
            self.verfalle()
            self.wiederhole_loeschungen()

    def _arbeite(self) -> None:
        while True:
            job = self.warteschlange.get()
            if job is None:
                return
            with self.lock:
                if job.geloescht or self.ende.is_set():
                    if job.id in self.wartend:
                        self.wartend.remove(job.id)
                    continue
                self.aktiv = job
                job.zustand = "laeuft"
                self.wartend.remove(job.id)
                job.beende("warteschlange")
            try:
                self._bearbeite(job)
            finally:
                with self.lock:
                    self.aktiv = None
                    if job.geloescht:
                        self.entferne_oder_merke(job.id, job.ordner)

    def _bearbeite(self, job: Job) -> None:
        try:
            aus = self.pipeline(job.ordner, dict(job.rollen), job.kennung, job.standbilder, job, job.prozesse)
        except Abgebrochen:
            aus = {"fehler": "Die Analyse wurde abgebrochen."}
        except Exception as exc:                # nur den Typ ausgeben: Meldungen koennen Pfade enthalten
            print(f"Analyse fehlgeschlagen ({type(exc).__name__})", file=sys.stderr, flush=True)
            aus = {"fehler": "Die Analyse ist unerwartet fehlgeschlagen."}
        fehler = aus.get("fehler")
        job.brich_schritte_ab()
        job.zwischen = None
        job.beginne("loeschen")
        try:
            raeume_auf(job.ordner, () if fehler else BERICHTE)
            job.beende("loeschen")
        except OSError:
            job.beende("loeschen", False)
            weg = self.entferne_oder_merke(job.id, job.ordner)
            fehler = ("Die Arbeitsdateien ließen sich nicht ordnungsgemäß löschen. Der Bericht wurde verworfen. "
                      + ("" if weg else "Die Löschung ist angefordert und wird erneut versucht."))
        job.ergebnisse = aus.get("ergebnisse", job.ergebnisse)
        job.hinweise = aus.get("hinweise", [])
        job.fehler = fehler
        job.kennung = ""
        job.ablauf = time.time() + ABLAUF_S
        job.zustand = "fehler" if fehler else "fertig"      # zuletzt: erst nach dem Aufraeumen

    def beende(self) -> None:
        self.ende.set()
        with self.lock:
            for job in list(self.jobs.values()):
                self.loesche(job)
        self.warteschlange.put(None)
        self.arbeiter.join(timeout=30)
        self.loesche_reste()
        if self.offen:
            print("Nicht alle Arbeitsordner ließen sich löschen; neuer Versuch beim nächsten Start.",
                  file=sys.stderr, flush=True)
        self._sperre.close()


# ---------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------

class Zugang:
    """Passwortpruefung, signierte Sitzungen und Bremse gegen Durchprobieren (nur Netzbetrieb)."""

    def __init__(self, passwort: str):
        self._soll = self._abdruck(passwort)
        self._schluessel = secrets.token_bytes(32)      # je Serverstart neu: ein Neustart meldet alle ab
        self._lock = threading.Lock()
        self._fehlversuche: list[tuple[float, str]] = []
        self._log_start, self._log_zahl = time.monotonic(), 0

    @staticmethod
    def _abdruck(text: str) -> bytes:
        return hashlib.sha256(unicodedata.normalize("NFC", text).encode("utf-8", "surrogatepass")).digest()

    @staticmethod
    def _gruppe(client: str) -> str:
        """IPv6 auf das /64-Praefix (ein Anschluss hat meist ein ganzes /64), IPv4 und IPv4-mapped einzeln."""
        try:
            ip = ipaddress.ip_address(client.split("%")[0])
        except ValueError:
            return client
        if ip.version == 6:
            if ip.ipv4_mapped is not None:
                return str(ip.ipv4_mapped)
            return str(ipaddress.ip_network(f"{ip}/64", strict=False))
        return str(ip)

    def _zaehle_fehlversuch(self, jetzt: float) -> None:
        """Hoechstens eine Zeile je Fenster, ohne IP und Passwort (Aufrufer haelt den Lock)."""
        if jetzt - self._log_start >= FENSTER_S:
            if self._log_zahl:
                print(f"Anmeldung: {self._log_zahl} Fehlversuche in der letzten Minute", file=sys.stderr, flush=True)
            self._log_start, self._log_zahl = jetzt, 0
        self._log_zahl += 1

    def pruefe(self, passwort: str, client: str) -> int:
        """-> 200, 401 (falsch) oder 429 (Grenze dieses Clients erreicht, das Passwort wird nicht verglichen).
        Ist nur die Gesamtgrenze erreicht, wird verzoegert (ausserhalb des Locks) und normal geprueft."""
        client = self._gruppe(client)
        with self._lock:                                # Zaehlen und Vergleichen unteilbar
            jetzt = time.monotonic()
            self._fehlversuche = [(t, c) for t, c in self._fehlversuche if jetzt - t < FENSTER_S]
            if sum(c == client for _, c in self._fehlversuche) >= FEHLVERSUCHE_JE_CLIENT:
                return 429
            gebremst = len(self._fehlversuche) >= FEHLVERSUCHE_GESAMT
            if hmac.compare_digest(self._abdruck(passwort), self._soll):
                code = 200
            else:
                self._fehlversuche.append((jetzt, client))
                self._zaehle_fehlversuch(jetzt)
                code = 401
        if gebremst:
            time.sleep(GLOBAL_VERZOEGERUNG_S)
        return code

    def _signatur(self, ablauf: str) -> str:
        return hmac.new(self._schluessel, ablauf.encode(), hashlib.sha256).hexdigest()

    def neue_sitzung(self) -> str:
        ablauf = str(int(time.time()) + SITZUNG_S)
        return f"{ablauf}.{self._signatur(ablauf)}"

    def gueltig(self, cookie_kopf: str) -> bool:
        for paar in cookie_kopf.split(";"):
            name, _, wert = paar.strip().partition("=")
            m = re.fullmatch(r"(\d{1,12})\.([0-9a-f]{64})", wert)
            if (name == COOKIE and m and hmac.compare_digest(self._signatur(m.group(1)), m.group(2))
                    and time.time() < int(m.group(1))):
                return True
        return False


class Handler(BaseHTTPRequestHandler):
    timeout = 60
    server_version = "tremor-lokal"
    sys_version = ""

    def log_message(self, *args) -> None:       # keine Zugriffslogs
        pass

    def _sende(self, code: int, daten: bytes, typ: str, csp: str = CSP_SEITE, extra: dict | None = None) -> None:
        self.send_response(code)
        for k, v in {"Content-Type": typ, "Content-Length": str(len(daten)), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": csp, **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(daten)

    def _json(self, code: int, obj: dict) -> None:
        self._sende(code, json.dumps(obj).encode(), "application/json; charset=utf-8")

    def _fehler(self, code: int, text: str) -> None:
        # kleinen Rumpf nur bei angemeldeten Clients noch lesen (sonst sieht der Browser statt der Antwort einen
        # Verbindungsabbruch); Unangemeldete koennen so keinen Faden mit langsam tropfendem Rumpf festhalten
        self.close_connection = True
        rest = self._laenge()
        if rest and rest <= KLEINER_RUMPF and not getattr(self, "_gelesen", False) and self._angemeldet():
            self._gelesen = True
            self.rfile.read(rest)
        self._json(code, {"fehler": text})

    def _laenge(self) -> int | None:
        wert = self.headers.get("Content-Length", "")
        return int(wert) if re.fullmatch(r"\d{1,12}", wert) else None

    def _pruefe(self, aendernd: bool) -> bool:
        port, name = self.server.server_address[1], self.server.hostname
        hosts = self.headers.get_all("Host") or []
        host = hosts[0].lower() if len(hosts) == 1 else None
        lokal = host in (f"127.0.0.1:{port}", f"localhost:{port}")
        if name is None:
            erlaubt = lokal
        else:           # Netzbetrieb: oeffentlicher Name; Loopback nur von innen (Healthcheck, nur lesend)
            erlaubt = host in (name, f"{name}:443") or (lokal and not aendernd
                                                       and self.client_address[0] == "127.0.0.1")
        if not erlaubt:
            self._fehler(403, "Unzulässiger Host.")
            return False
        if name is not None and aendernd and self.headers.get_all("Origin") != [f"https://{name}"]:
            self._fehler(403, "Unzulässige Herkunft.")
            return False
        if aendernd and self.headers.get(ANTI_CSRF) != "1":
            self._fehler(403, "Anfrage ohne Schutzkopfzeile.")
            return False
        return True

    def _angemeldet(self) -> bool:
        zugang = self.server.zugang
        return zugang is None or zugang.gueltig("; ".join(self.headers.get_all("Cookie") or []))

    def _abweisen(self) -> None:
        self._fehler(401, "Bitte melden Sie sich neu an.")

    def _healthcheck(self) -> bool:
        port = self.server.server_address[1]
        return (self.path == "/api/info" and self.client_address[0] == "127.0.0.1"
                and self.headers.get("Host", "").lower() in (f"127.0.0.1:{port}", f"localhost:{port}"))

    def _anmelden(self) -> None:
        n = self._laenge()
        if n is None or n > ANMELDUNG_MAX_BYTES or "Transfer-Encoding" in self.headers:
            return self._fehler(400, "Ungültige Anmeldung.")
        self._gelesen = True
        try:
            passwort = json.loads(self.rfile.read(n))["passwort"]
        except (ValueError, KeyError, TypeError, RecursionError):
            passwort = None
        if not isinstance(passwort, str):
            return self._fehler(400, "Ungültige Anmeldung.")
        # letzter Eintrag: den haengt der eigene Proxy an, davor Stehendes kann der Client erfinden
        weitergeleitet = ",".join(self.headers.get_all("X-Forwarded-For") or [])
        client = weitergeleitet.split(",")[-1].strip() or self.client_address[0]
        code = self.server.zugang.pruefe(passwort, client)
        if code == 429:
            self._sende(429, json.dumps({"fehler": "Zu viele Fehlversuche. Bitte eine Minute warten und dann "
                                                   "erneut versuchen."}).encode(),
                        "application/json; charset=utf-8", extra={"Retry-After": str(FENSTER_S)})
        elif code == 401:
            self._fehler(401, "Das Passwort ist falsch.")
        else:
            cookie = (f"{COOKIE}={self.server.zugang.neue_sitzung()}; Max-Age={SITZUNG_S}; Path=/; "
                      "HttpOnly; Secure; SameSite=Strict")
            self._sende(200, b"{}", "application/json; charset=utf-8", extra={"Set-Cookie": cookie})

    def _abmelden(self) -> None:
        # Der Server haelt keine Sitzungsliste: das Cookie wird nur im Browser geloescht (siehe Hinweis im Bericht)
        cookie = f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Strict"
        self._sende(200, b"{}", "application/json; charset=utf-8", extra={"Set-Cookie": cookie})

    def _route(self):
        """/api/jobs/<id>[/<teil>] -> (job, teil) oder None (404 gesendet)."""
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{24})(?:/([a-z.]+))?", self.path)
        v = self.server.verwaltung
        job = v.hole(m.group(1)) if m else None
        if job is None and m and not m.group(2) and self.command in ("GET", "DELETE"):
            v.wiederhole_loeschungen()
            if m.group(1) in v.offen:
                if self.command == "GET":
                    self._json(200, {"zustand": "loeschung_angefordert"})
                else:
                    self._json(202, {"geloescht": False, "text": "Löschung angefordert."})
                return None
        if job is None:
            self._fehler(404, "Unbekannt oder bereits gelöscht.")
            return None
        return job, m.group(2) or ""

    def _statische_seite(self, name: str, typ: str) -> None:
        """Statische Datei senden; im Netzbetrieb mit den eingesetzten Platzhaltern (Datenschutz, Impressum)."""
        daten = (STATIC / name).read_bytes()
        server = self.server
        if name in ("index.html", "anmeldung.html", "datenschutz.html") and server.hostname:
            text = daten.decode()
            if name == "datenschutz.html":
                text = server.datenschutzseite(text)
            else:
                links = RECHTLICHES_NETZ.replace("{impressum}", html.escape(server.impressum_url))
                text, n = RECHTLICHES.subn(lambda _: links, text)
                if name == "index.html":
                    text = ABMELDEN.sub(lambda _: ABMELDEN_NETZ, text)
                if name == "index.html" and n == 1:
                    kurz = DATENSCHUTZ_NETZ.format(host=server.hostname)
                    text, n = DATENSCHUTZ.subn(lambda _: kurz, text)
                if n != 1:
                    text = None
            if text is None:        # lieber nichts zeigen als eine falsche Zusage
                self._fehler(500, "Seite unvollständig.")
                return
            daten = text.encode()
        self._sende(200, daten, typ)

    def do_GET(self) -> None:
        self._gelesen = False
        if not self._pruefe(False):
            return
        if not self._angemeldet():
            if self.path in ANMELDESEITE:
                name, typ = ANMELDESEITE[self.path]
                return self._statische_seite(name, typ)
            if not self._healthcheck():
                return self._abweisen()
        if self.path == "/api/info":        # nur Zahlen, fuer die grobe Erwartung vor dem Start
            self._json(200, self.server.verwaltung.raten.werte)
            return
        if self.path in STATIK:
            name, typ = STATIK[self.path]
            if name == "datenschutz.html" and not self.server.hostname:
                return self._fehler(404, "Nicht vorhanden.")        # beschreibt nur den Netzbetrieb
            return self._statische_seite(name, typ)
        ziel = self._route()
        if ziel is None:
            return
        job, teil = ziel
        if teil == "":
            self._json(200, self.server.verwaltung.status(job))
            return
        erlaubt = (teil in BERICHTE and job.zustand == "fertig") or (teil == "zwischen.html" and job.zwischen is not None
                                                                    and job.zustand == "laeuft")
        if not erlaubt:
            self._fehler(404, "Nicht vorhanden.")
            return
        try:
            daten = (job.ordner / teil).read_bytes()
        except OSError:
            self._fehler(404, "Nicht vorhanden.")
            return
        if teil.endswith(".html"):
            self._sende(200, daten, "text/html; charset=utf-8", CSP_BERICHT)
        else:
            self._sende(200, daten, "application/pdf",
                        extra={"Content-Disposition": 'attachment; filename="Tremorbericht.pdf"'})

    def do_POST(self) -> None:
        self._gelesen = False
        if not self._pruefe(True):
            return
        if self.server.zugang is not None and self.path == "/anmelden":
            return self._anmelden()
        if self.server.zugang is not None and self.path == "/abmelden":
            return self._abmelden()
        if not self._angemeldet():
            return self._abweisen()
        v = self.server.verwaltung
        if self.path == "/api/jobs":
            job = v.neu()
            if job is None:
                self._fehler(503, "Zu viele offene Untersuchungen. Bitte Berichte löschen oder neu starten.")
            else:
                self._json(201, {"id": job.id})
            return
        ziel = self._route()
        if ziel is None:
            return
        job, teil = ziel
        if teil != "start":
            self._fehler(404, "Unbekannt.")
            return
        n = self._laenge()
        if n is None or n > 1000:
            self._fehler(400, "Ungültige Angaben.")
            return
        self._gelesen = True
        try:
            daten = json.loads(self.rfile.read(n))
            kennung, standbilder = daten.get("kennung", ""), daten["standbilder"]
        except (ValueError, KeyError, TypeError, AttributeError):
            self._fehler(400, "Ungültige Angaben.")
            return
        if not isinstance(kennung, str) or not KENNUNG.fullmatch(kennung) or not isinstance(standbilder, bool):
            self._fehler(400, "Kürzel: höchstens 20 Zeichen aus A–Z, a–z, 0–9, _ und -.")
            return
        with v.lock:
            if job.geloescht:
                code, text = 404, "Unbekannt oder bereits gelöscht."
            elif job.zustand != "angelegt" or job.im_upload:
                code, text = 409, "Die Untersuchung läuft bereits oder der Upload ist noch nicht fertig."
            elif not job.rollen:
                code, text = 400, "Wählen Sie mindestens ein Video aus."
            elif len(job.rollen) == 2 and filecmp.cmp(*[job.ordner / "eingang" / f"{r}_beide.{f}"
                                                        for r, f in job.rollen.items()], shallow=False):
                code, text = 400, "Beide Felder enthalten dieselbe Datei. Bitte eine Aufnahme ersetzen."
            else:
                v.starte(job, kennung, standbilder)
                code = 202
        if code == 202:
            self._json(202, v.status(job))
        else:
            self._fehler(code, text)

    def do_PUT(self) -> None:
        self._gelesen = False
        if not self._pruefe(True):
            return
        if not self._angemeldet():
            return self._abweisen()
        ziel = self._route()
        if ziel is None:
            return
        job, rolle = ziel
        fmt = self.headers.get("X-Format", "")
        n = self._laenge()
        if rolle not in ROLLEN:
            return self._fehler(404, "Unbekannte Rolle.")
        if fmt not in FORMATE:
            return self._fehler(415, "Nur MOV oder MP4.")
        if n is None or "Transfer-Encoding" in self.headers:
            return self._fehler(411, "Dateigröße fehlt.")
        if n == 0:
            return self._fehler(400, "Die Datei ist leer.")
        if n > MAX_BYTES:
            return self._fehler(413, "Die Datei ist größer als 50 MB.")
        v = self.server.verwaltung
        with v.lock:
            if job.geloescht:
                return self._fehler(404, "Unbekannt oder bereits gelöscht.")
            frei = job.zustand == "angelegt" and rolle not in job.rollen and rolle not in job.im_upload
            if frei:
                job.im_upload.add(rolle)
        if not frei:
            return self._fehler(409, "Für diese Aufnahme liegt bereits eine Datei vor.")
        self._gelesen = True
        teil = job.ordner / "eingang" / f".{rolle}.teil"      # Punktdatei: tremor.py ignoriert sie
        ok = False
        try:
            with open(teil, "xb") as fh:
                rest = n
                while rest:
                    block = self.rfile.read(min(rest, 1 << 16))
                    if not block:
                        break
                    fh.write(block)
                    rest -= len(block)
            if not rest:
                with v.lock:
                    if not job.geloescht:
                        teil.rename(job.ordner / "eingang" / f"{rolle}_beide.{fmt}")
                        job.rollen[rolle] = fmt
                        ok = True
        except OSError:
            pass
        finally:
            with v.lock:
                job.im_upload.discard(rolle)
            if not ok:
                try:
                    teil.unlink(missing_ok=True)
                except OSError:
                    pass
            if job.geloescht:           # auch nach vollstaendigem Upload: Loeschung kam waehrenddessen
                v.entferne_oder_merke(job.id, job.ordner)
            else:
                job.ablauf = max(job.ablauf, time.time() + v.angelegt_s)
        if job.geloescht:
            self._fehler(404, "Unbekannt oder bereits gelöscht.")
        elif ok:
            self._json(201, {"rolle": rolle})
        else:
            self._fehler(400, "Der Upload wurde nicht vollständig übertragen.")

    def do_DELETE(self) -> None:
        self._gelesen = False
        if not self._pruefe(True):
            return
        if not self._angemeldet():
            return self._abweisen()
        ziel = self._route()
        if ziel is None:
            return
        if ziel[1]:
            return self._fehler(404, "Unbekannt.")
        if self.server.verwaltung.loesche(ziel[0]):
            self._json(200, {"geloescht": True, "text": "Gelöscht."})
        else:
            self._json(202, {"geloescht": False, "text": "Löschung angefordert."})


def pruefe_impressum_url(url: str | None) -> str:
    if not url:
        raise RuntimeError("Netzbetrieb nur mit TREMOR_IMPRESSUM_URL (https-Adresse des Impressums)")
    if len(url) > IMPRESSUM_MAX or not IMPRESSUM_URL.fullmatch(url) or not urlsplit(url).hostname:
        raise RuntimeError("Ungültige TREMOR_IMPRESSUM_URL (nur https://, keine Leer-, Anführungs- oder Spitzklammerzeichen)")
    return url


def pruefe_hoster(hoster: str | None) -> str:
    hoster = (hoster or "").strip()
    if len(hoster) > HOSTER_MAX or any(unicodedata.category(c).startswith("C") for c in hoster):
        raise RuntimeError(f"Ungültiger TREMOR_HOSTER (höchstens {HOSTER_MAX} Zeichen, keine Steuerzeichen)")
    return hoster


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def process_request(self, request, client_address) -> None:
        # gleichzeitige Verbindungen begrenzen: bei Ueberlauf sofort schliessen statt einen Faden zu starten
        if not self._verbindungen.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._verbindungen.release()
            raise

    def process_request_thread(self, request, client_address) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._verbindungen.release()

    def __init__(self, port: int, basis: Path, schritt_funktion=pipeline, bind: str = "127.0.0.1",
                 hostname: str | None = None, max_offen: int = MAX_JOBS, passwort: str | None = None,
                 impressum_url: str | None = None, hoster: str | None = None):
        if hostname is not None and not HOSTNAME.fullmatch(hostname):
            raise RuntimeError("Ungültiger Hostname (nur der Name, ohne https:// und Port)")
        if hostname is None and bind != "127.0.0.1":
            raise RuntimeError("Andere Adressen als 127.0.0.1 nur mit --hostname (Netzbetrieb)")
        if hostname is not None and len(passwort or "") < PASSWORT_MIN:
            raise RuntimeError(f"Netzbetrieb nur mit TREMOR_PASSWORT (mindestens {PASSWORT_MIN} Zeichen)")
        if hostname is not None:
            self.impressum_url = pruefe_impressum_url(impressum_url)
            self.hoster = pruefe_hoster(hoster)
        self.hostname = hostname
        self._verbindungen = threading.BoundedSemaphore(MAX_VERBINDUNGEN)
        self.zugang = None if hostname is None else Zugang(passwort)
        self.verwaltung = None          # socketserver ruft server_close() schon, wenn der Port belegt ist
        super().__init__((bind, port), Handler)
        try:
            self.verwaltung = Verwaltung(basis, schritt_funktion, max_offen,
                                         ABLAUF_S if hostname is None else ANGELEGT_NETZ_S)
        except BaseException:
            super().server_close()
            raise

    def datenschutzseite(self, text: str) -> str | None:
        """Platzhalter {impressum}, {host}, {hoster} einsetzen (escaped, in einem Durchgang); None, wenn die Vorlage fehlt."""
        if self.hoster:
            text, n = HOSTER_BLOCK.subn(r"\1", text)
        else:
            text, n = HOSTER_BLOCK.subn("", text)
        werte = {"impressum": html.escape(self.impressum_url), "host": html.escape(self.hostname),
                 "hoster": html.escape(self.hoster)}
        if n != 1 or not {"impressum", "host"} <= set(PLATZHALTER.findall(text)):
            return None
        return PLATZHALTER.sub(lambda m: werte[m.group(1)], text)

    def handle_error(self, request, client_address) -> None:
        print(f"Verbindungsfehler ({type(sys.exc_info()[1]).__name__})", file=sys.stderr, flush=True)

    def server_close(self) -> None:
        super().server_close()
        if self.verwaltung is not None:
            self.verwaltung.beende()


def standard_basis() -> Path:
    return Path(tempfile.gettempdir()) / f"tremor-web-{os.getuid()}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Weboberfläche für die Tremoranalyse (Standard: lokal, nur 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--hostname", default=os.environ.get("TREMOR_HOSTNAME") or None,
                    help="Netzbetrieb: öffentlicher Name hinter einem TLS-Proxy (Env TREMOR_HOSTNAME)")
    ap.add_argument("--bind", default=os.environ.get("TREMOR_BIND") or "127.0.0.1",
                    help="Netzbetrieb: Bind-Adresse (Env TREMOR_BIND)")
    ap.add_argument("--max-offen", type=int, default=int(os.environ.get("TREMOR_MAX_OFFEN") or MAX_JOBS),
                    help="gleichzeitige Aufträge mit Videos (Env TREMOR_MAX_OFFEN)")
    ap.add_argument("--impressum-url", default=os.environ.get("TREMOR_IMPRESSUM_URL") or None,
                    help="Netzbetrieb, Pflicht: https-Adresse des Impressums (Env TREMOR_IMPRESSUM_URL)")
    ap.add_argument("--hoster", default=os.environ.get("TREMOR_HOSTER") or None,
                    help="Netzbetrieb, optional: Name des Hosting-Anbieters (Env TREMOR_HOSTER)")
    a = ap.parse_args(argv)
    passwort = os.environ.pop("TREMOR_PASSWORT", None)      # nicht an Unterprozesse weitergeben
    try:
        server = Server(a.port, standard_basis(), bind=a.bind, hostname=a.hostname, max_offen=a.max_offen,
                        passwort=passwort, impressum_url=a.impressum_url, hoster=a.hoster)
    except (OSError, RuntimeError) as exc:
        print(f"Start nicht möglich: {exc}", file=sys.stderr)
        return 1

    def stopp(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stopp)
    signal.signal(signal.SIGHUP, stopp)
    if a.hostname:
        print(f"Tremoranalyse im Netzbetrieb für https://{a.hostname} (Bind {a.bind}:{server.server_address[1]})", flush=True)
    else:
        print(f"Tremoranalyse: http://127.0.0.1:{server.server_address[1]}  (Beenden mit Strg+C)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
