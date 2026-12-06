"""Messbericht: Frequenzvariabilitaet an synthetischen Signalen mit bekannter Antwort (kein Video)."""
import numpy as np
import pytest

import analyse as an
import befundbericht as bb

FS = 120.0


def _kurve(y, dauer=10.0, seed=3, rausch=0.3):
    t = np.arange(int(dauer * FS)) / FS
    rng = np.random.default_rng(seed)
    y = y(t) + rausch * rng.standard_normal(len(t))
    xy = np.column_stack([y, 0.5 * y]) + [300.0, 500.0]
    r = an.analysiere_signal(t, xy, handlaenge_px=800.0)
    return r["kennwerte"], r["kurven"]


def test_konstante_frequenz_ist_frequenzstarr():
    kenn, kurve = _kurve(lambda t: 3.0 * np.sin(2 * np.pi * 8.0 * t))
    v = bb.frequenzverlauf(kurve, kenn["f0_hz"])
    assert v["median"] == pytest.approx(8.0, abs=0.1)
    assert v["sd"] < bb.STARR_SD_HZ
    assert v["anteil_klar"] > 0.9
    assert bb.kategorie(v["sd"], kenn["histogramm"]["variationskoeffizient"]) == "frequenzstarr"


def test_chirp_wird_als_variabel_erkannt_und_verfolgt():
    """Linear 6 -> 10 Hz in 10 s: Verlauf folgt der Frequenz, SD ~ 4/sqrt(12) = 1,15 Hz."""
    phase = lambda t: 2 * np.pi * (6.0 * t + 0.2 * t ** 2)           # f(t) = 6 + 0,4 t
    kenn, kurve = _kurve(lambda t: 3.0 * np.sin(phase(t)))
    v = bb.frequenzverlauf(kurve, 8.0)
    ok = ~np.isnan(v["f"])
    soll = 6.0 + 0.4 * v["t"][ok]
    assert np.median(np.abs(v["f"][ok] - soll)) < 0.25
    assert v["sd"] > bb.VARIABEL_SD_HZ
    assert bb.kategorie(v["sd"], 0.05) == "variabel"


def test_reines_rauschen_hat_keinen_klaren_verlauf():
    t = np.arange(int(10 * FS)) / FS
    rng = np.random.default_rng(5)
    xy = np.column_stack([rng.standard_normal(len(t)), rng.standard_normal(len(t))]) * 2 + [300.0, 500.0]
    r = an.analysiere_signal(t, xy, handlaenge_px=800.0)
    v = bb.frequenzverlauf(r["kurven"], r["kennwerte"]["f0_hz"])
    assert v is None or v["anteil_klar"] < 0.2


def test_halbwertsbreite_untergrenze_und_breiter_gipfel():
    _, schmal = _kurve(lambda t: 3.0 * np.sin(2 * np.pi * 8.0 * t))
    breit_y = lambda t: 3.0 * np.sin(2 * np.pi * (8.0 * t + 0.5 * np.sin(2 * np.pi * 0.7 * t) / 0.7 * 0.35))
    _, breit = _kurve(breit_y)
    fw_schmal = bb.halbwertsbreite(schmal, 8.0)
    fw_breit = bb.halbwertsbreite(breit, 8.0)
    assert 0.25 < fw_schmal < 0.7          # 4-s-Hann-Fenster: ca. 0,36 Hz
    assert fw_breit is None or fw_breit > fw_schmal


@pytest.mark.parametrize("sd,vk,erwartet", [(0.2, 0.05, "frequenzstarr"), (0.2, 0.12, "mäßig variabel"),
                                            (0.5, 0.05, "mäßig variabel"), (0.8, 0.05, "variabel"),
                                            (0.2, 0.25, "variabel"), (None, 0.1, None)])
def test_kategorie_schwellen(sd, vk, erwartet):
    assert bb.kategorie(sd, vk) == erwartet


