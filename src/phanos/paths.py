"""Canonical filesystem paths for Phanos.

All on-disk state lives under ``<project_root>/data/`` and is anchored here
so it doesn't matter which directory the server was launched from. Importing
from this module is the only correct way to reference these paths.
"""

from __future__ import annotations

from pathlib import Path

# This file is at <project_root>/src/phanos/paths.py — three parents up is the
# project root regardless of how the package was installed (editable, system,
# venv, etc.).
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent.parent

DATA_DIR: Path = PROJECT_ROOT / "data"
SESSIONS_DIR: Path = DATA_DIR / "sessions"
SCREENSHOTS_DIR: Path = DATA_DIR / "screenshots"
CHROME_PROFILE_DIR: Path = DATA_DIR / "chrome-profile"
LOGS_DIR: Path = DATA_DIR / "logs"
SETTINGS_PATH: Path = DATA_DIR / "settings.json"
MCP_CONFIG_PATH: Path = PROJECT_ROOT / "mcp_servers.json"
