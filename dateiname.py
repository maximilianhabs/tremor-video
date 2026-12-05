"""Dateinamen lesen: <Kuerzel>_<ruhe|halte|zeige|rauschboden>_<links|rechts|beide>.<Endung>.

Eigenes kleines Modul, damit der Parser ohne OpenCV/MediaPipe testbar ist.
"""

from __future__ import annotations

import re
from pathlib import Path

BEDINGUNGEN = ("rauschboden", "ruhe", "halte", "zeige")   # rauschboden = Referenz (ruhig aufgelegte Hand)
SEITEN = ("links", "rechts", "beide")
UNBEKANNT = "unbekannt"


def parse_dateiname(name: str | Path) -> dict:
    """Zerlegt den Dateinamen. Was fehlt oder nicht passt, wird 'unbekannt'.

    Teilweise Treffer zaehlen: 'P07_halte' ergibt Kuerzel P07, Bedingung halte,
    Seite unbekannt. Ohne jedes Schluesselwort (z. B. 'IMG_1234') ist auch das
    Kuerzel unbekannt, damit kein Kamerazaehler als Pseudonym durchgeht.
    """
    stamm = Path(name).stem
    if " " in stamm.strip():
        return _parse_freitext(stamm)
    teile = [t for t in stamm.replace("-", "_").replace(" ", "_").split("_") if t]
    klein = [t.lower() for t in teile]
    bedingung = next((t for t in klein if t in BEDINGUNGEN), UNBEKANNT)
    seite = next((t for t in klein if t in SEITEN), UNBEKANNT)
    kuerzel = UNBEKANNT
    if teile and (bedingung != UNBEKANNT or seite != UNBEKANNT) and klein[0] not in BEDINGUNGEN + SEITEN:
        kuerzel = teile[0]
    return {"kuerzel": kuerzel, "bedingung": bedingung, "seite": seite,
            "vollstaendig": UNBEKANNT not in (kuerzel, bedingung, seite)}


def _parse_freitext(stamm: str) -> dict:
    """Freier deutscher Dateiname, z. B. 'Armhalteversuch nur linke hand ansicht von oben'.

    Bedingung per Wortbestandteil (ruhe/halte/zeige). Die Hand ergibt sich aus
    'beide', 'linke', 'rechte' -- NICHT aus 'links'/'rechts', denn
    'Ansicht von links' beschreibt die Kamera, nicht die Hand.
    """
    t = stamm.lower()
    bedingung = next((b for b in BEDINGUNGEN if b in t), UNBEKANNT)
    if "beide" in t:
        seite = "beide"
    elif re.search(r"\blinke[nrs]?\b", t):
        seite = "links"
    elif re.search(r"\brechte[nrs]?\b", t):
        seite = "rechts"
    else:
        seite = UNBEKANNT
    m = re.search(r"ansicht\s+(.+)$", t)
    ansicht = m.group(1).strip() if m else UNBEKANNT
    return {"kuerzel": UNBEKANNT, "bedingung": bedingung, "seite": seite,
            "ansicht": ansicht, "vollstaendig": False}
