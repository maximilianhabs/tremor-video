<div align="center">

# tremor-video

**Tremor frequency analysis from 120 fps smartphone video**

[![Tests](https://github.com/maximilianhabs/tremor-video/actions/workflows/test.yml/badge.svg)](https://github.com/maximilianhabs/tremor-video/actions/workflows/test.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Research tool, not a medical device](https://img.shields.io/badge/research%20tool-not%20a%20medical%20device-orange.svg)](docs/GRENZEN.md)
[![Documentation: German](https://img.shields.io/badge/docs-Deutsch-lightgrey.svg)](#tremor-video-deutsch)

<img src="docs/abbildungen/hand_bahn_foto.jpg" alt="Arm-holding trial, both hands: video frame with hand skeleton and index fingertip path (magnified 10x), plus the power spectrum with a peak at 7.9 Hz, 15.9 dB above the 1/f background" width="100%">

</div>

## In short (English)

- **What it does.** Hand landmarks from MediaPipe are tracked in 120 fps smartphone video. The pipeline computes the power spectrum with a 1/f background, the peak prominence above that background, the signal-to-noise ratio and the frequency variability over time, and writes an A4 measurement report (HTML and compact PDF).
- **Who it is for.** Research and teaching. Analysis runs locally and offline.
- **What it is not.** Not a medical device, no diagnosis. The thresholds are provisional working limits derived from 3 videos of one person.
- **External check.** On the published Kiel reference data (20 tremor patients, 120 fps iPhone video with synchronous optical motion capture and IMU; Wolke et al., *Sci Rep* 2025) every frequency reported with a clear peak (15 of 20 recordings) agreed with motion capture within ±0.5 Hz: mean absolute error 0.13 Hz, ICC(2,1) 0.96, Lin's CCC 0.96. Details: [`docs/VALIDIERUNG.md`](docs/VALIDIERUNG.md).
- **Metronome self-test.** With an audible metronome as audio reference, the full chain (video, own hand tracking, analysis) hits 3.33 Hz and 3.00 Hz. The test first exposed a gap (3.00 Hz reported as its 6 Hz harmonic); the peak search now starts at 2 Hz, with ≥ 6 dB prominence required below 3 Hz.
- **Quickstart.**

  ```
  make venv                  # .venv with Python 3.13 (3.11 or newer), versions from requirements.lock
  make modell                # download models/hand_landmarker.task (SHA-256 checked)
  .venv/bin/python tremor.py --datei video.mov --ausgabe <output-folder>
  make test                  # synthetic signals, no video or model needed
  ```

  `ffmpeg` and `ffprobe` must be on the `PATH`.
- **Language.** The documentation below is in German; an English translation is planned.

## tremor-video (Deutsch)

Misst Frequenzen von Hand- und Fingertremor aus Smartphone-Videos mit 120 Bildern/s: Je Hand und Finger entstehen Hauptfrequenz, Nebenfrequenzen, Spektrum, Zyklushistogramm und Spektrogramm. Die Analyse läuft lokal und offline; optional gibt es einen selbst betriebenen Serverbetrieb (`web/deploy/`), bei dem Videos hochgeladen und nach der Verarbeitung gelöscht werden. Die Pipeline (`tremor.py`) speichert keine Einzelbilder, nur abgeleitete Daten; der Messbericht enthält standardmäßig keine Fotos (nur mit `--standbilder` zugeschnittene Standbilder).

> **Zweck und Grenzen.** Experimentelles Forschungswerkzeug für Forschung und Lehre, kein Medizinprodukt, keine Diagnose. Es misst
> Bewegungsfrequenzen in Videos und ordnet sie nicht als Befund ein. Die Schwellen sind vorläufige Arbeitsgrenzen aus
> drei Videos einer Person. Bekannte Grenzen: [`docs/GRENZEN.md`](docs/GRENZEN.md). Konzept: [`docs/KONZEPT.md`](docs/KONZEPT.md).

Die Videos (HEVC/Dolby Vision, Hochformat, bisher iPhone 17 Pro) liegen **außerhalb dieses Repos**, standardmäßig in
`~/Tremor` (`eingang/`, `ergebnisse/`). Landmarken und Kennwerte sind Gesundheitsdaten; die Verantwortung für ihren
Schutz liegt bei den Anwendenden.

### Inhalt

- [Beispiel](#beispiel)
- [Installation](#installation)
- [Start](#start)
- [Lokale Weboberfläche](#lokale-weboberfläche)
- [Wie es funktioniert](#wie-es-funktioniert)
- [Methodik der Analyse](#methodik-der-analyse)
- [Messbericht](#messbericht)
- [Geschwindigkeit](#geschwindigkeit)
- [Validierung an externen Referenzdaten](#validierung-an-externen-referenzdaten)
- [Status je Funktion](#status-je-funktion)
- [Fragen, die eine Gutachterin stellen würde](#fragen-die-eine-gutachterin-stellen-würde)
- [Bewusst nicht enthalten](#bewusst-nicht-enthalten)
- [Datenschutz](#datenschutz)
- [KI-Nutzung](#ki-nutzung)
- [Zitieren](#zitieren)
- [Lizenz](#lizenz)
- [Grenzen](#grenzen)

## Beispiel

Eigene Beispielaufnahme des Autors, mit Einwilligung veröffentlicht; nur Messwerte und Grafiken, keine Videos oder Rohdaten.

| Ruhe / Rest | Halten / Posture |
|:---:|:---:|
| <img src="docs/abbildungen/haende_ruhe_foto.jpg" alt="Hände in Ruhe: Videobild mit Handskelett (hands at rest, video frame with skeleton)" width="100%"> | <img src="docs/abbildungen/haende_halten_foto.jpg" alt="Hände im Armhalteversuch: Videobild mit Handskelett (arms held forward, video frame with skeleton)" width="100%"> |
| Ruhe: Hände aufgelegt, Videobild mit Handskelett.<br>Rest: hands supported, video frame with skeleton. | Halten: Arme nach vorn, Videobild mit Handskelett.<br>Posture: arms held forward, video frame with skeleton. |

**Spektrum, Frequenzverlauf und Fingerspitzenverlauf.** Halteversuch, linke Hand, Ringfingerspitze. Links das Leistungsspektrum mit dem 1/f-Hintergrund (Gipfel 7,9 Hz, 15,9 dB darüber), rechts oben der Frequenzverlauf f(t) (Median 8,1 Hz, SD 0,58 Hz), rechts unten die Fingerspitzenbewegung über 2 s.

<img src="docs/abbildungen/spektrum_verlauf.png" alt="Power spectrum, frequency over time (median 8.1 Hz, SD 0.58 Hz) and 2 s of fingertip motion" width="100%">

**Tremorkarte.** Die gemessenen Gipfel (Ruhe rechts 8,2 Hz, Halten links 7,9 Hz, Halten rechts 8,7 Hz, Halten nur links 7,9 Hz; Ruhe links ohne klaren Gipfel) vor den Referenzbändern der Literatur.

<img src="docs/abbildungen/tremorkarte.png" alt="Tremor map: measured peaks in four conditions plotted against reference frequency bands" width="100%">

*Orientierung, kein Befund; Bänder überlappen; 7,9 Hz liegt in mehreren Bändern.*

<details>
<summary>Skelettfassungen ohne Videobild</summary>

| | |
|:---:|:---:|
| <img src="docs/abbildungen/haende_ruhe.png" alt="Handskelett in Ruhe (hand skeleton, rest)" width="100%"> | <img src="docs/abbildungen/haende_halten.png" alt="Handskelett beim Halten (hand skeleton, posture)" width="100%"> |

<img src="docs/abbildungen/hand_bahn.png" alt="Handskelett mit Zeigefingerbahn (10-fach vergrößert) und Leistungsspektrum (hand skeleton with index fingertip path, magnified 10x, and power spectrum)" width="100%">

</details>

## Installation

- `ffmpeg` und `ffprobe` müssen im `PATH` liegen (z. B. `brew install ffmpeg`).
- `make venv` legt `.venv` mit Python 3.13 an und installiert die Versionen aus `requirements.lock`
  (anderer Interpreter: `make venv PYTHON=python3.12`, mindestens 3.11).
- `make modell` lädt `models/hand_landmarker.task` (SHA-256 geprüft; einziger Netzzugriff, nur beim Einrichten).
- `make test` führt die Tests aus (`.venv/bin/python -m pytest`; synthetische Signale, kein Video und kein Modell nötig).
  `.venv/` und `models/` sind lokal und nicht im Repo.
- Optional: Google Chrome oder Chromium für die kompakte PDF-Fassung des Messberichts.

## Start

```
.venv/bin/python tremor.py <pipeline-ordner>                      # alle Videos in <ordner>/eingang/
.venv/bin/python tremor.py --datei video.mov --ausgabe <ordner>   # Einzeldatei, ohne Verschieben
```

Optionen:

- `--referenz`: Aufnahme als Rauschboden-Referenz markieren (s. [Messrezepte](#messrezepte)); auch Dateiname mit „rauschboden“.
- `--kamera rueck|front`: Standard `rueck`; Links/Rechts der MediaPipe-Beschriftung wird übernommen, an einem Video geprüft; `front` tauscht.
- `--max-breite N`: Bilder verkleinern.

Anforderungen an die Videos: mindestens 100 Bilder/s (empfohlen 1080p mit 120), je 10 Sekunden in Echtzeit, MOV oder
MP4, unbearbeitetes Original. Zu niedrige Bildraten werden schon bei der Vorprüfung abgelehnt. Ablauf für Aufnahmen:
[`docs/AUFNAHMEPROTOKOLL.md`](docs/AUFNAHMEPROTOKOLL.md).

**Ordner**

```
<pipeline-ordner>/
  eingang/              Videos ablegen (.mov/.mp4)
  verarbeitet/          Original wandert nach Erfolg hierher (unverändert)
  ergebnisse/<video>/   kennwerte.json, landmarken.csv, kamerabahn.csv, bericht.html
  uebersicht.csv        je Video x Hand x Signal eine Zeile (wird je Video ersetzt)
```

**Dateinamen:** `<Kürzel>_<ruhe|halte|zeige|rauschboden>_<links|rechts|beide>.mov`, z. B. `P07_halte_beide.mov`
(Pseudonym, kein Name). Abweichungen werden ausgewertet und als „unbekannt“ geführt.

## Lokale Weboberfläche

```
make web        # http://127.0.0.1:8765   (anderer Port: .venv/bin/python web/server.py --port 8800)
```

Ruheaufnahme und/oder Armhalteversuch auswählen, Bericht als PDF herunterladen oder als HTML ansehen. Die Ergebnisseite
nennt je Aufnahme und Hand die Messqualität (wie im Bericht) und bietet bei Problemen das Ersetzen dieser Aufnahme an. Ein Video genügt;
zwei werden nacheinander und einzeln ausgewertet (nach dem ersten gibt es einen Zwischenbericht). Die Seite zeigt Schritte,
Bildfortschritt und eine geschätzte Restzeit (Erfahrungswerte: nur Zahlen in `raten.json`). Handfotos sind wie in der CLI nicht
vorausgewählt. Für das PDF ist Google Chrome nötig.

- **Netz und Zugriff:** Der Server bindet standardmäßig nur `127.0.0.1` (keine Anmeldung, kein TLS); der Netzbetrieb mit
  Anmeldung ist nur über `web/deploy/` vorgesehen (Passwortanmeldung).
- **Daten:** Je Auftrag ein Arbeitsordner unter dem System-Temp; nach der Auswertung bleiben nur `bericht.pdf` und
  `bericht.html`, höchstens 1 Stunde. Beim Beenden und beim nächsten Start wird alles gelöscht. Höchstens 50 MB
  je Datei, eine Analyse zur Zeit.
- **Ersetzen und Löschen:** „Ersetzen“ löscht den bisherigen Bericht erst, wenn eine gültige neue Datei gewählt ist. „Gelöscht“ erscheint erst,
  wenn der Arbeitsordner wirklich entfernt ist, sonst „Löschung angefordert“.
- **Smartphones:** Es gibt eine schmale Ansicht, einen Hinweis für iPhone/iPad, Wachhalten des Bildschirms und „PDF
  teilen oder sichern“. **Auf keinem echten Gerät erprobt**; vom Telefon aus ist der lokale Server ohnehin nicht
  erreichbar.
- **Sicherheit des Serverbetriebs:** Ein internes Sicherheitsreview (Dezember 2026) fand keine kritischen Befunde; die
  Korrekturen (Anmeldebremse, Verbindungsgrenze, Abmelden, Content-Security-Policy im Bericht) sind umgesetzt. Ein externes
  Audit gibt es nicht; der Betrieb bleibt ein Prototyp mit gemeinsamem Passwort (siehe [Datenschutz](#datenschutz)).
- **Dateien:** `web/server.py` (Server, nur Standardbibliothek), `web/qualitaet.py` (Vorprüfung und Qualitätsampel),
  `web/static/` (Seite, Anmeldeseite für den Serverbetrieb und Piktogramme). Tests: `tests/test_web.py`,
  `tests/web_ui_test.js` (braucht Node, sonst übersprungen).

## Wie es funktioniert

```mermaid
flowchart LR
    A[Video] --> B["Dekodieren<br/>(ffmpeg)"]
    B --> C["Handpunkte<br/>(MediaPipe)"]
    C --> D[Kamerakompensation]
    D --> E["Spektrum, 1/f-Hintergrund,<br/>Überhöhung"]
    E --> F[Messbericht]
```

Module: `dekodieren.py` (ffprobe/ffmpeg, echte Zeitstempel) · `tracking.py` (MediaPipe) ·
`kamera.py` (Hintergrundbewegung, läuft im selben Dekodierdurchlauf) ·
`analyse.py` (numerisch, ohne Video) · `bericht.py` (JSON/CSV/HTML) ·
`dateiname.py` · `tremor.py` (CLI) · `befundbericht.py` (Messbericht, s. [Messbericht](#messbericht)).

## Methodik der Analyse

**1/f-Hintergrund statt höchstem Punkt.** Armschwanken liefert ein 1/f-artiges Spektrum, das zum
unteren Bandrand ansteigt; der höchste Punkt lag deshalb oft bei 3 Hz (Auslauf), der echte
Tremorgipfel bei ~8 Hz kam nur als Nebenfrequenz. Jetzt wird im Welch-Spektrum
(leicht geglättet, 0,5 Hz Boxcar) ein Hintergrund log10 P = a − b·log10 f über 2–25 Hz robust
gefittet (iterativ, Gipfel > 1,5 robuste Sigma ausgeschlossen, Gewicht 1/f; Fallback:
konstanter Median-Hintergrund, z. B. bei rauschfreien Sinus-Signalen). f0 = Frequenz des lokalen
Maximums mit der größten Überhöhung P/Hintergrund in 2–25 Hz (Frequenz im feineren Periodogramm
verfeinert); unter 3 Hz zählt ein Gipfel nur ab 6 dB Überhöhung, damit Armschwanken nicht als
Tremor gilt. Überhöhung über 40 dB wird als „gesättigt“ behandelt, dort entscheidet die Leistung.
Kennwerte: `ueberhoehung_db`, `hintergrund_exponent`, `f0_roh_hz` (alter Argmax, nur zum
Vergleich). Unter 6 dB: Warnung „kein klarer Tremorgipfel“, keine Nebenfrequenzen. Nebenfrequenzen
brauchen ≥ 6 dB Überhöhung, ≥ 10 % Leistung des Hauptgipfels und 5 % Prominenz.
Zufallsspitzen im reinen Rauschen erreichen bei 10 s Signal gelegentlich > 6 dB (an 8 weißen
Rauschläufen: 1 von 8); die Warnung ist deshalb ein Hinweis, kein Test.

**Kamerabewegung** (`kamera.py`). Lucas-Kanade auf Hintergrundmerkmalen (verkleinertes Graubild,
540 px Breite), Maske = Bild ohne Handboxen (Rand 15 % der Bildbreite), Merkmale neu bei < 40 oder
alle ~1 s. Je Bild Translation (Median) und Ähnlichkeitstransformation (RANSAC); die
Ähnlichkeit wird gewählt, wenn sie in ≥ 90 % der Bilder plausibel war (Drehung < 0,01 rad,
Skalierung < 1 %), sonst Translation. Das „Hand“-Signal ist die Handmitte, über die
Transformation in Bild 0 zurückgerechnet; Fingersignale (Spitze − Handmitte) bleiben unverändert.
Kennwerte: Kamera-RMS 3–25 Hz, Spannweite, Kamera-f0 (`kamera_bewegung` in `kennwerte.json`, Panel im
Bericht, `kamerabahn.csv`). Warnung am „Hand“-Signal, wenn Kamera-RMS > 30 % des Hand-RMS im Band
(„Kamera nicht ruhig, Hand-Werte unsicher“). **Der Hintergrund kann den Körper der Person
enthalten** (Schulter, Rumpf, Atmung): dessen Eigenbewegung steckt dann in der Kamerabahn und
wird vom Hand-Signal abgezogen.

**Ausreißer.** Je Bahn vor der Analyse: Sprung zum letzten guten Bild > 3 % Handlänge (bei 120 fps
nicht physiologisch) oder Abweichung vom gleitenden Median (50 ms) > 6 MAD (mindestens 3 × P90 der
Abweichungen, sonst würde ein glatter Tremor wegen MAD = 0 als Ausreißer gelten) → NaN, danach die
übliche Lückenfüllung. Anteil je Signal in den Kennwerten; ab 5 % Warnung, über 20 % „nicht verwertbar“.

**Rauschboden-Proxy.** `rauschboden_psd` = mittlere Welch-PSD 18–30 Hz je Signal (der 1–30-Hz-
Bandpass drückt das obere Ende um 1–2 dB), `snr_db` = Gipfel / Rauschboden.

### Messrezepte

1. **Rauschboden-Aufnahme:** Hand flach auf den Tisch legen (entspannt, nicht halten), iPhone auf
   Stativ, 10 s, 120 fps. Datei mit „rauschboden“ im Namen speichern (z. B.
   `P07_rauschboden_rechts.mov`) oder mit `--referenz` auswerten. Ausgewertet wird wie sonst; der
   Bericht kennzeichnet sie, `uebersicht.csv` führt `referenz = ja`. Der RMS in px ist dann das
   Messrauschen (Kamera, Kompression, MediaPipe) und die Untergrenze für echte Amplituden.
2. **Taktgeber-Test:** Zeigefinger im Takt eines Metronoms bewegen (Hand aufgelegt oder gehalten,
   Stativ), je 10 s bei **3 Hz (180 bpm)** und **4 Hz (240 bpm)**. Erwartung: f0 des Zeigefingers
   = Metronomfrequenz ± 0,1 Hz bei klarer Überhöhung. Damit ist die Frequenzachse unabhängig von
   Tremor belegt (Bildzeitstempel, Filter, Gipfelsuche). Ein hörbarer Klick in der Tonspur liefert
   zusätzlich die Sollfrequenz. **Erster Lauf (05.12.2026, Daumen):** 200 bpm richtig (3,36 Hz statt
   3,33 Hz); 180 bpm zunächst falsch als 6,0 Hz (Oberwelle), nach Korrektur der Suchgrenze 2,9–3,1 Hz
   (siehe [Validierung](#validierung-an-externen-referenzdaten)); 240 bpm steht noch aus.

## Messbericht

```
.venv/bin/python befundbericht.py [--wurzel ~/Tremor] [--ausgabe datei.html]
.venv/bin/python befundbericht.py --kompakt [--pdf datei.pdf] [--nur-pdf]
.venv/bin/python befundbericht.py ... [--nicht-ausgewertet halte] [--ausstehend halte]
```

Eigenständige, A4-druckfähige HTML-Datei (Diagramme als inline-SVG): Kurzergebnis, Ergebnis-Matrix, Tremorkarte,
Handskelette, Detailgrafiken, Seitenvergleich, Kennwerttabelle, Grenzen, Anhang.

**Ein Bericht gehört zu einer Person.** Verschiedene Kürzel, ein Gemisch mit und ohne Kürzel oder mehrere Aufnahmetage
brechen ab (Rückgabe 5). `--aufnahmen <datei> …` wählt aus (bei Namensgleichheit `verarbeitet/<datei>`), `--kennung P07`
benennt Aufnahmen ohne Kürzel, `--tage-zusammenfuehren` lässt mehrere Tage zu. Ohne Kürzel kann die Zuordnung nicht
geprüft werden; der Bericht vermerkt das. Rauschboden-Referenzen gehen nicht ein. Original und Ergebnisse werden über
SHA-256 zugeordnet; gleichnamige Originale erhalten eigene Ordner (`<video>_2`). Ergebnisse aus älteren Läufen ohne
Prüfsumme werden mit Warnung über den Namen zugeordnet, wenn Bildzahl, Größe und Dauer passen.

**Aufnahmeübersicht** (lange Fassung, vorn): je Aufnahme das Bild nahe der Clipmitte mit Skelett, die Frequenz je
Finger links gegen rechts und die absolute Handmitte. Die Fingerbahn ist überall 10-fach vergrößert und zeigt die Spitze
des führenden Fingers der jeweiligen Hand. Mit
`--standbilder` zusätzlich das Originalbild mit L/R-Marke; die Fassung heißt dann `…_intern-mit-Fotos`.

**Fotos nur auf Wunsch:** `--standbilder` (auch bei `tremor.py`) bettet auf die Hände zugeschnittene JPEG-Ausschnitte ein.
Solche Berichte vor der Weitergabe ansehen. Früher erzeugte Berichte enthalten weiterhin Fotos.

**Führender Finger:** Detailgrafiken und Fingerbahn gelten je Hand und Aufnahme dem Finger mit klarem Gipfel und der größten
Amplitude (bei Gleichstand höherer SNR); unter den Detailgrafiken steht die Amplitude je Finger als Rangfolge. Der Daumen
gewinnt wegen seiner größeren Eigenbewegung leichter (Arbeitsregel, [`docs/GRENZEN.md`](docs/GRENZEN.md)). Peak, Spanne und
Kategorie der Kachel bleiben der Median über alle klaren Finger.

**Kurzergebnis:** nur Bedingung, Seite, Frequenz, Amplitude und Messqualität, keine Einordnung. Fingergipfel werden nur
zusammengefasst, wenn mindestens zwei höchstens 1 Hz auseinanderliegen (vorläufige Arbeitsgrenze); bei kritischer
Qualität steht „technisch nicht beurteilbar“.

**Frequenzvariabilität.** Der Messbericht rechnet die Kurven mit `analyse.py` nach und ergänzt Frequenzverlauf f(t)
(Fenster 2 s, Schritt 0,1 s, Gipfel im Band f0 ± 2,5 Hz, Fenster nur bei ≥ 6 dB Überhöhung und ≥ 10 dB SNR), Halbwertsbreite
und Stabilitätskategorie (frequenzstarr: SD < 0,3 Hz und Zyklus-VK < 10 %; variabel: SD > 0,7 Hz oder VK > 20 %;
vorläufige Arbeitsgrenzen, keine Normdaten). Die Videos werden nur gelesen; auf der Platte entsteht nur die HTML-Datei.
Das Hand-Signal wird aus `kamerabahn.csv` (Translation der Bildmitte) rekonstruiert und weicht minimal von
`kennwerte.json` ab (≤ 0,4 dB Überhöhung); die Fingersignale sind identisch. Tests: `tests/test_befundbericht.py`.

**Referenzbänder.** Die Referenzbänder (Tremorkarte, Anhang) zeigen je Form einen Kernbereich (Arbeitswert dieses Projekts, typische Frequenz) und, soweit beschrieben, einen helleren Randbereich (Streuung in der Literatur, Quellen im Anhang des Berichts). Der medikamentös/toxisch induzierte Tremor (ca. 5–12 Hz, schraffiert) hat Lithium als Beispiel einer Substanz.

**Kompakte PDF-Fassung** (`--kompakt`, zusätzlich zur vollständigen HTML; `--pdf` setzt den Zielpfad und impliziert `--kompakt`,
`--nur-pdf` lässt die HTML-Datei aus): höchstens 2 Seiten A4. Seite 1 Kopf, gestraffter Kurzergebnis, Ergebnis-Matrix, je
Aufnahme Handskelett mit Fingerbahn (mit `--standbilder` daneben das Originalbild); Seite 2 Tremorkarte (eine Zeile je
Bedingung/Seite, ohne klaren Gipfel keine Punkte), Spektrum + f(t), Seitenvergleich als Satz, Grenzen. Nur in der HTML-Fassung:
Pipeline-Schema, Vergleichsgrafik, Kennwerttabelle, Glossar, Referenztabelle, Histogramm, Zeitverlauf.
Gedruckt mit Chrome headless (Pfad `/Applications/Google Chrome.app/...`, sonst `CHROME_BIN`; fehlt Chrome, endet
der Lauf mit Meldung und Rückgabe 2); die Seitenzahl wird per `pdfinfo` geprüft, mehr als 2 Seiten = Rückgabe 4. Das temporäre
HTML liegt nur kurz in einem Temp-Ordner und wird gelöscht. Standard-Ziel: `ergebnisse/Messbericht_Tremoranalyse_<Kennung>_<Datum>_<Auswahl>_kompakt.pdf`.

## Geschwindigkeit

Zwischenstand, Parallelisierung und Hardware-Dekodierung:

```
.venv/bin/python tremor.py ~/Tremor                    # alle Videos parallel, danach Messbericht
.venv/bin/python tremor.py ~/Tremor --neu              # Tracking erzwingen
.venv/bin/python tremor.py ~/Tremor --prozesse 1 --ohne-befundbericht
```

- **Zwischenstand** `ergebnisse/<video>/tracking.npz`: Handpunkte, Scores und Kameramatrizen in voller
  Genauigkeit (die CSVs sind gerundet bzw. ohne Drehung/Skalierung und reichen für eine identische Analyse
  nicht). Wird wiederverwendet, wenn Videogröße + mtime, Auswertungsgröße (`--max-breite`), `--kamera`,
  Modelldatei, MediaPipe-Schwellen und Konstanten von `kamera.py` gleich sind; sonst wird neu getrackt.
  `--neu` erzwingt das Tracking. Verschieben nach `verarbeitet/` erhält die Gültigkeit. Keine Bilder darin.
- **Parallel** (Ordnermodus): je Video ein Prozess (`spawn`, eigene MediaPipe-Instanz), Standard je 2 Kerne
  einer, höchstens 4 (`--prozesse N`). `uebersicht.csv` und das Verschieben macht nur der Hauptprozess.
  Ausgaben der Prozesse tragen `[A]`, `[B]` … vor der Zeile.
- **Kameraverfolgung im Nebenthread**: Lucas-Kanade läuft parallel zu MediaPipe statt danach (gleiche
  Reihenfolge, Ergebnis bitgleich).
- **Hardware-Dekodierung** (macOS, VideoToolbox): an den drei Videos vom 04.12.2026 ist der rgb24-Bildstrom
  bitgleich zur Software-Dekodierung (MD5 über alle Bilder), die Handpunkte ebenfalls. Abschalten mit
  `TREMOR_HW_DEKODIERUNG=0`. Bei einem neuen iPhone/Codec einmal gegenprüfen.
- **Messbericht**: im Ordnermodus ruft `tremor.py` am Ende `befundbericht.py --wurzel <ordner>` für die eben verarbeiteten Videos auf
  (`--ohne-befundbericht` schaltet ab). Im Einzeldateimodus nicht.

Gemessen am 04.12.2026 (Mac, 3 Videos 120 fps, 7–11 s, 1080×1920/1920×1080):

| Lauf | Wanduhr |
|---|---|
| vorher, nacheinander: Tracking 55 + 45 + 32 s, Berichte je ~2–3 s, Messbericht 13 s | ~2,5 min |
| parallel (3 Prozesse), Software-Dekodierung | 68 s + 13 s = 81 s |
| + Hardware-Dekodierung | 59 s + 11 s = 70 s |
| + Kameraverfolgung im Nebenthread (**Standard**) | 52,5 s + 11 s = **64 s** |
| Wiederholungslauf aus Zwischenstand (Analyse, Berichte, Messbericht) | **15 s** |

Je Video (vorher, nacheinander, volle Auflösung): Dekodieren 5–9 s (36 s CPU, mehrere Threads), MediaPipe
20–36 s, Kamera-LK 5–11 s, Analyse < 0,2 s. MediaPipe ist der Engpass; das längste Video bestimmt die
Wanduhr.

**Verkleinertes Tracking-Bild bleibt Option, nicht Standard.** `--max-breite` gegen volle Auflösung, alle
Signale mit klarem Gipfel (verwertbar, ≥ 6 dB):

| | Zeit (3 Videos parallel, ohne Messbericht) | max. Abweichung f0 | SNR | Überhöhung | Zyklus-VK |
|---|---|---|---|---|---|
| volle Auflösung | 68 s | – | – | – | – |
| 720 px | 56 s | 0,88 Hz | 4,5 dB | 2,5 dB | 8 %-Pkt. |
| 540 px | 55 s | 0,84 Hz | 5,1 dB | 2,6 dB | 11 %-Pkt. |

f0 bleibt bei den meisten Signalen innerhalb ±0,02 Hz (Ausreißer: kleiner Finger rechts im Haltevideo,
7,9 → 8,7 Hz), aber SNR steigt systematisch um +1 bis +5 dB, und bei 540 px wird im Querformat-Ruhevideo
(540×304) die linke Hand nicht mehr verwertbar erkannt. Die Grenze (f0 ±0,1 Hz, SNR ±2 dB) ist damit verfehlt
und der Zeitgewinn klein (MediaPipe rechnet auf einem Handausschnitt fester Größe). `--max-breite` bezieht
sich auf die Breite, bei Querformat ist das Bild also deutlich kleiner als bei Hochformat.

## Validierung an externen Referenzdaten

Die Frequenzanalyse wurde an einem publizierten, öffentlich zugänglichen Referenzdatensatz geprüft: den Kieler
Tremoraufnahmen von Wolke, Welzel, Maetzler, Deuschl und Becktepe (*Sci Rep* 2025,
[doi:10.1038/s41598-025-97252-4](https://doi.org/10.1038/s41598-025-97252-4)), bereitgestellt im Projekt
[JuliusWelzel/TremorComputerVision](https://github.com/JuliusWelzel/TremorComputerVision). Aufgenommen wurden
20 Patientinnen und Patienten der Kieler Tremorambulanz (7 Ruhe-, 13 Haltetremor; essenzieller Tremor, Parkinson,
funktioneller und physiologischer Tremor). Gefilmt wurde mit einem iPhone mit 120 Bildern/s, zeitgleich gemessen
haben optisches Motion Capture (Marker an der Mittelfingerspitze) und ein IMU auf der Handfläche. Die
Originalvideos sind aus Datenschutzgründen nicht veröffentlicht. Ausgewertet wurden daher die veröffentlichten
MediaPipe-Handbahnen mit dem unveränderten Analysekern (`analyse.py`); Referenz ist das Spektrum der Motion-Capture-
bzw. IMU-Daten. Skript: [`scripts/validierung_kiel.py`](scripts/validierung_kiel.py).

**Übereinstimmung der Hauptfrequenz** (Fingerspitze, Aufnahmen mit klarem Gipfel):

| Gütemaß | gegen Motion Capture (n = 15) | gegen IMU (n = 15) |
|---|---|---|
| Mittlere absolute Abweichung | 0,13 Hz | 0,16 Hz |
| Median der absoluten Abweichung | 0,10 Hz | 0,07 Hz |
| Systematische Abweichung (Bias) | +0,06 Hz | −0,04 Hz |
| 95-%-Übereinstimmungsgrenzen (Bland-Altman) | −0,29 bis +0,41 Hz | −0,50 bis +0,43 Hz |
| ICC(2,1), absolute Übereinstimmung | 0,96 | 0,95 |
| Lins Konkordanzkoeffizient (CCC) | 0,96 | 0,94 |
| Anteil innerhalb ±0,5 Hz | 15/15 = 100 % (95-%-KI 80–100 %) | 14/15 = 93 % (KI 70–99 %) |

**Güte des Urteils „klarer Gipfel“.** Bei jeder Messung entscheidet tremor-video selbst, ob ein klarer
Tremorgipfel vorliegt (Überhöhung ≥ 6 dB über dem 1/f-Hintergrund, SNR ≥ 10 dB). Als Test betrachtet, mit
„Frequenz stimmt auf ±0,5 Hz mit Motion Capture überein“ als Zielgröße:

| Sensitivität | Spezifität | Positiver Vorhersagewert | Negativer Vorhersagewert |
|---|---|---|---|
| 15/16 = 94 % (KI 72–99 %) | 4/4 = 100 % (KI 51–100 %) | 15/15 = 100 % (KI 80–100 %) | 4/5 = 80 % |

Ein klares Ergebnis war also in allen Fällen richtig. Die Aufnahmen, deren Frequenz nicht stimmte, hat das Verfahren
durchweg selbst als unsicher gekennzeichnet. Dazu gehören die Aufnahme mit dem schwächsten Tremor (TETRAS 0,5), die
auch die Kieler Gruppe nicht auswerten konnte, und eine Aufnahme mit widersprüchlicher Referenz. Über alle
20 Aufnahmen, auch die als unsicher gekennzeichneten, liegt der Median der Abweichung bei 0,17 Hz (80 % innerhalb
±0,5 Hz), gleichauf mit der Auswertung der Kieler Autorinnen und Autoren selbst (Median 0,15 Hz). Haltetremor wird
genauer getroffen als Ruhetremor.

Geprüft ist damit die Frequenzanalyse samt Qualitätsurteil, nicht die eigene Handerkennung, die Amplitude oder
eine Diagnose. Die Stichprobe ist klein (20 Personen, Tremorfrequenzen etwa 4 bis 8 Hz). Vollständige Tabelle, Vorgehen
und Grenzen: [`docs/VALIDIERUNG.md`](docs/VALIDIERUNG.md).

**Selbsttest der ganzen Kette mit Metronom.** Zwei eigene Aufnahmen mit hörbarem Metronom, Daumen im Takt; die
Tonspur liefert die Sollfrequenz, und geprüft werden Video, eigene Handerkennung und Analyse zusammen. Bei 200 Schlägen
pro Minute (3,33 Hz) trifft tremor-video die Frequenz auf 0,03 Hz. Bei 180 Schlägen pro Minute (3,00 Hz) meldete es
zunächst die doppelte Frequenz (6,0 Hz), obwohl die Handerkennung die 3 Hz richtig erfasste: Die Gipfelsuche begann bei
3,0 Hz und verwarf einen Gipfel genau auf dieser Grenze. Seit der Korrektur (Suche ab 2 Hz, unter 3 Hz mit mindestens
6 dB Überhöhung) ergibt dieselbe Aufnahme 2,9–3,1 Hz; der Kieler Vergleich bleibt damit in allen Werten unverändert.
Details und Aufnahmeprotokoll: [`docs/VALIDIERUNG.md`, Abschnitt 9](docs/VALIDIERUNG.md#9-selbsttest-mit-metronom-ganze-kette-referenz-aus-der-tonspur).

## Status je Funktion

Eingetragen ist nur, was belegt ist. „Echte Aufnahmen“ heißt: 3 Videos einer Person (iPhone 17 Pro, Rückkamera), ohne
unabhängiges Referenzmessgerät. „Synthetisch“ heißt: Signale mit bekannter Antwort in `tests/`.

| Funktion | an echten Aufnahmen gemessen | an synthetischen Signalen geprüft | nicht validiert |
|---|---|---|---|
| Hauptfrequenz Hand/Finger (1/f-Überhöhung) | berechnet an 3 Videos; **extern geprüft** an 20 Kieler Patientenaufnahmen gegen Motion Capture und IMU (klare Gipfel: 15/15 innerhalb ±0,5 Hz, ICC 0,96) | ja (`test_t2.py`, `test_analyse.py`) | mit eigener Handerkennung gegen Referenz nur im Metronom-Selbsttest (3,0 und 3,33 Hz richtig, zwei Aufnahmen einer Person); unter 2 Hz nicht gesucht |
| Nebenfrequenzen, Histogramm, Kohärenz | berechnet an 3 Videos | ja (`test_analyse.py`) | Aussagekraft bei echtem Tremor |
| Stabilitätskategorie, Frequenzverlauf f(t) | berechnet an 3 Videos; Schwellen stammen daraus | ja (`test_befundbericht.py`) | Schwellen (frequenzstarr/variabel), keine Normdaten |
| Rauschboden und SNR | nicht gemessen (keine Rauschboden-Aufnahme) | ja (`test_t2.py`) | Schwelle `SNR_MIN_DB = 10`, Messrauschen von MediaPipe |
| Ausreißerbereinigung | läuft an 3 Videos | ja (`test_t2.py`) | Grenzwerte an echten Daten |
| Seitenzuordnung links/rechts | Rückkamera an einem Video mit bekannter Seite geprüft | nur Dateiname und Seitenpaare (`test_dateiname.py`, `test_kette.py`) | Frontkamera (Option `--kamera front` ungeprüft) |
| Kamerakompensation | läuft an 3 Videos, Hintergrund ohne Prüfung der Wirksamkeit | ja (`test_kamera.py`, `test_t2.py`) | Wirkung bei bewegter Kamera und bei Körper im Hintergrund |
| Amplitude | in px und % Handlänge berechnet | ja (`test_analyse.py`) | Umrechnung in mm |
| Hardware-Dekodierung (macOS) | Bildstrom und Handpunkte bitgleich an 3 Videos | Befehlsaufbau (`test_beschleunigung.py`) | andere Geräte und Codecs |
| Messbericht und PDF | erzeugt an 3 Videos | ja (`test_befundbericht.py`, `test_kette.py`) | Referenzbänder: Kern = Arbeitswert, Rand = Literatur (Zitate noch am Original zu prüfen, siehe [`docs/GRENZEN.md`](docs/GRENZEN.md)) |
| iPhone | iPhone 17 Pro, HEVC | – | andere iPhone-Modelle |
| Android | nein | variable Bildrate wird abgefangen (`test_kette.py`) | alles Weitere (HDR10+, Zeitstempel) |
| Weboberfläche auf echten Geräten | nein | Server und Ablauf (`tests/test_web.py`, `tests/web_ui_test.js`) | iPhone/Safari, Android, Lauf mit erkannten Händen |

## Fragen, die eine Gutachterin stellen würde

- **Wurde gegen Akzelerometer oder EMG verglichen?** Ja, für die Frequenzanalyse: an den publizierten Kieler Daten
  (20 Patientinnen und Patienten) gegen optisches Motion Capture und IMU, siehe
  [Validierung](#validierung-an-externen-referenzdaten). Gegen EMG nicht, und die eigene Handerkennung wurde dabei nicht
  mitgeprüft.
- **An wem wurde getestet?** Entwickelt an einer Testperson; die Frequenzanalyse ist zusätzlich an 20 Kieler
  Patientenaufnahmen geprüft. Die Schwellen stammen aus 3 Videos und wurden dafür nicht angepasst.
- **Wie verlässlich sind die Handpunkte?** MediaPipe ist für uns eine Blackbox, und Ergebnisse können sich mit neuen
  Versionen ändern. Deshalb sind die Versionen in `requirements.lock` und das Modell per SHA-256 festgelegt. Das
  Eigenrauschen des Trackings ist erst mit einer Rauschboden-Aufnahme belegbar.
- **Wie fein ist die Frequenzauflösung?** Die Clips dauern 10 s; die Spektralanalyse nutzt 4-s-Fenster, das ergibt rund
  0,25 Hz Auflösung. Frequenzen, die enger beieinander liegen, werden nicht getrennt.
- **Woher kommen die Schwellen?** Aus 3 Videos einer Person (`UEBERHOEHUNG_MIN_DB = 6`, `SNR_MIN_DB = 10`). Sie sind
  Arbeitsgrenzen, keine Normwerte.
- **Gilt das für andere Geräte?** Ungeprüft. Belegt ist nur ein iPhone 17 Pro mit der Rückkamera.

## Bewusst nicht enthalten

- kein Live-Modus (nur Auswertung fertiger Videos)
- keine Diagnose und keine Einordnung als Befund
- keine Cloud-Verarbeitung durch Dritte; wer den Serverbetrieb nutzt, betreibt den Server selbst
- keine Speicherung von Videos (Originale bleiben beim Anwender; im Serverbetrieb werden sie nach der Verarbeitung gelöscht)
- kein PyPI-Paket in 0.1.0

## Datenschutz

- **Gesundheitsdaten.** Landmarken (`landmarken.csv`, `tracking.npz`) und Kennwerte sind Gesundheitsdaten im Sinne von
  Art. 9 DSGVO. Videos zeigen Hände und können Merkmale enthalten, die eine Person erkennbar machen.
- **Verantwortung** liegt bei den Anwendenden: Einwilligung, Speicherort, Weitergabe, Löschung. Dieses Projekt gibt
  keine Rechtsberatung.
- **Pseudonyme verwenden.** Keine Namen in Dateinamen; Dateinamen fließen in Ordnernamen, Kennwerte und Berichte. Muster:
  `P07_halte_beide.mov`. Die Zuordnung Kürzel zu Person gehört nicht in dieselbe Ablage.
- **Berichte mit Standbildern** (`--standbilder`) vor der Weitergabe ansehen.
- **Daten außerhalb des Repos** (`~/Tremor`); `.gitignore` schließt Videos, Zwischenstände, CSVs, Berichte und Bilder aus.
- **Serverbetrieb** (optional, `web/deploy/`): Anmeldung mit gemeinsamem Passwort; die Videos liegen nur im Arbeitsspeicher
  des Containers (RAM-tmpfs, kein Swap) und werden nach der Verarbeitung gelöscht; der Bericht ist höchstens 1 Stunde
  abrufbar; die Sitzung ist ein Cookie (12 Stunden, `HttpOnly`, `Secure`). Wer den Dienst für andere anbietet, braucht
  eigene Datenschutzerklärung und Impressum.

## KI-Nutzung

Code und Dokumentation entstanden mit Unterstützung von KI-Werkzeugen; Inhalt, Tests und wissenschaftliche Bewertung verantwortet der Autor.

## Zitieren

Zitierangaben stehen in [`CITATION.cff`](CITATION.cff) (GitHub bietet daraus „Cite this repository“):

> Habs, M. *tremor-video: Tremoranalyse aus Smartphone-Videos* (Version 0.1.0). Experimentelles Forschungswerkzeug, Apache-2.0. <https://github.com/maximilianhabs/tremor-video>

## Lizenz

Apache-2.0, siehe [`LICENSE`](LICENSE) und [`NOTICE`](NOTICE) (Drittkomponenten, die nicht mitgeliefert werden).

## Grenzen

Eine öffentliche Zusammenfassung steht in [`docs/GRENZEN.md`](docs/GRENZEN.md). Kurz:

- Nur MediaPipe für die Handpunkte (kein optischer Fluss an der Hand). MediaPipe-Eigenrauschen ist
  erst mit einer Rauschboden-Aufnahme belegbar (s. [Messrezepte](#messrezepte)).
- Amplituden in px und % Handlänge, nicht in mm.
- Hält jemand das iPhone, steckt dessen Tremor im Signal „Hand“ (absolut). Stativ nutzen.
- Nebenfrequenz-Schwelle: Leistung ≥ 10 % des Hauptgipfels (Amplitude ≥ ca. 32 %) und ≥ 6 dB
  über dem 1/f-Hintergrund; ohne klaren Hauptgipfel (< 6 dB) werden keine Nebenfrequenzen gelistet.
- Histogramm aus Nulldurchgängen im Schmalband f0 ± 2 Hz; Kohärenz mit 0,5 Hz Auflösung.
- Links/Rechts bei `--kamera front` ungeprüft; an einem Video mit bekannter Seite gegenprüfen.
- Spektrum ≠ Diagnose: Frequenzbänder im Bericht sind nur Orientierung.
