"""Installierbare Web-App (Android/Browser): Manifest, Service Worker und Icons.

Ohne Anmeldung erreichbar (Browser laden Manifest/Icons ohne Cookies); enthalten keine Daten.
Der Service Worker speichert nur statische Dateien – nie Seiten mit Reisedaten.
"""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from functools import cache

from fastapi import APIRouter, Request
from fastapi.responses import Response

from reisekosten.seiten import statische_datei
from reisekosten.web import pfad

router = APIRouter()

AKZENT = (0x0B, 0x5C, 0xAD)


@router.get("/manifest.webmanifest")
def manifest(request: Request) -> Response:
    basis = pfad(request, "")
    daten = {
        "name": "Reisekosten",
        "short_name": "Reisekosten",
        "lang": "de",
        "start_url": f"{basis}/",
        "scope": f"{basis}/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#eef2f8",
        "icons": [
            {
                "src": f"{basis}/icon-{g}.png",
                "sizes": f"{g}x{g}",
                "type": "image/png",
                "purpose": "any maskable",
            }
            for g in (192, 512)
        ],
    }
    return Response(json.dumps(daten, ensure_ascii=False), media_type="application/manifest+json")


SERVICE_WORKER = """// Reisekosten – nur statische Dateien zwischenspeichern, Seiten immer frisch vom Server.
"use strict";
const SPEICHER = "reisekosten-statisch-v%(version)s";
const STATISCH = ["%(basis)s/statisch/stil.css", "%(basis)s/statisch/app.js", "%(basis)s/statisch/thema.js",
  "%(basis)s/icon-192.png"];
self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(SPEICHER).then((c) => c.addAll(STATISCH)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((namen) => Promise.all(
    namen.filter((n) => n !== SPEICHER).map((n) => caches.delete(n)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin || !STATISCH.includes(url.pathname)) {
    return;  // Browser-Standard: Netzwerk
  }
  e.respondWith(caches.match(e.request).then((treffer) => treffer || fetch(e.request)));
});
"""


@cache
def statisch_version() -> str:
    """Kurzer Hash über die zwischengespeicherten Dateien: ändert sich eine, lädt die App sie neu."""
    inhalt = "".join(statische_datei(name) for name in ("stil.css", "app.js", "thema.js"))
    return hashlib.sha256(inhalt.encode("utf-8")).hexdigest()[:12]


@router.get("/sw.js")
def service_worker(request: Request) -> Response:
    inhalt = SERVICE_WORKER % {"version": statisch_version(), "basis": pfad(request, "")}
    return Response(inhalt, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


def _chunk(art: bytes, daten: bytes) -> bytes:
    return (
        struct.pack(">I", len(daten)) + art + daten + struct.pack(">I", zlib.crc32(art + daten) & 0xFFFFFFFF)
    )


@cache
def icon_png(groesse: int) -> bytes:
    """Schlichtes Icon: blaue Fläche, weißes Ticket mit Linie – erzeugt, keine Bilddatei im Repository."""
    rand = groesse // 5  # sicherer Bereich für „maskable“
    zeilen = []
    for y in range(groesse):
        zeile = bytearray([0])  # Filter: keiner
        for x in range(groesse):
            im_ticket = (
                rand <= x < groesse - rand and rand + groesse // 10 <= y < groesse - rand - groesse // 10
            )
            linie = (
                im_ticket
                and abs(y - groesse // 2) < max(1, groesse // 48)
                and x < groesse - rand - groesse // 8
            )
            if im_ticket and not linie:
                zeile += bytes((255, 255, 255))
            else:
                zeile += bytes(AKZENT)
        zeilen.append(bytes(zeile))
    kopf = struct.pack(">IIBBBBB", groesse, groesse, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", kopf)
        + _chunk(b"IDAT", zlib.compress(b"".join(zeilen), 9))
        + _chunk(b"IEND", b"")
    )


def _icon(groesse: int) -> Response:
    return Response(
        icon_png(groesse), media_type="image/png", headers={"Cache-Control": "public, max-age=86400"}
    )


@router.get("/icon-192.png")
def icon_192() -> Response:
    return _icon(192)


@router.get("/icon-512.png")
def icon_512() -> Response:
    return _icon(512)
