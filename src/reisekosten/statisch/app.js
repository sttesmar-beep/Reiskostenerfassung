// Kleine Helfer ohne Inline-Skripte (CSP): Drucken, Rückfrage vor dem Löschen, Service Worker.
"use strict";
document.addEventListener("click", (e) => {
  const ziel = e.target instanceof Element ? e.target.closest("[data-drucken]") : null;
  if (ziel) { e.preventDefault(); window.print(); }
});
// „Lädt …“: Seiten, die auf Google warten (Gmail, Drive), zeigen sofort, dass etwas passiert.
const zeigeLaden = (knopf) => {
  document.body.classList.add("laedt");
  if (knopf instanceof HTMLElement) { knopf.classList.add("laedt-knopf"); knopf.setAttribute("aria-busy", "true"); }
};
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (form instanceof HTMLFormElement && form.dataset.rueckfrage && !window.confirm(form.dataset.rueckfrage)) {
    e.preventDefault();
    return;
  }
  if (form instanceof HTMLFormElement && form.hasAttribute("data-laedt")) zeigeLaden(e.submitter);
});
document.addEventListener("click", (e) => {
  const link = e.target instanceof Element ? e.target.closest("a[data-laedt]") : null;
  if (link && e.button === 0 && !e.ctrlKey && !e.metaKey && !e.shiftKey && !e.altKey) zeigeLaden(link);
});
// Zurückblättern zeigt die Seite aus dem Zwischenspeicher: Anzeige wieder entfernen.
window.addEventListener("pageshow", () => {
  document.body.classList.remove("laedt");
  document.querySelectorAll(".laedt-knopf").forEach((k) => { k.classList.remove("laedt-knopf"); k.removeAttribute("aria-busy"); });
});
if ("serviceWorker" in navigator && document.body.dataset.sw) {
  navigator.serviceWorker.register(document.body.dataset.sw, { scope: document.body.dataset.scope });
}

// Fortschritt eines Updates (Seite „System“): alle 2 s nachfragen. Beim Umschalten ist die App kurz weg;
// danach meldet sich die neue Version, und die Seite lädt einmal neu (neue Version, neue Dateien).
const fortschritt = document.querySelector("[data-update-status]");
if (fortschritt) {
  const feld = (name) => fortschritt.querySelector(`[data-feld="${name}"]`);
  const aktiv = (zustand) => zustand === "laeuft" || zustand === "angefordert";
  const texte = {
    angefordert: "Angefordert – wartet auf den Start auf dem Server …",
    erfolgreich: "Update erfolgreich",
    aktuell: "Schon aktuell – nichts zu tun",
    fehlgeschlagen: "Update fehlgeschlagen – alter Stand läuft weiter",
  };
  const zeige = (d) => {
    feld("zustand").textContent = d.zustand === "laeuft" ? `Läuft: ${d.text}` : (texte[d.zustand] || d.zustand);
    feld("grund").textContent = `Grund: ${d.grund}`;
    feld("grund").hidden = !d.grund || !["fehlgeschlagen", "laeuft"].includes(d.zustand);
    feld("veraltet").hidden = !d.veraltet;
    feld("balken").max = d.schritte;
    feld("balken").value = d.zustand === "aktuell" ? d.schritte : d.schritt;
    fortschritt.querySelectorAll("[data-schritt]").forEach((li) => {
      const n = Number(li.dataset.schritt);
      let klasse = "";
      if (d.zustand === "erfolgreich" || n < d.schritt) klasse = "erledigt";
      else if (n === d.schritt && d.zustand === "laeuft") klasse = "aktiv";
      else if (n === d.schritt && d.zustand === "fehlgeschlagen") klasse = "fehler";
      li.className = klasse;
    });
    feld("protokoll").textContent = d.protokoll.join("\n");
  };
  const frage = async () => {
    try {
      const antwort = await fetch(fortschritt.dataset.updateStatus, { cache: "no-store" });
      if (!antwort.ok || !(antwort.headers.get("content-type") || "").includes("json")) throw new Error("weg");
      const d = await antwort.json();
      zeige(d);
      if (!aktiv(d.zustand)) {
        window.setTimeout(() => window.location.reload(), 1500);
        return;
      }
    } catch {
      feld("zustand").textContent = "Die App startet neu – bitte kurz warten …";
    }
    window.setTimeout(frage, 2000);
  };
  if (aktiv(fortschritt.dataset.zustand)) window.setTimeout(frage, 2000);
}

// Blättern durch Wischen (Planung): nur deutlich waagerechte, zügige Bewegungen, nie in Eingabefeldern,
// damit normales Scrollen und Tippen unberührt bleiben.
const wischflaeche = document.querySelector("[data-wischen]");
if (wischflaeche) {
  let start = null;
  wischflaeche.addEventListener("touchstart", (e) => {
    const feld = e.target instanceof Element && e.target.closest("input, textarea, select, button");
    const t = e.touches[0];
    start = e.touches.length === 1 && !feld ? { x: t.clientX, y: t.clientY, zeit: Date.now() } : null;
  }, { passive: true });
  wischflaeche.addEventListener("touchend", (e) => {
    if (!start) return;
    const t = e.changedTouches[0];
    const dx = t.clientX - start.x;
    const dy = t.clientY - start.y;
    const ziel = dx > 0 ? wischflaeche.dataset.frueher : wischflaeche.dataset.spaeter;
    if (ziel && Date.now() - start.zeit < 800 && Math.abs(dx) > 80 && Math.abs(dx) > 2 * Math.abs(dy)) {
      window.location.assign(ziel);
    }
    start = null;
  }, { passive: true });
}
