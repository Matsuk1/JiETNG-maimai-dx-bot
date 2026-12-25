"""Guest access to API docs must not require an account or a database."""

import json
import re

import pytest

from modules.application import create_app


@pytest.fixture
def guest(monkeypatch):
    monkeypatch.setenv("JIETNG_SESSION_SECRET", "isolated-document-tests")
    monkeypatch.setenv("JIETNG_PUBLIC_URL", "https://jietng.org")
    monkeypatch.setenv("JIETNG_API_URL", "https://endpoint.jietng.org")
    app = create_app()
    app.testing = True
    return app.test_client()


@pytest.mark.parametrize(
    "lang,title,action",
    [
        ("zh-CN", "开发工具", "下载"),
        ("zh-TW", "開發工具", "下載"),
        ("ja", "開発ツール", "ダウンロード"),
        ("ko", "개발 도구", "다운로드"),
        ("en", "Developer tools", "Download"),
    ],
)
def test_download_drawer(guest, lang, title, action):
    page = guest.get("/player/api", headers={"Accept-Language": lang})
    assert page.status_code == 200
    before, marker, rest = page.text.partition('<details class="paper api-tools">')
    assert marker and 'class="no-api"' in before and "?download=1" not in before
    tools = rest.split("</details>", 1)[0]
    assert title in tools and tools.count(action) == 2
    assert tools.count("JSON · UTF-8") == 2
    assert re.findall(r'href="([^"]+)" download="([^"]+)"', tools) == [
        ("/static/openapi.json?download=1", "jietng-openapi.json"),
        ("/.well-known/oauth-authorization-server?download=1", "jietng-oauth-discovery.json"),
    ]


@pytest.mark.parametrize("split", [True, False])
def test_json_files(guest, monkeypatch, split):
    if not split:
        monkeypatch.delenv("JIETNG_API_URL")
    api = "https://endpoint.jietng.org" if split else "https://jietng.org"
    for path, name in [
        ("/static/openapi.json", "jietng-openapi.json"),
        ("/.well-known/oauth-authorization-server", "jietng-oauth-discovery.json"),
    ]:
        inline = guest.get(path)
        download = guest.get(path + "?download=1")
        assert inline.status_code == download.status_code == 200
        assert "Content-Disposition" not in inline.headers
        assert download.headers["Content-Disposition"] == "attachment; filename=" + name
        assert download.content_type == "application/json; charset=utf-8"
        content = download.data.decode("utf-8")
        assert "\n  " in content and inline.json == json.loads(content)
        if path.startswith("/static"):
            assert "成绩组" in content and "\\u6210" not in content
            assert inline.json["servers"] == [{"url": api}]
        else:
            assert inline.json["issuer"] == api
            assert inline.json["authorization_endpoint"] == "https://jietng.org/oauth/authorize"


def test_reference_examples_and_grouped_aliases(guest):
    from bs4 import BeautifulSoup

    from languages.player import STRINGS
    from modules.commands.command_config import rank_command_words
    from scripts.openapi_v3 import contract

    spec = guest.get("/static/openapi.json").json
    assert spec["paths"] == contract()["paths"]
    assert len(spec["paths"]) == 16
    for path, methods in spec["paths"].items():
        operation = next(iter(methods.values()))
        assert operation["x-usage"] in STRINGS
        media = operation["responses"]["200"]["content"]["application/json"]
        assert media["schema"] != {"type": "object"}
        assert (
            operation["responses"]["401"]["content"]["application/json"]["example"]["error"]
            == "invalid_token"
        )
        for variant in operation["x-requests"]:
            assert variant["url"].split("?")[0] == path.replace("{song_id}", "000008")
            if "response" in variant:
                assert media["examples"][variant["response"]]["value"]
        for param in operation["parameters"]:
            if param["name"] == "kind":
                assert "别名" in param["description"]
    for lang in ("zh-CN", "zh-TW", "ja", "ko", "en"):
        page = BeautifulSoup(guest.get("/player/api", headers={"Accept-Language": lang}).text, "html.parser")
        assert len(page.select(".endpoint")) == len(spec["paths"])
        for endpoint in page.select(".endpoint"):
            assert endpoint.select_one(".api-fields dt")
            assert any(
                'Authorization: Bearer $ACCESS_TOKEN' in block.text
                for block in endpoint.select(".api-snippet code")
            )
            rows = endpoint.select(".api-kind")
            if not rows:
                continue
            main = [row.select_one("dt > code").text for row in rows]
            aliases = [code.text for row in rows for code in row.select("small code")]
            assert not set(main).intersection(aliases)
            assert len(main + aliases) == len(set(main + aliases))
            assert set(rank_command_words()) <= set(main + aliases)
            assert rows[main.index("b50")].select_one("small code").text == "best50"
            assert rows[main.index("s50")].select_one("small").text.count("寸") == 2


def test_pkce_example_and_callback(monkeypatch, capsys):
    import base64
    import hashlib
    from urllib.parse import parse_qs, urlsplit

    from modules.platform.api_docs import oauth_examples

    examples = oauth_examples("https://jietng.org", "https://endpoint.jietng.org")
    monkeypatch.setenv("CLIENT_ID", "test-client")
    monkeypatch.setenv("REDIRECT_URI", "https://example.org/callback")
    context = {}
    exec(examples["start"], context)
    query = parse_qs(urlsplit(capsys.readouterr().out.strip()).query)
    proof = hashlib.sha256(context["verifier"].encode()).digest()
    assert query["scope"] == ["records"]
    assert query["code_challenge"] == [base64.urlsafe_b64encode(proof).decode().rstrip("=")]
    assert "code_verifier" not in query
    for suffix in ["state=bad&code=test", "state=" + context["state"] + "&error=access_denied"]:
        context["callback_url"] = "https://example.org/callback?" + suffix
        with pytest.raises(ValueError):
            exec(examples["callback"], context)
    context["callback_url"] = "https://example.org/callback?code=ok&state=" + context["state"]
    exec(examples["callback"], context)
    assert context["code"] == "ok"
