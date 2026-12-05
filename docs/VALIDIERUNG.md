# Validierung gegen unabhängige Referenzen (Entwurf, Stand 05.12.2026)

> Entwurf. Erster Frequenzvergleich an fremden, öffentlich verfügbaren Daten. Die Schwellen
> (`UEBERHOEHUNG_MIN_DB = 6`, `SNR_MIN_DB = 10`) wurden **nicht** verändert; dieses Dokument
> berichtet nur, was die Daten zeigen. Keine Diagnose, keine klinische Validierung.

## 1. Geprüfte Datensätze

| Datensatz | Referenz | Video | Zugang / Lizenz | Eignung |
|---|---|---|---|---|
| **Kiel 2025** [1] | Optisches Motion Capture (Qualisys, 340 bzw. 100 Hz, Marker u. a. Mittelfingerspitze), IMU (Noraxon myoMotion, 200 Hz, Handfläche) | iPhone 12 mini, 120 fps, 1920×1080; **Videos nicht veröffentlicht**, nur MediaPipe-Handbahnen | Öffentliches GitHub-Repo [2], ohne Anmeldung. Artikel CC BY 4.0, **Repo ohne Lizenzdatei** | **Geeignet** für den Frequenzkern (ab den Handbahnen, ohne unser Tracking) |
| TIM-Tremor (Leiden/Delft) [3] | Akzelerometer der stärker betroffenen Hand | Kinect v2, RGB 1920×1080 + Tiefe; Bildrate im Paper nicht genannt (der Farbstrom der Kinect v2 liefert höchstens 30 fps) | 4TU-DOI [4] führt am 05.12.2026 zu „HTTP 410 – This resource is gone“; kein Ersatzeintrag gefunden | Derzeit **nicht zugänglich**; bei 30 fps ohnehin unter `FPS_MIN = 100` |
| Leeds 2025, Zenodo 17079080 [5] | **keine** (kein Akzelerometer, keine Sollfrequenz in den Metadaten) | 3 MP4 (Ruhe, Halten, Kinetik), ein gesunder Teilnehmer; Titel „synthetic“, Beschreibung „healthy participant“; fps/Auflösung nicht angegeben | Offen, CC BY 4.0, 103 MB | **Keine Validierung möglich**, höchstens Probelauf der Pipeline |

Die Angaben „60 fps“ und „Lineal für Amplitude“ zum Zenodo-Datensatz aus einer früheren
Recherche ließen sich in den Metadaten nicht bestätigen.

## 2. Kieler Vergleich: Vorgehen

**Daten.** 20 Personen (7 Ruhe-, 13 Haltetremor; ET 8, ET-plus 5, Parkinson 5, funktionell 1,
physiologisch 1), je etwa 30 s, stärker betroffene Hand [1]. Geladen aus Commit
`e0ab9a56` des Repos [2]: `rawdata/human/{mp_norm,mocap,imu}/0NN.pkl`,
`figdata/hum_patient_info.csv`, `figdata/human_peaks_table.csv`. Die Dateien liegen nur lokal
unter `~/Tremor/validierung/kiel/` und sind nicht Teil dieses Repos. Die Git-Blob-Prüfsummen
aller 62 Dateien stimmen. Die `.pkl`-Dateien sind Python-Pickles; geladen wird nur mit einer
Allowlist (numpy-Arrays und -Skalare), andere Klassen brechen ab.

**Unser Schätzer.** `scripts/validierung_kiel.py` ruft `analyse.analysiere_signal`
unverändert auf, mit den veröffentlichten MediaPipe-Bahnen (`mp_norm`, x/y normiert, auf
1920×1080 px skaliert, 120 fps):

- *Spitze absolut*: Mittelfingerspitze (Punkt 12) im Bild,
- *Finger relativ*: unser reguläres Fingersignal, Spitze minus Handmitte (Punkte 0, 5, 9, 13, 17),
- *Handmitte*: absolutes Handsignal.

**Referenz.** Bewusst nicht unser Schätzer, sondern ein einfacher, neutraler: Bandpass
1–30 Hz, Welch-Spektrum je Achse (4-s-Hann-Fenster, 50 % Überlappung, 0,05-Hz-Raster),
Summe über x/y/z, Gipfel zwischen 3 und 12 Hz.

