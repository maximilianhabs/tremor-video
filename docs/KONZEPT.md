# Konzept: Tremoranalyse aus iPhone-Videos (offline)

Als privater Prototyp entstanden, seit 05.12.2026 eigenständig.

Stand 04.12.2026 · Entwurf

## Ziel

iPhone-17-Pro-Videos (1080×1920, 120 fps, 7–11 s) in einen Ordner legen, und
heraus kommt je Video: **Hauptfrequenz, Nebenfrequenzen, Spektrum, Histogramm
der Frequenzen**, getrennt nach Fingerspitzen und ganzer Hand, je Seite, mit
Ruhe- und Haltebedingung.

## Warum offline und nicht live mit einer Webcam

Ein früherer Webcam-Prototyp (privat, nicht veröffentlicht) schaffte live rund
20 Analysen/s, die belastbare Grenze lag dort bei 5 Hz. Ein iPhone-Video mit 120 Bildern/s und
gleichmäßigen Zeitstempeln wird **Bild für Bild** ausgewertet, ohne Zeitdruck:

| | Webcam live | iPhone offline |
|---|---|---|
| Abtastung | ~20/s, ungleichmäßig | 120/s, gleichmäßig |
| belastbar bis | 5 Hz | ~30 Hz (Nyquist 60) |
| Parkinson 4–6 Hz | knapp | ja |
| essentiell 6–12 Hz | nein | ja |
| orthostatisch 13–18 Hz | nein | ja |
| Spektralverfahren | Lomb-Scargle nötig | FFT/Welch genügt |

## Pipeline

```
eingang/  ──>  1 Dekodieren  ──>  2 Hand finden  ──>  3 Punkte verfolgen
                                                         │
ergebnisse/<video>/  <──  5 Bericht  <──  4 Spektralanalyse
```

**1 Dekodieren (ffmpeg).** HEVC mit Dolby Vision ist 10-bit-HDR; ohne
Tonemapping sieht OpenCV ein flaues, falsches Bild. ffmpeg wandelt nach 8-bit
SDR, beachtet die Drehung (Hochformat) und liefert die **echten Zeitstempel**
je Bild. Prüfen, ob die 120 fps wirklich konstant sind; falls nicht, rechnet
Schritt 4 auf den echten Zeitpunkten.

**2 Hand finden (MediaPipe Hand Landmarker, VIDEO-Modus).** 21 Punkte je Hand,
bis zu zwei Hände, Links/Rechts-Zuordnung. Für die Genauigkeit: Hand grob
finden, dann einen Ausschnitt um die Hand in voller Auflösung auswerten.

**3 Punkte verfolgen (hier liegt die eigentliche Überarbeitung).** MediaPipe
sagt gut, *wo* eine Fingerspitze ist, aber es zittert selbst um 1–3 px und
glättet zwischen Bildern. Kleine Tremoramplituden gehen darin unter. Deshalb
zweistufig:
- MediaPipe setzt die Startpunkte (Fingerspitzen 4, 8, 12, 16, 20,
  Handmitte aus 0, 5, 9, 13, 17).
- **Optischer Fluss (Lucas-Kanade, OpenCV)** verfolgt kleine Bildflecken um
  diese Punkte subpixelgenau weiter. MediaPipe korrigiert nur, wenn der Fluss
  wegdriftet.
- Erste Version nur mit MediaPipe. Optischer Fluss kommt dazu, sobald der
  Rauschbodentest (siehe Prüfung) zeigt, dass MediaPipe allein zu laut ist.

**4 Spektralanalyse (numpy/scipy).** Je Punkt:
- Bahn auf ihre Hauptrichtung projizieren (wie im früheren Webcam-Prototyp).
- Hochpass 1 Hz (Drift, Willkürbewegung), Tiefpass 30 Hz.
- **Zwei Signale trennen:** *Hand* = Handmitte absolut; *Finger* =
  Fingerspitze minus Handmitte. Sonst misst jede Fingerspitze den Handtremor mit.
- **Spektrum:** Welch, 4-s-Fenster, Auflösung 0,25 Hz; zusätzlich ganzes Signal
  mit Hann-Fenster, Gipfel per Parabel verfeinert (~0,1 Hz).
- **Hauptfrequenz** = höchster Gipfel 2–25 Hz. **Nebenfrequenzen** = weitere
  Gipfel über einer Schwelle, jeweils markiert als *Oberwelle* (≈2f, 3f) oder
  *eigenständig*.
- **Frequenzhistogramm:** Frequenz je einzelnem Zyklus (Nulldurchgänge oder
  Hilbert-Phase) über alle Zyklen. Zeigt, ob der Tremor stabil ist oder springt.
