"""Session persistence — save/load conversations as JSON files."""

from __future__ import annotations

import json
import logging
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from phanos.paths import SESSIONS_DIR

logger = logging.getLogger("phanos.sessions")


@dataclass
class SessionMeta:
    """Session metadata (stored in the JSON file and returned in listings)."""
    id: str
    title: str
    created_at: float
    updated_at: float
    message_count: int = 0


@dataclass
class SessionData:
    """Full session data including messages."""
    meta: SessionMeta
    messages: list[dict] = field(default_factory=list)  # OpenAI-format messages


def _ensure_dir() -> None:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)


def _session_path(session_id: str) -> Path:
    return SESSIONS_DIR / f"{session_id}.json"


def create_session(title: str = "New conversation") -> SessionData:
    """Create a new session with a unique ID."""
    _ensure_dir()
    now = time.time()
    meta = SessionMeta(
        id=str(uuid.uuid4())[:8],
        title=title,
        created_at=now,
        updated_at=now,
    )
    session = SessionData(meta=meta)
    save_session(session)
    return session


def save_session(session: SessionData) -> None:
    """Save session to disk."""
    _ensure_dir()
    session.meta.updated_at = time.time()
    session.meta.message_count = len([m for m in session.messages if m.get("role") in ("user", "assistant")])
    path = _session_path(session.meta.id)
    path.write_text(json.dumps({
        "meta": asdict(session.meta),
        "messages": session.messages,
    }, indent=2))
    logger.debug(
        "save_session: id=%s title=%r n_messages=%d path=%s",
        session.meta.id, session.meta.title, len(session.messages), path,
    )


def load_session(session_id: str) -> SessionData | None:
    """Load a session from disk."""
    path = _session_path(session_id)
    if not path.exists():
        logger.warning("load_session: id=%s not found at %s", session_id, path)
        return None
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError:
        logger.exception("load_session: id=%s corrupt JSON at %s", session_id, path)
        return None
    meta = SessionMeta(**data["meta"])
    logger.info("load_session: id=%s title=%r n_messages=%d", meta.id, meta.title, len(data.get("messages", [])))
    return SessionData(meta=meta, messages=data.get("messages", []))


def list_sessions() -> list[SessionMeta]:
    """List all sessions, sorted by most recently updated."""
    _ensure_dir()
    sessions = []
    for path in SESSIONS_DIR.glob("*.json"):
        try:
            data = json.loads(path.read_text())
            sessions.append(SessionMeta(**data["meta"]))
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
    return sorted(sessions, key=lambda s: s.updated_at, reverse=True)


def delete_session(session_id: str) -> bool:
    """Delete a session. Returns True if it existed."""
    path = _session_path(session_id)
    if path.exists():
        path.unlink()
        return True
    return False


def rename_session(session_id: str, new_title: str) -> bool:
    """Rename a session. Returns True if successful."""
    session = load_session(session_id)
    if not session:
        return False
    session.meta.title = new_title
    save_session(session)
    return True
