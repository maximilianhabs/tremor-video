from dateiname import parse_dateiname


def test_vollstaendig():
    r = parse_dateiname("P07_halte_beide.mov")
    assert (r["kuerzel"], r["bedingung"], r["seite"]) == ("P07", "halte", "beide")
    assert r["vollstaendig"]


def test_grossschreibung_und_endung():
    r = parse_dateiname("/x/y/p01_RUHE_Links.MOV")
    assert (r["kuerzel"], r["bedingung"], r["seite"]) == ("p01", "ruhe", "links")


def test_zeige_rechts_mit_suffix():
    r = parse_dateiname("A3_zeige_rechts_2.mp4")
    assert (r["bedingung"], r["seite"]) == ("zeige", "rechts")


def test_unbekannt():
    r = parse_dateiname("IMG_1234.MOV")
    assert (r["kuerzel"], r["bedingung"], r["seite"]) == ("unbekannt",) * 3
    assert not r["vollstaendig"]


def test_teilweise():
    r = parse_dateiname("P07_halte.mov")
    assert (r["kuerzel"], r["bedingung"], r["seite"]) == ("P07", "halte", "unbekannt")


def test_freitext_ansicht_ist_nicht_seite():
    r = parse_dateiname("Armhalteversuch nur linke hand ansicht von oben vorne.MOV")
    assert (r["bedingung"], r["seite"], r["ansicht"]) == ("halte", "links", "von oben vorne")
    r = parse_dateiname("ruheposition auf den oberschenkeln beide hände ansicht von links.MOV")
    assert (r["bedingung"], r["seite"], r["ansicht"]) == ("ruhe", "beide", "von links")
