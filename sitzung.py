"""Aufnahmen eindeutig ihren Ergebnissen zuordnen (Inhaltshash statt Dateiname)."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from pathlib import Path


def nfc(name: str) -> str:
    """Einheitliche Unicode-Form: macOS liefert Umlaute in Dateinamen teils zerlegt (NFD)."""
    return unicodedata.normalize("NFC", name)


def sha256_datei(pfad: Path) -> str:
    h = hashlib.sha256()
    with open(pfad, "rb") as fh:
        while block := fh.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def _kennwerte(ordner: Path) -> dict | None:
    try:
        return json.loads((ordner / "kennwerte.json").read_text())
    except (OSError, ValueError):
        return None


def _hash(kenn: dict | None) -> str | None:
    return ((kenn or {}).get("quelle") or {}).get("sha256")


def _passt(kenn: dict, video: Path) -> bool:
    """Altbestand: Bildzahl, Groesse und Dauer muessen zum Original passen (kein Beweis, nur Ausschluss)."""
    import dekodieren
    try:
        info = dekodieren.untersuche(video)
        v = kenn["video"]
        return (v["n_bilder"], v["breite"], v["hoehe"]) == (info.n_bilder, info.breite, info.hoehe) \
            and abs(v["dauer_s"] - info.dauer_s) < 0.01
    except (KeyError, TypeError, dekodieren.DekodierFehler):
        return False


def ergebnis_name(wurzel: Path, video: Path, sha: str, belegt=()) -> str:
    """Ordnername unter ergebnisse/: <stamm>, sonst <stamm>_2, _3 ...

    Ein Ordner mit Kennwerten eines anderen (oder unbekannten) Originals wird nie
    ueberschrieben. `belegt`: im selben Lauf schon vergebene Namen.
    """
    belegt = {b.casefold() for b in belegt}      # macOS: Gross/Klein ist derselbe Ordner
    for i in range(1, 10_000):
        name = video.stem if i == 1 else f"{video.stem}_{i}"
        if name.casefold() in belegt:
            continue
        ordner = Path(wurzel) / "ergebnisse" / name
        if not (ordner / "kennwerte.json").exists() or _hash(_kennwerte(ordner)) == sha:
            return name
    raise RuntimeError(f"Kein freier Ergebnisordner für {video.name}")


def finde_ergebnis(wurzel: Path, video: Path, sha: str) -> tuple[Path, bool] | None:
    """(Ergebnisordner, geprueft). Altbestand ohne Pruefsumme: <stamm>, geprueft=False."""
    basis = Path(wurzel) / "ergebnisse"
    treffer = [p.parent for p in basis.glob("*/kennwerte.json") if _hash(_kennwerte(p.parent)) == sha]
    if treffer:
        treffer.sort(key=lambda o: (nfc(o.name) != nfc(video.stem), -(o / "kennwerte.json").stat().st_mtime))
        return treffer[0], True
    stamm = nfc(video.stem)
    ordner = next((o for o in sorted(basis.iterdir()) if o.is_dir() and nfc(o.name) == stamm), None) \
        if basis.is_dir() else None
    alt = _kennwerte(ordner) if ordner else None
    if alt is not None and _hash(alt) is None and nfc(alt.get("datei") or "") == nfc(video.name) \
            and _passt(alt, video):
        return ordner, False
    return None
