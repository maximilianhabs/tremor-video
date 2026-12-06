# Bekannte Grenzen

Kurze öffentliche Übersicht. Tremor-video ist ein experimentelles Forschungswerkzeug, kein Medizinprodukt und keine Diagnose. Was je Funktion belegt ist, zeigt die Tabelle „Status je Funktion“ im README.

## Validierung

- Die Schwellen (`UEBERHOEHUNG_MIN_DB = 6`, `SNR_MIN_DB = 10`, Grenzen der Stabilitätskategorie) stammen aus drei Videos einer Person. Es sind Arbeitsgrenzen, keine Normwerte.
- Die Frequenzanalyse ist an den publizierten Kieler Daten (20 Patientinnen und Patienten, Motion Capture und IMU) extern geprüft, siehe [`VALIDIERUNG.md`](VALIDIERUNG.md). Nicht geprüft sind dabei die eigene Handerkennung (die Kieler Videos sind nicht öffentlich), die Amplitude und ein Vergleich mit EMG.
- Metronom-Selbsttest der ganzen Kette (05.12.2026, zwei eigene Aufnahmen, Sollfrequenz aus der Tonspur): 3,33 Hz und 3,00 Hz werden richtig erkannt. Vor der Korrektur der Suchgrenze (nächster Punkt) wurden 3,00 Hz als Oberwelle 6,0 Hz gemeldet, und zwar mit „klarem Gipfel“. Details in [`VALIDIERUNG.md`](VALIDIERUNG.md), Abschnitt 9.
- Referenzaufnahmen fehlen noch: Rauschboden (Hand flach auf dem Tisch), Metronom bei weiteren Takten (2,5 bis 8 Hz), Seitenprobe. Ohne sie ist das Eigenrauschen der Handerkennung und die Genauigkeit der Frequenzachse nicht vollständig belegt.
- Zehn-Sekunden-Clips ergeben eine Frequenzauflösung von etwa 0,25 Hz.
- Langsamer Tremor unter 3 Hz: Der Hauptgipfel wird ab 2 Hz gesucht, unter 3 Hz zählt er aber nur mit mindestens 6 dB Überhöhung über dem 1/f-Hintergrund. So sollen Ausläufer des Armschwankens nicht als Tremor gelten; in den drei Beispielvideos erreichten sie höchstens 5,2 dB. Der Abstand zur Schwelle ist also klein und stammt aus einer Person. Ein schwacher Tremor unter 3 Hz (unter 6 dB) bleibt deshalb unerkannt; ist zugleich seine Oberwelle deutlich, wird sie als Hauptgipfel gemeldet (doppelte Frequenz). Unter 2 Hz gibt es keine Gipfelsuche. Gipfel unter 3 Hz tragen eine Warnung, weil sie sich von willkürlicher Bewegung kaum trennen lassen. Bis 05.12.2026 begann die Suche bei 3 Hz; ein Tremor bei 3,0 Hz oder darunter wurde dann als Oberwelle (z. B. 6 Hz) gemeldet. Geprüft (05.12.2026) an zwei eigenen Aufnahmen mit im Metronomtakt gewipptem Daumen und an synthetischen Signalen von 2,5 bis 3,5 Hz, nicht an Patientendaten: 180 Schläge/min (Tonspur 3,003 Hz) ergab vorher 5,7–6,1 Hz, jetzt 2,9–3,1 Hz in allen sechs Signalen; 200 Schläge/min (Tonspur 3,333 Hz) ergab vorher wie nachher 3,34–3,36 Hz.
- Führender Finger im Messbericht: Detailgrafiken (Spektrum-Hintergrund, Zeitverlauf, Histogramm) und die Fingerbahn zeigen je Hand und Aufnahme den Finger mit klarem Gipfel und der größten Amplitude relativ zur Handmitte. Der Daumen hat eine größere Eigenbewegung und gewinnt dadurch leichter, auch bei schwachem Tremor. Bei gleicher Amplitude entscheidet der höhere SNR. Das ist eine Arbeitsregel ohne Validierung. Peak, Spanne und Stabilitätskategorie bleiben unverändert (Median über alle klaren Finger).
- Amplituden gibt es nur in Pixeln und in Prozent der Handlänge, nicht in Millimetern.
- Die Kernbereiche der Referenzbänder im Messbericht sind Arbeitswerte dieses Projekts ohne Normdaten; die helleren Randbereiche stammen aus der im Bericht genannten Literatur (Zitate noch am Original zu prüfen). Die Einordnungstexte haben keine eigene Quelle. Sie sind Orientierung, keine Aussage über eine Erkrankung.