- *OMC Spitze*: Marker Mittelfingerspitze, absolut.
- *OMC relativ*: Spitze minus Mittel aus Handgelenk- und Mittelfingergrundgelenk-Marker (mehr
  Marker der Handmitte hat der Datensatz nicht).
- *IMU*: Beschleunigung x/y/z auf der Handfläche.

**Vergleich.** Absolute Abweichung |unsere − Referenz| in Hz, getrennt nach Ruhe und Halten.
„Kein klarer Gipfel“ ist unser reguläres Urteil (Überhöhung < 6 dB oder SNR < 10 dB).

## 3. Ergebnisse je Aufnahme

Frequenzen in Hz. „Kiel OMC“ ist der Wert aus `human_peaks_table.csv` (Kontrolle der
Referenz). Ein `*` bei der Handmitte bedeutet: dort kein klarer Gipfel.

| ID | Zustand | Diag. | TETRAS | Ref. OMC Spitze | Ref. IMU | Kiel OMC | unsere Spitze abs. | Δ | kein klarer Gipfel | unser Finger rel. | Ref. OMC rel. | Δ | kein klarer Gipfel | Handmitte |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 001 | Ruhe | FUNC | 2.5 | 5.70 | 6.15 | 6.0 | 5.76 | 0.06 | nein | 7.08 | 5.70 | 1.38 | nein | 5.79 |
| 002 | Halten | ETPLUS | 2 | 5.80 | 5.80 | 5.6 | 5.79 | 0.01 | nein | 5.79 | 5.80 | 0.01 | nein | 5.79 |
| 003 | Halten | ET | 2 | 3.00 | 7.05 | 5.9 | 22.38 | 19.38 | **ja** | 18.87 | 4.35 | 14.52 | **ja** | 22.45* |
| 004 | Halten | ET | 3 | 5.15 | 5.65 | 5.0 | 5.05 | 0.10 | nein | 5.01 | 5.15 | 0.14 | nein | 5.10 |
| 005 | Ruhe | PD | 3.5 | 4.80 | 4.80 | 4.7 | 5.01 | 0.21 | nein | 5.08 | 4.80 | 0.28 | nein | 5.13 |
| 006 | Halten | ETPLUS | 3 | 4.70 | 4.70 | 4.6 | 4.69 | 0.01 | nein | 4.79 | 4.70 | 0.09 | nein | 4.78 |
| 007 | Halten | ETPLUS | 3 | 3.80 | 3.80 | 3.7 | 3.76 | 0.04 | nein | 3.76 | 3.80 | 0.04 | nein | 3.74 |
| 008 | Ruhe | PHYSIO | 0.5 | 7.80 | 8.30 | 7.6 | 6.38 | 1.42 | **ja** | 6.51 | 7.10 | 0.59 | **ja** | 24.87* |
| 009 | Halten | ETPLUS | 2 | 5.45 | 5.70 | 5.2 | 5.58 | 0.13 | nein | 5.57 | 5.45 | 0.12 | nein | 5.59 |
| 010 | Halten | ET | 1 | 5.25 | 6.05 | 5.0 | 5.05 | 0.20 | **ja** | 4.26 | 5.25 | 0.99 | **ja** | 5.08* |
| 011 | Halten | ET | 3 | 4.15 | 4.15 | 4.0 | 4.09 | 0.06 | nein | 4.13 | 4.15 | 0.02 | nein | 4.19 |
| 012 | Halten | ET | 2 | 6.00 | 6.00 | 6.2 | 6.34 | 0.34 | nein | 6.34 | 6.40 | 0.06 | nein | 6.32 |
| 013 | Halten | ETPLUS | 2.5 | 5.35 | 5.35 | 5.1 | 5.36 | 0.01 | nein | 5.36 | 5.35 | 0.01 | nein | 5.37 |
| 014 | Ruhe | PD | 1.5 | 5.00 | 5.30 | 5.0 | 17.10 | 12.10 | **ja** | 17.11 | 5.05 | 12.06 | **ja** | 8.02* |
| 015 | Ruhe | PD | 3.5 | 4.85 | 4.95 | 4.8 | 5.22 | 0.37 | nein | 4.60 | 4.85 | 0.25 | nein | 4.89 |
| 016 | Halten | ET | 2 | 4.40 | 4.45 | 4.3 | 10.00 | 5.60 | **ja** | 5.32 | 4.40 | 0.92 | **ja** | 8.63* |
| 017 | Ruhe | PD | 1 | 5.10 | 5.15 | 5.0 | 5.00 | 0.10 | nein | 5.00 | 5.15 | 0.15 | nein | 5.04* |
| 018 | Ruhe | PD | 3 | 4.15 | 4.15 | 4.0 | 4.13 | 0.02 | nein | 4.21 | 4.15 | 0.06 | nein | 4.18 |
| 019 | Halten | ET | 1 | 5.15 | 5.40 | 5.0 | 5.47 | 0.32 | nein | 5.24 | 5.15 | 0.09 | nein | 13.04 |
| 020 | Halten | ET | 1.5 | 5.35 | 5.15 | 5.2 | 5.12 | 0.23 | nein | 5.11 | 5.40 | 0.29 | **ja** | 5.79* |

