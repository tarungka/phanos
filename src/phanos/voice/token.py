"""LiveKit access-token minting (HS256, stdlib-only).

LiveKit JWTs are standard JWS HS256 with a video-grant claim. Doing it by
hand keeps the FastAPI process free of the ``livekit-api`` runtime dependency
— that lives only in the voice agent worker process.

Config comes from env vars:

* ``LIVEKIT_URL``         — e.g. ``ws://localhost:7880`` (returned to the
  frontend so it knows where to dial).
* ``LIVEKIT_API_KEY``     — issuer.
* ``LIVEKIT_API_SECRET``  — HS256 signing secret.

For local dev the docker-compose ships sensible defaults (``devkey`` /
``secret`` long enough for HS256), so unset env vars fall back to those.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass

DEFAULT_URL = "ws://localhost:7880"
DEFAULT_API_KEY = "devkey"
DEFAULT_API_SECRET = "secretsecretsecretsecretsecretsecret"  # ≥32 chars for HS256


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign(api_secret: str, header_payload: str) -> str:
    sig = hmac.new(api_secret.encode("utf-8"), header_payload.encode("ascii"), hashlib.sha256).digest()
    return _b64url(sig)


@dataclass(frozen=True)
class LiveKitConfig:
    url: str
    api_key: str
    api_secret: str

    @classmethod
    def from_env(cls) -> "LiveKitConfig":
        return cls(
            url=os.environ.get("LIVEKIT_URL", DEFAULT_URL),
            api_key=os.environ.get("LIVEKIT_API_KEY", DEFAULT_API_KEY),
            api_secret=os.environ.get("LIVEKIT_API_SECRET", DEFAULT_API_SECRET),
        )


@dataclass(frozen=True)
class TokenGrant:
    url: str
    token: str
    room: str
    identity: str


def room_for_session(session_id: str) -> str:
    return f"session-{session_id}"


def mint_user_token(
    session_id: str,
    *,
    identity: str | None = None,
    name: str | None = None,
    ttl_seconds: int = 3600,
    config: LiveKitConfig | None = None,
) -> TokenGrant:
    """Mint a JWT granting an end user permission to join the session room
    with full audio publish/subscribe rights."""
    cfg = config or LiveKitConfig.from_env()
    room = room_for_session(session_id)
    ident = identity or f"user-{uuid.uuid4().hex[:8]}"
    now = int(time.time())

    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "iss": cfg.api_key,
        "sub": ident,
        "iat": now,
        "nbf": now,
        "exp": now + ttl_seconds,
        "name": name or ident,
        "video": {
            "room": room,
            "roomJoin": True,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
        },
        "metadata": json.dumps({"session_id": session_id}),
    }

    h_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}"
    sig = _sign(cfg.api_secret, signing_input)
    token = f"{signing_input}.{sig}"

    return TokenGrant(url=cfg.url, token=token, room=room, identity=ident)
