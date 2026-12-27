"""Exercise the shipped SDK against the same resource definitions as the server."""

import asyncio
import base64
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from flask import Flask

from modules.platform import player_api

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "client" / "src"))

from jietng import AsyncOAuthClient, OAuthClient  # noqa: E402

ISSUER = "https://endpoint.jietng.org"
REDIRECT = "https://example.org/callback"


def test_v3_progress_validates_and_filters_before_pagination(monkeypatch):
    app = Flask(__name__, static_folder=str(ROOT / "assets"))
    p = SimpleNamespace(id="test", uid="test", region="jp")
    monkeypatch.setattr(player_api, "read_dxdata", lambda region: ([], []))
    monkeypatch.setattr(player_api, "read_record", lambda *a, **kw: [])
    rows = [dict(achieved=n == 100, achievement_rate=n) for n in (0, 90, 100)]
    monkeypatch.setattr("modules.images.progress.build_progress_entries", lambda *a, **kw: (rows, {}))
    for key, expected in (("cleared", [100]), ("uncleared", [0, 90]), ("unplayed", [0])):
        with app.test_request_context("/?level=14%2B&filter=" + key):
            args = player_api.parameters("me/progress")
            data = player_api.progress(p, args).json
            assert [r["achievement_rate"] for r in data["entries"]] == expected
            assert data["total"] == len(expected)
    for bad in ("unknown", "cleared&filter=unplayed"):
        with app.test_request_context("/?filter=" + bad), pytest.raises(player_api.Invalid):
            player_api.parameters("me/progress")


@pytest.mark.parametrize("sdk", [OAuthClient, AsyncOAuthClient])
def test_oauth_sdk_requires_https_even_on_loopback(sdk):
    with pytest.raises(ValueError, match="HTTPS issuer"):
        sdk("http://localhost", "example", REDIRECT)
    with pytest.raises(ValueError, match="HTTPS redirect"):
        sdk(ISSUER, "example", "http://127.0.0.1/callback")


@pytest.mark.parametrize("sdk", [OAuthClient, AsyncOAuthClient])
def test_oauth_sdk_matches_every_v3_method_and_response_type(sdk):
    paths = json.loads((ROOT / "assets/openapi.json").read_text())["paths"]
    calls = []

    def handler(request):
        assert request.url.host == "endpoint.jietng.org"
        path = request.url.path
        calls.append(path)
        if path.startswith("/oauth/"):
            data = parse_qs(request.content.decode())
            assert data["client_id"] == ["example"]
            if path.endswith("/revoke"):
                assert data["token"] == ["access"]
                return httpx.Response(204)
            if data["grant_type"] == ["authorization_code"]:
                assert data["code_verifier"] == [verifier]
                assert data["redirect_uri"] == [REDIRECT]
            else:
                assert data["refresh_token"] == ["refresh"]
            return httpx.Response(200, json={"access_token": "access"})
        assert request.headers["Authorization"] == "Bearer access"
        assert request.method.lower() in paths[path.replace("000001", "{song_id}")]
        if path.endswith("/recognition"):
            assert b'name="image"' in request.content and b"photo" in request.content
        elif request.method == "POST":
            assert json.loads(request.content) == {"test": True}
        if request.url.params.get("format") in ("png", "xml"):
            mime = "image/png" if path.endswith("/image") else "application/xml"
            return httpx.Response(200, headers={"content-type": mime}, content=b"bytes")
        return httpx.Response(200, json={"ok": True})

    client = sdk(ISSUER, "example", REDIRECT, transport=httpx.MockTransport(handler))
    url, state, verifier = client.authorize()
    assert urlsplit(url).hostname == "jietng.org"
    query = parse_qs(urlsplit(url).query)
    assert query["state"] == [state]
    digest = hashlib.sha256(verifier.encode()).digest()
    assert query["code_challenge"] == [base64.urlsafe_b64encode(digest).decode().rstrip("=")]
    with pytest.raises(ValueError):
        client.exchange("code", "mismatch", state, verifier)
    for path in ("../oauth/token", "me?token=foo", "https://evil.invalid"):
        with pytest.raises(ValueError):
            client.request("access", path)
    assert not calls

    def run(result):
        return asyncio.run(result) if sdk is AsyncOAuthClient else result

    assert run(client.exchange("code", state, state, verifier))["access_token"] == "access"
    assert run(client.refresh("refresh"))["access_token"] == "access"
    for path, methods in paths.items():
        resource = path.removeprefix("/api/v3/").replace("{song_id}", "000001")
        options = {}
        if resource == "recognition":
            options["image"] = b"photo"
        elif "post" in methods:
            options["body"] = {"test": True}
        assert run(client.request("access", resource, **options)) == {"ok": True}
    for path, fmt in (("me/image", "png"), ("me/export", "xml")):
        assert run(client.request("access", path, params={"format": fmt})) == b"bytes"
    assert run(client.revoke("access")) is None
