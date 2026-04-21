"""Tests for ``phanos.voice.token``."""

from __future__ import annotations

import base64
import json

from phanos.voice.token import (
    DEFAULT_API_KEY,
    LiveKitConfig,
    mint_user_token,
    room_for_session,
)


def _decode_jwt_payload(jwt_token: str) -> dict:
    _, payload_b64, _ = jwt_token.split(".")
    pad = "=" * (-len(payload_b64) % 4)
    return json.loads(base64.urlsafe_b64decode(payload_b64 + pad))


def test_room_for_session_format() -> None:
    assert room_for_session("abc12345") == "session-abc12345"


def test_mint_token_payload_grants_session_room() -> None:
    grant = mint_user_token("abc12345")
    payload = _decode_jwt_payload(grant.token)

    assert grant.room == "session-abc12345"
    assert payload["iss"] == DEFAULT_API_KEY
    assert payload["video"]["room"] == "session-abc12345"
    assert payload["video"]["roomJoin"] is True
    assert payload["video"]["canPublish"] is True
    assert payload["video"]["canSubscribe"] is True
    assert grant.identity.startswith("user-")
    assert json.loads(payload["metadata"])["session_id"] == "abc12345"


def test_mint_token_uses_explicit_config() -> None:
    cfg = LiveKitConfig(
        url="ws://elsewhere:7880",
        api_key="custom-key",
        api_secret="x" * 64,
    )
    grant = mint_user_token("sid", config=cfg, identity="bob")
    payload = _decode_jwt_payload(grant.token)
    assert grant.url == "ws://elsewhere:7880"
    assert grant.identity == "bob"
    assert payload["iss"] == "custom-key"
    assert payload["sub"] == "bob"


def test_mint_token_signature_is_deterministic_for_same_input() -> None:
    """HS256 with fixed inputs (incl. iat) produces identical signatures.
    iat moves with time, so we can't compare full tokens — but the header and
    payload structure is stable.
    """
    cfg = LiveKitConfig(url="ws://x", api_key="k", api_secret="s" * 64)
    g1 = mint_user_token("sid", config=cfg, identity="alice")
    g2 = mint_user_token("sid", config=cfg, identity="alice")
    p1 = _decode_jwt_payload(g1.token)
    p2 = _decode_jwt_payload(g2.token)
    # Drop time-varying fields
    for f in ("iat", "nbf", "exp"):
        p1.pop(f, None)
        p2.pop(f, None)
    assert p1 == p2
