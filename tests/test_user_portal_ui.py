import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"

USER_PORTAL_TEMPLATES = (
    "player/account_page.html",
    "success.html",
    "error.html",
    "loading.html",
    ROOT / "gateways/templates/liff_bootstrap.html",
)


def test_every_user_portal_page_uses_the_current_shared_stylesheet():
    for filename in USER_PORTAL_TEMPLATES:
        source = (TEMPLATES / filename).read_text()
        version = "20261226-1"
        assert f"/static/user-portal.css?v={version}" in source


def test_every_html_brand_surface_uses_the_project_logo_asset():
    filenames = (*USER_PORTAL_TEMPLATES, "admin_login.html", "admin_panel.html", "player/base.html")
    for filename in filenames:
        source = (TEMPLATES / filename).read_text()
        if filename == "player/account_page.html":
            source += (TEMPLATES / "player/base.html").read_text()
        if filename == "admin_panel.html":
            source += (TEMPLATES / "player/desk.html").read_text()
        assert 'src="/static/pics/logo.png"' in source
        assert 'href="/static/pics/logo.png"' in source
        assert "logo-padded.png" not in source
        assert '>J</span>' not in source


def test_shared_and_admin_stylesheets_have_current_cache_versions():
    common = (TEMPLATES / "common_styles.html").read_text()
    admin_login = (TEMPLATES / "admin_login.html").read_text()
    admin_panel = (TEMPLATES / "admin_panel.html").read_text()

    assert "/static/ui-system.css?v=20261226-1" in common
    assert "/static/dashboard.css?v=5" in admin_login
    assert "player/desk.html" in admin_panel and "admin-control-center.css" not in admin_panel
    admin_panel = (TEMPLATES / "dashboard/scripts.html").read_text()
    assert "/static/admin-panel.js?v=20261224-11" in admin_panel
    assert "/static/admin-catalog.js?v=20261224-11" in admin_panel
    assert "/static/admin-overview.js?v=20261224-10" in admin_panel


def test_logo_css_preserves_transparency_and_safe_space():
    shared = (ROOT / "assets" / "ui-system.css").read_text()
    portal = (ROOT / "assets" / "user-portal.css").read_text()
    console = (ROOT / "assets" / "console.css").read_text()
    assert ".desk-head .brand img" in console and "object-fit:contain" in console.replace(" ", "")

    for source in (shared, portal):
        assert "object-fit: contain" in source
        assert "background: transparent" in source
        assert "border-radius: 0" in source


def test_mobile_settings_layout_groups_fields_and_uses_single_arrow_selects():
    shared = (ROOT / "assets" / "ui-system.css").read_text()
    portal = (ROOT / "assets" / "user-portal.css").read_text()
    settings = (TEMPLATES / "player/base.html").read_text()

    assert "appearance: none" in shared
    assert ".portal-settings-page #settings-form { display: grid;" in portal
    assert "border: 0; border-radius: 0; box-shadow: none" in portal
    assert '<button type="submit" id="submit-btn"' in settings
    assert '<input type="submit" id="submit-btn"' not in settings


def test_admin_web_app_icon_uses_transparent_logo_and_paper_palette(monkeypatch):
    from unittest.mock import Mock

    from flask import Flask

    from modules.api.public_files import admin_pwa_icon
    from modules.images import composition

    render = Mock(return_value=b"png")
    monkeypatch.setattr(composition, "admin_icon_png", render)
    app = Flask(__name__, root_path=str(ROOT))
    with app.test_request_context("/static/admin-icon.png"):
        response = admin_pwa_icon()
        assert response.mimetype == "image/png"
        response.close()
    render.assert_called_once_with(str(ROOT / "assets" / "pics" / "logo.png"))
    icon_template = (TEMPLATES / "images" / "admin_icon.html").read_text()
    manifest = json.loads((ROOT / "assets" / "manifest.json").read_text())

    assert "background: rgb(247,243,237)" in icon_template
    assert "padding: 88px" in icon_template
    assert "object-fit: contain" in icon_template
    assert manifest["background_color"] == "#faf9f5"
    assert manifest["theme_color"] == "#faf9f5"


