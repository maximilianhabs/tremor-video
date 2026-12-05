// Prueft app.js mit einem Minimal-DOM (nur Node, keine Pakete). Aufruf: node web_ui_test.js <app.js>
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

class El {
  constructor() {
    this.kinder = {}; this.hoerer = {}; this.dataset = {}; this.files = []; this.value = ""; this.klicks = 0;
    this.textContent = ""; this.hidden = false; this.disabled = false; const k = new Set(); this.classList = { add: (c) => k.add(c), remove: (c) => k.delete(c), contains: (c) => k.has(c) };
  }
  querySelector(s) { return (this.kinder[s] ||= new El()); }
  addEventListener(art, f) { this.hoerer[art] = f; }
  loese(art) { return this.hoerer[art]?.({ preventDefault() {} }); }
  setAttribute() {} removeAttribute() {} load() {} focus() {} reset() {} append() {} after() {} replaceChildren() {} before() {}
  click() { this.klicks++; }
}
const ids = {};
const karten = ["ruhe", "halte"].map((r) => Object.assign(new El(), { dataset: { rolle: r } }));
const anfragen = [];
let loeschAntwort = { geloescht: true };
let sperren = 0, freigaben = 0;
let status = 200, neuGeladen = 0;
const gemerkt = {};
const geteilt = [];
const doc = {};
const navigator = {
  userAgent: "Mozilla/5.0 (Macintosh)", maxTouchPoints: 0,
  wakeLock: { request: async () => { sperren++; return { release: async () => { freigaben++; }, addEventListener() {} }; } },
  canShare: () => true,
  share: async (d) => { geteilt.push(d.files[0].name); },
};
const kontext = vm.createContext({
  navigator, File, Blob, matchMedia: () => ({ matches: true }),
  document: {
    visibilityState: "visible", addEventListener: (art, f) => { doc[art] = f; },
    title: "T", body: new El(), querySelectorAll: () => karten,
    getElementById: (i) => (ids[i] ||= new El()), createElement: () => new El(),
  },
  addEventListener() {}, setTimeout: () => 0, clearTimeout() {}, setInterval: () => 0,
  sessionStorage: { getItem: () => null, setItem: (k, v) => { gemerkt[k] = v; }, removeItem() {} },
  location: { reload: () => { neuGeladen++; } },
  URL: { createObjectURL: () => "blob:x", revokeObjectURL() {} },
  fetch: async (pfad, o = {}) => {
    anfragen.push(`${o.method || "GET"} ${pfad}`);
    return { ok: status === 200, status, blob: async () => new Blob(["%PDF"]), json: async () => (o.method === "DELETE" ? loeschAntwort : {}) };
  },
});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), kontext);
const js = (code) => vm.runInContext(code, kontext);
const geloescht = () => anfragen.filter((a) => a.startsWith("DELETE"));
const datei = (name, size = 10) => ({ name, size });
const waehle = (feld, d) => { feld.files = d ? [d] : []; feld.loese("change"); };
const ungueltig = [datei("a.avi"), datei("a.mov", 0), datei("a.mov", 101 * 1024 * 1024)];

(async () => {
  // vor dem Start: ungueltige Datei oder Abbruch laesst die Auswahl stehen
  const k = js("karten.ruhe");
  waehle(k.input, datei("alt.mov"));
  for (const d of ungueltig) {
    waehle(k.input, d);
    assert.strictEqual(k.datei.name, "alt.mov");
    assert.match(k.warnung.textContent, /bisherige Auswahl bleibt/);
  }
  k.input.loese("cancel");
  assert.match(k.warnung.textContent, /Keine neue Datei/);
  assert.strictEqual(k.datei.name, "alt.mov");

  // nach dem Ergebnis: erst waehlen und pruefen, dann loeschen
  waehle(js("karten.halte").input, datei("h.mov"));
  js("job = 'abc'; ersetze('ruhe')");
  const ersatz = js("ersatz");
  assert.strictEqual(ersatz.klicks, 1);
  assert.deepStrictEqual(geloescht(), []);
  ersatz.loese("cancel");
  for (const d of [null, ...ungueltig]) {
    waehle(ersatz, d);
    assert.match(js("ersatzHinweis").textContent, /unverändert/);
  }
  assert.deepStrictEqual(geloescht(), []);
  assert.strictEqual(js("job"), "abc");
  assert.strictEqual(k.datei.name, "alt.mov");
  waehle(ersatz, datei("neu.mov"));
  assert.deepStrictEqual(geloescht(), ["DELETE /api/jobs/abc"]);
  assert.strictEqual(k.datei.name, "neu.mov");
  assert.strictEqual(js("karten.halte").datei.name, "h.mov");

  // Loeschen: "angefordert" wird nicht als "Geloescht" gemeldet
  loeschAntwort = { geloescht: false };
  js("job = 'def'");
  await ids.loeschen.loese("click");
  assert.match(ids.meldung.textContent, /Löschung angefordert/);
  loeschAntwort = { geloescht: true };
  js("job = 'ghi'");
  await ids.loeschen.loese("click");
  assert.strictEqual(ids.meldung.textContent, "Gelöscht.");

  // iPhone/iPad-Erkennung
  const ios = js("istIOS");
  assert.ok(ios({ userAgent: "iPhone", maxTouchPoints: 5 }));
  assert.ok(ios({ userAgent: "Macintosh", maxTouchPoints: 5 }));
  assert.ok(!ios({ userAgent: "Macintosh", maxTouchPoints: 0 }));
  assert.ok(!ios({ userAgent: "Android", maxTouchPoints: 5 }));
  assert.strictEqual(karten[0].querySelector(".ios-tipp").hidden, true);

  // Wake Lock: anfordern, nach Rueckkehr erneut, am Ende freigeben; Fehler still
  sperren = freigaben = 0;
  await js("haltWach()");
  assert.strictEqual(sperren, 1);
  js("wachSperre = null");                      // der Browser hat beim Verbergen freigegeben
  await doc.visibilitychange();
  assert.strictEqual(sperren, 2);
  js("abschluss('x')");
  assert.strictEqual(freigaben, 1);
  await doc.visibilitychange();
  assert.strictEqual(sperren, 2);
  navigator.wakeLock.request = async () => { throw new Error("nein"); };
  await js("haltWach()");
  js("lassSchlafen()");

  // Teilen: vorab geladen, synchron im Klick, nach dem Loeschen verworfen
  await js("bereiteTeilen('/api/jobs/x/bericht.pdf')");
  assert.strictEqual(ids.teilen.hidden, false);
  assert.strictEqual(ids.teilen.className, "primaer");
  ids.teilen.loese("click");
  assert.deepStrictEqual(geteilt, ["Tremorbericht.pdf"]);
  const spaet = js("bereiteTeilen('/api/jobs/x/bericht.pdf')");
  js("raeumeAnzeige()");                        // geloescht, waehrend noch geladen wird
  await spaet;
  assert.strictEqual(js("teilDatei"), null);
  assert.strictEqual(ids.teilen.hidden, true);
  navigator.canShare = () => false;
  await js("bereiteTeilen('/api/jobs/x/bericht.pdf')");
  assert.strictEqual(ids.teilen.hidden, true);
  // abgelaufene Sitzung: einmal neu laden (Anmeldeseite), Hinweis merken
  await js("pruefeSitzung()");
  assert.strictEqual(neuGeladen, 0);
  status = 401;
  await js("anfrage('GET', '/api/jobs/x')").catch(() => {});
  await js("pruefeSitzung()");
  assert.strictEqual(neuGeladen, 1);
  assert.strictEqual(gemerkt.abgelaufen, "1");
  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