## 4. Zusammenfassung

Median der absoluten Abweichung und Anteil innerhalb ±0,5 Hz:

| Vergleich | Gruppe | alle Aufnahmen | nur „klarer Gipfel“ |
|---|---|---|---|
| Spitze abs. vs OMC Spitze | Ruhe | 0,21 Hz; 71 % (n = 7) | 0,10 Hz; 100 % (n = 5) |
| | Halten | 0,13 Hz; 85 % (n = 13) | 0,08 Hz; 100 % (n = 10) |
| | **alle** | **0,17 Hz; 80 % (n = 20)** | **0,10 Hz; 100 % (n = 15)** |
| Spitze abs. vs IMU | alle | 0,18 Hz; 70 % | 0,07 Hz; 93 % (n = 15) |
| Finger rel. vs OMC rel. | Ruhe | 0,28 Hz; 57 % | 0,25 Hz; 80 % (n = 5) |
| | Halten | 0,09 Hz; 77 % | 0,06 Hz; 100 % (n = 9) |
| | **alle** | **0,15 Hz; 70 %** | **0,09 Hz; 93 % (n = 14)** |
| Handmitte vs IMU | alle | 0,32 Hz; 60 % | 0,08 Hz; 85 % (n = 13) |

### Gütemaße der Übereinstimmung

Berechnet aus `ergebnis.csv` (Abschnitt 7). Bias und Übereinstimmungsgrenzen nach Bland-Altman (Mittel ± 1,96 SD der
Differenz unsere − Referenz); ICC(2,1) = zweifach zufälliges Modell, absolute Übereinstimmung, Einzelmessung; CCC =
Lins Konkordanzkoeffizient; Konfidenzintervalle für Anteile nach Wilson.

| Vergleich | Auswahl | n | MAE | Median \|Δ\| | Bias | 95-%-Grenzen | ICC(2,1) | CCC | ≤ 0,5 Hz (95-%-KI) |
|---|---|---|---|---|---|---|---|---|---|
| Spitze abs. vs OMC Spitze | klarer Gipfel | 15 | 0,13 | 0,10 | +0,06 | −0,29 … +0,41 | 0,96 | 0,96 | 100 % (80–100) |
| | alle | 20 | 2,04 | 0,17 | +1,82 | −8,1 … +11,8 | −0,13 | −0,12 | 80 % (58–92) |
| Spitze abs. vs IMU | klarer Gipfel | 15 | 0,16 | 0,07 | −0,04 | −0,50 … +0,43 | 0,95 | 0,94 | 93 % (70–99) |
| | alle | 20 | 1,90 | 0,18 | +1,46 | −7,2 … +10,1 | 0,14 | 0,14 | 70 % (48–85) |
| Finger rel. vs OMC rel. | klarer Gipfel | 14 | 0,19 | 0,09 | +0,10 | −0,67 … +0,87 | 0,88 | 0,87 | 93 % (69–99) |
| | alle | 20 | 1,60 | 0,15 | +1,35 | −6,8 … +9,5 | −0,01 | −0,01 | 70 % (48–85) |
| Kiel-eigene MP vs Kiel-OMC [2] | alle | 20 | 0,25 | 0,15 | – | – | 0,91 | 0,90 | 85 % |

ICC, CCC und die Bland-Altman-Grenzen über *alle* 20 Aufnahmen sind von den drei Fehlgriffen bei 10 bis 22 Hz
bestimmt (003, 014, 016). Diese Kennzahlen setzen normalverteilte Differenzen voraus und sind hier nicht sinnvoll
interpretierbar. Belastbar sind Median und Anteil innerhalb ±0,5 Hz. Alle drei Fehlgriffe hat das Verfahren als
„kein klarer Gipfel“ gekennzeichnet.

