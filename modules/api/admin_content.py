"""Admin notice, voting and tip/ad endpoints."""

import logging

from flask import jsonify, request, session

from modules.api import json_body
from modules.i18n import localized_payload
from modules.notice_manager import (
    calculate_notice_stats,
    create_tip_ad,
    delete_notice,
    delete_tip_ad,
    get_all_notices,
    get_all_notices_stats,
    get_all_tip_ads,
    get_latest_published_notice,
    get_notice_by_id,
    get_tip_ad_by_id,
    publish_notice,
    update_notice,
    update_tip_ad,
    upload_notice,
)
from modules.user_manager import clear_notice_read_status, clear_notice_record, record_notice_vote

logger = logging.getLogger(__name__)


def admin_get_notices():
    return jsonify({'success': True, 'notices': get_all_notices(include_drafts=True)})


def admin_create_notice():

    data = json_body()

    content = localized_payload(data, "content")
    if not any(content.values()):
        return jsonify({'success': False, 'message': 'At least one language content is required'}), 400

    status = data.get('status', 'published')  # 'draft' | 'published'
    voting_enabled = data.get('voting_enabled', False)
    created_by = session.get('user_id', 'admin')

    button_type = data.get('button_type')
    button_value = data.get('button_value', '').strip()
    button_labels = localized_payload(data, "button_label")

    notice_id = upload_notice(
        content=content,
        status=status,
        voting_enabled=voting_enabled,
        created_by=created_by,
        button_type=button_type,
        button_label=button_labels if button_type and button_value else None,
        button_value=button_value,
    )
    published = status == 'published'
    if published:
        clear_notice_read_status(notice_id)
    logger.info("[Admin] Notice %s: notice_id=%s", "published" if published else "saved", notice_id)
    action = "published" if published else "saved as draft"
    return jsonify({'success': True, 'message': f'Notice {action} successfully', 'notice_id': notice_id})


def admin_update_notice():

    data = json_body()
    notice_id = data.get('notice_id')

    content = localized_payload(data, "content", partial=True)
    if not notice_id:
        return jsonify({'success': False, 'message': 'Notice ID is required'}), 400
    has_update = (
        bool(content)
        or any(key.startswith('button_label_') for key in data)
        or any(
            key in data
            for key in {
                'status',
                'voting_enabled',
                'button_type',
                'button_label',
                'button_value',
                'remove_button',
            }
        )
    )
    if not has_update:
        return jsonify({'success': False, 'message': 'No fields to update'}), 400

    status = data.get('status') if 'status' in data else None
    if status is not None and status not in {'draft', 'published'}:
        return jsonify({'success': False, 'message': 'Invalid notice status'}), 400
    voting_enabled = data.get('voting_enabled') if 'voting_enabled' in data else None
    if voting_enabled is not None and not isinstance(voting_enabled, bool):
        return jsonify({'success': False, 'message': 'voting_enabled must be a boolean'}), 400

    button_type = data.get('button_type') if 'button_type' in data else None
    if button_type is not None and button_type not in {'uri', 'message'}:
        return jsonify({'success': False, 'message': 'Invalid button type'}), 400
    button_value = data.get('button_value') if 'button_value' in data else None
    if isinstance(button_value, str):
        button_value = button_value.strip()
    remove_button = data.get('remove_button', False)
    button_labels = localized_payload(data, "button_label", partial=True)
    notice = get_notice_by_id(notice_id)
    if not notice:
        return jsonify({'success': False, 'message': 'Notice not found'}), 404
    button_update = button_type is not None or bool(button_labels) or button_value is not None
    if button_update and not remove_button and not notice.get('button'):
        if not (button_type and button_labels and button_value):
            return jsonify(
                {'success': False, 'message': 'Creating a button requires type, label, and value'}
            ), 400

    if not update_notice(
        notice_id,
        content,
        status=status,
        voting_enabled=voting_enabled,
        button_type=button_type,
        button_label=button_labels,
        button_value=button_value,
        remove_button=remove_button,
    ):
        return jsonify({'success': False, 'message': 'Notice not found'}), 404

    notice = get_notice_by_id(notice_id)
    latest_notice = get_latest_published_notice()
    if notice.get('status') == 'published' and latest_notice and latest_notice.get('id') == notice_id:
        clear_notice_read_status(notice_id)
    logger.info("[Admin] Updated notice: notice_id=%s", notice_id)
    return jsonify({'success': True, 'message': 'Notice updated successfully'})


def admin_delete_notice():

    data = json_body()
    notice_id = data.get('notice_id')

    if not notice_id:
        return jsonify({'success': False, 'message': 'Notice ID is required'}), 400

    clear_notice_record(notice_id)
    if delete_notice(notice_id):
        logger.info("[Admin] Notice deleted: notice_id=%s", notice_id)
        return jsonify({'success': True, 'message': 'Notice deleted successfully'})
    return jsonify({'success': False, 'message': 'Notice not found'}), 404


def admin_publish_notice():

    data = json_body()
    notice_id = data.get('notice_id')

    if not notice_id:
        return jsonify({'success': False, 'message': 'Notice ID is required'}), 400

    if publish_notice(notice_id):
        clear_notice_read_status(notice_id)
        logger.info("[Admin] Published draft notice: notice_id=%s", notice_id)
        return jsonify({'success': True, 'message': 'Notice published successfully'})
    return jsonify({'success': False, 'message': 'Notice not found or already published'}), 404


