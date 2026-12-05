"use strict";
// Vor dem Klick auf die Startschaltflaeche geht nichts an den Server: Vorschau nur ueber Object-URLs.
const MAX_BYTES = 50 * 1024 * 1024;
const NAMEN = { ruhe: "Ruheaufnahme", halte: "Armhalteversuch" };
const KOPF = { "X-Tremor": "1" };
const $ = (id) => document.getElementById(id);
const karten = {};
let job = null;
let lauf = 0; // verwirft verspaetete Antworten einer frueheren Untersuchung

for (const el of document.querySelectorAll(".karte")) {
  const k = {
    rolle: el.dataset.rolle, el, datei: null, url: null, uhr: null,
    img: el.querySelector("img"), video: el.querySelector("video"), kachel: el.querySelector(".kachel"),
    input: el.querySelector("input[type=file]"), wahl: el.querySelector(".wahl"),
    auswahl: el.querySelector(".auswahl"), name: el.querySelector(".dateiname"), warnung: el.querySelector(".warnung"),
  };
  karten[k.rolle] = k;
  el.querySelector(".ios-tipp").hidden = !istIOS(navigator);
  k.input.addEventListener("change", () => { if (k.input.files[0]) setze(k, k.input.files[0]); k.input.value = ""; });
  k.input.addEventListener("cancel", () => {
    if (k.datei) k.warnung.textContent = "Keine neue Datei gewählt. Die bisherige Auswahl bleibt.";
  });
  el.querySelector(".ersetzen").addEventListener("click", () => k.input.click());
  el.querySelector(".entfernen").addEventListener("click", () => { leere(k); k.input.focus(); knopf(); });
  el.addEventListener("dragover", (e) => { e.preventDefault(); el.classList.add("ziehen"); });
  el.addEventListener("dragleave", () => el.classList.remove("ziehen"));
  el.addEventListener("drop", (e) => {
    e.preventDefault();
    el.classList.remove("ziehen");
    if (!$("eingaben").disabled && e.dataTransfer.files[0]) setze(k, e.dataTransfer.files[0]);
  });
}
// iPadOS meldet sich als Mac, hat aber Beruehrungspunkte
function istIOS(n) {
  return /iPhone|iPad|iPod/.test(n.userAgent) || (/Macintosh/.test(n.userAgent) && n.maxTouchPoints > 1);
}
// iOS zeigt :active nur, wenn es einen Touch-Listener gibt
addEventListener("touchstart", () => {}, { passive: true });

// Bildschirm waehrend Upload und Analyse wach halten, soweit der Browser das kann; Fehler bleiben still
let wachGewollt = false;
let wachSperre = null;
let wachAnfrage = false;
async function fordereSperre() {
  if (!wachGewollt || wachSperre || wachAnfrage || !navigator.wakeLock || document.visibilityState !== "visible") return;
  wachAnfrage = true;
  try {
    const sperre = await navigator.wakeLock.request("screen");
    if (wachGewollt) {
      wachSperre = sperre;
      sperre.addEventListener("release", () => { if (wachSperre === sperre) wachSperre = null; });
    } else sperre.release().catch(() => {});
  } catch { /* z. B. Stromsparmodus */ }
  wachAnfrage = false;
}
function haltWach() {
  wachGewollt = true;
  return fordereSperre();
}
function lassSchlafen() {
  wachGewollt = false;
  if (wachSperre) wachSperre.release().catch(() => {});
  wachSperre = null;
}
document.addEventListener("visibilitychange", fordereSperre);

