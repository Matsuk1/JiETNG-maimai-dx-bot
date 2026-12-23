"""
权限请求处理模块

提供发送、接受、拒绝权限请求的功能
"""

import logging
from datetime import datetime

from modules.devtoken_manager import load_dev_tokens, save_dev_tokens
from modules.user_db import get_user_field, user_exists
from modules.user_manager import edit_user_value

logger = logging.getLogger(__name__)


def send_perm_request(token_id: str, to_user_id: str, requester_name: str | None = None) -> dict:
    """
    发送权限请求

    Args:
        token_id: 请求权限的 token ID
        to_user_id: 目标用户ID
        requester_name: 请求者名称（可选，用于显示）

    Returns:
        包含状态和消息的字典
    """

    # 验证目标用户是否存在
    if not user_exists(to_user_id):
        return {"success": False, "error": "User not found", "message": f"User {to_user_id} does not exist"}

    # 验证 token 是否存在
    dev_tokens = load_dev_tokens()
    if token_id not in dev_tokens:
        return {"success": False, "error": "Invalid token", "message": "Token ID not found"}

    # 检查是否已经拥有权限（owner 或 allowed_users）
    if get_user_field(to_user_id, 'registered_via_token') == token_id:
        return {
            "success": False,
            "error": "Permission already granted",
            "message": f"Token is the owner of user {to_user_id} and already has full access",
        }

    token_permissions = dev_tokens[token_id].get('allowed_users', [])
    if to_user_id in token_permissions:
        return {
            "success": False,
            "error": "Permission already granted",
            "message": f"Token already has access to user {to_user_id}",
        }

    # 检查是否已经发送过请求
    user_perm_requests = get_user_field(to_user_id, 'perm_requests', [])
    for req in user_perm_requests:
        if req['token_id'] == token_id:
            return {
                "success": False,
                "error": "Request already sent",
                "message": "Permission request already sent, waiting for approval",
            }

    # 生成请求ID和时间戳
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    request_id = datetime.now().strftime('%Y%m%d%H%M%S') + "_" + token_id

    # 获取 token 的描述信息
    token_note = dev_tokens[token_id].get('note', token_id)
    if not requester_name:
        requester_name = token_note

    # 创建请求记录
    request_data = {
        "token_id": token_id,
        "token_note": token_note,
        "requester_name": requester_name,
        "timestamp": timestamp,
        "request_id": request_id,
    }

    # 添加到目标用户的请求列表
    user_perm_requests.append(request_data)
    edit_user_value(to_user_id, 'perm_requests', user_perm_requests)

    logger.info(
        f"[Permission] ✓ Request sent: token_id={token_id}, target_user={to_user_id}, request_id={request_id}"
    )

    return {
        "success": True,
        "request_id": request_id,
        "message": f"Permission request sent to user {to_user_id}",
        "user_id": to_user_id,
    }


def accept_perm_request(user_id: str, request_id: str) -> dict:
    """接受权限请求。"""
    return _resolve_perm_request(user_id, request_id, grant=True)


def reject_perm_request(user_id: str, request_id: str) -> dict:
    """拒绝权限请求。"""
    return _resolve_perm_request(user_id, request_id, grant=False)


def _resolve_perm_request(user_id: str, request_id: str, *, grant: bool) -> dict:
    if not user_exists(user_id):
        return {"success": False, "error": "User not found", "message": f"User {user_id} does not exist"}

    requests = get_user_field(user_id, 'perm_requests', [])
    request_data = next((req for req in requests if req['request_id'] == request_id), None)
    if not request_data:
        return {
            "success": False,
            "error": "Request not found",
            "message": "Permission request not found or already processed",
        }

    token_id = request_data['token_id']
    if grant:
        dev_tokens = load_dev_tokens()
        if token_id not in dev_tokens:
            requests.remove(request_data)
            edit_user_value(user_id, 'perm_requests', requests)
            return {"success": False, "error": "Invalid token", "message": "Token no longer exists"}
        allowed_users = dev_tokens[token_id].get('allowed_users', [])
        if user_id not in allowed_users:
            allowed_users.append(user_id)
            dev_tokens[token_id]['allowed_users'] = allowed_users
            save_dev_tokens(dev_tokens)

    requests.remove(request_data)
    edit_user_value(user_id, 'perm_requests', requests)
    action = "✓ Request accepted" if grant else "Request rejected"
    logger.info(
        "[Permission] %s: token_id=%s, user_id=%s, request_id=%s", action, token_id, user_id, request_id
    )
    return {
        "success": True,
        "token_id": token_id,
        "token_note": request_data.get('token_note', token_id),
        "requester_name": request_data.get('requester_name', token_id),
        "message": (
            f"Permission granted to token {token_id}"
            if grant
            else f"Permission request from token {token_id} rejected"
        ),
    }


def get_pending_perm_requests(user_id: str) -> list:
    """
    获取待处理的权限请求列表

    Args:
        user_id: 用户ID

    Returns:
        请求列表
    """
    if not user_exists(user_id):
        return []

    return get_user_field(user_id, 'perm_requests', [])
