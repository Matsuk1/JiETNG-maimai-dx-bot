/* global adminIcon, escapeHtml, showToast, switchTab */

function scrollLogsToBottom() {
  const logViewer = document.getElementById('log-viewer');
  if (logViewer) {
    logViewer.scrollTop = logViewer.scrollHeight;
  }
}

function ansiToHtml(text) {
  // ANSI 颜色代码映射
  const colors = {
    '30': '#000000', '31': '#cd3131', '32': '#0dbc79', '33': '#e5e510',
    '34': '#2472c8', '35': '#bc3fbc', '36': '#11a8cd', '37': '#e5e5e5',
    '90': '#666666', '91': '#f14c4c', '92': '#23d18b', '93': '#f5f543',
    '94': '#3b8eea', '95': '#d670d6', '96': '#29b8db', '97': '#ffffff',
    '40': '#000000', '41': '#cd3131', '42': '#0dbc79', '43': '#e5e510',
    '44': '#2472c8', '45': '#bc3fbc', '46': '#11a8cd', '47': '#e5e5e5'
  };

  let html = '';
  let currentStyle = '';

  // 转义 HTML 特殊字符
  text = text.replace(/&/g, '&amp;')
             .replace(/</g, '&lt;')
             .replace(/>/g, '&gt;');

  // 解析 ANSI 代码
  const escape = String.fromCharCode(27);
  const parts = text.split(new RegExp(escape + String.raw`\[([0-9;]+)m`));

  for (let i = 0; i < parts.length; i++) {
    if (i % 2 === 0) {
      // 文本部分
      if (currentStyle) {
        html += '<span style="' + currentStyle + '">' + parts[i] + '</span>';
      } else {
        html += parts[i];
      }
    } else {
      // ANSI 代码部分
      const codes = parts[i].split(';');
      let styles = [];

      for (const code of codes) {
        if (code === '0' || code === '') {
          // 重置
          currentStyle = '';
        } else if (code === '1') {
          // 粗体
          styles.push('font-weight: bold');
        } else if (code === '4') {
          // 下划线
          styles.push('text-decoration: underline');
        } else if (colors[code]) {
          // 前景色
          if (code.startsWith('3') || code.startsWith('9')) {
            styles.push('color: ' + colors[code]);
          }
          // 背景色
          else if (code.startsWith('4')) {
            styles.push('background-color: ' + colors[code]);
          }
        }
      }

      currentStyle = styles.join('; ');
    }
  }

  return html;
}

let _rawLogs = '';
let _logModules = [];
let _activeLogModule = 'all';

function parseLogModule(line) {
  const match = line.match(/\[([^\]\s][^\]]{0,40})\]/);
  return match ? match[1] : 'General';
}

function groupedLogLines() {
  const groups = new Map();
  for (const line of (_rawLogs || '').split('\n')) {
    const moduleName = parseLogModule(line);
    if (!groups.has(moduleName)) groups.set(moduleName, []);
    groups.get(moduleName).push(line);
  }
  return groups;
}

function setRawLogs(logText) {
  _rawLogs = logText || '';
  const groups = groupedLogLines();
  _logModules = [...groups.entries()]
    .map(([name, lines]) => ({name, count: lines.filter(Boolean).length}))
    .filter(item => item.count > 0)
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
  if (_activeLogModule !== 'all' && !_logModules.some(item => item.name === _activeLogModule)) {
    _activeLogModule = 'all';
  }
  renderLogs();
}

function selectLogModule(moduleName) {
  _activeLogModule = moduleName || 'all';
  renderLogs();
}

function renderLogModuleSummary(activeModule) {
  const summary = document.getElementById('log-module-summary');
  if (!summary) return;
  if (!_logModules.length) {
    summary.innerHTML = '';
    return;
  }
  summary.innerHTML = [
    `<button class="log-module-chip ${activeModule === 'all' ? 'active' : ''}" onclick="selectLogModule('all')">All ${_logModules.reduce((total, item) => total + item.count, 0)}</button>`,
    ..._logModules.map(item => `
          <button class="log-module-chip ${activeModule === item.name ? 'active' : ''}" data-log-module="${escapeHtml(item.name)}" onclick="selectLogModule(this.dataset.logModule)" title="${escapeHtml(item.name)}">
            ${escapeHtml(item.name)} ${item.count}
          </button>`)
  ].join('');
}

function renderLogs() {
  const logViewer = document.getElementById('log-viewer');
  if (!logViewer) return;
  const activeModule = _activeLogModule || 'all';
  const groups = groupedLogLines();
  const lines = activeModule === 'all'
    ? (_rawLogs || '').split('\n')
    : (groups.get(activeModule) || []);
  renderLogModuleSummary(activeModule);
  logViewer.innerHTML = ansiToHtml(lines.join('\n'));
  scrollLogsToBottom();
}