// PDF vorab laden: share() muss unmittelbar in der Nutzergeste aufgerufen werden
let teilDatei = null;
let teilNr = 0;
function verwerfePdf() {
  teilNr++;
  teilDatei = null;
  $("teilen").hidden = true;
  $("teilen").className = "";
  $("pdf").className = "primaer";
}
function kannTeilen(datei) {
  try { return !!navigator.canShare && navigator.canShare({ files: [datei] }); } catch { return false; }
}
async function bereiteTeilen(pfad) {
  verwerfePdf();
  const nr = teilNr;
  if (!navigator.share || !kannTeilen(new File(["%PDF"], "Tremorbericht.pdf", { type: "application/pdf" }))) return;
  try {
    const antwort = await fetch(pfad);
    if (!antwort.ok) return;
    const datei = new File([await antwort.blob()], "Tremorbericht.pdf", { type: "application/pdf" });
    if (nr !== teilNr || !kannTeilen(datei)) return;
    teilDatei = datei;
    if (matchMedia("(pointer: coarse)").matches) {
      $("teilen").className = "primaer";
      $("pdf").className = "zweitrangig primaer";
      $("pdf").before($("teilen"));
    }
    $("teilen").hidden = false;
  } catch { /* der Download bleibt */ }
}
$("teilen").addEventListener("click", () => {
  if (!teilDatei) return;
  navigator.share({ files: [teilDatei] }).catch((fehler) => {
    if (fehler.name !== "AbortError") melde("Teilen nicht möglich. Bitte das PDF herunterladen.");
  });
});

// danebengezogene Dateien sollen nicht die Seite ersetzen
addEventListener("dragover", (e) => e.preventDefault());
addEventListener("drop", (e) => e.preventDefault());

function format(datei) {
  const m = /\.(mov|mp4)$/i.exec(datei.name);
  return m ? m[1].toLowerCase() : null;
}

function leere(k) {
  clearTimeout(k.uhr);
  k.video.onloadedmetadata = k.video.onseeked = k.video.onerror = null;
  k.video.removeAttribute("src");
  k.video.load();
  if (k.url) URL.revokeObjectURL(k.url);
  k.datei = k.url = null;
  k.el.classList.remove("gewaehlt");
  k.video.hidden = k.kachel.hidden = k.auswahl.hidden = true;
  k.img.hidden = k.wahl.hidden = false;
  k.name.textContent = k.warnung.textContent = "";
}

function dateiFehler(datei) {
  if (!format(datei)) return "Nur MOV oder MP4.";
  if (datei.size > MAX_BYTES) return "Die Datei ist größer als 50 MB.";
  if (!datei.size) return "Die Datei ist leer.";
  return "";
}

function setze(k, datei) {
  const fehler = dateiFehler(datei);       // erst pruefen, dann die bisherige Auswahl ersetzen
  if (fehler) {
    k.warnung.textContent = fehler + (k.datei ? " Die bisherige Auswahl bleibt." : "");
    return;
  }
  leere(k);
  k.datei = datei;
  k.el.classList.add("gewaehlt");
  k.name.textContent = `${datei.name} (${(datei.size / 1048576).toFixed(1).replace(".", ",")} MB)`;
  k.auswahl.hidden = false;
  k.img.hidden = k.wahl.hidden = true;
  vorschau(k);
  knopf();
}

function vorschau(k) {
  const ersatz = () => { clearTimeout(k.uhr); k.video.hidden = true; k.kachel.hidden = false; };
  k.url = URL.createObjectURL(k.datei);
  k.video.hidden = false;
  k.video.onerror = ersatz;
  k.video.onloadedmetadata = () => {
    if (!k.video.videoWidth) { ersatz(); return; }
    const dauer = k.video.duration;
    if (Number.isFinite(dauer) && dauer > 20) {
      k.warnung.textContent = `Länger als die empfohlene Standardaufnahme (${Math.round(dauer)} s). Bitte prüfen Sie die Wiedergabegeschwindigkeit.`;
    }
    if (Number.isFinite(dauer)) k.video.currentTime = dauer / 2;
    erwartung();
  };
  k.video.onseeked = () => clearTimeout(k.uhr);
  k.uhr = setTimeout(() => { if (k.video.readyState < 2) ersatz(); }, 8000);
  k.video.src = k.url;
}

function kennungGueltig() {
  const ok = /^[A-Za-z0-9_-]{0,20}$/.test($("kennung").value);
  $("e-kennung").textContent = ok ? "" : "Nur A–Z, a–z, 0–9, _ und -, höchstens 20 Zeichen.";
  $("kennung").setAttribute("aria-invalid", String(!ok));
  return ok;
}

