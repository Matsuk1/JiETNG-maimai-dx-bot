/* global adminIcon, escapeHtml, setAdminIconButtonState, showToast */

const languageOptions = window.JIETNG_ADMIN_CONFIG.languageOptions;
const defaultLanguage = window.JIETNG_ADMIN_CONFIG.defaultLanguage;

function localizedValues(selector) {
  return Object.fromEntries(
    [...document.querySelectorAll(selector)].map(input => [input.dataset.language, input.value.trim()])
  );
}

function setLocalizedValues(selector, values = {}) {
  document.querySelectorAll(selector).forEach(input => {
    input.value = values[input.dataset.language] || '';
  });
}

// ==================== Notice Management Functions ====================

function loadNotices() {
  fetch('/admin/get_notices')
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        displayNotices(data.notices);
      } else {
        showToast('✗ Failed to load notices: ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

function displayNotices(notices) {
  const container = document.getElementById('notices-list');

  if (!notices || notices.length === 0) {
    container.innerHTML = '<div class="empty-state">No notices found</div>';
    return;
  }

  const html = notices.map(notice => {
    const content = typeof notice.content === 'string'
      ? {[defaultLanguage]: notice.content}
      : (notice.content || {});

    const statusBadge = notice.status === 'draft'
      ? '<span class="badge" style="color:var(--warning-color);border-color:var(--warning-color);">Draft</span>'
      : '<span class="badge" style="color:var(--success-color);border-color:var(--success-color);">Published</span>';
    const votingBadge = notice.voting_enabled
      ? '<span class="badge" style="color:var(--info-color);border-color:var(--info-color);">Voting</span>'
      : '';

    const actionBtns = [
      notice.status === 'published' ? `<button type="button" class="btn btn-primary btn-icon" onclick="showNoticeStats('${notice.id}')" aria-label="View statistics" title="View statistics">${adminIcon('chart')}</button>` : '',
      notice.status === 'draft'     ? `<button type="button" class="btn btn-success btn-icon" onclick="publishDraft('${notice.id}')" aria-label="Publish notice" title="Publish notice">${adminIcon('send')}</button>` : '',
      `<button type="button" class="btn btn-warning btn-icon" onclick="editNotice('${notice.id}')" aria-label="Edit notice" title="Edit notice">${adminIcon('edit')}</button>`,
      `<button type="button" class="btn btn-danger btn-icon" onclick="deleteNoticeConfirm('${notice.id}')" aria-label="Delete notice" title="Delete notice">${adminIcon('trash')}</button>`,
    ].filter(Boolean).join('');

    const buttonRow = notice.button ? `
          <div class="notice-button-meta">
            <span>Button</span>
            <span style="font-family:monospace; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(notice.button.value || '')}">${escapeHtml(notice.button.type || '')} · ${escapeHtml(notice.button.value || '')}</span>
          </div>` : '';

    const contentRows = languageOptions.map(({code, label}) => `
          <div class="notice-content-row">
            <div class="notice-lang">${escapeHtml(label)}</div>
            <div class="notice-text">${escapeHtml(content[code] || '—')}</div>
          </div>`).join('');

    return `
          <article class="notice-card">
            <div class="notice-card-head">
              <div>
                <div class="notice-card-title">Notice</div>
                <div class="notice-card-meta">${escapeHtml(notice.id)} · ${escapeHtml(notice.date || '')}</div>
              </div>
              <div class="notice-badges">
                ${statusBadge}${votingBadge}
              </div>
            </div>
            <div class="notice-content-grid">${contentRows}</div>
            ${buttonRow}
            <div class="notice-actions">${actionBtns}</div>
          </article>`;
  }).join('');
  container.innerHTML = html;
}

function toggleNoticeButtonFields() {
  const hasButton = document.getElementById('notice-has-button').checked;
  document.getElementById('noticeButtonFields').style.display = hasButton ? 'block' : 'none';
}

function showCreateNoticeModal() {
  document.getElementById('notice-modal-title').textContent = 'Create New Notice';
  document.getElementById('notice-id').value = '';
  setLocalizedValues('.notice-content-input');
  document.getElementById('notice-voting-enabled').checked = false;
  document.getElementById('notice-status').value = 'published';
  document.getElementById('notice-has-button').checked = false;
  document.getElementById('noticeButtonFields').style.display = 'none';
  document.getElementById('notice-button-type').value = 'uri';
  setLocalizedValues('.notice-button-label-input');
  document.getElementById('notice-button-value').value = '';
  setAdminIconButtonState(document.getElementById('notice-save-btn'), 'Create notice', false, 'check');
  document.getElementById('noticeModal').classList.add('show');
}

function editNotice(noticeId) {
  fetch('/admin/get_notices')
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        const notice = data.notices.find(n => n.id === noticeId);
        if (notice) {
          document.getElementById('notice-modal-title').textContent = 'Edit Notice';
          document.getElementById('notice-id').value = notice.id;

          // Handle multi-language content
          const content = notice.content;
          if (typeof content === 'string') {
            setLocalizedValues('.notice-content-input', {[defaultLanguage]: content});
          } else {
            setLocalizedValues('.notice-content-input', content);
          }

          document.getElementById('notice-voting-enabled').checked = notice.voting_enabled || false;
          document.getElementById('notice-status').value = notice.status || 'published';

          // Load button data
          if (notice.button) {
            document.getElementById('notice-has-button').checked = true;
            document.getElementById('noticeButtonFields').style.display = 'block';
            document.getElementById('notice-button-type').value = notice.button.type || 'uri';
            setLocalizedValues('.notice-button-label-input', notice.button.label);
            document.getElementById('notice-button-value').value = notice.button.value || '';
          } else {
            document.getElementById('notice-has-button').checked = false;
            document.getElementById('noticeButtonFields').style.display = 'none';
            setLocalizedValues('.notice-button-label-input');
            document.getElementById('notice-button-value').value = '';
          }

          setAdminIconButtonState(document.getElementById('notice-save-btn'), 'Update notice', false, 'check');
          document.getElementById('noticeModal').classList.add('show');
        }
      }
    });
}