def test_admin_panel_uses_flat_monitor_layout_and_icon_actions():
    panel = "".join(part.read_text() for part in (TEMPLATES / "dashboard").glob("*.html"))
    styles = (ROOT / "assets" / "dashboard-tools.css").read_text()
    script = (ROOT / "assets" / "admin-monitor.js").read_text()

    assert ".tab-content:not(.active)" in styles
    assert ".chart-panel{position:relative;min-height:0}" in styles
    assert "grid-template-columns:repeat(2,minmax(0,1fr))" in styles
    assert 'id="ai-monitor-send" type="submit" aria-label="Send diagnosis"' in panel
    assert 'id="create-backup-btn" onclick="createBackup()"' in panel
    assert 'id="notice-save-btn"' in panel
    assert "setAdminIconButtonState(button, busy ? 'Stop diagnosis' : 'Send diagnosis'" in script

    forbidden_text_actions = (
        ">Clear Cache<",
        ">Load More<",
        ">Create New Notice<",
        ">Update &amp; Check<",
        ">Create New Tip/Ad<",
        ">Send<",
        ">Save Changes<",
    )
    for action in forbidden_text_actions:
        assert action not in panel


def test_admin_mobile_safe_area_and_user_list_hierarchy():
    panel = "".join(part.read_text() for part in (TEMPLATES / "dashboard").glob("*.html"))
    script = (ROOT / "assets" / "admin-users.js").read_text()

    assert "navigator.standalone" not in panel
    assert "document.body.style.paddingTop" not in panel
    assert "safe-area-inset-top" in (ROOT / "assets/console.css").read_text()
    assert 'id="user-result-count"' in panel
    assert 'class="find-field"' in panel
    assert '<button class="user-header" aria-expanded="false"' in script
    assert 'class="user-score"' in script
    assert script.index('class="user-data"') < script.index('<dt>JiETNG</dt>')
    assert script.index('class="user-data"') < script.index('aria-label="Delete user"')
    assert "header?.setAttribute('aria-expanded'" in script


def test_admin_overview_elements_match_its_script():
    panel = "".join(part.read_text() for part in (TEMPLATES / "dashboard").glob("*.html"))
    script = (ROOT / "assets" / "admin-overview.js").read_text()
    panel_script = (ROOT / "assets" / "admin-panel.js").read_text()

    dynamic = {
        "overview-image-queue",
        "overview-image-query-queue",
        "overview-web-queue",
        "overview-image-queue-fill",
        "overview-image-query-queue-fill",
        "overview-web-queue-fill",
    }
    referenced = set(re.findall(r"(?:\$|setText)\('([a-zA-Z0-9-]+)'", script))
    missing = {name for name in (referenced | dynamic) - {"dau-cursor"} if f'id="{name}"' not in panel}
    assert not missing
    assert 'href="#icon-activity"' in panel
    assert "function refreshStats" not in panel_script
    assert "_cmdLabels" not in panel_script
    assert "Rendered {{" not in panel


def test_player_chinese_font_and_line_menu_branding():
    css = (ROOT / "assets/noteshub/base.css").read_text()
    assert '--font-system: "PingFang SC",' in css
    assert '--font-common: "NotesHub Sans"' in css
    from gateways.line_ui import view

    card = view(
        {
            "command": "home",
            "language": "zh",
            "linked": False,
            "origin": "https://example.org",
            "text": "hello",
        }
    )
    assert "/static/pics/logo" not in str(card) and "maimai DX" not in str(card)