function knopf() {
  const r = !!karten.ruhe.datei, h = !!karten.halte.datei;
  erwartung();
  const b = $("start");
  b.disabled = !(r || h) || !kennungGueltig();
  b.textContent = "PDF-Bericht erstellen" + (r && !h ? " · nur Ruheaufnahme" : h && !r ? " · nur Armhalteversuch" : "");
  $("h-start").textContent = r && h ? "Beide Aufnahmen sind ausgewählt."
    : r ? "Ein Video genügt. Der Armhalteversuch ist optional."
    : h ? "Ein Video genügt. Die Ruheaufnahme ist optional."
    : "Wählen Sie mindestens ein Video aus.";
}
$("kennung").addEventListener("input", knopf);

// grobe Erwartung vor dem Start; die echte Bildzahl ist erst nach der Pruefung bekannt
let raten = {};
function ladeRaten() {
  fetch("/api/info").then((a) => {
    if (a.status === 401) zurAnmeldung();
    return a.ok ? a.json() : {};
  }).then((r) => { raten = r; erwartung(); }).catch(() => {});
}
function erwartung() {
  const gewaehlt = Object.values(karten).filter((k) => k.datei);
  const p = $("erwartung");
  p.hidden = !gewaehlt.length;
  const dauern = gewaehlt.map((k) => k.video.duration);
  if (raten.fps && dauern.every((d) => Number.isFinite(d) && d > 0)) {
    const s = dauern.reduce((summe, d) => summe + (d * 120) / raten.fps + (raten.nach || 8), raten.bericht || 15);
    p.textContent = `Erfahrungswert früherer Läufe bei 120 Bildern/s: ${dauerText(s)}.`;
  } else {
    p.textContent = "Die Analyse dauert meist einige Minuten.";
  }
}
function dauerText(s) {
  if (s < 45) return "weniger als eine Minute";
  const m = Math.max(1, Math.round(s / 60));
  return `etwa ${m} ${m === 1 ? "Minute" : "Minuten"}`;
}

// Netzbetrieb: ist die Sitzung abgelaufen, liefert ein Neuladen die Anmeldeseite. Die Auftragsnummer bleibt in
// sessionStorage, nach der Anmeldung erscheint die Untersuchung wieder.
let abgemeldet = false;
function zurAnmeldung() {
  if (abgemeldet) return;
  abgemeldet = true;
  sessionStorage.setItem("abgelaufen", "1");
  location.reload();
}
function pruefeSitzung() {
  return fetch("/api/info").then((a) => { if (a.status === 401) zurAnmeldung(); }).catch(() => {});
}
// auch Berichtslinks sollen nicht erst ins Leere fuehren
addEventListener("focus", pruefeSitzung);
setInterval(pruefeSitzung, 60000);

async function anfrage(methode, pfad, rumpf) {
  const antwort = await fetch(pfad, { method: methode, headers: KOPF, body: rumpf });
  if (antwort.status === 401) zurAnmeldung();
  const daten = await antwort.json().catch(() => ({}));
  if (!antwort.ok) throw Object.assign(new Error(daten.fehler || "Anfrage fehlgeschlagen."), { code: antwort.status });
  return daten;
}

function lade(rolle, datei, fortschritt) {
  return new Promise((gut, schlecht) => {
    const x = new XMLHttpRequest();
    x.open("PUT", `/api/jobs/${job}/${rolle}`);
    x.setRequestHeader("X-Tremor", "1");
    x.setRequestHeader("X-Format", format(datei));
    x.upload.onprogress = (e) => fortschritt(e.loaded);
    x.onload = () => {
      if (x.status === 201) return gut();
      if (x.status === 401) zurAnmeldung();
      let text = "Upload fehlgeschlagen.";
      try { text = JSON.parse(x.responseText).fehler || text; } catch { /* Standardtext */ }
      schlecht(new Error(text));
    };
    // bei grossen Dateien kann statt der 401 nur ein Verbindungsabbruch ankommen
    x.onerror = () => { pruefeSitzung(); schlecht(new Error("Upload fehlgeschlagen. Läuft das Programm noch?")); };
    x.send(datei);
  });
}

const SYMBOL = { wartet: "○", laeuft: "▶", fertig: "✔", fehler: "✖", warnung: "▲" };
const ZUSTAND = { wartet: "wartet", laeuft: "läuft", fertig: "fertig", fehler: "fehlgeschlagen", warnung: "mit Einschränkung" };
const TITEL = document.title;
let upload = null;      // Schritt "Upload" kennt nur der Browser; nach einem Neuladen ist er abgeschlossen
let restEnde = null;    // geschaetzter Zeitpunkt, geglaettet