**Urteil „klarer Gipfel“ als Test** (Zielgröße: Frequenz auf ±0,5 Hz richtig gegenüber OMC):

| Signal | richtig-positiv | falsch-positiv | falsch-negativ | richtig-negativ | Sensitivität | Spezifität | PPV | NPV |
|---|---|---|---|---|---|---|---|---|
| Spitze abs. | 15 | 0 | 1 (010) | 4 | 94 % (72–99) | 100 % (51–100) | 100 % (80–100) | 80 % |
| Finger rel. | 13 | 1 (001) | 1 (008) | 5 | 93 % (69–99) | 83 % (44–97) | 93 % (69–99) | 83 % |

Die Zielgröße „richtig“ ist hier an unsere eigene Ausgabe gekoppelt. Sensitivität und Spezifität beschreiben also die
Verlässlichkeit des Qualitätsurteils, nicht das Erkennen von Tremor (alle 20 Personen haben Tremor; eine
Kontrollgruppe ohne Tremor fehlt).

Einordnung: Kiel berichtet für ihre MediaPipe-Auswertung gegen OMC einen Median von 0,1 Hz
(Artikeltext [1]); die Tabelle im Repo (`tables/table_frequencies_raw.md`) nennt 0,15 Hz
(MP vs OMC) und 0,1 Hz (MP vs IMU). Unsere Werte liegen in derselben Größenordnung.

## 5. Was die Daten zeigen

1. **Klares Urteil = richtige Frequenz.** Alle 15 Aufnahmen, für die unser Schätzer an der
   Fingerspitze einen klaren Gipfel meldet, liegen innerhalb von ±0,5 Hz der OMC-Referenz
   (Median 0,10 Hz). Gegen die IMU ist es 14 von 15; Ausreißer ist 004 (unsere 5,05 Hz, IMU 5,65 Hz),
   wo sich OMC (5,15 Hz) und IMU selbst um 0,5 Hz unterscheiden.
2. **„Kein klarer Gipfel“ fängt die Fehlschätzungen ab.** Von den 5 Aufnahmen ohne klaren
   Gipfel lägen 4 deutlich daneben (003, 008, 014, 016). Nur eine (010, TETRAS 1, Überhöhung
   4,5 dB) wäre richtig gewesen. In diesen 20 Fällen wirkt die Schwelle also eher
   vorsichtig, nicht zu großzügig. Für eine Änderung reicht n = 20 nicht.
3. **Einzelfälle:**
   - *003*: Schon die Referenz ist widersprüchlich (OMC 3,00 Hz am Bandrand, IMU 7,05 Hz,
     Kiel-OMC 5,9 Hz). Beide Hände im Video zeigen keinen Gipfel. Kein belastbarer Vergleich.
   - *008* (physiologischer Tremor, TETRAS 0,5): Auch Kiel konnte die Frequenz nicht schätzen [1].
     Die Referenz selbst ist schwach (10 dB über dem Median).
   - *014* (PD, TETRAS 1,5): Die Referenzen stimmen überein (5,0/5,3 Hz), das Video zeigt aber an
     keiner der beiden Hände einen Gipfel. Das ist ein echter Fehlschlag, wird aber als
     „kein klarer Gipfel“ gemeldet. Die Videobahn ist mit 26,5 s etwas kürzer als OMC (29,3 s).
   - *016*: Gewählt wurde die Hand, deren Beschriftung zur dokumentierten Seite passt
     („Right“). Die andere, als „Left“ beschriftete Hand zeigt einen klaren Gipfel bei 4,42 Hz
     (Überhöhung 18,9 dB), passend zur OMC-Referenz von 4,40 Hz. Wahrscheinlich ist das ein
     Fehler bei der Handzuordnung, nicht beim Schätzer. In den Kieler Pickles ist die
     Handbeschriftung von deren Pipeline erzeugt; ob unverändert von MediaPipe oder nach
     Bildposition (`conservative_handlabels` in deren Code), ist offen. **Daraus folgt nichts für
     unsere Links/Rechts-Regel.**
