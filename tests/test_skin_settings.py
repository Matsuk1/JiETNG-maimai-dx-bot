"""Exercise the real settings handler without starting production services."""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask
from PIL import Image

from modules.i18n import register_web_i18n
from modules.images.skins import DEFAULT_USER_SKIN, available_skins, current_skin, user_image

ROOT = Path(__file__).resolve().parents[1]


def settings_app(tmp_path, monkeypatch):
    app = Flask(__name__, template_folder=str(ROOT / 'templates'))
    register_web_i18n(app)
    app.jinja_env.globals['csrf_token'] = lambda: 'test'
    user = dict(
        import_only=True,
        language='zh',
        image_skin='default',
        bg_enabled=True,
        bg_files=['sample.png'],
        bg_blur=20,
        bg_overlay=40,
    )
    from modules.api import settings

    monkeypatch.setattr("modules.accounts.account_id_for", lambda uid: "ac91a8bc-44b8-440e-9e79-68580363ef95")

    monkeypatch.setattr(settings.service, "browser_profile", lambda: SimpleNamespace(id="profile", uid="user"))
    monkeypatch.setattr(settings, "get_user", lambda uid: user)
    monkeypatch.setattr(settings, "BG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "edit_user_value", lambda uid, key, value: user.update({key: value}))
    monkeypatch.setattr(settings, "list_import_tokens", lambda uid: [])
    app.add_url_rule('/account/settings', view_func=settings.website_settings, methods=['GET', 'POST'])
    return app, user


def test_settings_roundtrip_and_invalid_skin_fallback(tmp_path, monkeypatch):
    app, user = settings_app(tmp_path, monkeypatch)
    client = app.test_client()
    response = client.post(
        '/account/settings',
        data=dict(
            profile_id='profile',
            image_skin='glass',
            language='zh',
            bg_enabled_hidden='1',
            bg_files='sample.png',
            bg_blur='12',
            bg_overlay='30',
        ),
    )
    assert response.status_code == 200
    assert user['image_skin'] == 'glass'
    assert user['bg_files'] == ['sample.png'] and user['bg_blur'] == 12
    html = client.get('/account/settings').get_data(as_text=True)
    assert 'value="glass" data-uses-background="true" checked' in html
    assert 'id="import-token-create-btn"' in html
    assert 'portal-icon-action' in html
    assert 'class="token-generate-icon"' in html
    assert 'aria-label="Tokenを生成"' in html
    assert '>Tokenを生成</button>' not in html
    assert "createBtn.textContent = t.importTokenCreate" not in html
    assert 'class="token-action-btn portal-icon-action portal-icon-secondary"' in html
    assert 'class="portal-action-icon icon-copy"' in html
    assert 'class="btn-danger import-token-revoke-btn portal-icon-action portal-icon-danger"' in html
    assert "copyBtn.textContent = t.importTokenCopy" not in html
    assert "el.textContent = pt.revokeBtn" not in html
    client.post('/account/settings', data={'profile_id': 'profile', 'image_skin': '../../private'})
    assert user['image_skin'] == 'origin'


def test_user_without_skin_uses_origin():
    from modules.images.skins import user_skin

    with patch('modules.user_manager.get_user', return_value={}):
        assert DEFAULT_USER_SKIN == 'origin'
        assert user_skin('user') == 'origin'


def test_origin_has_no_claude_branding():
    skin = next(item for item in available_skins() if item['id'] == 'origin')
    assert skin['label'] == 'Origin'
    records = (ROOT / 'templates/images/records.html').read_text()
    assert 'CLAUDE' not in records


def test_async_request_skin_and_nested_target_are_isolated():
    @user_image
    async def target(user_id):
        await asyncio.sleep(0)
        return current_skin()

    @user_image
    async def operation(user_id):
        first = current_skin()
        nested = await target('different-user')
        await asyncio.sleep(0)
        return first, nested, current_skin()

    async def run():
        return await asyncio.gather(operation('sender'), operation('other'))

    with patch(
        'modules.images.skins.user_skin', side_effect=lambda uid: 'glass' if uid == 'sender' else 'default'
    ):
        assert asyncio.run(run()) == [('glass',) * 3, ('default',) * 3]
    assert current_skin() == 'origin'


def test_background_disabled_skin_does_not_read_background_files():
    from modules.images.composition import compose_images

    with Image.new('RGBA', (20, 20), 'red') as source:
        with (
            patch('modules.images.composition.skin_config', return_value={'uses_background': False}),
            patch('modules.images.composition.os.listdir') as scan,
            patch(
                'modules.images.renderer.render_template', return_value=Image.new('RGBA', (100, 200))
            ) as render,
        ):
            with compose_images([source], bg_filter={'files': ['sample.png'], 'blur': 12}):
                pass
            scan.assert_not_called()
            assert render.call_args.kwargs['background'] == ''


def test_skin_translations_on_initial_load_without_interaction(tmp_path, monkeypatch):
    import pytest

    if os.getenv('JIETNG_RENDER_TESTS') != '1':
        pytest.skip('requires installed Chromium')
    from playwright.sync_api import sync_playwright

    from modules.i18n import language_catalog

    app, user = settings_app(tmp_path, monkeypatch)
    client = app.test_client()
    translations = language_catalog('web.settings')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        from itertools import product

        for language, skin in product(['en', 'ja', 'zh', 'zh-tw', 'ko'], ['origin', 'glass']):
            user['image_skin'] = skin
            page = browser.new_page()
            page.route('**/*', lambda route: route.abort())
            user['language'] = language
            html = client.get('/account/settings').get_data(as_text=True)
            page.set_content(html, wait_until='domcontentloaded')
            # set_content uses about:blank and the request route intentionally blocks network access.
            for sheet in (
                "ui-system.css",
                "user-portal.css",
                "noteshub/base.css",
                "noteshub/jp-records.css",
                "player.css",
                "console.css",
                "account-editor.css",
            ):
                page.add_style_tag(path=ROOT / "assets" / sheet)
            expected = translations[language]
            assert page.locator('#skin-section-title').inner_text() == expected['skinSection']
            hint = "skinBackgroundHint" if skin == "glass" else "skinNoBackgroundHint"
            assert page.locator('input[name=image_skin]:checked').input_value() == skin
            assert page.locator('#skin-background-note').inner_text() == expected[hint]
            assert page.locator('#submit-btn').is_hidden()
            assert page.locator('#bg-toggle-row').is_visible() == (skin == 'glass')
            assert page.locator('#bg-settings-area').is_visible() == (skin == 'glass')
            if skin == 'glass' and language == 'zh':
                for width in (390, 1220):
                    page.set_viewport_size(dict(width=width, height=900))
                    heading = page.locator(".topbar h1").bounding_box()
                    center = heading["x"] + heading["width"] / 2
                    for field in ("blur", "overlay"):
                        slider = page.locator(f"#bg_{field}")
                        rect = slider.bounding_box()
                        assert abs(rect["x"] + rect["width"] / 2 - center) < 1
                        initial = slider.input_value()
                        maximum = int(slider.get_attribute("max"))
                        for percent in (0, 50, 100):
                            value = str(maximum * percent // 100)
                            slider.fill(value)
                            assert slider.evaluate("el => el.style.getPropertyValue('--fill')") == f"{percent}%"
                            assert page.locator(f"#bg-{field}-value").inner_text() == value
                        slider.fill(initial)
            other = 'origin' if skin == 'glass' else 'glass'
            page.locator(f'input[name=image_skin][value={other}]').check()
            assert page.locator('#bg-toggle-row').is_visible() == (other == 'glass')
            assert page.locator('#bg-settings-area').is_visible() == (other == 'glass')
            assert page.locator('#bg_enabled_hidden').input_value() == '1'
            assert page.locator('#bg_files_input').input_value() == 'sample.png'
            assert page.locator('#submit-btn').is_visible()
            page.locator(f'input[name=image_skin][value={skin}]').check()
            page.wait_for_selector('#submit-btn', state='hidden')
            page.close()
        browser.close()


def test_account_settings_navigation_uses_known_entries_and_parents(tmp_path, monkeypatch):
    app, user = settings_app(tmp_path, monkeypatch)
    client = app.test_client()
    for origin, entry, title, parent in [
        ('profiles', 'preferences', '管理导入', '/player/settings'),
        ('security', 'imports', '偏好设置', '/player/security'),
        ('//example.org', 'connect', '偏好设置', '/player/settings'),
    ]:
        if title == "偏好设置":
            user.update(sega_id="test", sega_pwd="fixture", version="jp")
        html = client.get(
            '/account/settings',
            query_string=dict(from_page=origin, entry=entry),
        ).get_data(as_text=True)
        assert f'<h1>{title}</h1>' in html
        assert f'class="go-back" href="{parent}"' in html
        assert 'id="desk-menu"' in html and 'aria-current="page" href="/player/settings"' in html


def test_score_access_keeps_existing_opt_out_and_can_be_changed(tmp_path, monkeypatch):
    from lxml import html

    app, user = settings_app(tmp_path, monkeypatch)
    client = app.test_client()
    url = "/account/settings"
    user["allow_mention_score_query"] = False
    for enabled in (False, True, False):
        if enabled != user["allow_mention_score_query"]:
            result = client.post(url, data={"profile_id": "profile", "allow_mention_score_query": "1" if enabled else "0"})
            assert result.status_code == 200
        assert user["allow_mention_score_query"] is enabled
        page = html.fromstring(client.get(url).text)
        assert bool(page.xpath('//input[@name="allow_mention_score_query"]/@checked')) == enabled