function melde(text) {  // aria-live: nur bei Schrittwechsel aendern
  if ($("meldung").textContent !== text) $("meldung").textContent = text;
}

function zeit(s) {
  s = Math.round(s);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
}

function zeigeSchritte(schritte, abschlussStatus) {
  const alle = [
    upload || { name: "Upload", status: "fertig", text: "", dauer: null },
    ...schritte,
    { name: "Fertig", status: abschlussStatus, text: "", dauer: null },
  ];
  $("schritte").replaceChildren(...alle.map((s) => {
    const li = document.createElement("li");
    li.dataset.status = s.status;
    let kopf = `${SYMBOL[s.status]} ${s.name} · ${ZUSTAND[s.status]}`;
    if (s.dauer !== null && s.dauer !== undefined) kopf += ` · ${zeit(s.dauer)}`;
    if (s.bilder) kopf += ` · Bild ${s.bild.toLocaleString("de-DE")} von ${s.bilder.toLocaleString("de-DE")}`;
    li.textContent = kopf;
    for (const teil of s.text ? s.text.split(" | ") : []) {
      const klein = document.createElement("small");
      klein.textContent = teil;
      li.append(klein);
    }
    return li;
  }));
}

// Countdown laeuft weich weiter; neue Schaetzungen korrigieren ihn nur anteilig
function schaetze(restS) {
  if (restS === null || restS === undefined) { restEnde = null; return; }
  const neu = Date.now() + restS * 1000;
  restEnde = restEnde === null ? neu : restEnde + (neu - restEnde) * 0.25;
}

function zeigeRest(laeuft) {
  let text = "";
  if (laeuft) {
    if (restEnde === null) text = "Dauer wird gerade ermittelt.";
    else if (restEnde - Date.now() < 3000) text = "Dauert etwas länger als geschätzt.";
    else {
      const dauer = dauerText((restEnde - Date.now()) / 1000);
      text = dauer.startsWith("etwa") ? `Noch ${dauer}.` : "Noch weniger als eine Minute.";
    }
  }
  if ($("restzeit").textContent !== text) $("restzeit").textContent = text;
}

function zeigeStatus() {
  $("status").hidden = false;
  $("eingaben").disabled = true;
  $("balken").hidden = false;
  $("balken").removeAttribute("value");
  $("fertig").hidden = $("loeschen").hidden = $("neu").hidden = $("zwischen").hidden = true;
  $("ergebnisse").replaceChildren();
  $("schritte").replaceChildren();
  $("restzeit").textContent = "";
  ersatzHinweis.textContent = "";
  restEnde = null;
  verwerfePdf();
  $("offenhalten").hidden = false;
  haltWach();
}

function abschluss(text, titel = "Fehler") {
  lassSchlafen();
  $("offenhalten").hidden = true;
  melde(text);
  $("balken").hidden = $("zwischen").hidden = true;
  $("restzeit").textContent = "";
  $("neu").hidden = false;
  document.title = `${titel} · ${TITEL}`;
}

$("formular").addEventListener("submit", async (e) => {
  e.preventDefault();
  if ($("start").disabled || $("eingaben").disabled) return;
  const dateien = Object.values(karten).filter((k) => k.datei).map((k) => [k.rolle, k.datei]);
  const angaben = { kennung: $("kennung").value, standbilder: $("fotos").checked };
  const nr = ++lauf;
  zeigeStatus();
  $("t-status").focus();
  upload = { name: "Upload", status: "laeuft", text: "", dauer: 0 };
  const start = Date.now();
  const zeigeUpload = (n, gesamt) => {
    upload.dauer = (Date.now() - start) / 1000;
    upload.text = `${(n / 1048576).toFixed(1).replace(".", ",")} von ${(gesamt / 1048576).toFixed(1).replace(".", ",")} MB`;
    $("balken").value = n / gesamt;
    document.title = `Upload ${Math.floor((100 * n) / gesamt)} % · ${TITEL}`;
    if (nr === lauf) zeigeSchritte([], "wartet");
  };
  try {
    job = (await anfrage("POST", "/api/jobs")).id;
    sessionStorage.setItem("job", job);
    const gesamt = dateien.reduce((summe, [, d]) => summe + d.size, 0);
    let davor = 0;
    melde("Videos werden an das Programm übergeben");
    for (const [rolle, datei] of dateien) {
      await lade(rolle, datei, (n) => zeigeUpload(Math.min(davor + n, gesamt), gesamt));
      if (nr !== lauf) return;
      davor += datei.size;
      zeigeUpload(davor, gesamt);
    }
    upload.status = "fertig";
    $("balken").removeAttribute("value");
    await anfrage("POST", `/api/jobs/${job}/start`, JSON.stringify(angaben));
    frage(nr);
  } catch (fehler) {
    if (nr !== lauf || abgemeldet) return;
    if (job) anfrage("DELETE", `/api/jobs/${job}`).catch(() => {});
    job = null;
    sessionStorage.removeItem("job");
    upload.status = "fehler";
    zeigeSchritte([], "fehler");
    abschluss(fehler.message);
  }
});

