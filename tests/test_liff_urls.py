from gateways.liff_urls import account_url


def test_account_url_preserves_direct_binding_entry(monkeypatch):
    monkeypatch.delenv("LIFF_ID", raising=False)
    fallback = "https://example.com/player/bind"
    assert account_url("rebind", fallback) == fallback


def test_liff_only_exposes_the_action(monkeypatch):
    monkeypatch.setenv("LIFF_ID", "1234567890-AbcdEfgh")
    assert (
        account_url("settings", "https://example.com/account/settings?token=private")
        == "https://liff.line.me/1234567890-AbcdEfgh/?action=settings"
    )


def test_missing_liff_id_preserves_direct_link(monkeypatch):
    monkeypatch.setenv("LIFF_ID", "")
    fallback = "https://example.com/player/settings"
    assert account_url("settings", fallback) == fallback
