"""OAuth apps replace developer grants. Personal upload tokens remain separate."""

from unittest.mock import Mock

import pytest

from modules.api import api_auth, record_transfer_api
from modules.application import create_app


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr("modules.application.load_session_key", lambda: "local-only")
    return create_app()


def test_only_upload_handler_remains_in_v1_v2(app):
    routes = {r.rule for r in app.url_map.iter_rules()}
    assert {r for r in routes if r.startswith(("/api/v1/", "/api/v2/"))} == {"/api/v2/import/records"}
    assert "/oauth/authorize" in routes and "/api/v3/me" in routes
    for prefix in ("account", "linebot"):
        assert f"/{prefix}/settings/import_tokens" in routes
        assert f"/{prefix}/settings/custom_bg" in routes
    assert not any("devtokens" in r or "/perms/" in r or "permissions" in r for r in routes)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/v2/users/old"),
        ("POST", "/api/v2/users"),
        ("GET", "/api/v2/users/U" + "1" * 32),
        ("GET", "/api/v2/users/00000000-0000-4000-8000-000000000001"),
        ("POST", "/api/v2/users/old/sync/stream"),
        ("GET", "/api/v2/songs/search"),
        ("GET", "/api/v2/users/old/image"),
        ("POST", "/api/v2/score-recognition"),
        ("POST", "/api/v2/score-recognition/image"),
        ("POST", "/api/v1/users/old/permissions"),
        ("PATCH", "/api/v2/users/old/permissions/requests/one"),
        ("GET", "/api/v2/users/old/export"),
        ("POST", "/linebot/perms/revoke"),
        ("POST", "/admin/devtokens"),
    ],
)
def test_retired_endpoints_do_not_accept_legacy_keys(app, method, path):
    response = app.test_client().open(path, method=method, headers={"Authorization": "Bearer retired"})
    assert response.status_code == 404


def test_import_only_endpoint_still_accepts_personal_tokens(app, monkeypatch):
    def verify(value):
        return {"user_id": "demo", "token_id": "upload", "game_revision": "first"} if value == "personal" else None

    monkeypatch.setattr(api_auth, "verify_import_token", verify)
    monkeypatch.setattr(record_transfer_api, "check_rate_limit", lambda *_: False)
    monkeypatch.setattr(record_transfer_api, "track_event", Mock())
    upload = Mock(return_value=dict(best_count=1, recent_count=0, version="jp"))
    monkeypatch.setattr(record_transfer_api, "import_processed_payload", upload)
    client = app.test_client()
    path = "/api/v2/import/records"
    assert client.options(path).status_code == 204
    assert client.post(path, headers={"Authorization": "Bearer retired"}, json={}).status_code == 401
    upload.assert_not_called()
    response = client.post(path, headers={"Authorization": "Bearer personal"}, json={"sample": 1})
    assert response.status_code == 200 and response.json["success"]
    upload.assert_called_once_with("demo", {"sample": 1}, source="import_token:upload", revision="first")
