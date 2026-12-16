"""Lesen und Schreiben der Fachdaten (nur parametrisierte Abfragen)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from reisekosten.berechnung import (
    Aufenthalt,
    BahnCard,
    Belegposition,
    Fahrtkostenvariante,
    Grunddaten,
    Positionsart,
    Stand,
    pruefe_aufenthalt,
)


def _dez(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _datum(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)


@contextmanager
def transaktion(db: sqlite3.Connection) -> Iterator[None]:
    """Mehrere Schritte ganz oder gar nicht (die Verbindung arbeitet sonst ohne Transaktion)."""
    db.execute("BEGIN")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK")
        raise
    db.execute("COMMIT")


# --- Grunddaten -------------------------------------------------------------------------------------


def lade_grunddaten(db: sqlite3.Connection) -> Grunddaten:
    z = db.execute("SELECT * FROM grunddaten WHERE id = 1").fetchone()
    if z is None:
        return Grunddaten()
    return Grunddaten(
        dhf_beginn=_datum(z["dhf_beginn"]),
        wohnort=z["wohnort"],
        arbeitsort=z["arbeitsort"],
        km_familienheimfahrt=z["km_familienheimfahrt"],
        km_arbeitsweg=z["km_arbeitsweg"],
        fahrtkostenvariante=Fahrtkostenvariante(z["fahrtkostenvariante"]),
        bundesland=z["bundesland"],
    )


def speichere_grunddaten(db: sqlite3.Connection, g: Grunddaten) -> None:
    db.execute(
        "INSERT INTO grunddaten (id, dhf_beginn, wohnort, arbeitsort, km_familienheimfahrt, km_arbeitsweg,"
        " fahrtkostenvariante, bundesland) VALUES (1, ?, ?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(id) DO UPDATE SET dhf_beginn = excluded.dhf_beginn, wohnort = excluded.wohnort,"
        " arbeitsort = excluded.arbeitsort, km_familienheimfahrt = excluded.km_familienheimfahrt,"
        " km_arbeitsweg = excluded.km_arbeitsweg, fahrtkostenvariante = excluded.fahrtkostenvariante,"
        " bundesland = excluded.bundesland",
        (
            g.dhf_beginn.isoformat() if g.dhf_beginn else None,
            g.wohnort,
            g.arbeitsort,
            g.km_familienheimfahrt,
            g.km_arbeitsweg,
            g.fahrtkostenvariante.value,
            g.bundesland,
        ),
    )


# --- Aufenthalte ------------------------------------------------------------------------------------


def _positionen(db: sqlite3.Connection, aufenthalt_id: int) -> tuple[Belegposition, ...]:
    zeilen = db.execute(
        "SELECT id, art, betrag, naechte, beleg_id FROM belegposition WHERE aufenthalt_id = ? ORDER BY id",
        (aufenthalt_id,),
    )
    return tuple(
        Belegposition(Positionsart(z["art"]), Decimal(z["betrag"]), z["naechte"], z["id"], z["beleg_id"])
        for z in zeilen
    )


def _aufenthalt(db: sqlite3.Connection, z: sqlite3.Row) -> Aufenthalt:
    return Aufenthalt(
        id=z["id"],
        anreise=datetime.fromisoformat(z["anreise"]),
        abreise=datetime.fromisoformat(z["abreise"]),
        familienheimfahrt=bool(z["familienheimfahrt"]),
        buerotage=z["buerotage"],
        km_arbeitsweg=z["km_arbeitsweg"],
        gestellt_fruehstueck=z["gestellt_fruehstueck"],
        gestellt_mittag_abend=z["gestellt_mittag_abend"],
        erstattung_arbeitgeber=Decimal(z["erstattung_arbeitgeber"]),
        positionen=_positionen(db, z["id"]),
        personen_hinweis=bool(z["personen_hinweis"]),
        unterkunft_name=z["unterkunft"],
        notiz=z["notiz"],
        vergleichspreis=_dez(z["vergleichspreis"]),
        stand=Stand(z["stand"]),
        storno_bis=None if z["storno_bis"] is None else datetime.fromisoformat(z["storno_bis"]),
    )


def liste_aufenthalte(db: sqlite3.Connection) -> list[Aufenthalt]:
    zeilen = db.execute("SELECT * FROM aufenthalt ORDER BY anreise, id").fetchall()
    return [_aufenthalt(db, z) for z in zeilen]


def lade_aufenthalt(db: sqlite3.Connection, aufenthalt_id: int) -> Aufenthalt | None:
    z = db.execute("SELECT * FROM aufenthalt WHERE id = ?", (aufenthalt_id,)).fetchone()
    return None if z is None else _aufenthalt(db, z)


def speichere_aufenthalt(db: sqlite3.Connection, a: Aufenthalt) -> int:
    """Legt an (id 0) oder ändert; Positionen werden getrennt gepflegt. Gibt die ID zurück."""
    pruefe_aufenthalt(a)
    werte = (
        a.anreise.isoformat(timespec="minutes"),
        a.abreise.isoformat(timespec="minutes"),
        a.unterkunft_name,
        a.notiz,
        int(a.familienheimfahrt),
        a.buerotage,
        a.km_arbeitsweg,
        a.gestellt_fruehstueck,
        a.gestellt_mittag_abend,
        str(a.erstattung_arbeitgeber),
        None if a.vergleichspreis is None else str(a.vergleichspreis),
        int(a.personen_hinweis),
        a.stand.value,
        None if a.storno_bis is None else a.storno_bis.isoformat(timespec="minutes"),
    )
    spalten = (
        "anreise, abreise, unterkunft, notiz, familienheimfahrt, buerotage, km_arbeitsweg,"
        " gestellt_fruehstueck, gestellt_mittag_abend, erstattung_arbeitgeber, vergleichspreis,"
        " personen_hinweis, stand, storno_bis"
    )
    if a.id == 0:
        cur = db.execute(
            f"INSERT INTO aufenthalt ({spalten}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",  # noqa: S608  # sql-erlaubt: feste Spaltennamen
            werte,
        )
        return int(cur.lastrowid or 0)
    zuweisung = ", ".join(f"{s.strip()} = ?" for s in spalten.split(","))
    db.execute(f"UPDATE aufenthalt SET {zuweisung} WHERE id = ?", (*werte, a.id))  # noqa: S608  # sql-erlaubt: feste Spaltennamen
    return a.id


def loesche_aufenthalt(db: sqlite3.Connection, aufenthalt_id: int) -> list[str]:
    """Löscht den Aufenthalt samt Positionen und Belegeinträgen; gibt die Belegdateien zum Löschen zurück."""
    dateien = [
        z["datei"] for z in db.execute("SELECT datei FROM beleg WHERE aufenthalt_id = ?", (aufenthalt_id,))
    ]
    db.execute("DELETE FROM aufenthalt WHERE id = ?", (aufenthalt_id,))
    return dateien


def fuege_position_hinzu(db: sqlite3.Connection, aufenthalt_id: int, p: Belegposition) -> None:
    db.execute(
        "INSERT INTO belegposition (aufenthalt_id, art, betrag, naechte, beleg_id) VALUES (?, ?, ?, ?, ?)",
        (aufenthalt_id, p.art.value, str(p.betrag), p.naechte, p.beleg_id),
    )


def loesche_positionen_von(db: sqlite3.Connection, aufenthalt_id: int, beleg_id: int | None) -> int:
    """Entfernt die Positionen, die aus einem Beleg stammen (None: alle der Woche); gibt die Anzahl zurück."""
    if beleg_id is None:
        cur = db.execute("DELETE FROM belegposition WHERE aufenthalt_id = ?", (aufenthalt_id,))
    else:
        cur = db.execute(
            "DELETE FROM belegposition WHERE aufenthalt_id = ? AND beleg_id = ?", (aufenthalt_id, beleg_id)
        )
    return cur.rowcount


def setze_stand(db: sqlite3.Connection, aufenthalt_id: int, stand: Stand) -> None:
    """Abgerechnet: die Stornofrist ist dann ohne Bedeutung und wird entfernt."""
    if stand == Stand.ABGERECHNET:
        db.execute(
            "UPDATE aufenthalt SET stand = ?, storno_bis = NULL WHERE id = ?", (stand.value, aufenthalt_id)
        )
    else:
        db.execute("UPDATE aufenthalt SET stand = ? WHERE id = ?", (stand.value, aufenthalt_id))


def loesche_position(db: sqlite3.Connection, aufenthalt_id: int, position_id: int) -> None:
    db.execute("DELETE FROM belegposition WHERE id = ? AND aufenthalt_id = ?", (position_id, aufenthalt_id))


# --- BahnCard ---------------------------------------------------------------------------------------


def liste_bahncards(db: sqlite3.Connection) -> tuple[BahnCard, ...]:
    zeilen = db.execute("SELECT * FROM bahncard ORDER BY zahlungsdatum, id")
    return tuple(
        BahnCard(
            zahlungsdatum=date.fromisoformat(z["zahlungsdatum"]),
            preis=Decimal(z["preis"]),
            versteuert=bool(z["versteuert"]),
            id=z["id"],
            bezeichnung=z["bezeichnung"],
            gueltig_ab=_datum_oder_none(z["gueltig_ab"]),
            gueltig_bis=_datum_oder_none(z["gueltig_bis"]),
        )
        for z in zeilen
    )


def _datum_oder_none(wert: str | None) -> date | None:
    return date.fromisoformat(wert) if wert else None


def _iso_oder_none(wert: date | None) -> str | None:
    return wert.isoformat() if wert else None


def lege_bahncard_an(db: sqlite3.Connection, b: BahnCard) -> int:
    cur = db.execute(
        "INSERT INTO bahncard (bezeichnung, zahlungsdatum, preis, versteuert, gueltig_ab, gueltig_bis)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (
            b.bezeichnung,
            b.zahlungsdatum.isoformat(),
            str(b.preis),
            int(b.versteuert),
            _iso_oder_none(b.gueltig_ab),
            _iso_oder_none(b.gueltig_bis),
        ),
    )
    return int(cur.lastrowid or 0)


def setze_bahncard_gueltigkeit(db: sqlite3.Connection, bahncard_id: int, ab: date, bis: date | None) -> bool:
    cur = db.execute(
        "UPDATE bahncard SET gueltig_ab = ?, gueltig_bis = ? WHERE id = ?",
        (ab.isoformat(), _iso_oder_none(bis), bahncard_id),
    )
    return cur.rowcount == 1


def loesche_bahncard(db: sqlite3.Connection, bahncard_id: int) -> list[str]:
    dateien = [
        z["datei"] for z in db.execute("SELECT datei FROM beleg WHERE bahncard_id = ?", (bahncard_id,))
    ]
    db.execute("DELETE FROM bahncard WHERE id = ?", (bahncard_id,))
    return dateien


# --- Belege -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Beleg:
    id: int
    aufenthalt_id: int | None
    bahncard_id: int | None
    datei: str  # relativ zum Datenverzeichnis, z. B. belege/2026/<uuid>.pdf
    originalname: str
    typ: str
    groesse: int
    hochgeladen: str
    buchung: bool = False  # Buchungsbestätigung (vorläufig), keine Rechnung


def _beleg(z: sqlite3.Row) -> Beleg:
    return Beleg(
        z["id"],
        z["aufenthalt_id"],
        z["bahncard_id"],
        z["datei"],
        z["originalname"],
        z["typ"],
        z["groesse"],
        z["hochgeladen"],
        bool(z["buchung"]),
    )


def lege_beleg_an(db: sqlite3.Connection, b: Beleg) -> int:
    cur = db.execute(
        "INSERT INTO beleg (aufenthalt_id, bahncard_id, datei, originalname, typ, groesse, hochgeladen,"
        " buchung)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            b.aufenthalt_id,
            b.bahncard_id,
            b.datei,
            b.originalname,
            b.typ,
            b.groesse,
            b.hochgeladen,
            int(b.buchung),
        ),
    )
    return int(cur.lastrowid or 0)


def liste_belege(db: sqlite3.Connection) -> list[Beleg]:
    return [_beleg(z) for z in db.execute("SELECT * FROM beleg ORDER BY id")]


def lade_beleg(db: sqlite3.Connection, beleg_id: int) -> Beleg | None:
    z = db.execute("SELECT * FROM beleg WHERE id = ?", (beleg_id,)).fetchone()
    return None if z is None else _beleg(z)


def loesche_beleg(db: sqlite3.Connection, beleg_id: int) -> None:
    db.execute("DELETE FROM beleg WHERE id = ?", (beleg_id,))


# --- Entwürfe: hochgeladene Rechnung ohne Woche --------------------------------------------------------


def lege_entwurf_an(db: sqlite3.Connection, b: Beleg) -> int:
    cur = db.execute(
        "INSERT INTO entwurf (datei, originalname, typ, groesse, hochgeladen, buchung)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (b.datei, b.originalname, b.typ, b.groesse, b.hochgeladen, int(b.buchung)),
    )
    return int(cur.lastrowid or 0)


def _entwurf(z: sqlite3.Row) -> Beleg:
    return Beleg(
        z["id"],
        None,
        None,
        z["datei"],
        z["originalname"],
        z["typ"],
        z["groesse"],
        z["hochgeladen"],
        bool(z["buchung"]),
    )


def liste_entwuerfe(db: sqlite3.Connection) -> list[Beleg]:
    return [_entwurf(z) for z in db.execute("SELECT * FROM entwurf ORDER BY id")]


def lade_entwurf(db: sqlite3.Connection, entwurf_id: int) -> Beleg | None:
    z = db.execute("SELECT * FROM entwurf WHERE id = ?", (entwurf_id,)).fetchone()
    return None if z is None else _entwurf(z)


def loesche_entwurf(db: sqlite3.Connection, entwurf_id: int) -> None:
    db.execute("DELETE FROM entwurf WHERE id = ?", (entwurf_id,))


def entwurf_zuordnen(db: sqlite3.Connection, entwurf: Beleg, aufenthalt_id: int, buchung: bool) -> int:
    """Macht aus dem Entwurf einen Beleg der Woche (gleiche Datei); gibt die Beleg-ID zurück."""
    beleg_id = lege_beleg_an(db, replace(entwurf, id=0, aufenthalt_id=aufenthalt_id, buchung=buchung))
    # Gmail-Herkunft wandert mit (sonst löschte ON DELETE SET NULL die Verknüpfung)
    db.execute(
        "UPDATE gmail_anhang SET beleg_id = ?, entwurf_id = NULL WHERE entwurf_id = ?", (beleg_id, entwurf.id)
    )
    loesche_entwurf(db, entwurf.id)
    return beleg_id


# --- Drive-Ordner -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class DriveEintrag:
    id: str
    name: str
    status: str  # "uebernommen" oder "ignoriert"
    geaendert: str


def liste_drive(db: sqlite3.Connection) -> dict[str, DriveEintrag]:
    return {
        z["id"]: DriveEintrag(z["id"], z["name"], z["status"], z["geaendert"])
        for z in db.execute("SELECT * FROM drive_datei ORDER BY geaendert DESC, id")
    }


def merke_drive(db: sqlite3.Connection, e: DriveEintrag) -> None:
    """Wirft sqlite3.IntegrityError, wenn die Datei schon gemerkt ist (doppeltes Übernehmen)."""
    db.execute(
        "INSERT INTO drive_datei (id, name, status, geaendert) VALUES (?, ?, ?, ?)",
        (e.id, e.name, e.status, e.geaendert),
    )


def vergiss_drive(db: sqlite3.Connection, datei_id: str) -> bool:
    return db.execute("DELETE FROM drive_datei WHERE id = ?", (datei_id,)).rowcount > 0


@dataclass(frozen=True)
class GmailEintrag(DriveEintrag):
    """Übernommene oder ausgeblendete Gmail-Nachricht bzw. -Anhang; dazu, was daraus wurde."""

    entwurf_id: int | None = None  # noch offener Entwurf
    beleg_id: int | None = None  # Beleg einer Woche
    aufenthalt_id: int | None = None  # Woche dieses Belegs


def liste_gmail(db: sqlite3.Connection) -> dict[str, GmailEintrag]:
    """Gmail-Nachrichten (ID:mail) und -Anhänge (ID = Nachricht:Teil), die übernommen oder ignoriert sind."""
    return {
        z["id"]: GmailEintrag(
            z["id"],
            z["name"],
            z["status"],
            z["geaendert"],
            z["entwurf_id"],
            z["beleg_id"],
            z["aufenthalt_id"],
        )
        for z in db.execute(
            "SELECT g.*, b.aufenthalt_id FROM gmail_anhang g LEFT JOIN beleg b ON b.id = g.beleg_id"
            " ORDER BY g.geaendert DESC, g.id"
        )
    }


def gmail_zu_entwurf(db: sqlite3.Connection, entwurf_id: int) -> str | None:
    """Kennung der Gmail-Übernahme, aus der dieser Entwurf stammt."""
    z = db.execute("SELECT id FROM gmail_anhang WHERE entwurf_id = ?", (entwurf_id,)).fetchone()
    return str(z["id"]) if z else None


def merke_gmail(db: sqlite3.Connection, e: GmailEintrag) -> None:
    """Wirft sqlite3.IntegrityError, wenn der Anhang schon gemerkt ist."""
    db.execute(
        "INSERT INTO gmail_anhang (id, name, status, geaendert, entwurf_id) VALUES (?, ?, ?, ?, ?)",
        (e.id, e.name, e.status, e.geaendert, e.entwurf_id),
    )


def vergiss_gmail(db: sqlite3.Connection, anhang_id: str) -> bool:
    return db.execute("DELETE FROM gmail_anhang WHERE id = ?", (anhang_id,)).rowcount > 0


# --- Einstellungen aus der App ------------------------------------------------------------------------


def lade_einstellung(db: sqlite3.Connection, name: str) -> str | None:
    zeile = db.execute("SELECT wert FROM einstellung WHERE name = ?", (name,)).fetchone()
    return None if zeile is None else str(zeile["wert"])


def setze_einstellung(db: sqlite3.Connection, name: str, wert: str | None) -> None:
    """None löscht die Einstellung (dann gilt der Standard bzw. die Umgebungsvariable)."""
    if wert is None:
        db.execute("DELETE FROM einstellung WHERE name = ?", (name,))
    else:
        db.execute("INSERT OR REPLACE INTO einstellung (name, wert) VALUES (?, ?)", (name, wert))


# --- Bestätigte Wochen ohne Aufenthalt --------------------------------------------------------------


def bestaetigte_wochen(db: sqlite3.Connection) -> dict[date, str]:
    """Montag → Grund."""
    return {
        date.fromisoformat(z["montag"]): z["grund"]
        for z in db.execute("SELECT montag, grund FROM woche_bestaetigt ORDER BY montag")
    }


def bestaetige_woche(db: sqlite3.Connection, montag: date, grund: str, zeit: str) -> None:
    db.execute(
        "INSERT OR REPLACE INTO woche_bestaetigt (montag, grund, bestaetigt) VALUES (?, ?, ?)",
        (montag.isoformat(), grund, zeit),
    )


def nimm_bestaetigung_zurueck(db: sqlite3.Connection, montag: date) -> None:
    db.execute("DELETE FROM woche_bestaetigt WHERE montag = ?", (montag.isoformat(),))


# --- Homeoffice (HO-01): nur bestätigte Monate zählen ----------------------------------------------------


def homeoffice_monate(db: sqlite3.Connection) -> dict[str, str]:
    """Bestätigte Monate ("JJJJ-MM") → Zeitpunkt der Bestätigung."""
    return {
        z["monat"]: z["bestaetigt"]
        for z in db.execute("SELECT monat, bestaetigt FROM homeoffice_monat ORDER BY monat")
    }


def homeoffice_tage(db: sqlite3.Connection) -> list[date]:
    return [date.fromisoformat(z["tag"]) for z in db.execute("SELECT tag FROM homeoffice_tag ORDER BY tag")]


def bestaetige_homeoffice_monat(db: sqlite3.Connection, monat: str, tage: list[date], zeit: str) -> None:
    """Ersetzt die Tage des Monats durch die gewählten (alles oder nichts)."""
    if any(t.strftime("%Y-%m") != monat for t in tage):
        raise ValueError("Homeoffice-Tag außerhalb des Monats")
    with transaktion(db):
        db.execute(
            "INSERT INTO homeoffice_monat (monat, bestaetigt) VALUES (?, ?)"
            " ON CONFLICT(monat) DO UPDATE SET bestaetigt = excluded.bestaetigt",
            (monat, zeit),
        )
        db.execute("DELETE FROM homeoffice_tag WHERE monat = ?", (monat,))
        db.executemany(
            "INSERT INTO homeoffice_tag (tag, monat) VALUES (?, ?)",
            [(t.isoformat(), monat) for t in sorted(set(tage))],
        )


def nimm_homeoffice_monat_zurueck(db: sqlite3.Connection, monat: str) -> None:
    db.execute("DELETE FROM homeoffice_monat WHERE monat = ?", (monat,))  # Tage per ON DELETE CASCADE