# --- Kurzergebnis: nur Beobachtetes ------------------------------------------------------------------
from types import SimpleNamespace as NS


def _k(seite, peak, bed="halte", tremor=True):
    return NS(seite=seite, tremor=tremor, peak=peak if tremor else None, fmed=peak, sd=0.4, vk=0.13, snr=20.0,
              kategorie="mäßig variabel", amp=1.0, qualitaet="gut", qualitaet_text="",
              aufnahme=NS(buchstabe="A", bedingung_text="Halten" if bed == "halte" else "Ruhe"))


def _haupt(*kacheln):
    h = {}
    for bed, k in kacheln:
        h.setdefault((bed, k.seite), []).append(k)
    return h


@pytest.mark.parametrize("peak", [3.2, 5.5, 8.0, 18.0])
@pytest.mark.parametrize("kompakt", [False, True])
def test_kurzbefund_nennt_messwert_ohne_einordnung(peak, kompakt):
    text = " ".join(bb.kurzbefund(_haupt(("halte", _k("links", peak))), kompakt=kompakt))
    assert bb.de(peak) + " Hz" in text
    for wort in ("Einordnung", "essentiell", "physiologisch", "Parkinson", "medikament", "funktionell"):
        assert wort.lower() not in text.lower()


def test_kritische_qualitaet_ist_nicht_beurteilbar():
    k = _k("links", 7.9)
    k.qualitaet, k.qualitaet_text = "kritisch", "x"
    text = " ".join(bb.kurzbefund(_haupt(("halte", k))))
    assert "technisch nicht beurteilbar" in text and "Hz" not in text


def _form(praefix):
    return next(f for f in bb.FORMEN if f.name.startswith(praefix))


def test_referenzband_und_tabellenzeile_medikamentoes():
    f = _form("Medikamentös")
    assert f.kern == (5, 12) and f.rand is None and f.unscharf is True and "substanzabhängig" in f.karte
    assert "dosisabhängig" in f.auftreten and "Einzelsubstanz" in f.auftreten and "Medikamentenanamnese" in f.stabilitaet


def test_kern_und_randbereiche_nach_vorgabe():
    erwartet = {"Parkinson": ((4, 6), (4, 7)), "Essentiell": ((5, 9), (4, 12)), "Funktionell": ((4, 7), (6, 11)),
                "Gesteigert": ((8, 12), None), "Lithium": ((8, 12), None), "Dyston": ((3, 7), None),
                "Neuropathisch": ((3, 6), (2.8, 6.5)), "Zerebellär": ((3, 4), (2, 5)), "Holmes": ((2, 4), (2, 5)),
                "Orthostatisch": ((13, 18), None)}
    for name, (kern, rand) in erwartet.items():
        f = _form(name)
        assert (f.kern, f.rand) == (kern, rand), name
        if rand:       # Randbereich ueberlappt den Kern (funktionell: Literatur 6–11 liegt teils darueber)
            lit = "–".join(f"{g:g}".replace(".", ",") for g in rand)
            assert rand[0] < kern[1] and kern[0] < rand[1] and f"Lit. {lit}" in f.karte, name
    namen = [f.name for f in bb.FORMEN]
    lith = _form("Lithium")
    assert lith.unterzeile and namen.index(lith.name) == namen.index(_form("Medikamentös").name) + 1


def test_quellen_vollstaendig():
    text = " ".join(bb.QUELLEN)
    for teil in ("Bhatia", "Vial", "Morgan", "Çakmaklı", "10.1002/mds.27121", "10.7916/D8FJ2V9Q", "10.29399/npa.27378",
                 "10.5334/tohm.115", "10.4137/JCNSD.S6561", "10.1093/brain/119.3.789", "10.1136/jnnp-2012-303013",
                 "10.1111/ene.15693"):
        assert teil in text, teil


