// Darstellung hell/dunkel/automatisch je Gerät (localStorage). Läuft im <head> vor dem Zeichnen, damit die
// Seite nicht erst hell aufblitzt. Das Stylesheet kennt nur :root[data-thema="dunkel"]; „automatisch“ folgt
// der Einstellung des Geräts und wechselt live mit. Ohne Skript bleibt die App hell.
"use strict";
(() => {
  const wurzel = document.documentElement;
  const geraetDunkel = window.matchMedia("(prefers-color-scheme: dark)");
  const WAHLEN = ["auto", "hell", "dunkel"];
  const lies = () => {
    try {
      const wert = window.localStorage.getItem("thema");
      return WAHLEN.includes(wert) ? wert : "auto";
    } catch {
      return "auto";  // z. B. privater Modus ohne Speicher
    }
  };
  const anwenden = () => {
    const wahl = lies();
    const dunkel = wahl === "dunkel" || (wahl === "auto" && geraetDunkel.matches);
    wurzel.dataset.thema = dunkel ? "dunkel" : "hell";
    document.querySelectorAll('meta[name="theme-color"]').forEach((m) => {
      m.setAttribute("content", dunkel ? "#101218" : "#eef2f8");
    });
    const schema = document.querySelector('meta[name="color-scheme"]');
    if (schema) schema.setAttribute("content", dunkel ? "dark" : "light");
    document.querySelectorAll('input[name="thema"]').forEach((feld) => { feld.checked = feld.value === wahl; });
  };
  anwenden();
  geraetDunkel.addEventListener("change", anwenden);
  document.addEventListener("DOMContentLoaded", anwenden);
  document.addEventListener("change", (e) => {
    const feld = e.target;
    if (!(feld instanceof HTMLInputElement) || feld.name !== "thema" || !WAHLEN.includes(feld.value)) return;
    try { window.localStorage.setItem("thema", feld.value); } catch { /* nur für diese Seite */ }
    anwenden();
  });
})();