def test_guide_has_direct_bot_links_for_visitors_and_players(monkeypatch):
    from types import SimpleNamespace

    from modules.application import create_app
    from modules.platform import locale, review, service

    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    monkeypatch.setattr(review, "developer", lambda aid: None)
    monkeypatch.setattr(locale.store, "profile", lambda aid: SimpleNamespace(uid="example"))
    monkeypatch.setattr(locale, "get_user_field", lambda uid, name, default: default)
    client = create_app().test_client()
    for aid in (None, "example"):
        monkeypatch.setattr(service, "require_session", lambda aid=aid: aid)
        for lang in locale.HTML:
            for path, headers in (
                (f"/{lang}/guide/getting-started", {}),
                ("/player/guide", {"X-JiETNG-Fragment": "page", "Accept-Language": lang}),
            ):
                result = client.get(path, headers=headers, follow_redirects=True)
                if path != "/player/guide":
                    assert [(r.status_code, r.location) for r in result.history] == [(308, f"/player/guide?lang={lang}")]
                    assert 'href="/player/guide"' in result.text and "/guide/getting-started" not in result.text
                assert result.status_code == 200
                html = result.text
                assert 'data-parent=""' in html
                assert locale.translate("添加好友", lang) in html
                assert "tool-note" not in html and "/more/privacy" not in html
                assert 'href="/player/privacy"' in html
                section = html.split('class="guide-clients">', 1)[1].split("</div>", 1)[0]
                assert re.findall(r'<a href="([^"]+)"', section) == [
                    "https://line.me/R/ti/p/@299bylay",
                    "https://discord.com/oauth2/authorize?client_id=1513911239225638973",
                    "https://bot.q.qq.com/s/xRKtrWZhh6",
                ]


def test_privacy_notice_uses_the_player_shell_and_preserves_old_urls(monkeypatch):
    from types import SimpleNamespace

    from languages.privacy import notice
    from modules.application import create_app
    from modules.platform import locale, review, service

    monkeypatch.setenv("JIETNG_SITE_ENABLED", "1")
    monkeypatch.setattr(review, "developer", lambda aid: None)
    monkeypatch.setattr(locale.store, "profile", lambda aid: SimpleNamespace(uid="example"))
    monkeypatch.setattr(locale, "get_user_field", lambda uid, name, default: default)
    client = create_app().test_client()
    for aid in (None, "example"):
        monkeypatch.setattr(service, "require_session", lambda aid=aid: aid)
        for lang in locale.HTML:
            for suffix in ("", ".html", "/"):
                result = client.get(f"/{lang}/more/privacy{suffix}", follow_redirects=True)
                assert [(r.status_code, r.location) for r in result.history] == [(308, "/player/privacy")]
                assert result.status_code == 200
                html = result.text
                assert notice(lang)["introduction"] in html and 'data-parent="/player/guide"' in html
                assert html.count("<h2>") == 7 and "mailto:" in html
                assert ('href="/player/apps"' in html) == bool(aid)
                assert 'data-section="guide"' in html and "unbind" not in html
            fragment = client.get("/player/privacy", headers={"X-JiETNG-Fragment": "page", "Accept-Language": lang})
            assert "<html" not in fragment.text and notice(lang)["introduction"] in fragment.text
            client.get(f"/{lang}/guide/getting-started", follow_redirects=True)
            assert notice(lang)["introduction"] in client.get("/player/privacy").text
    assert notice("ja")["introduction"] in client.get("/more/privacy", follow_redirects=True).text
    client.get("/player/guide")
    assert notice("zh")["introduction"] in client.get("/player/privacy").text


def test_old_public_paths_redirect_to_player_without_forwarding_secrets(monkeypatch):
    from modules.application import create_app
    from modules.platform import locale, service

    monkeypatch.setattr(service, "require_session", lambda: None)
    client = create_app().test_client()
    for old, page in (("guide", "guide"), ("guide/getting-started", "guide"), ("commands", "commands"),
                      ("guide/commands", "commands"), ("bookmarklet", "bookmarklet")):
        for lang in ("", *locale.HTML):
            for suffix in ("", "/", ".html"):
                prefix = "/" + lang if lang else ""
                result = client.get(f"{prefix}/{old}{suffix}?token=private&next=https://example.com")
                assert result.status_code == 308
                assert result.location == f"/player/{page}" + (f"?lang={lang}" if lang else "")
