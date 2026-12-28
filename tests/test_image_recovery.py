"""Exercise the authenticated command boundary without contacting a provider."""

import io
import json
from unittest.mock import Mock

import pytest
from flask import Flask

from modules.platform import commands


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.testing = True
    app.register_blueprint(commands.api)
    monkeypatch.setattr(commands, "authorized", lambda provider: True)
    monkeypatch.setattr(commands, "preferred", lambda *args: "zh")
    monkeypatch.setattr(commands.accounts, "by_identity", lambda *args: None)
    monkeypatch.setattr(commands.control, "active", lambda: False)
    monkeypatch.setitem(commands.handlers, "command", Mock(side_effect=AssertionError("unexpected OCR")))
    return app.test_client()


@pytest.mark.parametrize("provider", ["qq", "discord"])
def test_image_error_is_localized_and_validated(client, provider):
    url = f"/internal/v3/channels/{provider}/commands"
    data = dict(subject="123", scope="group", conversation="42", mentioned=True, text="ocr")
    response = client.post(url, json=dict(data, image_error="unavailable"))
    assert response.status_code == 200
    item, = response.json["messages"]
    assert item["title"] == "原图无法获取"
    assert ("@机器人" if provider == "qq" else "/ocr") in item["text"]
    assert client.post(url, json=dict(data, image_error="raw URL")).status_code == 400
    assert client.post(url, json=dict(data, text="rank", image_error="invalid")).status_code == 400


@pytest.mark.parametrize("code,key,title", [(413, "image_too_large", "图片过大"), (415, "invalid_image", "无法读取图片")])
def test_rejected_upload_keeps_http_error_and_provides_recovery(client, monkeypatch, code, key, title):
    if code == 413:
        monkeypatch.setattr(commands, "SCREENSHOT_LIMIT", 2)
    data = dict(subject="123", scope="user", text="ocr")
    response = client.post("/internal/v3/channels/qq/commands", data={
        "request": json.dumps(data), "image": (io.BytesIO(b"invalid"), "photo"),
    })
    assert response.status_code == code and response.json["error"] == key
    item, = response.json["messages"]
    assert item["title"] == title and "ocr" in item["text"]