function saveNotice(event) {
  event.preventDefault();

  const noticeId = document.getElementById('notice-id').value;
  const content = localizedValues('.notice-content-input');
  const votingEnabled = document.getElementById('notice-voting-enabled').checked;
  const status = document.getElementById('notice-status').value;

  // Validate at least one language
  if (!Object.values(content).some(Boolean)) {
    showToast('✗ At least one language content is required');
    return;
  }

  const isUpdate = !!noticeId;
  const url = isUpdate ? '/admin/update_notice' : '/admin/create_notice';
  const payload = {
    content,
    voting_enabled: votingEnabled,
    status: status
  };

  if (isUpdate) {
    payload.notice_id = noticeId;
  }

  // Add button data
  const hasButton = document.getElementById('notice-has-button').checked;
  if (hasButton) {
    payload.button_type = document.getElementById('notice-button-type').value;
    payload.button_label = localizedValues('.notice-button-label-input');
    payload.button_value = document.getElementById('notice-button-value').value;
  } else if (isUpdate) {
    payload.remove_button = true;
  }

  const btn = document.getElementById('notice-save-btn');
  btn.disabled = true;
  setAdminIconButtonState(btn, isUpdate ? 'Updating notice' : 'Creating notice', true);

  fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload)
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      showToast(`✓ Notice ${isUpdate ? 'updated' : 'created'} successfully`);
      closeNoticeModal();
      loadNotices();
    } else {
      showToast('✗ ' + data.message);
    }
    btn.disabled = false;
    setAdminIconButtonState(btn, isUpdate ? 'Update notice' : 'Create notice');
  })
  .catch(err => {
    showToast('✗ Network error: ' + err);
    btn.disabled = false;
    setAdminIconButtonState(btn, isUpdate ? 'Update notice' : 'Create notice');
  });
}

function deleteNoticeConfirm(noticeId) {
  if (!confirm('Are you sure you want to delete this notice?\n\nThis action cannot be undone.')) {
    return;
  }

  fetch('/admin/delete_notice', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({notice_id: noticeId})
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      showToast('✓ Notice deleted successfully');
      loadNotices();
    } else {
      showToast('✗ ' + data.message);
    }
  })
  .catch(err => {
    showToast('✗ Network error: ' + err);
  });
}

function closeNoticeModal() {
  document.getElementById('noticeModal').classList.remove('show');
  document.getElementById('noticeForm').reset();
}

