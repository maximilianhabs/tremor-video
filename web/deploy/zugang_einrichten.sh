#!/usr/bin/env bash
# Auf dem Mac ausfuehren: bash web/deploy/zugang_einrichten.sh <benutzer@server>
# Setzt das Passwort der Anmeldeseite: Programm nach ~/trm kopieren, web/deploy/zugang.env schreiben, Dienst bauen
# und pruefen. Erst danach faellt basic_auth im gemeinsamen Caddy (Sicherung, Pruefung, Neustart, bei Fehler
# Rueckbau). TROCKEN=1 prueft nur die Caddy-Aenderung an einer Kopie und aendert nichts.
# AKTUALISIEREN=1 spielt nur eine neue Programmversion ein: Passwort (zugang.env), .env und Caddy bleiben unveraendert,
# es wird kein Passwort abgefragt. Vorher Sicherung von ~/trm und des Images; bei Fehler Rueckbau auf das alte Image.
set -euo pipefail
SERVER=${1:?Aufruf: bash web/deploy/zugang_einrichten.sh benutzer@server}
TROCKEN=${TROCKEN:-0}
ABLAGE="$HOME/Tremor/web-zugang.txt"
HIER=$(cd "$(dirname "$0")" && pwd)

# ---- Betriebswerte aus web/deploy/betrieb.env (nicht versioniert, Vorlage: betrieb.env.example) -----------------
ENV_DATEI="$HIER/betrieb.env"
[ -f "$ENV_DATEI" ] || { echo "STOPP: $ENV_DATEI fehlt. Vorlage: web/deploy/betrieb.env.example kopieren und ausfuellen."; exit 1; }
# shellcheck disable=SC1090
. "$ENV_DATEI"
for v in TREMOR_DOMAIN TREMOR_IMPRESSUM_URL CADDY_IMAGE CADDY_ORDNER CADDY_CONTAINER CADDY_PRUEF_DOMAIN; do
  [ -n "${!v:-}" ] || { echo "STOPP: $v fehlt oder ist leer in $ENV_DATEI."; exit 1; }