def admin_get_notice_stats():
    notice_id = request.args.get('notice_id')
    stats = calculate_notice_stats(notice_id) if notice_id else get_all_notices_stats()
    if stats is None:
        return jsonify({'success': False, 'message': 'Notice not found'}), 404
    return jsonify({'success': True, 'stats': stats})


def notice_vote():
    data = json_body()
    user_id = data.get('user_id')
    notice_id = data.get('notice_id')
    vote_type = data.get('vote_type')  # 'support' | 'oppose'

    if not all([user_id, notice_id, vote_type]):
        return jsonify({'success': False, 'message': 'Missing required parameters'}), 400

    if vote_type not in ['support', 'oppose']:
        return jsonify({'success': False, 'message': 'Invalid vote type'}), 400

    notice = get_notice_by_id(notice_id)
    if not notice:
        return jsonify({'success': False, 'message': 'Notice not found'}), 404
    if not notice.get('voting_enabled'):
        return jsonify({'success': False, 'message': 'Voting is not enabled for this notice'}), 400
    if not record_notice_vote(user_id, notice_id, vote_type):
        return jsonify({'success': False, 'message': 'Failed to record vote'}), 500
    logger.info("[Notice] User voted: user_id=%s notice_id=%s vote=%s", user_id, notice_id, vote_type)
    return jsonify(
        {'success': True, 'message': 'Vote recorded successfully', 'stats': calculate_notice_stats(notice_id)}
    )


# ==================== Tip/Ad 管理 API ====================


def admin_get_tip_ads():
    return jsonify({'success': True, 'tip_ads': get_all_tip_ads()})


def admin_get_tip_ad(tip_ad_id):
    return jsonify({'success': True, 'tip_ad': get_tip_ad_by_id(tip_ad_id)})


def admin_create_tip_ads():

    data = json_body()
    tip_type = data.get('type')
    text = localized_payload(data, "text")
    button_type = data.get('button_type')
    button_labels = localized_payload(data, "button_label")
    button_value = data.get('button_value')
    enabled = data.get('enabled', True)

    if not tip_type or not any(text.values()):
        return jsonify({'success': False, 'message': 'Missing required fields'}), 400

    if tip_type not in ['tip', 'ad']:
        return jsonify({'success': False, 'message': 'Invalid type'}), 400

    tip_ad = create_tip_ad(
        tip_type=tip_type,
        text=text,
        button_type=button_type,
        button_labels=button_labels,
        button_value=button_value,
        enabled=enabled,
    )
    logger.info("[Admin] Created tip/ad: id=%s type=%s", tip_ad['id'], tip_type)
    return jsonify({'success': True, 'tip_ad': tip_ad})


def admin_put_tip_ads(tip_ad_id):

    data = json_body()

    if not tip_ad_id:
        return jsonify({'success': False, 'message': 'Missing id'}), 400

    text = localized_payload(data, "text", partial=True)
    has_update = (
        bool(text)
        or any(key.startswith('button_label_') for key in data)
        or any(
            key in data
            for key in {
                'type',
                'enabled',
                'button_type',
                'button_label',
                'button_value',
                'remove_button',
            }
        )
    )
    if not has_update:
        return jsonify({'success': False, 'message': 'No fields to update'}), 400
    tip_type = data.get('type') if 'type' in data else None
    if tip_type is not None and tip_type not in {'tip', 'ad'}:
        return jsonify({'success': False, 'message': 'Invalid type'}), 400
    button_type = data.get('button_type') if 'button_type' in data else None
    if button_type is not None and button_type not in {'uri', 'message'}:
        return jsonify({'success': False, 'message': 'Invalid button type'}), 400
    button_labels = localized_payload(data, "button_label", partial=True)
    button_value = data.get('button_value') if 'button_value' in data else None
    if isinstance(button_value, str):
        button_value = button_value.strip()
    enabled = data.get('enabled') if 'enabled' in data else None
    if enabled is not None and not isinstance(enabled, bool):
        return jsonify({'success': False, 'message': 'enabled must be a boolean'}), 400
    remove_button = data.get('remove_button', False)
    current_tip_ad = get_tip_ad_by_id(tip_ad_id)
    if not current_tip_ad:
        return jsonify({'success': False, 'message': 'Tip/ad not found'}), 404
    button_update = button_type is not None or bool(button_labels) or button_value is not None
    if button_update and not remove_button and not current_tip_ad.get('button'):
        if not (button_type and button_labels and button_value):
            return jsonify(
                {'success': False, 'message': 'Creating a button requires type, label, and value'}
            ), 400

    tip_ad = update_tip_ad(
        tip_ad_id=tip_ad_id,
        tip_type=tip_type,
        text=text,
        button_type=button_type,
        button_labels=button_labels,
        button_value=button_value,
        enabled=enabled,
        remove_button=remove_button,
    )
    if not tip_ad:
        return jsonify({'success': False, 'message': 'Tip/ad not found'}), 404
    logger.info("[Admin] Updated tip/ad: id=%s", tip_ad_id)
    return jsonify({'success': True, 'tip_ad': tip_ad})


def admin_delete_tip_ads(tip_ad_id):

    if not tip_ad_id:
        return jsonify({'success': False, 'message': 'Missing id'}), 400

    if delete_tip_ad(tip_ad_id):
        logger.info("[Admin] Deleted tip/ad: id=%s", tip_ad_id)
        return jsonify({'success': True})
    return jsonify({'success': False, 'message': 'Tip/ad not found'}), 404
