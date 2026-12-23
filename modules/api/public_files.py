"""Public LINE links, generated files, and admin PWA assets."""

import logging
import os
from io import BytesIO

from flask import current_app, redirect, send_file, send_from_directory

from modules.config_loader import EXPORT_DIR, IMG_DIR, LINE_ADDING_URL

logger = logging.getLogger(__name__)


def admin_pwa_icon():
    """Serve the cached HTML-rendered PWA icon."""
    from modules.images.composition import admin_icon_png

    website_logo = os.path.join(current_app.root_path, "assets", "pics", "logo.png")
    return send_file(BytesIO(admin_icon_png(website_logo)), mimetype='image/png')


def service_worker():
    """提供 Service Worker 文件（必须从根路径提供以控制 /admin/ 范围）"""
    response = current_app.send_static_file('sw.js')
    response.headers['Content-Type'] = 'application/javascript'
    response.headers['Service-Worker-Allowed'] = '/admin/'
    return response


def line_add_page():
    """重定向到LINE添加好友页面"""
    return redirect(LINE_ADDING_URL)


def serve_image(image_id):
    # 验证image_id格式（防止路径穿越攻击）
    if not image_id.replace('-', '').replace('_', '').isalnum():
        logger.warning(f"[ImageHost] ⚠ Invalid image_id format: id={image_id}")
        return send_from_directory('assets/pics', '404.png', mimetype='image/png'), 404

    filename = next(
        (
            name
            for name in (f"{image_id}.jpg", f"{image_id}.png")
            if os.path.exists(os.path.join(IMG_DIR, name))
        ),
        None,
    )
    if not filename:
        logger.warning(f"[ImageHost] ⚠ Image not found: id={image_id}")
        return send_from_directory('assets/pics', '404.png', mimetype='image/png'), 404

    return send_from_directory(
        IMG_DIR, filename, mimetype='image/jpeg' if filename.endswith(".jpg") else 'image/png'
    )


def serve_export(file_id, friendly_name):
    # 防路径穿越：id 只允许 token_urlsafe 字符集（字母数字 + _ -）
    if not file_id.replace('-', '').replace('_', '').isalnum():
        logger.warning(f"[Export] ⚠ Invalid file_id: {file_id}")
        return ("Not Found", 404)

    # friendly_name 由 Flask 自动 url-decode；校验扩展名 + 无路径穿越字符
    if '/' in friendly_name or '\\' in friendly_name or '..' in friendly_name:
        return ("Bad Request", 400)
    _, _, ext = friendly_name.rpartition('.')
    if ext not in ('json', 'xml'):
        logger.warning(f"[Export] ⚠ Unsupported ext: {friendly_name}")
        return ("Not Found", 404)

    disk_name = f"{file_id}.{ext}"
    if not os.path.exists(os.path.join(EXPORT_DIR, disk_name)):
        logger.warning(f"[Export] ⚠ Export not found / expired: {disk_name}")
        return ("Gone", 410)

    mimetype = 'application/json' if ext == 'json' else 'application/xml'
    # download_name 走 friendly_name，浏览器另存为时直接是这个名字（含 CJK）
    return send_from_directory(
        EXPORT_DIR,
        disk_name,
        mimetype=mimetype,
        as_attachment=True,
        download_name=friendly_name,
    )