let _notificationsLoading = false;
let _notificationsData = [];

function notificationCopyText(item = {}) {
  const context = item.context || {};
  const contextText = Object.keys(context).length
    ? Object.entries(context).map(([key, value]) => `${key}: ${String(value)}`).join('\n')
    : '';
  return [
    `Title: ${item.title || 'Notification'}`,
    `Time: ${item.timestamp || item.time || 'Just now'}`,
    `User: ${item.user_id || 'Unknown'}`,
    contextText ? `Context:\n${contextText}` : '',
    `Details:\n${item.details || item.body || 'No details'}`
  ].filter(Boolean).join('\n\n');
}

function copyTextToClipboard(text) {
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text);
  }
  const textarea = document.createElement('textarea');
  textarea.value = text;
  textarea.setAttribute('readonly', '');
  textarea.style.position = 'fixed';
  textarea.style.top = '-9999px';
  document.body.appendChild(textarea);
  textarea.select();
  const ok = document.execCommand('copy');
  document.body.removeChild(textarea);
  return ok ? Promise.resolve() : Promise.reject(new Error('Clipboard unavailable'));
}

function copyNotification(index) {
  const item = _notificationsData[index];
  if (!item) return;
  copyTextToClipboard(notificationCopyText(item))
    .then(() => showToast('✓ Notification copied'))
    .catch(err => showToast('✗ Copy failed: ' + err.message, 'error'));
}

function refreshNotifications({force = false} = {}) {
  if (_notificationsLoading && !force) return Promise.resolve(null);
  _notificationsLoading = true;
  return fetch('/admin/notifications')
    .then(res => res.json())
    .then(data => {
      const list = document.getElementById('notifications-list');
      const badge = document.getElementById('notification-badge');
      _notificationsData = Array.isArray(data) ? data : [];

      // 更新 badge
      if (_notificationsData.length > 0) {
        badge.textContent = _notificationsData.length;
        badge.style.display = 'inline';
      } else {
        badge.style.display = 'none';
      }

      if (_notificationsData.length === 0) {
        list.innerHTML = '<div style="text-align:center; opacity:0.5; padding:20px;">No notifications</div>';
        return;
      }

      list.className = 'notification-stack';
      list.innerHTML = _notificationsData.map((n, i) => {
        const context = n.context || {};
        const timestamp = n.timestamp || n.time || '';
        const details = n.details || n.body || '';
        const userId = n.user_id || 'Unknown';
        return `
              <div class="notification-card">
                <div class="notification-card-head" onclick="toggleNotification(${i})">
                  <div>
                    <div class="notification-title">${escapeHtml(n.title || 'Notification')}</div>
                    <div class="notification-meta">
                      ${timestamp ? escapeHtml(timestamp) : 'Just now'}
                      ${userId !== 'Unknown' ? ` · User ${escapeHtml(userId)}` : ''}
                    </div>
                  </div>
                  <div class="notification-head-actions">
                    <button type="button" class="btn notification-copy-btn btn-icon" onclick="event.stopPropagation(); copyNotification(${i})" aria-label="Copy notification" title="Copy notification">${adminIcon('copy')}</button>
                    <span id="notif-arrow-${i}" style="color:var(--text-tertiary);">+</span>
                  </div>
                </div>
                <div id="notif-detail-${i}" class="notification-detail">
                  ${Object.keys(context).length > 0 ? `
                    <div style="margin-bottom:10px; color:var(--text-tertiary); font-size:12px;">
                      ${Object.entries(context).map(([k,v]) => `<span style="margin-right:12px;"><b>${escapeHtml(k)}:</b> ${escapeHtml(String(v))}</span>`).join('')}
                    </div>` : ''}
                  <pre>${escapeHtml(details || 'No details')}</pre>
                </div>
              </div>
            `;
      }).join('');
    })
    .catch(() => {
      document.getElementById('notifications-list').innerHTML =
        '<div style="text-align:center; color:var(--danger-color); padding:20px;">Failed to load notifications</div>';
    })
    .finally(() => {
      _notificationsLoading = false;
    });
}

function toggleNotification(i) {
  const detail = document.getElementById(`notif-detail-${i}`);
  const arrow = document.getElementById(`notif-arrow-${i}`);
  const visible = detail.style.display !== 'none';
  detail.style.display = visible ? 'none' : 'block';
  arrow.textContent = visible ? '+' : '-';
}

