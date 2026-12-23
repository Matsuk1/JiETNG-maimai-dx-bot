/* global adminIcon, closeEditModal, escapeHtml, setAdminIconButtonState, showToast */

function toggleUserData(userId) {
  const dataElement = document.getElementById('data-' + userId);
  const toggleIcon = document.getElementById('toggle-' + userId);
  const header = dataElement?.previousElementSibling;
  const expanded = !dataElement.classList.contains('expanded');
  dataElement.classList.toggle('expanded', expanded);
  toggleIcon?.classList.toggle('is-open', expanded);
  header?.setAttribute('aria-expanded', expanded ? 'true' : 'false');
}

function triggerUpdate(userId, btn) {
  if (confirm('Trigger maimai_update for user ' + userId + '?\n\nThe update will run in the background.')) {
    btn.disabled = true;
    btn.classList.add('is-loading');
    btn.setAttribute('aria-busy', 'true');

    fetch('/admin/trigger_update', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({user_id: userId})
    })
    .then(res => res.json())
    .then(data => {
      // 显示成功消息但不重载页面
      alert('✅ ' + (data.message || 'Update task queued successfully!\n\nThe update is running in the background.\nYou will receive a notification when it completes.'));

      // 恢复按钮
      btn.disabled = false;
      btn.classList.remove('is-loading');
      btn.removeAttribute('aria-busy');
    })
    .catch(err => {
      alert('❌ Error: ' + err);
      btn.disabled = false;
      btn.classList.remove('is-loading');
      btn.removeAttribute('aria-busy');
    });
  }
}

function refreshUserData(userId, btn) {
  btn.disabled = true;
  btn.classList.add('is-loading');
  btn.setAttribute('aria-busy', 'true');

  fetch('/admin/get_user_data', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({user_id: userId})
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      // 更新 JSON 显示
      const jsonViewer = document.querySelector('#data-' + userId + ' .json-viewer pre');
      jsonViewer.textContent = data.json_str;

      // 更新昵称
      const nicknameElement = document.querySelector('[data-user-id="' + userId + '"] .user-nickname');
      nicknameElement.textContent = data.nickname;
      const userItem = document.querySelector('[data-user-id="' + userId + '"]');
      if (userItem) {
        userItem.setAttribute('data-nickname', data.nickname.toLowerCase());
      }

      // 显示成功消息
      showToast('✅ User data refreshed', 'success');
    } else {
      alert('❌ Error: ' + (data.message || 'Unknown error'));
    }

    btn.disabled = false;
    btn.classList.remove('is-loading');
    btn.removeAttribute('aria-busy');
  })
  .catch(err => {
    alert('❌ Network error: ' + err);
    btn.disabled = false;
    btn.classList.remove('is-loading');
    btn.removeAttribute('aria-busy');
  });
}

// Close modal when clicking outside
window.addEventListener('click', function(event) {
  const modal = document.getElementById('editUserModal');
  if (event.target === modal) {
    closeEditModal();
  }
});

function deleteUser(userId, button) {
  if (confirm('⚠️ Are you sure you want to delete this user?\n\nUser ID: ' + userId + '\n\nThis action CANNOT be undone!')) {
    button.disabled = true;
    button.classList.add('is-loading');
    button.setAttribute('aria-busy', 'true');

    fetch('/admin/delete_user', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({user_id: userId})
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ User deleted successfully');
        // 移除用户元素
        const userElement = document.querySelector('[data-user-id="' + userId + '"]');
        if (userElement) {
          userElement.style.opacity = '0';
          userElement.style.transition = 'opacity 0.3s';
          setTimeout(() => userElement.remove(), 300);
        }
      } else {
        showToast('✗ ' + (data.message || 'Failed to delete user'));
        button.disabled = false;
        button.classList.remove('is-loading');
        button.removeAttribute('aria-busy');
      }
    })
    .catch(err => {
      showToast('✗ Error: ' + err);
      button.disabled = false;
      button.classList.remove('is-loading');
      button.removeAttribute('aria-busy');
    });
  }
}

let _usersLoading = false;
let _usersOffset = 0;
let _usersHasMore = false;
let _usersSearchTimer = null;
const USERS_PAGE_SIZE = 50;