4. **Ruhe schwächer als Halten**, vor allem beim relativen Fingersignal (Median 0,28 gegen
   0,09 Hz). Bei 001 (funktionell) liegt das relative Signal bei 7,08 Hz statt 5,70 Hz, und das
   mit „klarem Gipfel“. Das ist der einzige klar gemeldete Fehler über 0,5 Hz; das absolute
   Spitzensignal trifft dort (5,76 Hz). Wahrscheinlich bewegen sich Finger und Hand hier
   gegeneinander mit einer anderen Komponente. Mit n = 7 in Ruhe ist das nur ein Hinweis.
5. **Handmitte gegen IMU** trifft seltener (60 % ≤ 0,5 Hz insgesamt), mit klarem Gipfel aber
   85 %. Ausreißer ist 019: Die Handmitte liegt bei 13,04 Hz und gilt als klar, während die
   Fingerspitze 5,47 Hz trifft. Das passt zur bisherigen Annahme, dass das Fingersignal das
   robustere Tremorsignal ist.

## 6. Grenzen dieses Vergleichs

- **Unser Tracking ist nicht mitgeprüft.** Verwendet sind die Kieler MediaPipe-Bahnen
  (ältere MediaPipe-Hands-Lösung, anderes Modell und andere Einstellungen als `tracking.py`).
  Geprüft ist nur der Frequenzkern (`analyse.py`) samt Klarheitsurteil.
- **Keine zeitgleichen Ausschnitte.** Die Daten enthalten keine gemeinsamen Zeitstempel. Verglichen
  werden ganze Aufnahmen; die Dauern stimmen meist auf etwa 1 s überein (Ausnahmen 003:
  Video 29,9 s gegen OMC 35,2 s; 014: 26,5 s gegen 29,3 s). Bei stationärem Tremor ist das für die
  Gipfelfrequenz unkritisch, für schwankenden Tremor nicht.
- **Bildrate:** Drei Dateien (016–018) tragen `srate = 48`. Die Bildzahl (~3600) passt nur zu
  120 fps und 30 s (wie OMC, IMU und Paper). Ausgewertet wurde mit 120 fps; bei 017 und 018
  bestätigt die Übereinstimmung mit der Referenz das.
- **Pixelskala:** Annahme Querformat 1920×1080. Die Skala beeinflusst nur
  Ausreißerprüfung und Amplituden, nicht die Frequenz.
- **Referenz-Offset:** Unsere OMC-Auswertung liegt im Median 0,15 Hz über den Kieler
  OMC-Werten. Deren Video-Werte sind ähnlich verschoben, es handelt sich also um einen
  Methodenunterschied der Kieler Auswertung (Fenster bzw. Frequenzraster), nicht um einen Fehler
  in den Daten. Verglichen wird immer mit unserer eigenen Referenzauswertung.
- **Kleine, ausgewählte Stichprobe:** 20 Personen einer Spezialambulanz, überwiegend
  mittelstarker Tremor (TETRAS 2,2 ± 0,9), meist unter Medikation; nur 3 bis 8 Hz.
  Hochfrequente Tremores (z. B. orthostatisch) fehlen.
- **Rechte:** Das Kieler Repo hat keine Lizenz. Die Daten wurden nur lokal gelesen; hier stehen
  nur daraus abgeleitete Kennzahlen mit Quellenangabe.

## 7. Reproduzieren

```bash
.venv/bin/python scripts/validierung_kiel.py ~/Tremor/validierung/kiel --csv ~/Tremor/validierung/kiel/ergebnis.csv
```

Die Daten liegen nicht im Repo; die Dateiliste steht in Abschnitt 2.

## 8. Qualitativer Zusatztest: Leeds-Videos (ohne Referenz)

**Material.** `resting.mp4` und `postural.mp4` aus [5]: eine gesunde Person mit Einwilligung, die
Tremor nachahmt; 1920×1440 px, 60 fps, 22 bzw. 23 s; MD5-Prüfsummen wie im Zenodo-Eintrag.
Eine Referenz gibt es nicht, daher ist das **keine Validierung**, sondern ein Blick darauf, wie sich
die ganze Pipeline (unser Tracking, Kameraausgleich, Analyse) verhält.

**Regulärer Lauf.** `tremor.py` lehnt beide Videos ab („Zeitbasis unpassend … 60,0 fps
(mindestens 100)“). Das ist gewollt.

**Lauf mit gesenkter Untergrenze.** Nur für diesen Test wurde `FPS_MIN` per Hilfsskript außerhalb
des Repos auf 50 gesetzt; der Code blieb unverändert. Dadurch fehlt im Ergebnis auch die
übliche Warnung „Bildrate < 100 fps“.