async function frage(nr) {
  if (nr !== lauf) return;
  let s;
  try {
    s = await anfrage("GET", `/api/jobs/${job}`);
  } catch (fehler) {
    if (nr !== lauf || abgemeldet) return;
    if (fehler.code === 404) { sessionStorage.removeItem("job"); abschluss("Diese Untersuchung ist abgelaufen oder gelöscht."); return; }
    melde("Keine Verbindung zum Programm. Neuer Versuch …");
    setTimeout(() => frage(nr), 3000);
    return;
  }
  if (nr !== lauf) return;
  if (s.zustand === "loeschung_angefordert") { warteAufLoeschung(job); return; }
  if (s.zustand === "angelegt") {     // Seite waehrend des Uploads neu geladen
    anfrage("DELETE", `/api/jobs/${job}`).catch(() => {});
    sessionStorage.removeItem("job");
    job = null;
    abschluss("Der Upload wurde unterbrochen. Bitte neu beginnen.");
    return;
  }
  if (s.zustand === "wartet" || s.zustand === "laeuft") {
    laufend(s);
    setTimeout(() => frage(nr), 1000);
    return;
  }
  ergebnis(s, nr);
}

function laufend(s) {
  zeigeSchritte(s.schritte, "wartet");
  const aktuell = s.schritte.find((x) => x.status === "laeuft");
  if (aktuell) melde(aktuell.id === "warteschlange" ? `Warteschlange, ${aktuell.text}` : aktuell.name);
  if (aktuell && aktuell.bilder) $("balken").value = aktuell.bild / aktuell.bilder;
  else $("balken").removeAttribute("value");
  schaetze(s.rest_s);
  zeigeRest(true);
  const prozent = s.anteil === null ? null : Math.floor(100 * s.anteil);
  document.title = (aktuell && aktuell.id === "bericht" ? "Bericht … " : prozent === null ? "Wartet " : `${prozent} % `) + `· ${TITEL}`;
  zeigeErgebnisse(s, false);
  $("zwischen").hidden = !s.zwischen;
  if (s.zwischen) {
    const a = $("zwischen").querySelector("a");
    a.href = `/api/jobs/${job}/zwischen.html`;
    a.textContent = `Zwischenbericht ansehen (nur ${NAMEN[s.zwischen]})`;
  }
  $("loeschen").hidden = false;
  $("loeschen").textContent = "Analyse abbrechen und löschen";
}

const STUFEN = { gut: "✔ gut", warnung: "▲ Warnung", kritisch: "✖ technisch nicht auswertbar" };
const ERSETZEN = { ruhe: "Ruheaufnahme ersetzen", halte: "Haltevideo ersetzen" };

function clipQualitaet(li, e, abgeschlossen) {
  const zeile = (text) => {
    const p = document.createElement("div");
    p.textContent = text;
    li.append(p);
  };
  zeile(e.ok ? `${NAMEN[e.rolle]}: ${e.text}` : `${NAMEN[e.rolle]}: ${STUFEN.kritisch}. ${e.text}`);
  for (const h of e.haende) zeile(`Hand ${h.seite}: ${STUFEN[h.stufe]} (${h.text})`);
  if (!abgeschlossen || (e.ok && e.haende.every((h) => h.stufe === "gut"))) return;
  const b = document.createElement("button");
  b.type = "button";
  b.textContent = ERSETZEN[e.rolle];
  b.addEventListener("click", () => ersetze(e.rolle));
  li.append(b);
  zeile("Erst wenn eine gültige neue Datei gewählt ist, werden dieses Ergebnis und der Bericht gelöscht.");
}