## Smartphones

- Geprüft ist nur ein iPhone 17 Pro mit der Rückkamera (HEVC, 1080p bei 120 Bildern/s).
- Android-Videos (variable Bildrate, anderes HDR-Format) sind ungetestet. Die Zeitstempel der Bilder werden zwar verwendet, aber nicht an echten Android-Aufnahmen geprüft.
- Bei der Frontkamera ist die Zuordnung links/rechts ungeprüft.
- Wird das Telefon in der Hand gehalten, steckt dessen Zittern im Signal. Ein Stativ ist nötig.
- Die Weboberfläche wurde auf keinem echten Gerät erprobt (iPhone/Safari, Android).

## Portabilität

- Entwickelt und geprüft auf einem Mac. Die Hardware-Dekodierung nutzt VideoToolbox (nur macOS); unter Linux läuft die Software-Dekodierung.
- Der PDF-Druck braucht Google Chrome oder Chromium und das Programm `pdfinfo` (Poppler). Die Standardpfade sind auf macOS zugeschnitten; sonst hilft die Umgebungsvariable `CHROME_BIN`.
- ffmpeg und Chrome sind externe Programme und werden nicht mitgeliefert.

## Reproduzierbarkeit

- Die Handpunkte kommen von MediaPipe, einem Modell, das wir nicht einsehen können. Versionen und Modell sind festgelegt (`requirements.lock`, SHA-256 des Modells), neue Versionen können andere Werte liefern.
- Die Ergebnisdateien tragen noch keine Softwareversion, keine Schemaversion und keine Modellprüfsumme. Ältere und neuere Ergebnisse lassen sich deshalb nicht sicher unterscheiden.
- Ffmpeg-, OpenCV- und MediaPipe-Version sind nicht in den Ergebnissen vermerkt.

## Datenhaltung in einfachen Worten

- Zwei Videos mit gleichem Dateinamen aus verschiedenen Sitzungen können sich gegenseitig überschreiben, wenn sie im selben Ergebnisordner landen.
- Die Übersichtstabelle `uebersicht.csv` wird beim Schreiben ersetzt; ein Abbruch oder zwei gleichzeitige Läufe können Zeilen kosten. Namen, die mit `=`, `+`, `-` oder `@` beginnen, werden in Tabellenkalkulationen nicht entschärft.
- Das Video wird für den Zwischenstand nur an Größe und Änderungsdatum erkannt, nicht an seinem Inhalt. Umbenennen oder Kopieren kann dazu führen, dass neu gerechnet wird oder ein alter Stand zu einem umbenannten Video passt.
- Es gibt keinen Befehl, der alle Daten einer Messung auf einmal löscht (Ordner, Zeile in der Übersicht, Original).
- Der Name einer Aufnahme steht in Ordnernamen, Dateien und Berichten. Datenschutz hängt deshalb daran, dass Pseudonyme verwendet werden.

## Serverbetrieb

- Der optionale Serverbetrieb (`web/deploy/`) ist ein Prototyp mit einem gemeinsamen Passwort für alle Angemeldeten.
- Ein internes Sicherheitsreview (Dezember 2026) fand keine kritischen Befunde; die daraus folgenden Korrekturen (Anmeldebremse, Verbindungsgrenze, Abmelden, Content-Security-Policy im Bericht) sind umgesetzt. Ein externes Audit gibt es nicht. Der Betrieb bleibt ein Prototyp mit gemeinsamem Passwort.
- Wer ihn für andere betreibt, braucht eine eigene Datenschutzerklärung und ein Impressum.