function userCardHtml(user) {
  const userId = escapeHtml(user.user_id);
  const nickname = escapeHtml(user.nickname || '');
  let details = {};
  try {
    details = JSON.parse(user.json_str || '{}');
  } catch (_) {
    details = {};
  }
  const profile = details.personal_info && typeof details.personal_info === 'object'
    ? details.personal_info : {};
  const playerName = String(profile.name || '').trim();
  const displayName = escapeHtml(user.nickname || playerName || 'Unnamed account');
  const region = String(details.version || 'unknown').toUpperCase();
  const regionLabel = region === 'JP' ? 'JP' : region === 'INTL' ? 'INTL' : '—';
  const languageNames = {'ja': '日本語', 'zh-hans': '简中', 'zh-cn': '简中', 'zh-hant': '繁中', 'zh-tw': '繁中', 'en': 'English'};
  const language = languageNames[String(details.language || '').toLowerCase()] || String(details.language || '').trim();
  const rating = profile.rating === undefined || profile.rating === null ? '' : String(profile.rating);
  const linked = Boolean(details.sega_id || playerName);
  const metadata = [
    language,
    playerName && playerName !== user.nickname ? `Player ${playerName}` : '',
    rating ? `Rating ${rating}` : '',
    details.last_update ? `Updated ${details.last_update}` : '',
  ].filter(Boolean).map(escapeHtml);
  return `
        <div class="user-item" data-user-id="${userId}" data-nickname="${nickname.toLowerCase()}">
          <div class="user-header" role="button" tabindex="0" aria-expanded="false" onclick="toggleUserData('${userId}')" onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();toggleUserData('${userId}')}">
            <div class="user-identity">
              <span class="user-region-mark">${regionLabel}</span>
              <div class="user-identity-copy">
                <div class="user-title-row">
                  <strong class="user-nickname">${displayName}</strong>
                  <span class="user-link-state ${linked ? 'is-linked' : 'is-unbound'}">${linked ? 'Linked' : 'Unbound'}</span>
                </div>
                <div class="user-id-row"><span>LINE</span><code title="${userId}">${userId}</code></div>
                <div class="user-meta-row">${metadata.length ? metadata.map(item => `<span>${item}</span>`).join('') : '<span>No profile data</span>'}</div>
              </div>
            </div>
            <div class="user-actions" onclick="event.stopPropagation()">
              <button type="button" class="btn btn-primary btn-icon" onclick="triggerUpdate('${userId}', this)" aria-label="Queue score update" title="Queue score update">${adminIcon('activity')}</button>
              <button type="button" class="btn btn-success btn-icon" onclick="refreshUserData('${userId}', this)" aria-label="Refresh user data" title="Refresh user data">${adminIcon('refresh')}</button>
              <button type="button" class="btn btn-warning btn-icon" onclick="editUser('${userId}')" aria-label="Edit user" title="Edit user">${adminIcon('edit')}</button>
              <button type="button" class="btn btn-danger btn-icon" onclick="deleteUser('${userId}', this)" aria-label="Delete user" title="Delete user">${adminIcon('trash')}</button>
              <span class="toggle-icon" id="toggle-${userId}" aria-hidden="true">${adminIcon('chevron-down')}</span>
            </div>
          </div>
          <div class="user-data" id="data-${userId}">
            <div class="json-viewer"><pre>${escapeHtml(user.json_str || '{}')}</pre></div>
          </div>
        </div>`;
}

function loadUsers({append = false} = {}) {
  if (_usersLoading) return Promise.resolve(null);
  _usersLoading = true;
  const list = document.getElementById('user-list');
  const moreBtn = document.getElementById('load-more-users-btn');
  const query = document.getElementById('user-search')?.value.trim() || '';
  const offset = append ? _usersOffset : 0;
  if (!append) {
    list.innerHTML = '<div class="empty-state">Loading users...</div>';
    _usersOffset = 0;
  }
  if (moreBtn) {
    moreBtn.disabled = true;
    setAdminIconButtonState(moreBtn, 'Loading more users', true);
  }
  return fetch(`/admin/api/users?offset=${offset}&limit=${USERS_PAGE_SIZE}&q=${encodeURIComponent(query)}`)
    .then(res => res.json())
    .then(data => {
      if (!data.success) throw new Error(data.message || 'Failed to load users');
      const html = (data.users || []).map(userCardHtml).join('');
      if (append) {
        list.insertAdjacentHTML('beforeend', html);
      } else {
        list.innerHTML = html || '<div class="empty-state">No users found</div>';
      }
      _usersOffset = data.offset + data.users.length;
      _usersHasMore = data.has_more;
      const resultCount = document.getElementById('user-result-count');
      if (resultCount) resultCount.textContent = data.total;
      if (moreBtn) {
        moreBtn.style.display = _usersHasMore ? 'inline-flex' : 'none';
        moreBtn.disabled = false;
        setAdminIconButtonState(moreBtn, 'Load more users');
      }
    })
    .catch(err => {
      if (!append) list.innerHTML = `<div class="empty-state">Failed to load users: ${escapeHtml(err.message)}</div>`;
      showToast('✗ ' + err.message, 'error');
    })
    .finally(() => {
      _usersLoading = false;
    });
}

