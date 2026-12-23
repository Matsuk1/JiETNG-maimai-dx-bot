/* global loadBackgrounds, loadBackups, loadDXDataAudit, loadDXDataStatus, loadDevTokens */
/* global loadNotices, loadTipAds, loadUsers, refreshNotifications, scrollLogsToBottom */
/* global setRawLogs */

const adminPageTitles = {
  stats: 'Overview',
  operations: 'Operations',
  users: 'Users',
  content: 'Notices',
  tipad: 'Tip / Ad',
  dxdata: 'DXData',
  backups: 'Backups',
  backgrounds: 'Assets',
  devtoken: 'API Tokens'
};

const adminTabGroups = {
  stats: ['stats'],
  operations: ['operations'],
  users: ['users'],
  content: ['notices'],
  tipad: ['tipad'],
  dxdata: ['dxdata'],
  backups: ['backups'],
  backgrounds: ['backgrounds'],
  devtoken: ['devtoken']
};

function normalizeAdminTab(tabName) {
  if (tabName === 'logs' || tabName === 'notifications') return 'operations';
  if (tabName === 'notices') return 'content';
  if (tabName === 'maintenance') return 'dxdata';
  return tabName || 'stats';
}

function activateAdminTab(tabName, tabButton) {
  const panes = adminTabGroups[tabName] || [tabName];
  document.querySelectorAll('.tab-content').forEach(tab => {
    tab.classList.remove('active');
  });
  document.querySelectorAll('.tab').forEach(tab => {
    tab.classList.remove('active');
  });
  panes.forEach(pane => {
    document.getElementById(pane + '-tab')?.classList.add('active');
  });
  const activeButton = tabButton || document.querySelector('.tab[data-tab="' + tabName + '"]');
  if (activeButton) activeButton.classList.add('active');
  const pageTitle = document.getElementById('admin-page-title');
  if (pageTitle) pageTitle.textContent = adminPageTitles[tabName] || 'Admin Console';
}

function loadAdminTabData(tabName) {
  if (tabName === 'operations') {
    refreshNotifications();
    setTimeout(scrollLogsToBottom, 100);
  }
  if (tabName === 'content') {
    loadNotices();
  }
  if (tabName === 'tipad') {
    loadTipAds();
  }
  if (tabName === 'users') {
    loadUsers();
  }
  if (tabName === 'dxdata') {
    loadDXDataStatus();
    loadDXDataAudit();
  }
  if (tabName === 'backups') {
    loadBackups();
  }
  if (tabName === 'backgrounds') {
    loadBackgrounds();
  }
  if (tabName === 'devtoken') {
    loadDevTokens();
  }
}

function isMobileAdminLayout() {
  return window.matchMedia('(max-width: 768px)').matches;
}

function updateMobileTopbarOffset() {
  if (!isMobileAdminLayout()) {
    document.body.style.removeProperty('--mobile-nav-offset');
    return;
  }

  const sidebar = document.querySelector('.sidebar');
  const brand = document.querySelector('.brand-block');
  const collapsed = document.body.classList.contains('admin-mobile-nav-collapsed');
  const sidebarStyle = sidebar ? getComputedStyle(sidebar) : null;
  const sidebarChrome = sidebarStyle
    ? ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth']
        .reduce((total, property) => total + parseFloat(sidebarStyle[property] || 0), 0)
    : 0;
  const height = collapsed
    ? (brand ? brand.getBoundingClientRect().height + sidebarChrome : 62)
    : (sidebar ? sidebar.getBoundingClientRect().height : 64);
  document.body.style.setProperty('--mobile-nav-offset', height + 'px');
}

function setMobileNavCollapsed(collapsed) {
  const nextCollapsed = isMobileAdminLayout() ? collapsed : false;
  document.body.classList.toggle('admin-mobile-nav-collapsed', nextCollapsed);
  const btn = document.getElementById('mobile-nav-toggle');
  if (btn) {
    btn.setAttribute('aria-expanded', nextCollapsed ? 'false' : 'true');
  }
  window.requestAnimationFrame(updateMobileTopbarOffset);
}