function clearNotifications() {
  if (!confirm('Clear all notifications?')) return;
  fetch('/admin/notifications', { method: 'DELETE', headers: {'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken} })
    .then(res => res.json())
    .then(() => refreshNotifications());
}

// ===== Service Worker 注册（PWA 支持） =====
let _swRegistration = null;
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js', { scope: '/admin/', updateViaCache: 'none' })
    .then(reg => {
      _swRegistration = reg;
      reg.update().catch(() => {});
    })
    .catch(() => {});

  // 收到 SW 消息（点击通知时跳转 tab 并刷新）
  navigator.serviceWorker.addEventListener('message', e => {
    if (e.data?.type === 'OPEN_TAB') {
      switchTab(e.data.tab || 'operations');
    }
  });
}

// ===== 浏览器通知开关（Web Push） =====
function _urlB64ToUint8Array(b64) {
  const pad = '='.repeat((4 - b64.length % 4) % 4);
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from([...raw].map(c => c.charCodeAt(0)));
}

async function _getSubscription() {
  const reg = _swRegistration || await navigator.serviceWorker.ready;
  return reg.pushManager.getSubscription();
}

async function _applyNotifToggleUI() {
  const btn = document.getElementById('notif-toggle-btn');
  const sub = await _getSubscription().catch(() => null);
  if (sub) {
    btn.classList.add('is-active');
    btn.setAttribute('aria-label', 'Notifications on');
    btn.title = 'Notifications on';
    btn.style.borderColor = 'var(--accent-color)';
    btn.style.color = 'var(--accent-color)';
  } else {
    btn.classList.remove('is-active');
    btn.setAttribute('aria-label', 'Notifications off');
    btn.title = 'Notifications off';
    btn.style.borderColor = 'var(--border-color)';
    btn.style.color = 'var(--text-color)';
  }
}

async function toggleBrowserNotifications() {
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) {
    alert('Push notifications are not supported in this browser.');
    return;
  }

  try {
    const reg = await navigator.serviceWorker.ready;
    _swRegistration = reg;
    const sub = await reg.pushManager.getSubscription();

    if (sub) {
      // 关闭：取消订阅
      await sub.unsubscribe();
      fetch('/admin/push-subscription', {
        method: 'DELETE',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken },
        body: JSON.stringify({ endpoint: sub.endpoint })
      });
      _applyNotifToggleUI();
      return;
    }

    // 开启：请求权限 → 订阅 push
    if (Notification.permission === 'denied') {
      alert('Browser notifications are blocked. Please allow them in your browser settings.');
      return;
    }
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      alert('Notification permission was denied.');
      return;
    }

    const vapidRes = await fetch('/admin/vapid-public-key');
    if (!vapidRes.ok) {
      alert('Failed to fetch VAPID key: ' + vapidRes.status);
      return;
    }
    const vapidKey = await vapidRes.text();

    const newSub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: _urlB64ToUint8Array(vapidKey)
    });
    await fetch('/admin/push-subscription', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken },
      body: JSON.stringify(newSub.toJSON())
    });
    _applyNotifToggleUI();

  } catch (e) {
    alert('Notification error: ' + e.name + ': ' + e.message);
  }
}

// 初始化 UI 状态
if ('serviceWorker' in navigator) {
  navigator.serviceWorker.ready.then(reg => {
    _swRegistration = reg;
    _applyNotifToggleUI();
  });
}

// 定期轮询：更新 badge，无 Push 订阅时作为 fallback 弹通知
let _lastNotifCount = -1;  // -1 = 尚未初始化，首次不弹通知
let _notificationPollLoading = false;

async function pollNotificationBadge() {
  if (document.hidden || _notificationPollLoading) return;
  _notificationPollLoading = true;
  try {
    const res = await fetch('/admin/notifications');
    const data = await res.json();
    const badge = document.getElementById('notification-badge');
    if (data.length > 0) {
      badge.textContent = data.length;
      badge.style.display = 'inline';
    } else {
      badge.style.display = 'none';
    }

    if (_lastNotifCount === -1) {
      // 首次：仅初始化基线，不弹通知
      _lastNotifCount = data.length;
      return;
    }

    // 有新通知、有权限、且没有 Push 订阅时才用 fallback 弹
    if (data.length > _lastNotifCount && Notification.permission === 'granted') {
      const sub = await _getSubscription().catch(() => null);
      if (!sub) {
        const latest = data[0];
        new Notification(`JiETNG: ${latest.title}`, {
          body: `${latest.timestamp}${latest.user_id !== 'Unknown' ? '  User: ' + latest.user_id : ''}`,
          tag: 'jietng-fallback'
        });
      }
    }
    _lastNotifCount = data.length;
  } catch {
    // A transient failure will be retried by the next poll.
  } finally {
    _notificationPollLoading = false;
  }
}

document.addEventListener('visibilitychange', function() {
  if (!document.hidden) pollNotificationBadge();
});

const _notificationPollTimer = setInterval(() => {
  pollNotificationBadge();
}, 30000);

window.addEventListener('pagehide', function() {
  clearInterval(_notificationPollTimer);
});

function refreshLogs() {
  fetch('/admin/get_logs')
    .then(res => res.json())
    .then(data => {
      setRawLogs(data.logs);
    })
    .catch(err => alert('Error refreshing logs: ' + err));
}