def test_jede_genannte_quelle_steht_in_quellen():
    """Jede in Bandtexten oder Kartenherkunft genannte Arbeit steht in QUELLEN (jede Grenze nennt ihre Herkunft)."""
    import re
    quellen = " ".join(bb.QUELLEN)
    texte = " ".join([bb.KARTE_HERKUNFT] + [f.frequenz + " " + f.auftreten + " " + f.stabilitaet for f in bb.FORMEN])
    for autor in set(re.findall(r"([A-ZÇ][a-zçı]+)(?: et al\.| & [A-Z][a-z]+(?: [A-Z][a-z]+)?) \d{4}", texte)):
        assert autor in quellen, autor


def test_kompakter_kurzbefund_ist_kuerzer():
    h = _haupt(("halte", _k("links", 7.9)), ("halte", _k("rechts", 8.7)), ("ruhe", _k("rechts", 8.2, bed="ruhe")))
    for liste in h.values():
        liste[0].qualitaet, liste[0].qualitaet_text = "warnung", "Kamera nicht ruhig"
    assert sum(map(len, bb.kurzbefund(h, kompakt=True))) < sum(map(len, bb.kurzbefund(h)))


def test_pdf_ohne_chrome_meldet_sauber(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(bb, "CHROME_PFADE", ())
    monkeypatch.setattr(bb, "chrome_finden", lambda: None)
    assert bb.html_zu_pdf("<html></html>", tmp_path / "x.pdf") == 2
    assert "Chrome nicht gefunden" in capsys.readouterr().err
    assert not (tmp_path / "x.pdf").exists()


# --- Einzelaufnahmen: fehlende Bedingung nie wie unauffaellig --------------------------------------

@pytest.mark.parametrize("da,fehlt", [("ruhe", "Halten"), ("halte", "Ruhe")])
def test_fehlende_bedingung_heisst_nicht_aufgenommen(da, fehlt):
    kacheln, saetze = bb.luecken([NS(bedingung=da)])
    assert kacheln == {} and saetze == [f"{fehlt}: nicht aufgenommen."]


def test_gescheitert_und_ausstehend_sind_nicht_nicht_aufgenommen():
    for kw, text in (({"nicht_ausgewertet": ["halte"]}, "aufgenommen, aber nicht auswertbar"),
                     ({"ausstehend": ["halte"]}, "noch nicht ausgewertet")):
        kacheln, saetze = bb.luecken([NS(bedingung="ruhe")], **kw)
        assert set(kacheln.values()) == {text} and saetze == [f"Halten: {text}."]


def test_unbekannte_bedingung_behauptet_nichts():
    assert bb.luecken([NS(bedingung="unbekannt")]) == ({}, [])


def test_seitenvergleich_nennt_nur_vorhandene_vergleiche():
    links, rechts = _k("links", 8.0, "ruhe"), _k("rechts", 8.0, "ruhe")
    rechts.aufnahme = links.aufnahme
    _, aussage = bb.vergleichs_paare(_haupt(("ruhe", links), ("ruhe", rechts)))
    assert aussage.startswith("Zwischen Seiten unterscheidet")


def test_seitenpaar_nur_aus_derselben_aufnahme():
    a, b = (NS(buchstabe=x, bedingung_text="Halten") for x in "AB")
    kacheln = {}
    for name, seite, aufnahme in (("al", "links", a), ("ar", "rechts", a), ("bl", "links", b), ("br", "rechts", b)):
        k = _k(seite, 8.0, tremor=name != "al")
        k.aufnahme = aufnahme
        kacheln[name] = k
    paare, _ = bb.vergleichs_paare(_haupt(*(("halte", k) for k in kacheln.values())))
    assert [(x, y) for _, x, y in paare] == [(kacheln["bl"], kacheln["br"])]
    assert "Aufnahme B" in paare[0][0]
    kacheln["br"].sd = None                                  # ohne Verlauf kein Paar
    assert bb.vergleichs_paare(_haupt(*(("halte", k) for k in kacheln.values())))[0] == []


# --- CSP im Bericht ---------------------------------------------------------------------------------
def test_bericht_traegt_csp_und_laedt_nichts_von_aussen():
    import inspect
    import re
    from datetime import datetime
    from pathlib import Path
    a = NS(buchstabe="A", datum=datetime(2026, 1, 2))
    text = bb.erzeuge_leer([a], "P07")
    assert bb.CSP_META in text and text.index(bb.CSP_META) < text.index("<style>")
    assert "default-src 'none'" in bb.CSP_META and "img-src data:" in bb.CSP_META
    assert "script-src" not in bb.CSP_META and "<script" not in text
    assert not re.findall(r"""(?:src|href)\s*=\s*["']?(?:file:|https?:)""", text)
    assert "url(" not in bb.CSS and "@import" not in bb.CSS
    for f in (bb.erzeuge_html, bb.erzeuge_kompakt_html):          # alle drei Kopfzeilen setzen das meta
        assert "{CSP_META}" in inspect.getsource(f)


# --- fuehrender Finger je Kachel -------------------------------------------------------------
def _sig(name, klar=True, amp=None, snr=None, verlauf=True):
    return bb.Signal(name=name, kenn={} if snr is None else {"snr_db": snr}, kurve=None, klar=klar,
                     verlauf={"f": np.array([8.0])} if verlauf else None, amplitude=amp)


def _kachel_sig(**kw):
    """Kachel mit Signalen aus {name: Signal}; fehlende Namen = Signal ohne klaren Gipfel."""
    signale = {n: kw.get(n) or _sig(n, klar=False, verlauf=False) for n in bb.SIGNALE}
    return NS(signale=signale)


def test_fuehrend_daumen_mit_groesserer_amplitude_schlaegt_klaren_zeigefinger():
    k = _kachel_sig(Daumen=_sig("Daumen", amp=1.4, snr=12), Zeigefinger=_sig("Zeigefinger", amp=0.6, snr=25))
    assert bb.lead_signal(k).name == "Daumen"
    assert bb.lead_finger(k) == "Daumen"


def test_fuehrend_gleichstand_entscheidet_snr_auch_bei_fehlender_amplitude():
    k = _kachel_sig(Daumen=_sig("Daumen", amp=0.8, snr=11), Mittelfinger=_sig("Mittelfinger", amp=0.8, snr=18))
    assert bb.lead_signal(k).name == "Mittelfinger"
    k = _kachel_sig(Ringfinger=_sig("Ringfinger", amp=None, snr=14), Zeigefinger=_sig("Zeigefinger", amp=0, snr=20))
    assert bb.lead_signal(k).name == "Zeigefinger"


def test_fuehrend_ohne_klaren_finger_ist_none_und_platzhalter_zeigefinger():
    k = _kachel_sig(Daumen=_sig("Daumen", klar=False, amp=3.0), Zeigefinger=_sig("Zeigefinger", amp=1.0, verlauf=False))
    assert bb.lead_signal(k) is None
    assert bb.lead_finger(k) == "Zeigefinger"


def test_fuehrend_zaehlt_nur_finger_nicht_die_hand():
    k = _kachel_sig(Hand=_sig("Hand", amp=9.0, snr=30))
    assert bb.lead_signal(k) is None
    k.signale["Kleiner Finger"] = _sig("Kleiner Finger", amp=0.2)
    assert bb.lead_signal(k).name == "Kleiner Finger"


def test_amplitude_rangfolge_nur_klare_finger_absteigend():
    k = _kachel_sig(Daumen=_sig("Daumen", amp=1.25), Zeigefinger=_sig("Zeigefinger", amp=0.6),
                    Ringfinger=_sig("Ringfinger", klar=False, amp=5.0))
    assert bb.amplitude_rangfolge(k) == "Daumen 1,25 > Zeigefinger 0,60"
