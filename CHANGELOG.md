# Änderungen

## Unveröffentlicht

**Messbericht, führender Finger:** Detailgrafiken und Fingerbahn nehmen je Kachel nicht mehr fest den Zeigefinger, sondern den
Finger mit klarem Gipfel und der größten Amplitude (bei Gleichstand höherer SNR; ohne klaren Finger Zeigefinger als
Platzhalter). Unter den Detailgrafiken steht die Amplitude je Finger als Rangfolge. Peak, Spanne und Kategorie bleiben
unverändert. Arbeitsregel ohne Validierung, siehe `docs/GRENZEN.md`.

**Weboberfläche, Sicherheit:** Anmeldebremse sperrt nicht mehr alle (Verzögerung statt globaler Sperre, IPv6 je /64),
abgewiesene Anfragen lesen keinen Rumpf, höchstens 64 gleichzeitige Verbindungen, Abmelden, Start/Upload nach Löschen
ergibt 404, Content-Security-Policy im Messbericht, Zufallspasswort im Einrichtungsskript.

**Langsamer Tremor:** Hauptgipfelsuche ab 2 Hz statt 3 Hz, unter 3 Hz nur mit mindestens 6 dB Überhöhung
(`SUCH_BEREICH`). Vorher wurde ein Tremor bei 3,0 Hz und darunter als Oberwelle gemeldet (Metronom bei 180 Schlägen/min, Ton
3,003 Hz: 6,0 statt 3,0 Hz; bei 200 Schlägen/min, Ton 3,333 Hz, unverändert 3,35 Hz). Die Beispielaufnahmen vom 04.12.2026 bleiben unverändert.

**Referenzbänder:** funktionell Literaturrand 6–11 Hz (Vial 2019), dyston ohne Literaturrand bis zur Primärquelle;
Lithium zusätzlich nach Tyrer et al. 1981. Neuropathisch mit
Literaturrand 2,8–6,5 Hz; fünf weitere Quellen, Herkunft je Grenze bei medikamentös, zerebellär und Holmes.

**Validierung:** externer Frequenzvergleich an den publizierten Kieler Daten (Wolke et al. 2025; Motion Capture und
IMU, 20 Personen), Skript `scripts/validierung_kiel.py`, Bericht `docs/VALIDIERUNG.md`. Dazu Metronom-Selbsttest der
ganzen Kette mit Sollfrequenz aus der Tonspur; er hat die Lücke bei 3 Hz aufgedeckt (siehe „Langsamer Tremor“).

**Messbericht findet Umlaut-Dateien:** macOS liefert Umlaute in Dateinamen teils zerlegt (NFD), `kennwerte.json`
speichert sie zusammengesetzt (NFC). Namen werden jetzt normalisiert verglichen; vorher wurden solche Aufnahmen
übersprungen.

**Herkunft der Ergebnisse:** `kennwerte.json` enthält einen Block `herkunft` (Version, Git-Stand, Python,
MediaPipe/NumPy/SciPy, Schwellen und Spektralparameter); `uebersicht.csv` hat die Spalten `version`,
`schwelle_ueberhoehung_db` und `schwelle_snr_db`. Das Docker-Image enthält dafür `pyproject.toml`.

## 0.1.0 (unveröffentlicht)

Als privater Prototyp entstanden, eigenständiges Repo seit 05.12.2026. Die Git-Historie beginnt mit diesem Stand.

**T1:** Dekodieren mit ffmpeg (echte Zeitstempel, 10-bit-HDR nach 8-bit SDR, Drehung), Handpunkte mit MediaPipe Hand Landmarker, Spektrum (Welch), Zyklushistogramm, Spektrogramm, HTML-Bericht je Video, `uebersicht.csv`.

**T2:** 1/f-Überhöhung statt höchstem Punkt, SNR-Schwelle gegen den Rauschboden, Kamerakompensation (Lucas-Kanade auf Hintergrundmerkmalen), Seitenansicht, Ausreißerbereinigung, Rauschboden-Referenzaufnahme.

**Befundbericht:** A4-druckfähige HTML-Datei über alle Aufnahmen mit Frequenzvariabilität f(t), Halbwertsbreite und Stabilitätskategorie, Tremorkarte, dazu kompakte PDF-Fassung (Chrome headless).

**Messbericht:** Bericht heißt Messbericht; Referenzbänder mit Kern- und Literaturbereich.

**Beschleunigung:** Zwischenstand `tracking.npz` (Tracking wird wiederverwendet), Parallelisierung über Videos, Kameraverfolgung im Nebenthread, Hardware-Dekodierung unter macOS.
