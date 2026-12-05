# Aufnahmeprotokoll (Entwurf, an eigenen Aufnahmen noch nicht erprobt)

Experimentell. Winkel, Dauer und Abnahmewerte sind Startwerte, keine geprüften Normen.

## Einmal je Aufbau und Gerät

1. Rauschboden: Hand flach auf den Tisch, 10 s (`P00_rauschboden_rechts.mov`).
2. Taktgeber: Zeigefinger zum Metronom, 180 und 240 bpm; erwartet 3,0 und 4,0 Hz (±0,1).
3. Seitenprobe: nur die linke Hand filmen; die Auswertung muss „links“ melden.
4. Aufbau festhalten (Skizze oder Markierungen: Stativ, Stuhl, Abstand, Höhe).

5. Zeitbasis: 10 s nach einer unabhängigen Uhr filmen, über den späteren Weg übertragen; erwartet rund 10 s,
   1200 Bilder, 120 fps.

## Aufbau

- Smartphone quer auf dem Stativ, Rückkamera, 1×, kein Digitalzoom. 1080p, 120 fps.
  iPhone: Einstellungen → Kamera → Zeitlupe aufnehmen → 1080p mit 120 fps (Voreinstellung der Rückkamera ist 240).
- Blick von vorn, **etwa 45° von oben**. Von vorn zeigen die Finger zur Kamera und erscheinen verkürzt:
  sichtbar sind bei 30° nur rund 50 % der Fingerlänge und 87 % der senkrechten Bewegung, bei 45° je rund 70 %.
- Beide Hände ganz im Bild, mit Handgelenk und etwas Unterarm, mit Lücke zwischen den Händen und Rand für Bewegung.
- Hintergrund: am besten eine starre, matte Platte (mittelblau oder grau) hinter den Händen, ohne Berührung,
  mit einigen matten Schachbrettfeldern am äußeren Rand, in beiden Haltungen sichtbar. Die Software erkennt keine
  Marken als solche, sie sucht Ecken außerhalb der Handbereiche. Zusätzlich **unbewegliche** Kanten oder Marken neben den Händen
  und neben der Person (Tisch, Rahmen, Klebemarken). Tücher auf den Beinen bewegen sich mit und zählen nicht dazu.
- Helles, gleichmäßiges Licht ohne Flimmern. Fokus und Belichtung auf Handhöhe sperren (iPhone: lange drücken).
- Kein Gesicht im Bild. Uhr und Armbänder möglichst ablegen.

## Durchführung

| | Ruhe | Halten |
|---|---|---|
| Haltung | sitzend, angelehnt, Unterarme bis kurz vor das Handgelenk aufgelegt, Hände hängen locker | Arme nach vorn auf Schulterhöhe, Handflächen unten, Finger gestreckt und leicht gespreizt |
| Ansage | „Lassen Sie beide Hände ganz locker. Sie müssen nichts stillhalten.“ | „Arme nach vorn, Handflächen nach unten, so halten.“ |
| Start | wenn die Hände zur Ruhe gekommen sind | wenn die Zielhaltung erreicht ist |
| Dauer | 10 s | 10 s |
| Dateiname | `P07_ruhe_beide.mov` | `P07_halte_beide.mov` |

- Die Ansagen wörtlich und immer gleich. Während der Aufnahme nicht sprechen und das Stativ nicht berühren.
- 10 s: Die Spektralanalyse nutzt 4-s-Fenster mit halber Überlappung, das ergibt 4 Fenster (15 s ergäben 6; zugunsten
  kurzer Aufnahmen und kleiner Dateien verzichtet, Grenze der Weboberfläche: 50 MB je Datei).
- Halten möglichst zweimal (mit Pause): So wird sichtbar, ob sich der Wert wiederholt.
- Nach dem Wechsel von Ruhe zu Halten Fokus erneut prüfen (der Abstand ändert sich).
- Verdecken sich Finger in Ruhe, zuerst die Kamera versetzen, nicht die Handhaltung verändern.
- Optional, Ruhe mit Rückwärtszählen als eigener Clip.
- Optional bei Frage nach verzögert wiederauftretendem Haltetremor: Aufnahme in Ruhe starten, auf „jetzt“ Arme
  heben, 30 s ab Zielhaltung halten. **Die Software misst keine Latenz**; Zielhaltung und Tremorbeginn am Video
  bestimmen. Kennwerte über den ganzen Clip mischen Übergang und Halten, deshalb nicht in den Bericht nehmen:
  mit `tremor.py --datei … --ausgabe <eigener Ordner>` getrennt auswerten.
- Abbrechen bei Schmerzen oder wenn die Haltung nicht gehalten werden kann; das notieren.

> **Offen:** Weboberfläche und Piktogramm zeigen für die Ruheaufnahme Hände auf den Oberschenkeln mit den Handflächen
> nach oben; die Tabelle oben verlangt aufgelegte Unterarme mit locker hängenden Händen. Vor Messungen festlegen,
> welche Haltung gilt, und beides angleichen.

## Dateien

- Unbearbeitetes Original übertragen (Mac, Fotos: Ablage → Exportieren → Unbearbeitetes Original). Kein Messenger.
- Umbenennen **ohne Leerzeichen**, Pseudonym vorn. Alle Dateien einer Untersuchung mit demselben Kürzel.

## Abnahme, solange die Person noch da ist

1. Ansehen: beide Hände vollständig, scharf, getrennt, Haltung durchgehend.
2. Auswerten und die Konsole lesen: rund 10 s, 1200 Bilder, 120 fps. Unter 100 fps bricht die Auswertung ab
   („Zeitbasis unpassend“), typisch bei eingerechneter Zeitlupe. Datei als Original neu übertragen.
3. Bericht: Messqualität „gut“, keine Warnung „Kamera nicht ruhig“. Sonst wiederholen.

Ein Clip ohne sichtbares Zittern ist eine gültige Aufnahme.

## Grenze des Verfahrens

Fingersignale sind „Fingerspitze minus Handmitte“. Zittert nur die Erkennung der Handmitte, erscheinen alle fünf
Finger mit derselben Frequenz (synthetisch nachgestellt). Guter Kontrast senkt vermutlich das Risiko; belegt ist das nicht.