done
# ~ in betrieb.env wird beim Einlesen lokal zum Mac-Home expandiert; fuer den Server wieder als ~/ weitergeben
case "$CADDY_ORDNER" in "$HOME") CADDY_ORDNER="~";; "$HOME"/*) CADDY_ORDNER="~/${CADDY_ORDNER#"$HOME"/}";; esac
CADDY_NACHBARN=${CADDY_NACHBARN:-}   # optional: weitere Domains des Caddys, die am Ende nur angezeigt werden
case "$TREMOR_DOMAIN" in *[!A-Za-z0-9.-]*) echo "STOPP: TREMOR_DOMAIN enthaelt unzulaessige Zeichen."; exit 1;; esac
# Impressum-Link: nur https, keine Leer-, Anfuehrungs-, Spitzklammer-, Gravis- oder Backslash-Zeichen (wie server.py);
# $ ist in einfachen Anfuehrungszeichen der .env unkritisch
case "$TREMOR_IMPRESSUM_URL" in
  https://?*) ;;
  *) echo "STOPP: TREMOR_IMPRESSUM_URL muss mit https:// beginnen."; exit 1;;
esac
case "$TREMOR_IMPRESSUM_URL" in
  *[[:space:][:cntrl:]\"\'\<\>\`\\]*) echo "STOPP: TREMOR_IMPRESSUM_URL enthaelt unzulaessige Zeichen."; exit 1;;
esac
TREMOR_HOSTER=${TREMOR_HOSTER:-}     # optional: Freitext fuer die Datenschutzerklaerung
case "$TREMOR_HOSTER" in
  *[[:cntrl:]\']*) echo "STOPP: TREMOR_HOSTER darf keine Steuerzeichen und kein ' enthalten."; exit 1;;
esac
cd "$HIER/../.."

# ---- Programmdateien nach ~/trm kopieren (zugang.env und .env werden nie ueberschrieben) ----------------------
programm_kopieren() {
  COPYFILE_DISABLE=1 tar --no-xattrs -czf - requirements.lock pyproject.toml ./*.py scripts/modell_laden.sh web/server.py \
    web/qualitaet.py web/static web/deploy/messen.sh web/deploy/messen_bericht.py web/deploy/Dockerfile \
    web/deploy/Dockerfile.dockerignore web/deploy/compose.yml |
  ssh "$SERVER" 'mkdir -p ~/trm && tar -xzf - -C ~/trm'
}

# ---- Pruefung von aussen (ohne Anmeldung moeglich) ----------------------------------------------------------------
pruefen_von_aussen() {
  code() { curl -s -o /dev/null -w '%{http_code}' --max-time 20 "$1" || true; }
  echo "$TREMOR_DOMAIN/:            $(code "https://$TREMOR_DOMAIN/") (erwartet 200, Anmeldeseite)"
  echo "$TREMOR_DOMAIN/datenschutz: $(code "https://$TREMOR_DOMAIN/datenschutz") (erwartet 200)"
  echo "$TREMOR_DOMAIN/app.js:      $(code "https://$TREMOR_DOMAIN/app.js") (erwartet 401)"
  if curl -s --max-time 20 "https://$TREMOR_DOMAIN/" | grep -q 'id="anmeldung"'; then
    echo "Anmeldeseite wird ausgeliefert."
  else
    echo "ACHTUNG: Anmeldeseite wird von aussen nicht ausgeliefert."
  fi
  for d in $CADDY_PRUEF_DOMAIN $CADDY_NACHBARN; do
    echo "$d: $(code "https://$d/")"
  done
}

# ---- Nur Programm aktualisieren: Passwort, .env und Caddy bleiben ------------------------------------------------
aktualisieren() {
  echo "Aktualisiere nur das Programm auf $SERVER (Passwort, .env und Caddy bleiben unveraendert) ..."
  ssh "$SERVER" 'test -f ~/trm/web/deploy/zugang.env && test -f ~/trm/web/deploy/.env' ||
    { echo "STOPP: ~/trm/web/deploy/zugang.env oder .env fehlt auf dem Server. Erst-Einrichtung ohne AKTUALISIEREN=1."; exit 1; }
  LOKAL=$(shasum -a 256 befundbericht.py | cut -d' ' -f1)
  TS=$(date +%Y%m%d-%H%M%S)
  # Sicherung: Quellordner ohne Passwortdatei und das laufende Image (Rueckweg)
  ssh "$SERVER" "bash -s -- $TS" <<'FERN'
set -euo pipefail
TS=$1
tar -C ~ --exclude=trm/web/deploy/zugang.env -czf ~/trm.bak-$TS.tgz trm
docker image inspect local/tremor-web:0.1 >/dev/null
docker tag local/tremor-web:0.1 local/tremor-web:vorher
echo "Sicherung: ~/trm.bak-$TS.tgz und Image local/tremor-web:vorher"
FERN
  programm_kopieren
  echo "Baue und starte den Dienst (kann einige Minuten dauern) ..."
  if ! ssh "$SERVER" 'bash -s' <<'FERN'
set -euo pipefail
cd ~/trm
docker compose -f web/deploy/compose.yml up -d --build
ID=$(docker compose -f web/deploy/compose.yml ps -q trm)
for _ in $(seq 90); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$ID")" = healthy ] && exit 0
  sleep 2
done
docker logs --tail 5 "$ID"
exit 1
FERN
  then
    echo "FEHLER: Dienst nicht healthy. Baue auf das alte Image zurueck."
    ssh "$SERVER" 'cd ~/trm && docker tag local/tremor-web:vorher local/tremor-web:0.1 && docker compose -f web/deploy/compose.yml up -d --force-recreate --no-build' || true
    exit 1
  fi
  IM_DIENST=$(ssh "$SERVER" 'cd ~/trm && docker compose -f web/deploy/compose.yml exec -T trm python -c "import hashlib;print(hashlib.sha256(open(\"befundbericht.py\",\"rb\").read()).hexdigest())"')
  if [ "$IM_DIENST" = "$LOKAL" ]; then echo "Neue Version laeuft (befundbericht.py stimmt mit dem lokalen Stand ueberein)."
  else echo "ACHTUNG: befundbericht.py im Dienst weicht vom lokalen Stand ab."; fi
  echo "Sicherung bleibt auf dem Server (~/trm.bak-$TS.tgz, Image local/tremor-web:vorher); nach Abnahme loeschen."
  sleep 5
  pruefen_von_aussen
}

# ---- Caddy: basic_auth im Block der Domain entfernen (laeuft auf dem Server) ---------------------------------
caddy_umstellen() {
  # Werte als Argumente, shell-sicher gequotet (%q); auf dem Server liest sie haupt() als $1 bis $6
  local args
  args=$(printf '%q ' "$CADDY_IMAGE" "$TREMOR_DOMAIN" "$TROCKEN" "$CADDY_ORDNER" "$CADDY_CONTAINER" "$CADDY_PRUEF_DOMAIN")
  ssh "$SERVER" "bash -s -- $args" <<'FERN'
set -euo pipefail
haupt() {
  IMAGE=$1; DOMAIN_TRM=$2; TROCKEN=$3; ORDNER=$4; CONTAINER=$5; PRUEF_DOMAIN=$6
  case "$ORDNER" in "~/"*) ORDNER=$HOME/${ORDNER#"~/"};; "~") ORDNER=$HOME;; esac
  cd "$ORDNER"
  NEU=$(mktemp -d); trap 'rm -rf "$NEU"' EXIT
  python3 - "$DOMAIN_TRM" Caddyfile "$NEU/Caddyfile" <<'PY'
import re, sys
domain, quelle, ziel = sys.argv[1:]
zeilen = open(quelle).read().split("\n")
tiefe, im_block, ueberspringen, bloecke, entfernt, neu = 0, False, None, 0, 0, []
for z in zeilen:
    code = "" if z.lstrip().startswith("#") else z
    if tiefe == 0 and re.match(re.escape(domain) + r"\s*\{", code):
        im_block, bloecke = True, bloecke + 1
    if im_block and ueberspringen is None and re.match(r"\s*basic_?auth\b.*\{\s*$", code):
        ueberspringen, entfernt = tiefe, entfernt + 1
    tiefe += code.count("{") - code.count("}")
    if ueberspringen is None:
        neu.append(z)
    elif tiefe <= ueberspringen:
        ueberspringen = None
    if tiefe == 0:
        im_block = False
if bloecke != 1 or tiefe != 0 or ueberspringen is not None:
    sys.exit("STOPP: Block " + domain + " im Caddyfile nicht eindeutig.")
if entfernt:
    open(ziel, "w").write("\n".join(neu))
PY
  if [ ! -f "$NEU/Caddyfile" ]; then echo "Kein basic_auth mehr vorhanden, Caddy bleibt unveraendert."; return 0; fi
  stand() { docker exec "$CONTAINER" md5sum /etc/caddy/Caddyfile | cut -d' ' -f1; }
  [ "$(stand)" = "$(md5sum Caddyfile | cut -d' ' -f1)" ] || { echo "STOPP: Caddyfile im Container weicht ab."; return 1; }
  docker run --rm -v "$NEU/Caddyfile:/etc/caddy/Caddyfile:ro" -e DOMAIN="$PRUEF_DOMAIN" "$IMAGE" \
    caddy validate --config /etc/caddy/Caddyfile >"$NEU/pruefung.log" 2>&1 || { echo "STOPP: Caddyfile ungueltig."; tail -3 "$NEU/pruefung.log"; return 1; }
  if [ "$TROCKEN" = 1 ]; then echo "Trockenlauf in Ordnung, nichts geaendert."; return 0; fi

  TS=$(date +%Y%m%d-%H%M%S)
  cp -p Caddyfile "Caddyfile.bak-trm-$TS"
  neu_erstellen() { docker compose -f docker-compose.prod.yml up -d --no-deps --force-recreate caddy; }
  zurueck() {
    echo "FEHLER: baue zurueck."
    cat "Caddyfile.bak-trm-$TS" > Caddyfile
    neu_erstellen
  }
  cat "$NEU/Caddyfile" > Caddyfile
  neu_erstellen || { zurueck; return 1; }
  sleep 8
  [ "$(docker inspect -f '{{.State.Running}} {{.State.Restarting}}' "$CONTAINER")" = "true false" ] || { zurueck; return 1; }
  [ "$(stand)" = "$(md5sum Caddyfile | cut -d' ' -f1)" ] || { zurueck; return 1; }
  echo "Caddy neu gestartet, basic_auth entfernt. Sicherung: Caddyfile.bak-trm-$TS"
}
haupt "$@" </dev/null
FERN
}

if [ "$TROCKEN" = 1 ]; then caddy_umstellen; exit 0; fi
if [ "${AKTUALISIEREN:-0}" = 1 ]; then aktualisieren; exit 0; fi

# ---- Passwort --------------------------------------------------------------------------------------------------
VORHANDEN=""
if [ -f "$ABLAGE" ]; then VORHANDEN=$(sed -n 's/^Passwort: //p' "$ABLAGE" | head -n 1); fi
MINDEST=8   # Betreiberentscheidung; das erzeugte Zufallspasswort hat 32 Zeichen
HINWEIS=""
[ -n "$VORHANDEN" ] && HINWEIS=", Enter = vorhandenes uebernehmen"
[ -z "$VORHANDEN" ] && HINWEIS=", Enter = Zufallspasswort erzeugen"
if [ -n "$VORHANDEN" ] && [ "${#VORHANDEN}" -lt "$MINDEST" ]; then
  echo "Hinweis: Das vorhandene Passwort hat weniger als $MINDEST Zeichen und wird nicht uebernommen."
  VORHANDEN=""
  HINWEIS=", Enter = Zufallspasswort erzeugen"
fi
IFS= read -r -s -p "Passwort (mind. $MINDEST Zeichen$HINWEIS): " PASSWORT; echo
if [ -z "$PASSWORT" ] && [ -n "$VORHANDEN" ]; then
  PASSWORT=$VORHANDEN
elif [ -z "$PASSWORT" ]; then
  # 24 Zufallsbytes -> 32 Zeichen Base64; / + = werden ersetzt bzw. entfernt (keine ' oder \ moeglich)
  PASSWORT=$(openssl rand -base64 24 | tr -d '\n=' | tr '/+' 'xy')
  [ "${#PASSWORT}" -ge "$MINDEST" ] || { echo "Zufallspasswort konnte nicht erzeugt werden (openssl)."; exit 1; }
  echo "Erzeugtes Passwort (wird nur jetzt angezeigt, bitte sicher notieren): $PASSWORT"
else
  IFS= read -r -s -p "Passwort wiederholen: " NOCHMAL; echo
  [ "$PASSWORT" = "$NOCHMAL" ] || { echo "Passwoerter verschieden."; exit 1; }
fi
[ "${#PASSWORT}" -ge "$MINDEST" ] && [ "${#PASSWORT}" -le 200 ] || { echo "Passwort: $MINDEST bis 200 Zeichen."; exit 1; }
case "$PASSWORT" in *[[:cntrl:]]*) echo "Passwort: keine Steuerzeichen (Tabulator, Zeilenumbruch)."; exit 1;; esac
# Einzige Einschraenkung der env_file-Schreibweise: ein \ darf nicht am Ende oder direkt vor ' stehen
case "$PASSWORT" in *\\|*\\\'*) echo "Passwort: \\ nicht am Ende und nicht direkt vor '."; exit 1;; esac
# in einfachen Anfuehrungszeichen liest Compose alles woertlich ($, #, \, Leerzeichen); nur ' wird zu \'
GEQUOTET=$(printf '%s' "$PASSWORT" | sed "s/'/\\\\'/g")

# ---- Programm kopieren, Passwort ablegen, Dienst starten -------------------------------------------------------
echo "Kopiere Programmdateien nach ~/trm ..."
programm_kopieren
# nur ueber stdin, nie als Argument
printf "TREMOR_PASSWORT='%s'\n" "$GEQUOTET" |
  ssh "$SERVER" 'cd ~/trm/web/deploy && umask 077 && cat > zugang.env.neu && chmod 600 zugang.env.neu && mv zugang.env.neu zugang.env'
# compose.yml verlangt TREMOR_HOSTNAME beim Aufloesen (${TREMOR_HOSTNAME:?}); compose liest dafuer web/deploy/.env
# (env_file gilt nur fuer den Container); dasselbe gilt fuer TREMOR_IMPRESSUM_URL (Pflicht) und TREMOR_HOSTER
# (optional). Einfache Anfuehrungszeichen: Compose liest den Inhalt woertlich (geprueft: kein ' darin).
# Kein Geheimnis, die Datei trotzdem nur fuer den Besitzer.
printf "TREMOR_HOSTNAME=%s\nTREMOR_IMPRESSUM_URL='%s'\nTREMOR_HOSTER='%s'\n" "$TREMOR_DOMAIN" "$TREMOR_IMPRESSUM_URL" "$TREMOR_HOSTER" |
  ssh "$SERVER" 'cd ~/trm/web/deploy && umask 077 && cat > .env.neu && mv .env.neu .env'

echo "Baue und starte den Dienst (kann einige Minuten dauern) ..."
ssh "$SERVER" 'bash -s' <<'FERN'
set -euo pipefail
haupt() {
  cd ~/trm
  docker network inspect trm_intern >/dev/null 2>&1 || docker network create --internal trm_intern
  docker compose -f web/deploy/compose.yml up -d --build
  ID=$(docker compose -f web/deploy/compose.yml ps -q trm)
  for _ in $(seq 90); do
    [ "$(docker inspect -f '{{.State.Health.Status}}' "$ID")" = healthy ] && return 0
    sleep 2
  done
  echo "STOPP: Dienst wird nicht healthy. Caddy bleibt unveraendert."
  docker logs --tail 5 "$ID"
  return 1
}
haupt </dev/null
FERN

# Pruefung im Container: ohne Cookie nur die Anmeldeseite, und das Passwort kam unveraendert an
PRUEFUNG=$(cat <<'PY'
import http.client, json, sys
domain = sys.argv[1]
passwort = sys.stdin.buffer.read().decode()


def ruf(methode, pfad, rumpf=None):
    c = http.client.HTTPConnection("127.0.0.1", 8765, timeout=10)
    c.request(methode, pfad, rumpf, {"Host": domain, "Origin": "https://" + domain, "X-Tremor": "1"})
    r = c.getresponse()
    return r.status, r.getheader("Set-Cookie"), r.read()


s, _, seite = ruf("GET", "/")
assert s == 200 and b'id="anmeldung"' in seite, "Anmeldeseite fehlt"
s, _, seite = ruf("GET", "/datenschutz")
assert s == 200 and b"Datenschutzerkl" in seite and b"{impressum}" not in seite, "Datenschutzseite fehlt"
for methode, pfad in (("GET", "/app.js"), ("GET", "/api/info"), ("POST", "/api/jobs")):
    assert ruf(methode, pfad)[0] == 401, "ohne Cookie nicht 401: " + pfad
s, cookie, _ = ruf("POST", "/anmelden", json.dumps({"passwort": passwort}))
assert s == 200 and cookie, "Anmeldung mit dem Passwort scheitert"
print("Dienst geprueft: ohne Cookie nur Anmeldeseite bzw. 401, Anmeldung klappt.")
PY
)
printf '%s' "$PASSWORT" |
  ssh "$SERVER" "cd ~/trm && docker compose -f web/deploy/compose.yml exec -T trm python -c $(printf '%q' "$PRUEFUNG") $TREMOR_DOMAIN" ||
  { echo "STOPP: Pruefung fehlgeschlagen. Caddy bleibt unveraendert."; exit 1; }

# sofort ablegen: der Dienst verlangt dieses Passwort jetzt, auch falls der Caddy-Schritt scheitert
umask 077
mkdir -p "$(dirname "$ABLAGE")"
printf 'https://%s\nPasswort: %s\n' "$TREMOR_DOMAIN" "$PASSWORT" > "$ABLAGE"
chmod 600 "$ABLAGE"
echo "Zugang gespeichert in $ABLAGE"

caddy_umstellen

echo "Pruefe von aussen (Zertifikat kann eine Minute brauchen) ..."
sleep 20
pruefen_von_aussen
