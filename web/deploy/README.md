# Serverbetrieb (optionaler Prototyp)

TLS macht der vorhandene Caddy davor; die Anmeldung (nur Passwort) macht der Dienst selbst.

1. Auf dem Server im Projektordner: `docker network create --internal trm_intern`
2. `web/deploy/zugang.env` anlegen (Rechte 600), eine Zeile `TREMOR_PASSWORT='...'`, und `web/deploy/.env` mit
   `TREMOR_HOSTNAME=tremor.example.org` (dein Name) und `TREMOR_IMPRESSUM_URL='https://example.org/impressum.html'`
   (optional dazu `TREMOR_HOSTER='...'`). `compose.yml` verlangt `TREMOR_HOSTNAME` und `TREMOR_IMPRESSUM_URL` und bricht sonst mit
   Meldung ab; Compose liest ihn aus `.env` im selben Ordner oder aus der Umgebung (`env_file` gilt nur im Container).
   Dann `docker compose -f web/deploy/compose.yml up -d --build`
3. Messen: `docker compose -f web/deploy/compose.yml run --rm --no-deps trm sh web/deploy/messen.sh`
4. Caddy zusätzlich in `trm_intern` hängen (in dessen Compose-Datei als `external`), Block aus
   `caddy-trm.example` nach dem Ablauf der Serverdokumentation einsetzen. DNS für den eigenen Namen (z. B. `tremor.example.org`) vorher anlegen.

Das Netz ist `internal`: Der Dienst hat keinen Weg ins Internet. Das Modell wird beim Bauen geladen und geprüft.
Netzbetrieb in `server.py`: `TREMOR_HOSTNAME`, `TREMOR_PASSWORT`, `TREMOR_IMPRESSUM_URL`, `TREMOR_HOSTER` (optional),
`TREMOR_BIND`, `TREMOR_MAX_OFFEN`. Geänderte Dinge gegenüber
lokal: Host und Origin müssen zum Namen passen, eigener Datenschutztext, nicht gestartete Uploads verfallen nach
15 Minuten. Alle Angemeldeten teilen sich eine Warteschlange; ein Bericht ist nur über seine zufällige ID abrufbar.

Geprüft am Entwicklungsrechner (linux/amd64 emuliert): Mit eigener Sandbox bricht Chromium unter diesen
Einschränkungen ab ("No usable sandbox"); mit TREMOR_CHROME_OHNE_SANDBOX=1 druckt es. Zeiten aus der Emulation
sind nicht übertragbar, deshalb auf dem Server mit messen.sh messen.

## Anmeldung

Ohne `TREMOR_PASSWORT` (mindestens 8 Zeichen) startet der Netzbetrieb nicht. Ohne Sitzung gibt es nur die
Anmeldeseite, alles andere antwortet mit 401; ausgenommen ist `/api/info` von 127.0.0.1 (Healthcheck). Die Sitzung
ist ein signiertes Cookie (12 Stunden, `HttpOnly`, `Secure`, `SameSite=Strict`); ein Neustart des Dienstes meldet
alle ab. Nach 5 Fehlversuchen je Minute und Adresse (insgesamt 30) antwortet die Anmeldung mit 429. Die
Gesamtgrenze kann auch Berechtigte kurz aussperren. Es gibt ein gemeinsames Passwort und keine Abmeldung.

## Impressum und Datenschutz

Im Netzbetrieb ist `TREMOR_IMPRESSUM_URL` Pflicht (nur `https://`, keine Leer-, Anführungs- oder Spitzklammerzeichen;
sonst startet der Dienst nicht). Der Betreiber verlinkt damit das Impressum seiner Hauptseite; es steht nicht im Repo.
Der Link erscheint im Fuß der Anmelde- und der Hauptseite und in der Datenschutzerklärung. Diese liegt in
`web/static/datenschutz.html`, ist unter `/datenschutz` auch ohne Anmeldung erreichbar und wird nur im Netzbetrieb
ausgeliefert (lokal 404, dort gilt der Kurztext in der Hauptseite). `{impressum}`, `{host}` und `{hoster}` setzt der
Server escaped ein. `TREMOR_HOSTER` (Freitext, höchstens 200 Zeichen, z. B. Name des Hosting-Anbieters) ist optional;
ohne Wert entfällt der Satz zum Hosting-Anbieter. Der Abschnitt zu den Protokollen des Webservers nennt bewusst keine
Speicherdauer: Sie hängt von der Caddy-Konfiguration ab und ist vor dem Betrieb zu prüfen und, falls nötig, im Text zu ergänzen.

## Zugang einrichten

`bash web/deploy/zugang_einrichten.sh benutzer@server` (vom Mac) fragt das Passwort ab (Enter übernimmt das aus
`~/Tremor/web-zugang.txt`), kopiert die Programmdateien nach `~/trm`, schreibt dort `web/deploy/zugang.env`, baut und
startet den Dienst und prüft die Anmeldung im Container. Erst danach entfernt es `basic_auth` aus dem Caddy-Block
(Sicherung `Caddyfile.bak-trm-<Zeit>`, Prüfung, Neustart, bei Fehler Rückbau); ohne `basic_auth` bleibt Caddy
unberührt. `TROCKEN=1` prüft nur die Caddy-Änderung an einer Kopie. Voraussetzung: DNS ist angelegt, der Block
mit dem eigenen Namen (siehe `caddy-trm.example`) steht im Caddyfile und Caddy hängt in `trm_intern`. Zum Ändern des
Passworts das Skript erneut ausführen. Das Passwort steht nie im Repo.

### Betriebswerte: `betrieb.env`

Servernamen und Containernamen stehen nicht im Repo, sondern in `web/deploy/betrieb.env` (in `.gitignore`). Vorlage:
`betrieb.env.example` kopieren und ausfüllen. Das Skript lädt die Datei per `source` und bricht mit Meldung ab,
wenn sie oder eine Pflichtvariable fehlt.

| Variable | Bedeutung |
|---|---|
| `TREMOR_DOMAIN` | öffentlicher Name des Dienstes; das Skript schreibt ihn als `TREMOR_HOSTNAME` nach `web/deploy/.env` auf dem Server |
| `TREMOR_IMPRESSUM_URL` | Pflicht: https-Adresse des Impressums; das Skript schreibt sie nach `web/deploy/.env` auf dem Server |
| `TREMOR_HOSTER` | optional: Name des Hosting-Anbieters für die Datenschutzerklärung (kein Apostroph) |
| `CADDY_IMAGE` | Caddy-Image mit Rate-Limit-Modul, mit dem die geänderte Caddyfile geprüft wird |
| `CADDY_ORDNER` | Ordner auf dem Server mit `Caddyfile` und `docker-compose.prod.yml` (`~` = Home des SSH-Benutzers) |
| `CADDY_CONTAINER` | Name des laufenden Caddy-Containers |
| `CADDY_PRUEF_DOMAIN` | Wert für die Umgebungsvariable `DOMAIN` beim Prüfen, falls die Caddyfile sie nutzt |
| `CADDY_NACHBARN` | optional: weitere Domains desselben Caddys, deren Antwortcode am Ende angezeigt wird |

## Messwerte (Beispiel: Server mit 2 Kernen, Testclip ohne Hand, 10 s, 1080p/120)

Eine Messung auf einem Server mit 2 Kernen: `tremor.py` 74 s, Bericht mit PDF 21 s, Spitzen-RAM 648 MiB. Mit echten
Händen noch nicht gemessen. Die Werte hängen von der Hardware ab; mit `messen.sh` auf dem eigenen Server nachmessen.
