/* global adminIcon, setAdminIconButtonState, showToast */

// ========== Backup Management ==========
function createBackup() {
  const btn = document.getElementById('create-backup-btn');
  btn.disabled = true;
  setAdminIconButtonState(btn, 'Creating backup', true);

  fetch('/admin/backups', {
    method: 'POST',
    headers: {'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken}
  })
    .then(res => res.json())
    .then(data => {
      btn.disabled = false;
      setAdminIconButtonState(btn, 'Create backup');
      if (data.success) {
        alert(data.message || 'Backup created successfully');
        loadBackups();
      } else {
        alert('Failed: ' + (data.message || 'Unknown error'));
      }
    })
    .catch(err => {
      btn.disabled = false;
      setAdminIconButtonState(btn, 'Create backup');
      alert('Network error: ' + err);
    });
}

function loadBackups() {
  const listEl = document.getElementById('backups-list');
  listEl.innerHTML = '<div style="text-align: center; padding: 40px; color: var(--text-tertiary);">Loading backups...</div>';

  fetch('/admin/get_backups')
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        listEl.innerHTML = `<div style="text-align: center; padding: 40px; color: var(--danger-color);">Error: ${data.message}</div>`;
        return;
      }

      if (data.backups.length === 0) {
        listEl.innerHTML = '<div style="text-align: center; padding: 40px; color: var(--text-tertiary);">No backup files found</div>';
        return;
      }

      displayBackups(data.backups);
    })
    .catch(err => {
      listEl.innerHTML = `<div style="text-align: center; padding: 40px; color: var(--danger-color);">Network error: ${err}</div>`;
    });
}

function displayBackups(backups) {
  const listEl = document.getElementById('backups-list');

  if (backups.length === 0) {
    listEl.innerHTML = '<div class="empty-state">No backup files found.</div>';
    return;
  }

  let html = `
        <table style="width:100%; border-collapse:collapse; font-size:13px;">
          <thead>
            <tr style="border-bottom:2px solid var(--border-color); text-align:left;">
              <th style="padding:10px 8px;">Filename</th>
              <th style="padding:10px 8px;">Size</th>
              <th style="padding:10px 8px;">Created At</th>
              <th style="padding:10px 8px;">Actions</th>
            </tr>
          </thead>
          <tbody>
      `;

  backups.forEach(backup => {
    html += `
          <tr style="border-bottom:1px solid var(--border-color);">
            <td style="padding:8px; font-family:monospace; font-size:12px;">${backup.filename}</td>
            <td style="padding:8px; font-size:12px;">${backup.size_mb} MB</td>
            <td style="padding:8px; font-size:12px;">${backup.created_at}</td>
            <td style="padding:8px;">
              <button type="button" onclick="downloadBackup('${backup.filename}')" class="btn btn-primary btn-icon" aria-label="Download backup" title="Download backup">${adminIcon('download')}</button>
              <button type="button" onclick="deleteBackup('${backup.filename}')" class="btn btn-danger btn-icon" aria-label="Delete backup" title="Delete backup">${adminIcon('trash')}</button>
            </td>
          </tr>
        `;
  });

  html += '</tbody></table>';
  listEl.innerHTML = html;
}

function downloadBackup(filename) {
  window.location.href = `/admin/download_backup?file=${encodeURIComponent(filename)}`;
  showToast('Downloading ' + filename);
}

function deleteBackup(filename) {
  if (!confirm(`Are you sure you want to delete this backup?\n\n${filename}\n\nThis action cannot be undone.`)) {
    return;
  }

  fetch('/admin/delete_backup', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({filename: filename})
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Backup deleted successfully');
        loadBackups(); // Reload the list
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}

// ==================== Background Management Functions ====================

function loadBackgrounds() {
  const grid = document.getElementById('admin-bg-grid');
  grid.innerHTML = '<div style="text-align:center; padding:30px 40px; color:var(--text-tertiary); white-space:nowrap;">Loading...</div>';

  fetch('/admin/backgrounds')
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        grid.innerHTML = `<div style="text-align:center; padding:30px 40px; color:var(--danger-color); white-space:nowrap;">Error: ${data.message}</div>`;
        return;
      }
      displayBackgrounds(data.files);
    })
    .catch(err => {
      grid.innerHTML = `<div style="text-align:center; padding:30px 40px; color:var(--danger-color); white-space:nowrap;">Network error: ${err}</div>`;
    });
}

