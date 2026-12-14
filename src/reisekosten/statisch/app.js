// Kleine Helfer ohne Inline-Skripte (CSP): Drucken, Rückfrage vor dem Löschen, Service Worker.
"use strict";
document.addEventListener("click", (e) => {
  const ziel = e.target instanceof Element ? e.target.closest("[data-drucken]") : null;
  if (ziel) { e.preventDefault(); window.print(); }
});
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (form instanceof HTMLFormElement && form.dataset.rueckfrage && !window.confirm(form.dataset.rueckfrage)) {
    e.preventDefault();
  }
});
if ("serviceWorker" in navigator && document.body.dataset.sw) {
  navigator.serviceWorker.register(document.body.dataset.sw, { scope: document.body.dataset.scope });
}