| Video | Signal | Frequenz | Urteil | Bemerkung |
|---|---|---|---|---|
| resting | Handmitte | 24,3 Hz | kein klarer Gipfel (SNR 3,4 dB) | Die Handmitte bewegt sich kaum; die nachgeahmte Bewegung liegt in den Fingern |
| resting | alle Finger | – | **nicht verwertbar** | 34–51 % der Bilder als „Tracking-Sprung“ entfernt |
| postural | Handmitte, Mittelfinger, Daumen | 7,4–7,7 Hz | klar | Nebengipfel bei 5,8 Hz |
| postural | Zeigefinger, Ringfinger, kleiner Finger | 5,8–5,9 Hz | klar | Nebengipfel bei 7,6 Hz |

Die Hand wurde vollständig erkannt (99,6–100 % der Bilder). Die Kamera war ruhig (Kamera-RMS
1–6 % des Hand-RMS).

**Befunde.**

1. **Sprungerkennung bei großer Bewegung.** Im Ruhevideo bewegt sich die Mittelfingerspitze
   relativ zur Handmitte über 337 px, bei einer Handlänge von 704 px. Die Schritte von Bild zu Bild
   liegen im Median bei 17 px und im 99. Perzentil bei 44 px. Die Sprungschwelle von
   `SPRUNG_ANTEIL` = 3 % der Handlänge pro Bild (21 px) ist laut Code auf 120 fps ausgelegt. Bei
   60 fps verdoppeln sich die Schritte, und echte Bewegung wird als Sprung verworfen; die zweite
   Stufe (gleitender Median, MAD) allein entfernt nichts. Das ist primär eine Folge der zu
   niedrigen Bildrate.
   **Hinweis für 120 fps:** Die Schwelle entspricht bei sinusförmiger Bewegung einer
   Spitze-Spitze-Amplitude von etwa 3,6 Handlängen/s ÷ (π·f), bei 5 Hz also rund 23 % der
   Handlänge (bei 18 cm Handlänge etwa 4 cm). Sehr starker Tremor (TETRAS-Halteamplitude ab
   etwa 5 cm) kann das auch bei 120 fps überschreiten. Ungeprüft; mit diesen Daten nicht belegbar.
2. **Zwei Frequenzen im Haltevideo.** Die Signale zeigen klare Gipfel teils bei 7,4 Hz, teils bei
   5,8 Hz, jeweils mit dem anderen Wert als Nebengipfel. Ob die nachgeahmte Bewegung zwischen den
   beiden Frequenzen wechselt oder mehrere Komponenten hat, lässt sich ohne Referenz nicht
   entscheiden. Klar ist nur: „Klarer Gipfel“ garantiert nicht, dass alle Signale einer Hand
   dieselbe Hauptfrequenz melden.
3. Nachgeahmter Tremor eines Gesunden ist kein Ersatz für pathologischen Tremor.

## 9. Selbsttest mit Metronom (ganze Kette, Referenz aus der Tonspur)

**Idee.** Ein Metronom mit hörbarem Klick läuft während der Aufnahme mit. Die Person bewegt einen
Finger im Takt, einmal hin und zurück je Schlag. Die Tonspur des Videos liefert dann eine
unabhängige Sollfrequenz (Schläge pro Minute ÷ 60). Anders als beim Kieler Vergleich wird hier die
**ganze Kette** geprüft: Dekodieren, unser Tracking, Kameraausgleich, Analyse. Die Tonspur wertet
nur der Abgleich aus, nicht die Pipeline.

**Material (05.12.2026).** Zwei eigene Aufnahmen des Autors, rechte Hand, Daumen im Takt gewippt,
iPhone-Rückkamera mit 120 fps; die Videos sind nicht veröffentlicht. Referenz: Hüllkurve der
AAC-Tonspur (Hochpass 300 Hz, Hilbert-Betrag), Gipfel im Periodogramm und Median der
Klickabstände. Die erste Tonspur der iPhone-Datei ist Apples Raumklangformat, das ffmpeg nicht
dekodiert; verwendet wurde die zweite (AAC-Stereo).