// Ersetzen nach dem Ergebnis: eigenes Dateifeld (das der Karte ist gesperrt). Geloescht wird erst,
// wenn eine gueltige neue Datei vorliegt; die andere Aufnahme und die Angaben bleiben.
const ersatz = document.createElement("input");
ersatz.type = "file";
ersatz.accept = ".mov,.mp4,video/quicktime,video/mp4";
ersatz.hidden = true;
const ersatzHinweis = document.createElement("p");
ersatzHinweis.setAttribute("role", "status");
document.body.append(ersatz);
$("ergebnisse").after(ersatzHinweis);
let ersatzFuer = null;      // { rolle, nr }

const UNVERAENDERT = "Bericht und bisherige Auswahl bleiben unverändert.";

function ersetze(rolle) {
  ersatzFuer = { rolle, nr: lauf };
  ersatzHinweis.textContent = "";
  ersatz.value = "";
  ersatz.click();
}

ersatz.addEventListener("cancel", () => { ersatzHinweis.textContent = `Keine Datei gewählt. ${UNVERAENDERT}`; });
ersatz.addEventListener("change", () => {
  const datei = ersatz.files[0];
  if (!ersatzFuer || ersatzFuer.nr !== lauf) return;
  if (!datei) { ersatzHinweis.textContent = `Keine Datei gewählt. ${UNVERAENDERT}`; return; }
  const fehler = dateiFehler(datei);
  if (fehler) { ersatzHinweis.textContent = `${fehler} ${UNVERAENDERT}`; return; }
  const k = karten[ersatzFuer.rolle];
  ersatzFuer = null;
  if (job) anfrage("DELETE", `/api/jobs/${job}`).catch(() => {});
  lauf++;
  job = null;
  sessionStorage.removeItem("job");
  verwerfePdf();
  $("status").hidden = true;
  $("eingaben").disabled = false;
  document.title = TITEL;
  ladeRaten();
  setze(k, datei);
  k.input.focus();
});

function zeigeErgebnisse(s, abgeschlossen) {
  // waehrend des Laufs nur Fertiges zeigen; nicht neu aufbauen, wenn sich nichts geaendert hat
  const stand = JSON.stringify([s.ergebnisse, abgeschlossen, s.hinweise]);
  if (stand === $("ergebnisse").dataset.stand && $("ergebnisse").childElementCount) return;
  $("ergebnisse").dataset.stand = stand;
  const zeilen = [];
  for (const rolle of ["ruhe", "halte"]) {
    const e = s.ergebnisse.find((x) => x.rolle === rolle);
    if (!e && !abgeschlossen) continue;
    const li = document.createElement("li");
    if (!e) {
      const gewaehlt = s.schritte.some((x) => x.id === `analyse_${rolle}`);
      li.textContent = `${NAMEN[rolle]}: ${gewaehlt ? "ohne Ergebnis" : "nicht aufgenommen"}`;
    } else clipQualitaet(li, e, abgeschlossen);
    zeilen.push(li);
  }
  for (const text of s.hinweise) {
    const li = document.createElement("li");
    li.textContent = `▲ ${text}`;
    zeilen.push(li);
  }
  $("ergebnisse").replaceChildren(...zeilen);
}

function ergebnis(s, nr) {
  zeigeSchritte(s.schritte, s.zustand);
  zeigeErgebnisse(s, true);
  abschluss(s.zustand === "fertig" ? "Fertig. Videos und Arbeitsdateien sind gelöscht." : s.fehler,
    s.zustand === "fertig" ? "Fertig" : "Fehler");
  $("loeschen").hidden = s.zustand !== "fertig";
  $("loeschen").textContent = "Bericht jetzt löschen";
  if (s.zustand !== "fertig") return;
  $("fertig").hidden = false;
  $("pdf").hidden = !s.pdf;
  $("pdf").href = `/api/jobs/${job}/bericht.pdf`;
  if (s.pdf) bereiteTeilen(`/api/jobs/${job}/bericht.pdf`);
  $("ansehen").hidden = !s.html;
  $("ansehen").href = `/api/jobs/${job}/bericht.html`;
  $("fotostatus").textContent = s.fotos ? "Enthält Handfotos (sofern eine Hand erkannt wurde)." : "Ohne Handfotos.";
  const ende = new Date(s.laeuft_ab * 1000);
  $("ablauf").textContent = `Abrufbar bis ${ende.toLocaleDateString("de-DE")}, ${ende.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" })} Uhr.`;
  setTimeout(() => {
    if (nr !== lauf) return;
    $("fertig").hidden = $("loeschen").hidden = true;
    verwerfePdf();
    melde("Der Bericht ist abgelaufen und wurde gelöscht.");
  }, Math.max(0, ende - Date.now()));
}

