"""Structured logging with Rich support for the orchestrator and agents."""

import logging
import sys
from pathlib import Path
from datetime import datetime

try:
    from rich.logging import RichHandler
    from rich.console import Console
    _RICH = True
except ImportError:
    _RICH = False

_console = Console() if _RICH else None

_logger = logging.getLogger("devteam")
_logger.setLevel(logging.DEBUG)


def setup(log_level: str = "INFO", log_file: str | None = None):
    _logger.handlers.clear()

    if _RICH:
        handler = RichHandler(console=_console, rich_tracebacks=True, markup=True)
        fmt = "%(message)s"
    else:
        handler = logging.StreamHandler(sys.stdout)
        fmt = "[%(asctime)s] %(levelname)-7s %(name)s | %(message)s"
        handler.setFormatter(logging.Formatter(fmt, datefmt="%H:%M:%S"))

    handler.setLevel(getattr(logging, log_level.upper(), logging.INFO))
    _logger.addHandler(handler)

    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(path, encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter(
            "[%(asctime)s] %(levelname)-7s %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        ))
        _logger.addHandler(fh)

    _logger.propagate = False


def get() -> logging.Logger:
    return _logger


def console() -> "Console | None":
    return _console


# Shorthand helpers
info = lambda msg: _logger.info(msg)
debug = lambda msg: _logger.debug(msg)
warn = lambda msg: _logger.warning(msg)
error = lambda msg: _logger.error(msg)
