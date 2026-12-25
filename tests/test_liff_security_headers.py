from flask import Flask

from modules.application import set_security_headers


def _security_headers_app():
    app = Flask(__name__)
    app.after_request(set_security_headers)
    app.add_url_rule("/regular", endpoint="regular", view_func=lambda: "regular")
    return app


def test_liff_entry_csp_allows_line_sdk_and_connections(monkeypatch):
    from gateways.app import app

    monkeypatch.setenv("PROVIDER", "line")
    monkeypatch.setenv("CHANNEL_KEY", "k" * 32)
    monkeypatch.setenv("LIFF_ID", "123-test")
    response = app.test_client().get("/linebot/liff")
    assert response.status_code == 200 and "123-test" in response.text
    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self' 'unsafe-inline' https://static.line-scdn.net" in policy
    assert "connect-src 'self' https://*.line.me https://*.line-scdn.net" in policy


def test_non_liff_pages_keep_strict_csp():
    response = _security_headers_app().test_client().get("/regular")
    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self' 'unsafe-inline';" in policy
    assert "connect-src 'self';" in policy
    assert "line-scdn.net" not in policy