function displayBackgrounds(files) {
  const grid = document.getElementById('admin-bg-grid');
  const countEl = document.getElementById('admin-bg-count');
  countEl.textContent = files.length + ' images';

  if (!files.length) {
    grid.innerHTML = '<div style="text-align:center; padding:30px 40px; color:var(--text-tertiary); white-space:nowrap;">No background images found</div>';
    return;
  }

  grid.innerHTML = files.map(f => `
        <div class="admin-bg-option">
          <img src="/static/pics/bg/${f.name}?t=${Date.now()}" alt="${f.name}" loading="lazy" />
          <div class="bg-size">${f.size}</div>
          <div class="bg-label" title="${f.name}">${f.name}</div>
          <button type="button" class="bg-delete-btn btn-icon" onclick="event.stopPropagation(); deleteBackground('${f.name}')" aria-label="Delete background" title="Delete background">${adminIcon('trash')}</button>
          ${f.is_user ? '<span class="bg-user-badge">User</span>' : ''}
        </div>
      `).join('');
}

function onAdminFileSelected(input) {
  const area = document.getElementById('admin-upload-area');
  const icon = document.getElementById('admin-upload-icon');
  const text = document.getElementById('admin-upload-text');
  const btn = document.getElementById('admin-upload-btn');
  if (input.files && input.files.length > 0) {
    area.classList.add('has-file');
    icon.textContent = '✓';
    text.textContent = input.files[0].name;
    btn.style.display = 'inline-grid';
  } else {
    area.classList.remove('has-file');
    icon.textContent = '+';
    text.textContent = 'Choose Image';
    btn.style.display = 'none';
  }
}

function uploadBackground() {
  const input = document.getElementById('bg-upload-input');
  if (!input.files.length) return;

  const file = input.files[0];
  const ext = file.name.split('.').pop().toLowerCase();
  if (!['png', 'jpg', 'jpeg', 'webp', 'heic', 'heif'].includes(ext)) {
    showToast('✗ Only PNG, JPG, WebP, HEIC are supported');
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    showToast('✗ File too large (max 10MB)');
    return;
  }

  const btn = document.getElementById('admin-upload-btn');
  btn.disabled = true;
  setAdminIconButtonState(btn, 'Uploading background', true);

  const formData = new FormData();
  formData.append('file', file);

  fetch('/admin/backgrounds', {
    method: 'POST',
    body: formData
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Uploaded: ' + data.filename);
        input.value = '';
        // 重置上传区域
        const area = document.getElementById('admin-upload-area');
        area.classList.remove('has-file');
        document.getElementById('admin-upload-icon').textContent = '+';
        document.getElementById('admin-upload-text').textContent = 'Choose Image';
        btn.style.display = 'none';
        btn.disabled = false;
        setAdminIconButtonState(btn, 'Upload background');
        loadBackgrounds();
      } else {
        showToast('✗ ' + (data.message || 'Upload failed'));
        btn.disabled = false;
        setAdminIconButtonState(btn, 'Upload background');
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
      btn.disabled = false;
      setAdminIconButtonState(btn, 'Upload background');
    });
}

function deleteBackground(filename) {
  if (!confirm(`Delete "${filename}"?`)) return;

  fetch('/admin/backgrounds/' + encodeURIComponent(filename), {
    method: 'DELETE'
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Deleted: ' + filename);
        loadBackgrounds();
      } else {
        showToast('✗ ' + (data.message || 'Delete failed'));
      }
    })
    .catch(err => {
      showToast('✗ Network error: ' + err);
    });
}
