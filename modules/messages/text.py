"""Shared localized command text and short error messages."""

from modules.i18n import localized_catalog, select_text
from modules.maimai import jp_access
from modules.messages.results import text_message
from modules.portal_navigation import words

MESSAGE_TEXTS = localized_catalog("messages")
system_error_text = MESSAGE_TEXTS["system_error_text"]


def create_text_message(msg_text_dict, user_id=None):
    """
    生成多语言 TextMessage

    Args:
        msg_text_dict: 多语言消息字典
        user_id: 用户ID（可选）

    Returns:
        TextMessage: 多语言文本消息
    """
    text = select_text(msg_text_dict, user_id)
    return text_message(text=text)


def _message_factory(message_text):
    def build_message(user_id=None):
        return create_text_message(message_text, user_id)

    return build_message


def segaid_error(user_id=None):
    return dict(create_text_message(MESSAGE_TEXTS["segaid_error_text"], user_id), prompt="bind")


sega_auth_error = _message_factory(MESSAGE_TEXTS["sega_auth_error_text"])
record_error = _message_factory(MESSAGE_TEXTS["record_error_text"])
info_error = _message_factory(MESSAGE_TEXTS["info_error_text"])
access_error = _message_factory(MESSAGE_TEXTS["access_error_text"])
system_error = _message_factory(system_error_text)
input_error = _message_factory(MESSAGE_TEXTS["input_error_text"])
song_error = _message_factory(MESSAGE_TEXTS["song_error_text"])
level_not_supported = _message_factory(MESSAGE_TEXTS["level_not_supported_text"])
plate_error = _message_factory(MESSAGE_TEXTS["plate_error_text"])
version_error = _message_factory(MESSAGE_TEXTS["version_error_text"])
store_error = _message_factory(MESSAGE_TEXTS["store_error_text"])
rate_limit_msg = _message_factory(MESSAGE_TEXTS["rate_limit_msg_text"])
jp_restricted_message = _message_factory(words(jp_access.MESSAGE))
maintenance_error = _message_factory(MESSAGE_TEXTS["maintenance_error_text"])
friend_error = _message_factory(MESSAGE_TEXTS["friend_error_text"])
friend_rcd_error = _message_factory(MESSAGE_TEXTS["friend_rcd_error_text"])
mention_error = _message_factory(MESSAGE_TEXTS["mention_error_text"])
mention_not_allowed = _message_factory(MESSAGE_TEXTS["mention_not_allowed_text"])
mention_record_error = _message_factory(MESSAGE_TEXTS["mention_record_error_text"])
cannot_do_for_others = _message_factory(MESSAGE_TEXTS["cannot_do_for_others_text"])
no_matching_data = _message_factory(MESSAGE_TEXTS["no_matching_data_text"])
mention_no_matching_data = _message_factory(MESSAGE_TEXTS["mention_no_matching_data_text"])


def level_record_not_found(level, page, user_id=None):
    """生成指定等级记录未找到消息"""
    text = select_text(MESSAGE_TEXTS["level_record_not_found_text"], user_id).format(level=level, page=page)
    return text_message(text=text)


def level_record_page_hint(page, user_id=None):
    """生成等级记录页面提示消息"""
    text = select_text(MESSAGE_TEXTS["level_record_page_hint_text"], user_id).format(page=page)
    return text_message(text=text)


def get_friend_list_alt_text(user_id=None):
    """获取好友列表 alt_text（多语言）"""
    return select_text(MESSAGE_TEXTS["friend_list_alt_text"], user_id)


def get_nearby_stores_alt_text(user_id=None):
    """获取附近机厅列表 alt_text（多语言）"""
    return select_text(MESSAGE_TEXTS["nearby_stores_alt_text"], user_id)
