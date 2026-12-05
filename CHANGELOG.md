# Änderungen

## Unveröffentlicht

**Weboberfläche, Sicherheit:** Anmeldebremse sperrt nicht mehr alle (Verzögerung statt globaler Sperre, IPv6 je /64),
abgewiesene Anfragen lesen keinen Rumpf, höchstens 64 gleichzeitige Verbindungen, Abmelden, Start/Upload nach Löschen
ergibt 404, Content-Security-Policy im Messbericht, Zufallspasswort im Einrichtungsskript.

**Referenzbänder:** funktionell Literaturrand 6–11 Hz (Vial 2019), dyston ohne Literaturrand bis zur Primärquelle;
Lithium zusätzlich nach Tyrer et al. 1981.

**Validierung:** externer Frequenzvergleich an den publizierten Kieler Daten (Wolke et al. 2025; Motion Capture und
IMU, 20 Personen), Skript `scripts/validierung_kiel.py`, Bericht `docs/VALIDIERUNG.md`. Dazu Metronom-Selbsttest der
ganzen Kette mit Sollfrequenz aus der Tonspur: 3,33 Hz richtig, 3,00 Hz als Oberwelle 6 Hz gemeldet (bekannte Lücke an
der unteren Suchgrenze, Korrektur folgt).

## 0.1.0 (unveröffentlicht)

Als privater Prototyp entstanden, eigenständiges Repo seit 05.12.2026. Die Git-Historie beginnt mit diesem Stand.

**T1:** Dekodieren mit ffmpeg (echte Zeitstempel, 10-bit-HDR nach 8-bit SDR, Drehung), Handpunkte mit MediaPipe Hand Landmarker, Spektrum (Welch), Zyklushistogramm, Spektrogramm, HTML-Bericht je Video, `uebersicht.csv`.

**T2:** 1/f-Überhöhung statt höchstem Punkt, SNR-Schwelle gegen den Rauschboden, Kamerakompensation (Lucas-Kanade auf Hintergrundmerkmalen), Seitenansicht, Ausreißerbereinigung, Rauschboden-Referenzaufnahme.

**Befundbericht:** A4-druckfähige HTML-Datei über alle Aufnahmen mit Frequenzvariabilität f(t), Halbwertsbreite und Stabilitätskategorie, Tremorkarte, dazu kompakte PDF-Fassung (Chrome headless).

**Messbericht:** Bericht heißt Messbericht; Referenzbänder mit Kern- und Literaturbereich.

**Beschleunigung:** Zwischenstand `tracking.npz` (Tracking wird wiederverwendet), Parallelisierung über Videos, Kameraverfolgung im Nebenthread, Hardware-Dekodierung unter macOS.
