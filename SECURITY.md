# Sicherheitsrichtlinie

## Was als Sicherheitslücke gilt

tremor-video verarbeitet Videos von Händen und daraus abgeleitete Messwerte (Gesundheitsdaten). Als Sicherheitslücke gilt insbesondere:

- ein Weg, wie Videos, Einzelbilder oder Landmarken das Gerät verlassen (ausgenommen der ausdrücklich eingerichtete Serverbetrieb, s. u.)
- ein Weg, wie das Programm entgegen der Zusage Einzelbilder als eigene Dateien speichert (zugesagt ist: keine Fotopixel im Messbericht; nur mit `--standbilder` wenige auf die Hände zugeschnittene Standbilder)
- ein präparierter Dateiname oder eine präparierte `kennwerte.json`, die Markup oder Skript in `bericht.html` oder den Messbericht einschleust
- ein präpariertes Video, das eine Lücke im Dekoder nutzt (ffmpeg aktuell halten; die Lücke selbst liegt außerhalb dieses Projekts, wird aber gern gemeldet)
- eine Zwischenstand-Datei (`tracking.npz`), die beim Lesen Code ausführt (sie wird mit `allow_pickle=False` gelesen)

Zusätzlich im optionalen Serverbetrieb (`web/deploy/`):

- ein Weg, die Anmeldung oder die Sitzung zu umgehen oder zu fälschen (Passwort, signiertes Cookie, Bremse gegen Durchprobieren), oder einen Bericht ohne Anmeldung abzurufen
- ein Fehler in der Upload-Verarbeitung: präparierte Dateien, Größen- oder Mengenlimits, die sich umgehen lassen, Pfadangaben aus Dateinamen, Erschöpfung von Speicher oder Rechenzeit
- ein Fall, in dem hochgeladene Videos oder Berichte entgegen der Löschzusage (Videos nach der Verarbeitung, Bericht spätestens nach 1 Stunde) auf der Platte oder im Speicher bleiben
- ein Ausbruch aus dem Container (Rechte, Netz nach außen, Zugriff auf andere Dienste des Servers)

Eine ungenaue Messung ist kein Sicherheitsproblem, sondern ein Fehler für ein normales Issue.

## Wie melden

Über die private Sicherheitsmeldung von GitHub im Reiter Security. Bitte keine Patientenvideos und keine echten Messdaten anhängen.

## Geltungsbereich

Geprüft wird die aktuelle Fassung auf `main`. Die Analyse läuft lokal. Es gibt keine Benutzerverwaltung und keinen Dienst des Projekts. Wer den optionalen Serverbetrieb (`web/deploy/`) selbst einrichtet, betreibt ihn in eigener Verantwortung; er ist ein Prototyp mit gemeinsamem Passwort. Ein internes Sicherheitsreview (Dezember 2026) fand keine kritischen Befunde, die Korrekturen sind umgesetzt; ein externes Audit gibt es nicht.
