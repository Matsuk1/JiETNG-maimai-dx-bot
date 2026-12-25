import os
import re
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from bs4 import BeautifulSoup
from flask import Flask, render_template

from modules.api import admin_api as admin
from modules.notice_manager import summarize_notices

# Every endpoint whose inline auth guard was consolidated.
PROTECTED_ENDPOINTS = """
admin_api_overview
admin_api_hourly
admin_api_tasks
admin_api_users
admin_trigger_update
admin_get_logs
admin_ai_monitor_query
admin_ai_monitor_result
admin_ai_monitor_reset_session
admin_ai_monitor_image
admin_get_notices
admin_create_notice
admin_update_notice
admin_delete_notice
admin_publish_notice
admin_get_notice_stats
admin_get_tip_ads
admin_get_tip_ad
admin_create_tip_ads
admin_put_tip_ads
admin_delete_tip_ads
admin_backgrounds
admin_delete_background
admin_delete_user
admin_clear_cache
admin_get_user_data
admin_load_nicknames
admin_create_backup
admin_get_backups
admin_download_backup
admin_delete_backup
admin_dxdata_status
admin_update_dxdata
admin_get_notifications
admin_clear_notifications
admin_vapid_public_key
admin_add_push_subscription
admin_remove_push_subscription
""".split()


@pytest.fixture
def app():
    application = Flask(__name__)
    application.secret_key = 'test-only-key'
    application.register_blueprint(admin.admin_api)
    return application


@pytest.mark.parametrize('name', PROTECTED_ENDPOINTS)
def test_denied_endpoints_keep_http_contract(app, name):
    # Blueprint names need not match the Python module name.
    endpoint = next(key for key in app.view_functions if key.endswith('.' + name))
    rule = next(rule for rule in app.url_map.iter_rules() if rule.endpoint == endpoint)
    with app.test_request_context():
        from flask import url_for

        url = url_for(endpoint, **{argument: 'fixture' for argument in rule.arguments})
    method = next(m for m in sorted(rule.methods) if m not in ('HEAD', 'OPTIONS'))
    with patch.object(admin, 'check_admin_auth', return_value=False) as check:
        response = app.test_client().open(url, method=method)
    assert response.status_code == 401
    assert response.json == {'error': 'Unauthorized'}
    check.assert_called_once_with()


def test_auth_wrapper_runs_body_once_and_preserves_endpoint(app):
    body = Mock(return_value='ok')

    def endpoint(value):
        return body(value)

    wrapped = admin.require_admin(endpoint)
    assert wrapped.__name__ == 'endpoint'
    with app.test_request_context(), patch.object(admin, 'check_admin_auth', return_value=True) as check:
        assert wrapped('value') == 'ok'
    check.assert_called_once_with()
    body.assert_called_once_with('value')


def test_real_admin_session_and_local_bridge_rules(app):
    from flask import session

    with app.test_request_context():
        session['admin_authenticated'] = True
        assert admin.check_admin_auth() is True
    with app.test_request_context(
        headers={'X-JiETNG-Monitor-Token': 'valid'}, environ_base={'REMOTE_ADDR': '127.0.0.1'}
    ):
        with patch.object(admin, 'verify_service_bridge_token', return_value=True) as verify:
            assert admin.check_admin_auth() is True
            verify.assert_called_once_with('valid')
    with app.test_request_context(
        headers={'X-JiETNG-Monitor-Token': 'valid'}, environ_base={'REMOTE_ADDR': '203.0.113.5'}
    ):
        with patch.object(admin, 'verify_service_bridge_token', return_value=True) as verify:
            assert admin.check_admin_auth() is False
            verify.assert_not_called()


