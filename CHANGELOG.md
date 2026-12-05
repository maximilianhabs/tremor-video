# Änderungen

## 0.1.0 (unveröffentlicht)

Als privater Prototyp entstanden, eigenständiges Repo seit 05.12.2026. Die Git-Historie beginnt mit diesem Stand.

**T1:** Dekodieren mit ffmpeg (echte Zeitstempel, 10-bit-HDR nach 8-bit SDR, Drehung), Handpunkte mit MediaPipe Hand Landmarker, Spektrum (Welch), Zyklushistogramm, Spektrogramm, HTML-Bericht je Video, `uebersicht.csv`.

**T2:** 1/f-Überhöhung statt höchstem Punkt, SNR-Schwelle gegen den Rauschboden, Kamerakompensation (Lucas-Kanade auf Hintergrundmerkmalen), Seitenansicht, Ausreißerbereinigung, Rauschboden-Referenzaufnahme.

**Befundbericht:** A4-druckfähige HTML-Datei über alle Aufnahmen mit Frequenzvariabilität f(t), Halbwertsbreite und Stabilitätskategorie, Tremorkarte, dazu kompakte PDF-Fassung (Chrome headless).

**Messbericht:** Bericht heißt Messbericht; Referenzbänder mit Kern- und Literaturbereich.

**Beschleunigung:** Zwischenstand `tracking.npz` (Tracking wird wiederverwendet), Parallelisierung über Videos, Kameraverfolgung im Nebenthread, Hardware-Dekodierung unter macOS.
