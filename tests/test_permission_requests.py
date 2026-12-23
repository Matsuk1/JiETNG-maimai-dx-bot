from unittest.mock import Mock

import pytest

from modules import perm_request_handler as permissions


@pytest.mark.parametrize('decision', ['accept', 'reject', 'expired', 'already_allowed', 'missing'])
def test_permission_response_consumes_only_the_requested_item(monkeypatch, decision):
    other = {'request_id': 'other', 'token_id': 'different'}
    requests = [other, {'request_id': 'current', 'token_id': 'token', 'requester_name': 'Client'}]
    tokens = (
        {}
        if decision == 'expired'
        else {'token': {'allowed_users': ['user'] if decision == 'already_allowed' else []}}
    )
    load = Mock(return_value=tokens)
    save = Mock()
    write = Mock()
    monkeypatch.setattr(permissions, 'user_exists', lambda user: True)
    monkeypatch.setattr(permissions, 'get_user_field', lambda *args: requests)
    monkeypatch.setattr(permissions, 'edit_user_value', write)
    monkeypatch.setattr(permissions, 'load_dev_tokens', load)
    monkeypatch.setattr(permissions, 'save_dev_tokens', save)

    resolve = permissions.reject_perm_request if decision == 'reject' else permissions.accept_perm_request
    result = resolve('user', 'missing' if decision == 'missing' else 'current')
    if decision == 'missing':
        assert result['error'] == 'Request not found'
        write.assert_not_called()
        load.assert_not_called()
    else:
        write.assert_called_once_with('user', 'perm_requests', [other])
        if decision == 'expired':
            assert result['error'] == 'Invalid token'
        else:
            assert result['success'] and result['requester_name'] == 'Client'
            assert tokens['token']['allowed_users'] == ([] if decision == 'reject' else ['user'])
    if decision == 'accept':
        save.assert_called_once_with(tokens)
    else:
        save.assert_not_called()
    if decision == 'reject':
        load.assert_not_called()
