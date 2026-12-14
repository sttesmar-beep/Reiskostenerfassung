"""Einheitliches Logging (kein print)."""

from __future__ import annotations

import logging

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def richte_logging_ein(level: str) -> None:
    logging.basicConfig(level=level, format=FORMAT, force=True)