function showNoticeStats(noticeId) {
  fetch(`/admin/get_notice_stats?notice_id=${noticeId}`)
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        displayNoticeStats(data.stats);
        document.getElementById('noticeStatsModal').classList.add('show');
      } else {
        showToast('✗ Failed to load statistics');
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

function displayNoticeStats(stats) {
  const container = document.getElementById('stats-content');

  const supportPct = stats.support_count + stats.oppose_count > 0
    ? (stats.support_count / (stats.support_count + stats.oppose_count) * 100).toFixed(1)
    : 0;
  const opposePct = stats.support_count + stats.oppose_count > 0
    ? (stats.oppose_count / (stats.support_count + stats.oppose_count) * 100).toFixed(1)
    : 0;

  container.innerHTML = `
        <div style="margin-bottom: 24px;">
          <h3 style="font-size: 14px; color: var(--text-secondary); margin-bottom: 12px;">📖 Read Statistics</h3>
          <div style="padding: 16px; border-radius: 8px;">
            <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
              <span>Total Users:</span>
              <strong>${stats.total_users}</strong>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
              <span>Read Count:</span>
              <strong style="color: var(--jietng-success);">${stats.read_count}</strong>
            </div>
            <div style="display: flex; justify-content: space-between;">
              <span>Read Percentage:</span>
              <strong style="color: var(--jietng-success);">${stats.read_percentage}%</strong>
            </div>

            <!-- Progress bar -->
            <div style="margin-top: 12px; background: var(--jietng-surface-soft); height: 8px; border-radius: 4px; overflow: hidden;">
              <div style="width: ${stats.read_percentage}%; height: 100%; background: var(--jietng-success); transition: width 0.3s;"></div>
            </div>
          </div>
        </div>

        <div>
          <h3 style="font-size: 14px; color: var(--text-secondary); margin-bottom: 12px;">🗳️ Voting Statistics</h3>
          <div style="padding: 16px; border-radius: 8px;">
            <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
              <span>Support:</span>
              <strong style="color: var(--jietng-success);">${stats.support_count} (${supportPct}%)</strong>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
              <span>Oppose:</span>
              <strong style="color: var(--jietng-danger);">${stats.oppose_count} (${opposePct}%)</strong>
            </div>
            <div style="display: flex; justify-content: space-between; margin-bottom: 8px;">
              <span>No Vote:</span>
              <strong style="color: var(--jietng-ink-500);">${stats.no_vote_count}</strong>
            </div>
            <div style="display: flex; justify-content: space-between;">
              <span>Vote Participation:</span>
              <strong>${stats.vote_percentage}%</strong>
            </div>

            <!-- Vote visualization -->
            <div style="margin-top: 12px; display: flex; height: 8px; border-radius: 4px; overflow: hidden;">
              <div style="width: ${supportPct}%; background: var(--jietng-success);"></div>
              <div style="width: ${opposePct}%; background: var(--jietng-danger);"></div>
            </div>
          </div>
        </div>
      `;
}

function closeStatsModal() {
  document.getElementById('noticeStatsModal').classList.remove('show');
}

function publishDraft(noticeId) {
  if (!confirm('Are you sure you want to publish this draft?\n\nThis will send the notice to all users.')) {
    return;
  }

  fetch('/admin/publish_notice', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({notice_id: noticeId})
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Notice published successfully');
        loadNotices();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

// Close modals when clicking outside
window.addEventListener('click', function(event) {
  const noticeModal = document.getElementById('noticeModal');
  if (event.target === noticeModal) {
    closeNoticeModal();
  }
});

// Load notices when notices tab is opened
document.addEventListener('DOMContentLoaded', function() {
  if (document.getElementById('notices-tab').classList.contains('active')) {
    loadNotices();
  }
});

// ==================== Tip/Ad Management Functions ====================

function loadTipAds() {
  fetch('/admin/tip_ads')
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        displayTipAds(data.tip_ads);
      } else {
        showToast('✗ Failed to load tip/ads');
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

function displayTipAds(tipads) {
  const container = document.getElementById('tipadList');
  if (tipads.length === 0) {
    container.innerHTML = '<div class="empty-state">No tip/ads found. Create one to get started!</div>';
    return;
  }

  const html = '<div class="tipad-list">' + tipads.map(tipad => {
    const typeLabel = tipad.type === 'ad' ? 'AD' : 'TIP';
    const enabledBadge = tipad.enabled
      ? '<span class="badge badge-success">ON</span>'
      : '<span class="badge badge-secondary">OFF</span>';

    const buttonRow = tipad.button ? `
          <div class="tipad-button-meta">
            <span>Button</span>
            <span style="font-family:monospace; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="${escapeHtml(tipad.button.value)}">${escapeHtml(tipad.button.type)} · ${escapeHtml(tipad.button.value)}</span>
          </div>` : '';

    return `
          <article class="tipad-card">
            <div class="tipad-card-head">
              <div>
                <div class="tipad-title">${typeLabel}</div>
                <div class="tipad-meta">${escapeHtml(tipad.id)} · ${escapeHtml(tipad.created_at || '')}</div>
              </div>
              <div class="tipad-status">
                ${enabledBadge}
              </div>
            </div>
            <div class="notice-content-grid">
              ${languageOptions.map(({code, label}) => `
                <div class="notice-content-row">
                  <div class="notice-lang">${escapeHtml(label)}</div>
                  <div class="notice-text">${escapeHtml((tipad.text || {})[code] || '—')}</div>
                </div>`).join('')}
            </div>
            ${buttonRow}
            <div class="tipad-actions">
              <button type="button" class="btn btn-warning btn-icon" onclick="editTipAd('${tipad.id}')" aria-label="Edit tip or ad" title="Edit tip or ad">${adminIcon('edit')}</button>
              <button type="button" class="btn btn-danger btn-icon" onclick="deleteTipAd('${tipad.id}')" aria-label="Delete tip or ad" title="Delete tip or ad">${adminIcon('trash')}</button>
            </div>
          </article>`;
  }).join('') + '</div>';
  container.innerHTML = html;
}

function showCreateTipAdForm() {
  document.getElementById('tipadFormTitle').textContent = 'Create Tip/Ad';
  document.getElementById('tipadForm').reset();
  document.getElementById('tipad_id').value = '';
  document.getElementById('tipad_enabled').checked = true;
  document.getElementById('tipad_has_button').checked = false;
  document.getElementById('buttonFields').style.display = 'none';
  document.getElementById('tipadFormModal').classList.add('show');
}

function editTipAd(tipAdId) {
  fetch(`/admin/tip_ads/${tipAdId}`)
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        const tipad = data.tip_ad;
        if (tipad) {
          document.getElementById('tipadFormTitle').textContent = 'Edit Tip/Ad';
          document.getElementById('tipad_id').value = tipad.id;
          document.getElementById('tipad_type').value = tipad.type;
          setLocalizedValues('.tipad-text-input', tipad.text);
          document.getElementById('tipad_enabled').checked = tipad.enabled;

          if (tipad.button) {
            document.getElementById('tipad_has_button').checked = true;
            document.getElementById('buttonFields').style.display = 'block';
            document.getElementById('tipad_button_type').value = tipad.button.type;
            setLocalizedValues('.tipad-button-label-input', tipad.button.label);
            document.getElementById('tipad_button_value').value = tipad.button.value || '';
          } else {
            document.getElementById('tipad_has_button').checked = false;
            document.getElementById('buttonFields').style.display = 'none';
            setLocalizedValues('.tipad-button-label-input');
            document.getElementById('tipad_button_value').value = '';
          }

          document.getElementById('tipadFormModal').classList.add('show');
        }
      }
    })
    .catch(err => {
      showToast('✗ Failed to load tip/ad: ' + err);
    });
}

function closeTipAdForm() {
  document.getElementById('tipadFormModal').classList.remove('show');
}

function toggleButtonFields() {
  const hasButton = document.getElementById('tipad_has_button').checked;
  document.getElementById('buttonFields').style.display = hasButton ? 'block' : 'none';
}

function saveTipAd(event) {
  event.preventDefault();

  const tipAdId = document.getElementById('tipad_id').value;
  const hasButton = document.getElementById('tipad_has_button').checked;

  const data = {
    type: document.getElementById('tipad_type').value,
    text: localizedValues('.tipad-text-input'),
    enabled: document.getElementById('tipad_enabled').checked
  };

  if (!Object.values(data.text).some(Boolean)) {
    showToast('✗ At least one language text is required');
    return;
  }

  if (tipAdId) {
    data.id = tipAdId;
  }

  if (hasButton) {
    data.button_type = document.getElementById('tipad_button_type').value;
    data.button_label = localizedValues('.tipad-button-label-input');
    data.button_value = document.getElementById('tipad_button_value').value;
  } else if (tipAdId) {
    data.remove_button = true;
  }

  const url = tipAdId ? `/admin/tip_ads/${tipAdId}` : '/admin/tip_ads';
  const load_method = tipAdId ? 'PUT' : 'POST';

  fetch(url, {
    method: load_method,
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(data)
  })
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Tip/Ad saved successfully');
        closeTipAdForm();
        loadTipAds();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

function deleteTipAd(tipAdId) {
  if (!confirm('Are you sure you want to delete this tip/ad?')) {
    return;
  }

  fetch(`/admin/tip_ads/${tipAdId}`, {
    method: 'DELETE',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({id: tipAdId})
  })
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Tip/Ad deleted successfully');
        loadTipAds();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}