function zuruecksetzen() {
  lauf++;
  lassSchlafen();
  verwerfePdf();
  job = null;
  sessionStorage.removeItem("job");
  document.title = TITEL;
  ladeRaten();
  $("status").hidden = true;
  $("eingaben").disabled = false;
  $("formular").reset();
  Object.values(karten).forEach(leere);
  knopf();
  karten.ruhe.input.focus();
}

function raeumeAnzeige() {
  verwerfePdf();
  $("fertig").hidden = $("loeschen").hidden = true;
  $("ergebnisse").replaceChildren();
  $("schritte").replaceChildren();
  ersatzHinweis.textContent = "";
  upload = null;
}

function geloescht() {
  job = null;
  sessionStorage.removeItem("job");
  raeumeAnzeige();
  abschluss("Gelöscht.", "Gelöscht");
  $("neu").focus();
}

// "Geloescht" erst, wenn das Programm den Auftrag nicht mehr kennt
function warteAufLoeschung(id) {
  const nr = ++lauf;
  job = null;
  sessionStorage.setItem("job", id);
  raeumeAnzeige();
  abschluss("Löschung angefordert. Die Dateien sind noch nicht bestätigt gelöscht.", "Löschung angefordert");
  const pruefe = async () => {
    if (nr !== lauf) return;
    try {
      await anfrage("GET", `/api/jobs/${id}`);
    } catch (fehler) {
      if (fehler.code === 404 && nr === lauf) { geloescht(); return; }
    }
    setTimeout(pruefe, 2000);
  };
  setTimeout(pruefe, 1000);
}

$("loeschen").addEventListener("click", async () => {
  const id = job;
  let antwort = {};
  try {
    antwort = await anfrage("DELETE", `/api/jobs/${id}`);
  } catch (fehler) {
    if (fehler.code !== 404) { melde("Löschen fehlgeschlagen. Läuft das Programm noch?"); return; }
  }
  if (antwort.geloescht === false) { warteAufLoeschung(id); return; }
  lauf++;
  geloescht();
});

$("neu").addEventListener("click", () => {
  // ein noch vorhandener Bericht bleibt nicht unbemerkt liegen
  if (job) anfrage("DELETE", `/api/jobs/${job}`).catch(() => {});
  zuruecksetzen();
});

// nur im Netzbetrieb vorhanden: das Cookie wird geloescht, dann zeigt die Startseite die Anmeldung
if ($("abmelden")) {
  $("abmelden").addEventListener("click", async () => {
    abgemeldet = true; // unterdrueckt die 401-Behandlung der Sitzungspruefung
    sessionStorage.clear();
    try { await fetch("/abmelden", { method: "POST", headers: KOPF }); } catch (fehler) { /* Neuladen zeigt den Stand */ }
    location.assign("/");
  });
}

knopf();
ladeRaten();
setInterval(() => { if (!$("balken").hidden && $("restzeit").textContent) zeigeRest(true); }, 1000);
// Neuladen der Seite: laufende oder fertige Untersuchung wieder anzeigen
if (sessionStorage.getItem("job")) {
  job = sessionStorage.getItem("job");
  upload = null;
  zeigeStatus();
  frage(lauf);
}

// am Handy nur die Kernwerte zeigen, Einzelheiten aufklappbar
if (typeof matchMedia === "function") {
  const schmal = matchMedia("(max-width: 639px)");
  const hinweis = () => { $("hinweis-mehr").open = !schmal.matches; };
  hinweis();
  if (schmal.addEventListener) schmal.addEventListener("change", hinweis);
}