function scheduleUserSearch() {
  clearTimeout(_usersSearchTimer);
  _usersSearchTimer = setTimeout(() => loadUsers(), 250);
}

// ===== DevToken Management =====
function loadDevTokens() {
  const listEl = document.getElementById('devtoken-list');
  listEl.innerHTML = '<div style="text-align:center; padding:40px; opacity:0.5;">Loading tokens...</div>';

  fetch('/admin/devtokens')
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        listEl.innerHTML = `<div style="text-align:center; padding:40px; color:var(--danger-color);">Error: ${escapeHtml(data.message)}</div>`;
        return;
      }

      if (data.tokens.length === 0) {
        listEl.innerHTML = '<div style="text-align:center; padding:40px; opacity:0.5;">No developer tokens found</div>';
        return;
      }

      listEl.innerHTML = `
            <table style="width:100%; border-collapse:collapse; font-size:13px;">
              <thead>
                <tr style="border-bottom:2px solid var(--border-color); text-align:left;">
                  <th style="padding:10px 8px;">Token ID</th>
                  <th style="padding:10px 8px;">Note</th>
                  <th style="padding:10px 8px;">Created</th>
                  <th style="padding:10px 8px;">Last Used</th>
                  <th style="padding:10px 8px;">Users</th>
                  <th style="padding:10px 8px;">Status</th>
                  <th style="padding:10px 8px;">Actions</th>
                </tr>
              </thead>
              <tbody>
                ${data.tokens.map(t => `
                  <tr style="border-bottom:1px solid var(--border-color);">
                    <td style="padding:8px; font-family:monospace; font-size:12px;">${escapeHtml(t.token_id)}</td>
                    <td style="padding:8px;">${escapeHtml(t.note)}</td>
                    <td style="padding:8px; font-size:12px;">${escapeHtml(t.created_at)}</td>
                    <td style="padding:8px; font-size:12px;">${escapeHtml(t.last_used || 'Never')}</td>
                    <td style="padding:8px; font-size:12px;">${t.allowed_users_count}</td>
                    <td style="padding:8px;">
                      ${t.revoked
                    ? '<span style="color:var(--danger-color); font-weight:600;">Revoked</span>'
                    : '<span style="color:var(--success-color); font-weight:600;">Active</span>'}
                    </td>
                    <td style="padding:8px;">
                      ${!t.revoked
                    ? `<button type="button" class="btn btn-danger btn-icon" onclick="revokeDevToken('${escapeHtml(t.token_id)}')" aria-label="Revoke token" title="Revoke token">${adminIcon('trash')}</button>`
                    : `<button type="button" class="btn btn-danger btn-icon" onclick="deleteDevToken('${escapeHtml(t.token_id)}')" aria-label="Delete token" title="Delete token">${adminIcon('trash')}</button>`}
                    </td>
                  </tr>
                `).join('')}
              </tbody>
            </table>`;
    })
    .catch(err => {
      listEl.innerHTML = `<div style="text-align:center; padding:40px; color:var(--danger-color);">Network error: ${err}</div>`;
    });
}

function showCreateTokenModal() {
  document.getElementById('create-token-note').value = '';
  document.getElementById('createTokenModal').classList.add('show');
}

function closeCreateTokenModal() {
  document.getElementById('createTokenModal').classList.remove('show');
}

function closeTokenCreatedModal() {
  document.getElementById('tokenCreatedModal').classList.remove('show');
}

