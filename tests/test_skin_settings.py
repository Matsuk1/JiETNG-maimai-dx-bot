"""Exercise the real settings handler without starting production services."""

import asyncio
import os
from pathlib import Path
from unittest.mock import Mock, patch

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

    monkeypatch.setattr(settings, "get_user_id_from_settings_token", lambda token: "user")
    monkeypatch.setattr(settings, "user_exists", lambda uid: True)
    monkeypatch.setattr(settings, "get_user", lambda uid: user)
    monkeypatch.setattr(settings, "BG_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "edit_user_value", lambda uid, key, value: user.update({key: value}))
    monkeypatch.setattr(settings, "link_bound_rich_menu", Mock())
    monkeypatch.setattr(settings, "load_dev_tokens", lambda: {})
    monkeypatch.setattr(settings, "generate_perm_token", lambda uid: "permission")
    monkeypatch.setattr(settings, "list_import_tokens", lambda uid: [])
    app.add_url_rule('/linebot/settings', view_func=settings.website_settings, methods=['GET', 'POST'])
    return app, user


def test_settings_roundtrip_and_invalid_skin_fallback(tmp_path, monkeypatch):
    app, user = settings_app(tmp_path, monkeypatch)
    client = app.test_client()
    response = client.post(
        '/linebot/settings?token=test',
        data=dict(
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
    html = client.get('/linebot/settings?token=test').get_data(as_text=True)
    assert 'value="glass" data-uses-background="true" selected' in html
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
    client.post('/linebot/settings?token=test', data={'image_skin': '../../private'})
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

        for language, skin in product(['en', 'ja', 'zh', 'zh-tw'], ['origin', 'glass']):
            user['image_skin'] = skin
            page = browser.new_page()
            page.route('**/*', lambda route: route.abort())
            user['language'] = language
            html = client.get('/linebot/settings?token=test').get_data(as_text=True)
            page.set_content(html, wait_until='domcontentloaded')
            # set_content uses about:blank and the request route intentionally blocks network access.
            for sheet in ("ui-system.css", "user-portal.css"):
                page.add_style_tag(path=ROOT / "assets" / sheet)
            expected = translations[language]
            assert page.locator('#skin-section-title').inner_text() == expected['skinSection']
            assert page.locator('#label-image-skin').inner_text() == expected['labelSkin']
            hint = "skinBackgroundHint" if skin == "glass" else "skinNoBackgroundHint"
            assert page.locator('#image_skin').input_value() == skin
            assert page.locator('#skin-background-note').inner_text() == expected[hint]
            assert (
                page.locator('#image_skin optgroup').first.get_attribute('label')
                == expected['skinUsesBackground']
            )
            assert page.locator('#submit-btn').is_hidden()
            page.close()
        browser.close()
