"""Testdaten-Generator: absichtlich gemein, deterministisch (fester Startwert)."""

from __future__ import annotations

import random
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

STARTWERT = 20261214
BERLIN = ZoneInfo("Europe/Berlin")

GEMEINE_TEXTE: tuple[str, ...] = (
    "",
    " ",
    "O'Brien",
    'Hotel "Zur Post"',
    "100 % Rabatt",
    "a_b",
    "; DROP TABLE reise; --",
    "Übernachtung Größe Straße",
    "Ærø – Śląsk – 東京",  # noqa: RUF001 (Gedankenstrich ist Absicht)
    "x" * 500,
)

GRENZDATEN: tuple[date, ...] = (
    date(2026, 1, 1),  # Jahresbeginn
    date(2026, 9, 15),  # Beginn doppelte Haushaltsführung
    date(2026, 12, 14),  # letzter Tag der 3-Monats-Frist
    date(2026, 12, 15),  # erster Tag danach
    date(2026, 12, 31),  # Jahresende
    date(2028, 2, 29),  # Schalttag
)

GRENZZEITEN: tuple[datetime, ...] = (
    datetime(2026, 9, 22, 0, 0, tzinfo=BERLIN),  # Mitternacht
    datetime(2026, 9, 22, 8, 0, tzinfo=BERLIN),  # genau 8 Stunden ab Mitternacht
    datetime(2026, 9, 22, 23, 59, tzinfo=BERLIN),
)

GRENZBETRAEGE: tuple[Decimal, ...] = (
    Decimal("0.00"),
    Decimal("0.01"),
    Decimal("5.60"),
    Decimal("999.99"),
    Decimal("1000.00"),  # Monatsgrenze Unterkunft
    Decimal("1000.01"),
    Decimal("4899.00"),
)


def zufall(startwert: int = STARTWERT) -> random.Random:
    """Eigener Zufallsgenerator mit festem Startwert (nicht kryptografisch, nur für Tests)."""
    return random.Random(startwert)  # noqa: S311


def zufaelliger_text(rng: random.Random) -> str:
    return rng.choice(GEMEINE_TEXTE)


def zufaelliger_betrag(rng: random.Random, maximum: Decimal = Decimal("500.00")) -> Decimal:
    cent = rng.randint(0, int(maximum * 100))
    return Decimal(cent) / 100
