"""Точка входа пакета `dodo`."""

from __future__ import annotations

import logging


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from .app import run

    run()


__all__ = ["main"]
