/* global adminIcon, closeEditModal, escapeHtml, setAdminIconButtonState, showToast */

function toggleUserData(userId) {
  const dataElement = document.getElementById('data-' + userId);
  const header = dataElement?.previousElementSibling;
  const expanded = !dataElement.classList.contains('expanded');
  dataElement.classList.toggle('expanded', expanded);
  header?.setAttribute('aria-expanded', expanded ? 'true' : 'false');
}

async function triggerUpdate(userId, btn) {
  if (await confirmAction("同步成绩？","将为该账号创建后台同步任务。","开始同步",false)) {
    btn.disabled = true;
    btn.classList.add('is-loading');
    btn.setAttribute('aria-busy', 'true');

    fetch('/admin/trigger_update', {
      method: 'POST',
      headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
      body: JSON.stringify({user_id: userId})
    })
    .then(res => res.json())
    .then(data => {
      // 显示成功消息但不重载页面
      showToast(data.success?'已加入同步队列':'✗ '+(data.message||data.error||'同步失败'));

      // 恢复按钮
      btn.disabled = false;
      btn.classList.remove('is-loading');
      btn.removeAttribute('aria-busy');
    })
    .catch(err => {
      showToast('✗ ' + err);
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
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({user_id: userId})
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      const card = btn.closest('.user-item');
      card.outerHTML=userCardHtml({user_id:userId,account_id:card.querySelector("dd").textContent,
        line_id:card.querySelector(".line-key")?.textContent,nickname:data.nickname,json_str:data.json_str});
      toggleUserData(userId);
      showToast("已刷新");
    } else {
      showToast('✗ ' + (data.message || '未知错误'));
    }

    btn.disabled = false;
    btn.classList.remove('is-loading');
    btn.removeAttribute('aria-busy');
  })
  .catch(err => {
    showToast('✗ 网络错误 ' + err);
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

async function deleteUser(userId, button) {
  if (await confirmAction("删除账号？",button.closest(".user-item").querySelector(".user-nickname").textContent+" · "+userId+"\n删除后无法恢复。")) {
    button.disabled = true;
    button.classList.add('is-loading');
    button.setAttribute('aria-busy', 'true');

    fetch('/admin/delete_user', {
      method: 'POST',
      headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
      body: JSON.stringify({user_id: userId})
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ 已删除账号');
        // 移除用户元素
        const userElement = document.querySelector('[data-user-id="' + userId + '"]');
        if (userElement) {
          userElement.style.opacity = '0';
          userElement.style.transition = 'opacity 0.3s';
          setTimeout(() => loadUsers(), 300);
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
  const accountId = escapeHtml(user.account_id || user.user_id);
  const lineId = escapeHtml(user.line_id || "");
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
  const displayName = escapeHtml(user.nickname || playerName || '未命名账号');
  const region = String(details.version || 'unknown').toUpperCase();
  const regionLabel = region === 'JP' ? 'JP' : region === 'INTL' ? 'INTL' : '—';
  const languageNames = {'ja': '日本語', 'zh-hans': '简中', 'zh-cn': '简中', 'zh-hant': '繁中', 'zh-tw': '繁中', 'en': 'English'};
  const language = languageNames[String(details.language || '').toLowerCase()] || String(details.language || '').trim();
  const rating = profile.rating === undefined || profile.rating === null ? '' : String(profile.rating);
  const linked = Boolean(details.sega_id || playerName);
  const id = "this.closest('.user-item').dataset.userId"
  return `<article class="user-item" data-user-id="${userId}" data-nickname="${nickname.toLowerCase()}">
    <button class="user-header" aria-expanded="false" onclick="toggleUserData(${id})">
      <span class="monogram">${escapeHtml(Array.from(user.nickname||playerName||"？")[0])}</span>
      <span class="user-copy"><strong class="user-nickname">${displayName}</strong>
        <small>${[regionLabel, language,playerName!==user.nickname?playerName:""].filter(Boolean).map(escapeHtml).join(" · ")}</small>
      </span>
      <span class="user-score">${rating?`<b>${escapeHtml(rating)}</b>`:""}<small class="${linked?"linked":""}">${linked?"已绑定":"未绑定"}</small></span>
      ${adminIcon("chevron-down")}
    </button>
    <div class="user-data" id="data-${userId}">
      <dl><dt>JiETNG</dt><dd>${accountId}</dd>${lineId?`<dt>LINE</dt><dd class="line-key">${lineId}</dd>`:""}
      ${details.last_update?`<dt>上次同步</dt><dd>${escapeHtml(details.last_update)}</dd>`:""}</dl>
      <details class="json-viewer"><summary>查看账号数据</summary><pre>${escapeHtml(user.json_str||"{}")}</pre></details>
      <div class="row-actions">
        <button class="act" onclick="triggerUpdate(${id}, this)">同步成绩</button>
        <button class="act" onclick="refreshUserData(${id}, this)">刷新</button>
        <button class="act" onclick="editUser(${id})">编辑</button>
        <button class="quiet danger" onclick="deleteUser(${id}, this)" aria-label="Delete user" title="删除账号">${adminIcon("trash")}</button>
      </div>
    </div>
  </article>`
}

function loadUsers({append = false} = {}) {
  if (_usersLoading) return Promise.resolve(null);
  _usersLoading = true;
  const list = document.getElementById('user-list');
  const moreBtn = document.getElementById('load-more-users-btn');
  const query = document.getElementById('user-search')?.value.trim() || '';
  const offset = append ? _usersOffset : 0;
  if (!append) {
    list.innerHTML = '<div class="empty-state">正在加载账号…</div>';
    _usersOffset = 0;
  }
  if (moreBtn) {
    moreBtn.disabled = true;
    setAdminIconButtonState(moreBtn, '正在加载', true);
  }
  return fetch(`/admin/api/users?offset=${offset}&limit=${USERS_PAGE_SIZE}&q=${encodeURIComponent(query)}`)
    .then(res => res.json())
    .then(data => {
      if (!data.success) throw new Error(data.message || '账号加载失败');
      const html = (data.users || []).map(userCardHtml).join('');
      if (append) {
        list.insertAdjacentHTML('beforeend', html);
      } else {
        list.innerHTML = html || '<div class="empty-state">暂无用户</div>';
      }
      _usersOffset = data.offset + data.users.length;
      _usersHasMore = data.has_more;
      const resultCount = document.getElementById('user-result-count');
      if (resultCount) resultCount.textContent = data.total;
      if (moreBtn) {
        moreBtn.style.display = _usersHasMore ? 'inline-flex' : 'none';
        moreBtn.disabled = false;
        setAdminIconButtonState(moreBtn, '加载更多');
      }
    })
    .catch(err => {
      if (!append) list.innerHTML = `<div class="empty-state">账号加载失败: ${escapeHtml(err.message)}</div>`;
      showToast('✗ ' + err.message, 'error');
    })
    .finally(() => {
      _usersLoading = false;
      if(query !== document.getElementById('user-search').value.trim())loadUsers();
    });
}

function scheduleUserSearch() {
  clearTimeout(_usersSearchTimer);
  _usersSearchTimer = setTimeout(() => loadUsers(), 250);
}

async function clearNicknameCache() {
  if (await confirmAction("清空昵称缓存？","已保存的昵称会保留至下次刷新。","清空")) {
    fetch('/admin/clear_cache', {
      method: 'POST',
      headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken}
    })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✅ 已清空昵称缓存');
      } else {
        showToast('✗ ' + (data.message || '未知错误'));
      }
    })
    .catch(err => showToast('✗ 网络错误 ' + err));
  }
}

async function loadAllNicknames(btn, refreshFromLine = false) {
  if (refreshFromLine && !await confirmAction("刷新全部昵称？","将逐个向 LINE 请求最新昵称。","刷新",false)) {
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
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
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
