# tests/test_settings_api.py
from fastapi.testclient import TestClient
from phanos.web.app import app
from phanos.settings import set_global, Settings


def test_get_settings_masks_keys():
    s = Settings()
    s.api_keys.openai = "sk-abcdef1234567890"
    set_global(s)
    client = TestClient(app)
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert body["api_keys"]["openai"]["set"] is True
    assert "sk-" in body["api_keys"]["openai"]["preview"]
    assert "abcdef1234567890" not in body["api_keys"]["openai"]["preview"]


def test_post_patch_updates_setting():
    s = Settings()
    set_global(s)
    client = TestClient(app)
    r = client.post("/api/settings", json={"chat": {"temperature": 0.2}})
    assert r.status_code == 200
    from phanos.settings import get_settings
    assert get_settings().chat.temperature == 0.2
