"use strict";
const $ = (id) => document.getElementById(id);

if (sessionStorage.getItem("abgelaufen")) {
  $("abgelaufen").hidden = false;
  sessionStorage.removeItem("abgelaufen");
}
$("passwort").focus();

$("zeigen").addEventListener("click", () => {
  const offen = $("passwort").type === "password";
  $("passwort").type = offen ? "text" : "password";
  $("zeigen").textContent = offen ? "verbergen" : "anzeigen";
  $("zeigen").setAttribute("aria-pressed", String(offen));
});

function melde(text) {
  $("fehler").textContent = text;
  $("passwort").setAttribute("aria-invalid", String(!!text));
}

$("anmeldung").addEventListener("submit", async (e) => {
  e.preventDefault();
  if ($("los").disabled) return;
  const passwort = $("passwort").value;
  if (!passwort) { melde("Bitte geben Sie das Passwort ein."); return; }
  $("los").disabled = true;
  melde("");
  try {
    const antwort = await fetch("/anmelden", {
      method: "POST", headers: { "X-Tremor": "1" }, body: JSON.stringify({ passwort }),
    });
    if (antwort.ok) { location.reload(); return; }
    const daten = await antwort.json().catch(() => ({}));
    melde(daten.fehler || "Anmeldung fehlgeschlagen.");
  } catch {
    melde("Keine Verbindung zum Server. Bitte erneut versuchen.");
  }
  $("los").disabled = false;
  $("passwort").select();
});
