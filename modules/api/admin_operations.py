"""Admin assets, backups, browser notifications and developer tokens."""

import json
import logging
import os
from contextlib import closing
from datetime import datetime

from flask import jsonify, request, send_file

from modules.api import json_body
from modules.backup_manager import create_backup
from modules.config_loader import (
    ADMIN_PASSWORD,
    BACKUP_DIR,
    BG_DIR,
    CONFIG_PATH,
    DB_HOST,
    DB_NAME,
    DB_PASSWORD,
    DB_USER,
    VAPID_PUBLIC_KEY,
)
from modules.devtoken_manager import (
    create_dev_token,
    list_dev_tokens,
    load_dev_tokens,
    revoke_dev_token,
    save_dev_tokens,
)
from modules.images.inputs import BACKGROUND_EXTENSIONS, MAX_ADMIN_BACKGROUND_BYTES, open_background
from modules.notification_manager import (
    add_push_subscription,
    clear_notifications,
    get_notifications,
    remove_push_subscription,
)
from modules.user_db import (
    load_all_users,
)
from modules.user_manager import (
    edit_user_value,
)

logger = logging.getLogger(__name__)


def _resolve_backup(filename, missing_message):
    if not filename:
        return None, (jsonify({'success': False, 'message': missing_message}), 400)
    if (
        not filename.startswith("backup_")
        or not filename.endswith(".zip")
        or ".." in filename
        or "/" in filename
        or "\\" in filename
    ):
        return None, (jsonify({'success': False, 'message': 'Invalid backup filename'}), 400)
    path = os.path.join(BACKUP_DIR, filename)
    if not os.path.isfile(path):
        return None, (jsonify({'success': False, 'message': 'Backup file not found'}), 404)
    return path, None


# ==================== 背景图管理 API ====================


def admin_backgrounds():
    if request.method == "GET":
        files = []
        for filename in sorted(os.listdir(BG_DIR)):
            if not filename.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
                continue
            size_bytes = os.path.getsize(os.path.join(BG_DIR, filename))
            if size_bytes < 1024:
                size = f"{size_bytes}B"
            elif size_bytes < 1024 * 1024:
                size = f"{size_bytes / 1024:.1f}KB"
            else:
                size = f"{size_bytes / (1024 * 1024):.1f}MB"
            files.append({'name': filename, 'size': size, 'is_user': filename.startswith("jietnguser_")})
        return jsonify({'success': True, 'files': files})

    uploaded = request.files.get('file')
    if not uploaded or not uploaded.filename:
        return jsonify({'success': False, 'message': 'No file provided'}), 400

    original_name = uploaded.filename
    ext = os.path.splitext(original_name)[1].lower()
    if ext not in BACKGROUND_EXTENSIONS:
        return jsonify({'success': False, 'message': 'Unsupported format. Only PNG/JPG/WebP/HEIC.'}), 400

    file_data = uploaded.read(MAX_ADMIN_BACKGROUND_BYTES + 1)
    if len(file_data) > MAX_ADMIN_BACKGROUND_BYTES:
        return jsonify({'success': False, 'message': 'File too large (max 10MB)'}), 400

    stem = os.path.splitext(os.path.basename(original_name))[0]
    if not stem or stem.startswith('.'):
        return jsonify({'success': False, 'message': 'Invalid filename'}), 400

    convert = ext in {'.heic', '.heif'}
    safe_name = stem + ('.webp' if convert else ext)
    save_path = os.path.join(BG_DIR, safe_name)
    try:
        with open_background(file_data) as source:
            if convert:
                try:
                    with closing(source.convert("RGB")) as rgb:
                        rgb.save(save_path, "WEBP", quality=85)
                except (ValueError, OSError):
                    logger.exception("[Admin] HEIC conversion failed")
                    return jsonify({'success': False, 'message': 'Failed to convert HEIC'}), 500
    except (ValueError, OSError, SyntaxError):
        return jsonify({'success': False, 'message': 'Invalid or corrupted image file'}), 400

    if not convert:
        with open(save_path, 'wb') as file:
            file.write(file_data)

    logger.info("[Admin] Uploaded background: %s", safe_name)
    return jsonify({'success': True, 'filename': safe_name}), 201