function createDevToken() {
  const note = document.getElementById('create-token-note').value.trim();
  if (!note) {
    alert('Please enter a note/description');
    return;
  }

  fetch('/admin/devtokens', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({ note: note })
  })
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        alert('Failed to create token: ' + (data.message || 'Unknown error'));
        return;
      }
      closeCreateTokenModal();
      document.getElementById('created-token-id').textContent = data.token_id;
      document.getElementById('created-token-value').textContent = data.token;
      document.getElementById('tokenCreatedModal').classList.add('show');
      loadDevTokens();
    })
    .catch(err => alert('Network error: ' + err));
}

function copyCreatedToken() {
  const token = document.getElementById('created-token-value').textContent;
  navigator.clipboard.writeText(token).then(() => {
    alert('Token copied to clipboard');
  });
}

function revokeDevToken(tokenId) {
  if (!confirm('Revoke token ' + tokenId + '? This will disable API access.')) return;

  fetch('/admin/devtokens/' + tokenId, {
    method: 'PATCH',
    headers: {'Content-Type': 'application/json', 'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({ revoked: true })
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        loadDevTokens();
      } else {
        alert('Failed to revoke: ' + (data.message || 'Unknown error'));
      }
    })
    .catch(err => alert('Network error: ' + err));
}

function deleteDevToken(tokenId) {
  if (!confirm('Permanently delete token ' + tokenId + '?')) return;

  fetch('/admin/devtokens/' + tokenId, {
    method: 'DELETE',
    headers: {'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken}
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        loadDevTokens();
      } else {
        alert('Failed to delete: ' + (data.message || 'Unknown error'));
      }
    })
    .catch(err => alert('Network error: ' + err));
}

function clearNicknameCache() {
  if (confirm('Clear nickname cache? Saved nicknames will still be used until you manually refresh from LINE API.')) {
    fetch('/admin/clear_cache', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'}
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        alert('✅ Nickname cache cleared.');
      } else {
        alert('❌ Error: ' + (data.message || 'Unknown error'));
      }
    })
    .catch(err => alert('❌ Network error: ' + err));
  }
}

function loadAllNicknames(btn, refreshFromLine = false) {
  if (refreshFromLine && !confirm('Refresh all nicknames from LINE API? This may send one request per user.')) {
    return;
  }
  if (btn) {
    btn.classList.add('btn-spinning');
    btn.disabled = true;
  }
  const loadingIndicator = document.getElementById('nickname-loading');
  if (loadingIndicator) {
    loadingIndicator.style.display = 'flex';
  }
  fetch('/admin/load_nicknames', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({refresh: refreshFromLine})
  })
  .then(res => res.json())
  .then(data => {
    if (btn) {
      btn.classList.remove('btn-spinning');
      btn.disabled = false;
    }
    if (data.success) {
      if (loadingIndicator) {
        loadingIndicator.style.display = 'none';
      }

      // 更新所有用户的昵称
      const nicknames = data.nicknames;
      for (const userId in nicknames) {
        const nicknameElement = document.querySelector('[data-user-id="' + userId + '"] .user-nickname');
        if (nicknameElement) {
          nicknameElement.textContent = nicknames[userId];
        }

        // 更新搜索用的 data 属性
        const userItem = document.querySelector('[data-user-id="' + userId + '"]');
        if (userItem) {
          userItem.setAttribute('data-nickname', nicknames[userId].toLowerCase());
        }
      }

      if (btn) showToast('✓ ' + (data.refreshed ? 'Refreshed ' : 'Loaded ') + data.count + ' nicknames');
    } else {
      console.error('Failed to load nicknames:', data.message);
      // 隐藏加载指示器即使失败
      if (loadingIndicator) {
        loadingIndicator.innerHTML = '<span style="color: var(--danger-color);">⚠️ Failed to load nicknames</span>';
      }
      if (btn) showToast('✗ Failed to load nicknames', 'error');
    }
  })
  .catch(err => {
    if (btn) {
      btn.classList.remove('btn-spinning');
      btn.disabled = false;
    }
    console.error('Error loading nicknames:', err);
    if (loadingIndicator) {
      loadingIndicator.innerHTML = '<span style="color: var(--danger-color);">⚠️ Network error</span>';
    }
    if (btn) showToast('✗ Network error', 'error');
  });
}