function toggleMobileNav() {
  setMobileNavCollapsed(!document.body.classList.contains('admin-mobile-nav-collapsed'));
}

function switchTab(tabName, tabButton) {
  tabName = normalizeAdminTab(tabName);
  activateAdminTab(tabName, tabButton);
  localStorage.setItem('admin_active_tab', tabName);
  if (isMobileAdminLayout()) {
    setMobileNavCollapsed(true);
  }
  loadAdminTabData(tabName);
}

// Restore tab on page load
window.addEventListener('DOMContentLoaded', function() {
  setMobileNavCollapsed(isMobileAdminLayout());
  updateMobileTopbarOffset();
  document.getElementById('mobile-nav-content')?.addEventListener('transitionend', updateMobileTopbarOffset);

  // 从通知点击进入时，hash 为 #notifications，跳转到 Operations
  if (window.location.hash === '#notifications') {
    switchTab('operations');
    return;
  }

  const savedTab = normalizeAdminTab(localStorage.getItem('admin_active_tab'));
  if (savedTab && adminTabGroups[savedTab]) {
    activateAdminTab(savedTab);
    loadAdminTabData(savedTab);
  }

  // 转换日志中的 ANSI 颜色代码
  const logViewer = document.getElementById('log-viewer');
  if (logViewer && logViewer.textContent) {
    const logText = logViewer.textContent;
    setRawLogs(logText);
  }

  // 如果当前显示的是 Operations，滚动日志到底部
  if (document.getElementById('operations-tab')?.classList.contains('active')) {
    setTimeout(scrollLogsToBottom, 100);
  }
});

window.addEventListener('resize', function() {
  setMobileNavCollapsed(isMobileAdminLayout());
  updateMobileTopbarOffset();
});

// Toast 通知
let _toastOffset = 0;
function showToast(message, type) {
  if (!type) type = message.startsWith('✗') ? 'error' : 'success';
  const borderColor = type === 'success' ? 'var(--success-color)'
                    : type === 'warning'  ? 'var(--warning-color)'
                    : 'var(--danger-color)';
  const textColor = borderColor;

  const toast = document.createElement('div');
  const offset = _toastOffset;
  _toastOffset += 56;
  toast.style.cssText = `
        position: fixed;
        bottom: ${24 + offset}px;
        right: 20px;
        background: var(--card-bg);
        border: 1px solid var(--border-color);
        border-left: 3px solid ${borderColor};
        color: ${textColor};
        padding: 10px 16px;
        border-radius: var(--radius-md);
        box-shadow: var(--shadow-lg);
        z-index: 10000;
        font-size: 13px;
        font-weight: 600;
        max-width: 280px;
        line-height: 1.5;
        animation: toastIn 0.25s ease;
      `;
  toast.textContent = message;
  document.body.appendChild(toast);

  setTimeout(() => {
    toast.style.animation = 'toastOut 0.25s ease forwards';
    setTimeout(() => {
      toast.remove();
      _toastOffset = Math.max(0, _toastOffset - 56);
    }, 250);
  }, 3000);
}

// 添加动画样式
const style = document.createElement('style');
style.textContent = `
      @keyframes toastIn {
        from { transform: translateX(60px); opacity: 0; }
        to { transform: translateX(0); opacity: 1; }
      }
      @keyframes toastOut {
        from { transform: translateX(0); opacity: 1; }
        to { transform: translateX(60px); opacity: 0; }
      }
    `;
document.head.appendChild(style);

function escapeHtml(str) {
  return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function adminIcon(name, extraClass = '') {
  return `<svg class="admin-action-icon ${extraClass}" aria-hidden="true"><use href="#icon-${name}"></use></svg>`;
}

function setAdminIconButtonState(button, label, loading = false, icon = '') {
  if (!button) return;
  button.setAttribute('aria-label', label);
  button.setAttribute('title', label);
  button.classList.toggle('is-loading', loading);
  if (loading) button.setAttribute('aria-busy', 'true');
  else button.removeAttribute('aria-busy');
  if (icon) button.querySelector('use')?.setAttribute('href', `#icon-${icon}`);
}
