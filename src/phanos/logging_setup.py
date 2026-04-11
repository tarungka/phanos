"""Centralised logging configuration for Phanos.

Writes a rotating DEBUG-level log to ``data/logs/phanos.log`` and a concise
INFO-level summary to the console. Call :func:`setup_logging` exactly once
at process start — it's idempotent so repeated calls are harmless.

Sensitive values (API keys, passwords, full base64 frames, large tool
payloads) SHOULD be truncated or redacted before being passed into log
calls — the formatter does not do this automatically. The helper
:func:`redact` is provided for that purpose.

Environment variables:
    PHANOS_LOG_FILE          Override the log file path (default: data/logs/phanos.log)
    PHANOS_LOG_MAX_BYTES     Rotation threshold in bytes (default: 25 MB)
    PHANOS_LOG_BACKUP_COUNT  How many rotated backups to keep (default: 5)
    PHANOS_LOG_LEVEL         File log level (default: DEBUG)
    PHANOS_CONSOLE_LOG_LEVEL Console log level (default: INFO). Set to DEBUG for verbose terminal output.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
from pathlib import Path
from typing import Any

# Anchor the default log directory to the project root so that launching the
# server from any CWD (e.g. `cd frontend && python -m phanos.web.app`) always
# writes to the same canonical location. `__file__` is at
# `<project>/src/phanos/logging_setup.py`, so three parents up is the project.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_DEFAULT_LOG_DIR = _PROJECT_ROOT / "data" / "logs"
_DEFAULT_LOG_FILE = _DEFAULT_LOG_DIR / "phanos.log"
_DEFAULT_MAX_BYTES = 25 * 1024 * 1024  # 25 MB
_DEFAULT_BACKUP_COUNT = 5

_configured = False


def _log_file_path() -> Path:
    override = os.environ.get("PHANOS_LOG_FILE")
    return Path(override).resolve() if override else _DEFAULT_LOG_FILE


def setup_logging() -> Path:
    """Install root handlers and silence noisy third-party loggers.

    Returns the resolved log file path.
    """
    global _configured
    log_path = _log_file_path()
    if _configured:
        return log_path
    _configured = True

    log_path.parent.mkdir(parents=True, exist_ok=True)

    root = logging.getLogger()
    root.setLevel(logging.DEBUG)

    # Clear anything that basicConfig or a third-party library may have added
    for h in list(root.handlers):
        root.removeHandler(h)

    # File handler — EVERYTHING at DEBUG, rotating
    file_fmt = logging.Formatter(
        fmt="%(asctime)s.%(msecs)03d %(levelname)-8s [%(name)s:%(funcName)s:%(lineno)d] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    max_bytes = int(os.environ.get("PHANOS_LOG_MAX_BYTES", _DEFAULT_MAX_BYTES))
    backup_count = int(os.environ.get("PHANOS_LOG_BACKUP_COUNT", _DEFAULT_BACKUP_COUNT))
    file_level = getattr(logging, os.environ.get("PHANOS_LOG_LEVEL", "DEBUG").upper(), logging.DEBUG)

    file_handler = logging.handlers.RotatingFileHandler(
        log_path,
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
    )
    file_handler.setLevel(file_level)
    file_handler.setFormatter(file_fmt)
    root.addHandler(file_handler)

    # Console handler — concise, INFO by default
    console_fmt = logging.Formatter(
        fmt="%(asctime)s %(levelname)-5s %(name)-22s %(message)s",
        datefmt="%H:%M:%S",
    )
    console_level = getattr(
        logging,
        os.environ.get("PHANOS_CONSOLE_LOG_LEVEL", "INFO").upper(),
        logging.INFO,
    )
    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_level)
    console_handler.setFormatter(console_fmt)
    root.addHandler(console_handler)

    # Tame chatty third-party loggers — they still reach the file handler
    # through the root at WARNING+, just not DEBUG-level spam.
    for noisy, lvl in (
        ("httpx", logging.WARNING),
        ("httpcore", logging.WARNING),
        ("urllib3", logging.WARNING),
        ("websockets", logging.WARNING),
        ("openai._base_client", logging.WARNING),
        ("mcp", logging.INFO),
        ("anyio", logging.WARNING),
        ("asyncio", logging.WARNING),
        ("watchfiles", logging.WARNING),
        ("uvicorn.access", logging.WARNING),
    ):
        logging.getLogger(noisy).setLevel(lvl)

    logging.getLogger("phanos").info(
        "logging initialised: file=%s level=%s console=%s rotate=%dMB x%d",
        log_path.resolve(),
        logging.getLevelName(file_level),
        logging.getLevelName(console_level),
        max_bytes // (1024 * 1024),
        backup_count,
    )
    return log_path


def redact(value: str, *, keep: int = 4) -> str:
    """Mask most of a secret, preserving only the first/last ``keep`` chars.

    ``redact("sk-abcdefg12345")`` → ``"sk-a…2345"``.
    Returns ``"<empty>"`` for empty values so it's obvious in logs.
    """
    if not value:
        return "<empty>"
    if len(value) <= keep * 2:
        return "***"
    return f"{value[:keep]}…{value[-keep:]}"


def summarize(obj: Any, *, max_chars: int = 800) -> str:
    """Best-effort compact string for structured data in log messages.

    Uses ``json.dumps`` when possible, falls back to ``repr``, then truncates
    to keep log lines a reasonable size. Never raises.
    """
    try:
        text = json.dumps(obj, default=str, ensure_ascii=False)
    except Exception:
        try:
            text = repr(obj)
        except Exception:
            text = "<unrepresentable>"
    if len(text) > max_chars:
        text = text[:max_chars] + f"…[+{len(text) - max_chars} chars]"
    return text