- **Spektrogramm** über die Zeit (bei 10 s grob, aber sichtbar).
- Kennwerte: Leistungsanteil im Gipfel (Konzentration), Amplitude RMS und
  Spitze-Spitze in px und in % der Handlänge (mm nur mit Maßstab im Bild).
- **Links gegen rechts:** Hauptfrequenz je Seite plus Kohärenz. Gleiche
  Frequenz mit hoher Kohärenz ist auffällig (Mitbewegung, Entrainment).

**5 Bericht.** Je Video: `kennwerte.json`, `landmarken.csv` (abgeleitete
Daten), eine HTML-Seite mit Zeitverlauf, Spektrum mit beschrifteten Gipfeln,
Histogramm und Spektrogramm. Dazu eine Sammeltabelle `uebersicht.csv` über alle
Videos.

## Ordner und Benennung

```
~/Tremor/
  eingang/        Videos hier ablegen
  verarbeitet/    Original wandert nach Erfolg hierher (wird nicht verändert)
  ergebnisse/<video>/
  uebersicht.csv
```

Die Bedingung steht im Dateinamen, weil sie sich aus dem Bild nicht verlässlich
erkennen lässt: `<Kürzel>_<ruhe|halte|zeige>_<links|rechts|beide>.mov`, z. B.
`P07_halte_beide.mov`. Pseudonym statt Name. Fehlt die Angabe, wird trotzdem
ausgewertet und als „unbekannt“ markiert.

Erste Version: ein Befehl, der den Eingang abarbeitet
(`.venv/bin/python tremor.py ~/Tremor`). Ein Dauerwächter auf dem Ordner kommt erst,
wenn der Befehl stabil läuft.

## Aufnahme: was die Messung am meisten verbessert

1. **Stativ oder iPhone aufgelegt.** Hält die Untersucherin oder der
   Untersucher das iPhone in der Hand, misst die Pipeline deren physiologischen
   Tremor (8–12 Hz) mit, genau im Bereich des essentiellen Tremors. Notlösung:
   Hintergrundbewegung per optischem Fluss abziehen. Das wird aber nie so sauber
   wie ein Stativ.
2. **HDR-Video aus** (Einstellungen › Kamera › Video aufnehmen). Spart das
   Tonemapping und halbiert ungefähr die Dateigröße.
3. Fokus und Belichtung sperren (lang auf die Hand tippen), kein Aktionsmodus.
4. Optional ein Maßstab im Bild (Lineal, 2-cm-Aufkleber), dann gibt es
   Amplituden in mm.
5. Hände ruhig vor neutralem Hintergrund, nicht abgeschnitten.

## Prüfung, bevor Zahlen an Patientinnen und Patienten gehen

- **Synthetisch:** künstliche Bahnen mit bekannten Frequenzen (4,5 Hz plus
  9 Hz Oberwelle plus Rauschen) durch Schritt 4. Ergebnis muss stimmen; perfekte
  Eingabe ergibt Abweichung 0.
- **Physikalisch:** Pendel filmen, Fadenlänge L bekannt, f = √(g/L)/2π. Für
  höhere Frequenzen einen Taktgeber oder einen vibrierenden Gegenstand mit
  bekannter Frequenz.
- **Rauschboden:** ruhig aufgelegte Hand oder Gegenstand filmen. Das Spektrum
  zeigt, was die Kette selbst erfindet. Daran entscheidet sich, ob der optische
  Fluss nötig ist.

## Datenschutz

Läuft lokal auf dem Mac. Kein Video geht in eine Cloud, kein Bild landet im
Repo. Die Originale verwaltest du selbst. Die Pipeline kopiert sie nicht und
hebt keine Einzelbilder auf. Es bleiben nur abgeleitete Daten und Berichte. Die
Ergebnisordner liegen außerhalb des Repos (gitignored).

## Etappen

| | Inhalt | Ergebnis |
|---|---|---|
| T1 | Dekodieren, MediaPipe, Spektrum, Bericht für **ein** Video; synthetischer Test | erste Frequenzen aus echtem Video |
| T2 | Rauschboden und Pendel; je nach Ergebnis optischer Fluss | belegte Genauigkeit |
| T3 | Ordner-Abarbeitung, Sammeltabelle, Links/Rechts-Kohärenz | Pipeline |
| T4 (optional) | Wächter auf dem Ordner, ggf. auf einem Heimserver | „ablegen und fertig“ |

## Offen

- Läuft T4 auf dem Mac oder auf einem kleinen Heimserver? Rechnerisch geht beides: rund
  1 200 Bilder je Video, auf dem Mac Sekunden, auf einem Mini-PC etwa eine Minute.
- Nach T2 entscheiden, ob mm-Amplituden über einen Maßstab gebraucht werden.