def admin_delete_background(filename):

    safe_name = os.path.basename(filename)
    filepath = os.path.join(BG_DIR, safe_name)

    if not os.path.exists(filepath):
        return jsonify({'success': False, 'message': 'File not found'}), 404

    os.remove(filepath)
    logger.info("[Admin] Deleted background: %s", safe_name)
    for user_id, user_data in load_all_users().items():
        background_files = user_data.get('bg_files', [])
        if safe_name in background_files:
            background_files.remove(safe_name)
            edit_user_value(user_id, 'bg_files', background_files)
    return jsonify({'success': True})


def admin_create_backup():
    with open(CONFIG_PATH, encoding='utf-8') as file:
        config_data = json.load(file)
    db_config = {'host': DB_HOST, 'user': DB_USER, 'password': DB_PASSWORD, 'database': DB_NAME}
    success, message, _ = create_backup(load_all_users(), config_data, db_config, ADMIN_PASSWORD)
    return jsonify({'success': success, 'message': message})


def admin_get_backups():
    backup_files = []
    for filename in os.listdir(BACKUP_DIR) if os.path.isdir(BACKUP_DIR) else ():
        if not (filename.startswith("backup_") and filename.endswith(".zip")):
            continue
        stat = os.stat(os.path.join(BACKUP_DIR, filename))
        backup_files.append(
            {
                'filename': filename,
                'size': stat.st_size,
                'size_mb': round(stat.st_size / (1024 * 1024), 2),
                'created_at': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S'),
                'timestamp': stat.st_mtime,
            }
        )
    backup_files.sort(key=lambda item: item['timestamp'], reverse=True)
    return jsonify({'success': True, 'backups': backup_files, 'count': len(backup_files)})


def admin_download_backup():
    filename = request.args.get('file')
    backup_path, error = _resolve_backup(filename, 'Missing file parameter')
    if error:
        return error
    return send_file(backup_path, as_attachment=True, download_name=filename, mimetype='application/zip')


def admin_delete_backup():
    filename = json_body().get('filename')
    backup_path, error = _resolve_backup(filename, 'Missing filename parameter')
    if error:
        return error
    os.remove(backup_path)
    logger.info("[Admin] Backup deleted: file=%s", filename)
    return jsonify({'success': True, 'message': f'Backup {filename} deleted successfully'})


def admin_get_notifications():

    return jsonify(get_notifications())


def admin_clear_notifications():

    clear_notifications()
    return jsonify({'success': True})


def admin_vapid_public_key():

    return VAPID_PUBLIC_KEY, 200, {'Content-Type': 'text/plain'}


def admin_add_push_subscription():

    sub = json_body()
    if not sub or not sub.get('endpoint'):
        return jsonify({'error': 'Invalid subscription'}), 400

    add_push_subscription(sub)
    return jsonify({'success': True})


def admin_remove_push_subscription():

    data = json_body()
    endpoint = data.get('endpoint') if data else None
    if not endpoint:
        return jsonify({'error': 'Missing endpoint'}), 400

    remove_push_subscription(endpoint)
    return jsonify({'success': True})


# ==================== Admin DevToken Management ====================


def admin_list_devtokens():
    tokens = list_dev_tokens()
    all_tokens = load_dev_tokens()
    for token in tokens:
        token['allowed_users_count'] = len(all_tokens.get(token['token_id'], {}).get('allowed_users', []))
    return jsonify({'success': True, 'tokens': tokens})


def admin_create_devtoken():

    data = json_body()
    note = data.get('note', '').strip() if data else ''
    if not note:
        return jsonify({'success': False, 'message': 'Note is required'})

    result = create_dev_token(note, created_by='admin')
    if result:
        return jsonify({'success': True, 'token_id': result['token_id'], 'token': result['token']})
    return jsonify({'success': False, 'message': 'Failed to create token'})


def admin_update_devtoken(token_id):

    data = json_body()
    if data and data.get('revoked'):
        if revoke_dev_token(token_id):
            return jsonify({'success': True})
        return jsonify({'success': False, 'message': 'Token not found'})

    return jsonify({'success': False, 'message': 'No valid fields to update'})


def admin_delete_devtoken(token_id):

    tokens = load_dev_tokens()
    if token_id not in tokens:
        return jsonify({'success': False, 'message': 'Token not found'})

    del tokens[token_id]
    save_dev_tokens(tokens, force=True)
    return jsonify({'success': True})