| Takt | Referenz Ton | Pipeline vor der Korrektur (Daumen / Finger / Hand) | nach der Korrektur |
|---|---|---|---|
| 180 bpm, 8,9 s | 3,003 Hz (27 Klicks) | 6,04 / 5,68–6,08 / 6,11 Hz, alle „klarer Gipfel“: **doppelte Frequenz** | 2,9–3,1 Hz in allen sechs Signalen |
| 200 bpm, 6,2 s | 3,333 Hz (20 Klicks) | 3,356 / 3,34–3,35 / 3,36 Hz, alle „klarer Gipfel“ | unverändert 3,34–3,36 Hz |

**Befund (vor der Korrektur).** Das Tracking war in beiden Fällen richtig: Im Rohsignal der Handpunkte liegt das
Maximum bei 3,01 bzw. 3,36 Hz, die erste Oberwelle ist 10–19 dB schwächer. Den Fehler bei 180 bpm
macht die Gipfelauswahl. `analyse.hauptgipfel` wertet nur lokale Maxima *innerhalb* von
`HAUPT_BEREICH = (3,0, 25,0)`. Auf dem 0,25-Hz-Raster des 4-s-Welch-Fensters ist 3,0 Hz der Randpunkt.
Die Randregel ist Absicht und soll Armschwanken unter 3 Hz abweisen, schließt aber auch einen
echten Gipfel bei genau 3 Hz aus. Gewählt wird dann die Oberwelle, und zwar mit „klarem Gipfel“.
Das Klarheitsurteil fängt diesen Fehler also nicht ab.

**Einordnung.** Tremorfrequenz zählt volle Zyklen pro Sekunde, hin und zurück (Bhatia et al.,
Mov Disord 2018). Eine Bewegung je Metronomschlag ist ein Zyklus. 180 bpm sind deshalb 3 Hz;
die 6 Hz entstehen, weil die Bewegung nicht sinusförmig ist (zügig auf den Schlag, kurz verharren,
zurück). Langsamer Tremor um 3 Hz (z. B. Holmes-, zerebellärer Tremor, unterer Rand des
Parkinsontremors) war damit eine Lücke.

**Korrektur (05.12.2026).** Der Hauptgipfel wird jetzt ab 2 Hz gesucht (`SUCH_BEREICH`). Unter 3 Hz zählt
ein Gipfel nur mit mindestens 6 dB Überhöhung (`UEBERHOEHUNG_MIN_DB`, unverändert). Das Armschwanken
der drei Beispielaufnahmen erreichte dort höchstens 5,2 dB, die 3-Hz-Gipfel des Metronom-Videos 11,8–15,4 dB.
Der Abstand ist klein und stammt von einer Person; Einzelheiten und Grenzen stehen in
[`GRENZEN.md`](GRENZEN.md). **Der Kieler Vergleich (Abschnitte 3 und 4) wurde mit dem korrigierten Code
neu gerechnet und ist in allen Werten unverändert;** dort liegen die Referenzgipfel bis auf den widersprüchlichen
Fall 003 über 3,5 Hz.

**Protokoll für weitere Selbsttests.** Metronom-App laut neben der Kamera, Rückkamera mit 120 fps,
10 s, ein Finger oder die ganze Hand im Takt, einmal hin und zurück je Schlag. Sinnvolle Takte:
150, 180, 240, 300, 360 und 480 bpm, das sind 2,5, 3, 4, 5, 6 und 8 Hz. Nachgeahmter Tremor ist
gleichmäßiger als pathologischer. Der Test prüft die Messkette, nicht die klinische Aussagekraft.

## Quellen

1. Wolke R, Welzel J, Maetzler W, Deuschl G, Becktepe J. Validity of tremor analysis using
   smartphone compatible computer vision frameworks. *Sci Rep* 15 (2025).
   doi:10.1038/s41598-025-97252-4, PMC12008214. CC BY 4.0.
2. Wolke R, Welzel J. TremorComputerVision. https://github.com/JuliusWelzel/TremorComputerVision,
   Commit `e0ab9a56d989741229a9661f109b1c93c648cc62` (keine Lizenzdatei).
3. Pintea SL et al. Hand-tremor frequency
   estimation in videos. ECCV Workshops 2018. arXiv:1809.03218.
4. TIM-Tremor, 4TU.ResearchData, doi:10.4121/uuid:522d14ed-3019-4206-b49e-a4e674b6440a
   (am 05.12.2026: HTTP 410).
5. Wong D. Example synthetic tremor videos. Zenodo (2025). doi:10.5281/zenodo.17079080. CC BY 4.0.