def test_catalog_update_is_queued_and_manual_audits_removed(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["admin_authenticated"] = True
    for route in ("", "/versions", "/correction"):
        assert client.post("/admin/dxdata_audit" + route, json={"mode":"notes"}).status_code == 404
    with patch.object(admin, "start_catalog_update") as start:
        response = client.post("/admin/update_dxdata", json={"password":"ignored"})
        assert response.status_code == 202
        start.assert_called_once_with(admin.DXDATA_URL, admin.DXDATA_FILE)
        start.side_effect = ValueError()
        assert client.post("/admin/update_dxdata").status_code == 409


def test_dxdata_writes_require_csrf(app):
    from flask_wtf.csrf import CSRFProtect

    CSRFProtect(app)
    client = app.test_client()
    with client.session_transaction() as session:
        session['admin_authenticated'] = True
    assert client.post("/admin/update_dxdata", json={}).status_code == 400


def test_notice_stats_share_one_user_snapshot():
    users = {
        'a': {'notice_interactions': {'n1': {'read': True, 'vote': 'support'}, 'n2': {'read': True}}},
        'b': {'notice_interactions': {'n1': {'read': True, 'vote': 'oppose'}, 'deleted': {'read': True}}},
        'c': {},
    }
    result = summarize_notices(['n1', 'n2', 'n3'], users)
    assert result['n1'] == dict(
        total_users=3,
        read_count=2,
        support_count=1,
        oppose_count=1,
        read_percentage=66.67,
        vote_percentage=100.0,
        no_vote_count=0,
    )
    assert result['n2']['no_vote_count'] == 1
    assert result['n3']['read_percentage'] == 0
    assert summarize_notices(['n'], {})['n']['vote_percentage'] == 0


@pytest.fixture
def admin_page():
    root = Path(__file__).resolve().parents[1]
    source = (root / 'templates/dashboard/stats.html').read_text()
    stats = {key: 0 for key in re.findall(r'stats\.([a-zA-Z_0-9]+)', source)}
    stats.update(
        dau_30d=[],
        image_command_breakdown=[],
        memory_components=[
            dict(key='ocr', name='OCR', description='Table OCR', memory_mb=512, percent=50),
            dict(key='playwright', name='Playwright', description='Browser', memory_mb=256, percent=25),
        ],
    )
    application = Flask(
        __name__,
        template_folder=str(root / 'templates'),
        static_folder=str(root / 'assets'),
        static_url_path='/static',
    )
    with application.test_request_context():
        html = render_template(
            'admin_panel.html',
            stats=stats,
            total_users=0,
            logs='',
            language_options=[],
            default_language='ja',
            csrf_token=lambda: 'csrf-test-token',
        )
    return application, html


def test_admin_template_renders_config_and_serves_assets(admin_page):
    application, html = admin_page
    page = BeautifulSoup(html, 'html.parser')
    runtime = page.find('h2', string='资源占用').find_parent('section')
    assert 'csrf-test-token' in html
    assert len(runtime.select('[data-memory-component]')) == 2
    assert '512 MiB' in runtime.get_text()
    assert page.select_one('.process-memory-panel') is None
    assert '进程内存' in page.select_one('.system-summary').get_text()
    assert html.index('window.JIETNG_ADMIN_CONFIG') < html.index('src="/static/admin-panel.js?')
    assert '/static/dashboard.css?v=' in html
    static_icon_actions = page.select('.btn-icon')
    assert static_icon_actions
    assert all(action.get('aria-label') and action.get('title') for action in static_icon_actions)
    assert all(not action.get_text(strip=True) for action in static_icon_actions)
    scripts = [
        node['src'].split('?')[0].removeprefix('/static/')
        for node in page.select('script[src^="/static/admin-"]')
    ]
    assert scripts == [
        f'admin-{name}.js'
        for name in (
            'user-editor',
            'panel',
            'users',
            'operations',
            'monitor',
            'content',
            'catalog',
            'assets',
            'overview',
        )
    ]
    admin_js = '\n'.join((Path(application.static_folder) / name).read_text() for name in scripts)
    assert "function adminIcon(name" in admin_js
    assert 'aria-label="Delete user"' in admin_js
    assert 'aria-label="Copy notification"' in admin_js
    assert 'button.textContent = \'Copy\'' not in admin_js
    for name in ('dashboard.css', 'dashboard-tools.css', *scripts):
        assert '/static/' + name in html
        response = application.test_client().get('/static/' + name)
        assert response.status_code == 200
        response.close()


@pytest.mark.skipif(os.getenv('JIETNG_RENDER_TESTS') != '1', reason='requires installed Chromium')
def test_admin_tabs_in_browser(admin_page):
    from urllib.parse import urlsplit

    from playwright.sync_api import sync_playwright

    application, html = admin_page
    errors = []

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == '/admin/panel':
            route.fulfill(content_type='text/html', body=html)
        elif path.startswith('/static/'):
            with application.test_client().get(path) as response:
                route.fulfill(
                    status=response.status_code, content_type=response.content_type, body=response.data
                )
        else:
            route.fulfill(
                json={
                    'success': True,
                    'users': [],
                    'notices': [],
                    'backups': [],
                    'tokens': [],
                    'backgrounds': [],
                }
            )

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(service_workers='block')
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.route('**/*', serve)
            page.goto('http://localhost/admin/panel')
            tabs = page.locator('.tab[data-tab]')
            assert tabs.count() == 12
            assert page.locator('[data-tab=devtoken],#devtoken-tab').count() == 0
            for tab in tabs.all():
                tab.click()
                name = tab.get_attribute('data-tab')
                pane = 'notices' if name == 'content' else name
                assert page.locator('.tab-content.active').get_attribute('id') == f'{pane}-tab'
                assert page.evaluate("localStorage.getItem('admin_active_tab')") == name
            page.reload()
            assert page.locator('.tab-content.active').get_attribute('id') == f'{pane}-tab'
            assert page.locator('.desk-side [aria-current=page]').get_attribute('data-tab') == name
            assert not errors
        finally:
            browser.close()


@pytest.mark.parametrize('status', ['completed', 'stopped', 'running', 'failed'])
def test_monitor_progress_and_terminal_result(app, monkeypatch, status):
    import time

    from modules.api import admin_monitor

    job_id = 'a' * 32
    job = admin_monitor._AIMonitorJob(
        session_id='owner:example',
        created_at=time.monotonic(),
        status=status,
        answer='draft',
        result={'answer': 'saved', 'answer_html': '<p>saved</p>'},
        reasoning='**reason**',
        activity='Reviewing',
        images=['draft.png'],
        error='problem',
        status_code=502,
    )
    monkeypatch.setattr(admin_monitor, '_ai_monitor_jobs', {job_id: job})
    client = app.test_client()
    url = f'/admin/api/ai-monitor/query/{job_id}'
    with client.session_transaction() as session:
        session.update(admin_authenticated=True, ai_monitor_owner_id='other')
    assert client.get(url).status_code == 404
    with client.session_transaction() as session:
        session['ai_monitor_owner_id'] = 'owner'
    response = client.get(url)
    data = response.json
    assert data['job_id'] == job_id
    assert data['status'] == status
    assert data['activity'] == 'Reviewing'
    assert '<strong>reason</strong>' in data['reasoning_html']
    assert data['success'] is (status != 'failed')
    if status in {'completed', 'stopped'}:
        assert response.status_code == 200
        assert data['answer'] == 'saved'
        assert 'images' not in data
    else:
        assert data['answer'] == 'draft'
        assert data['images'] == ['draft.png']
        assert response.status_code == (202 if status == 'running' else 502)
        if status == 'failed':
            assert data['message'] == 'problem'
