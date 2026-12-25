/* global adminIcon, setAdminIconButtonState, showToast */

// ========== Backup Management ==========
function createBackup() {
  const btn = document.getElementById('create-backup-btn');
  btn.disabled = true;
  setAdminIconButtonState(btn, '正在创建备份', true);

  fetch('/admin/backups', {
    method: 'POST',
    headers: {'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken}
  })
    .then(res => res.json())
    .then(data => {
      btn.disabled = false;
      setAdminIconButtonState(btn, '创建备份');
      if (data.success) {
        showToast('备份已创建');
        loadBackups();
      } else {
        showToast('Failed: ' + (data.message || '未知错误'));
      }
    })
    .catch(err => {
      btn.disabled = false;
      setAdminIconButtonState(btn, '创建备份');
      showToast('网络错误 ' + err);
    });
}

function loadBackups() {
  const listEl = document.getElementById('backups-list');
  listEl.innerHTML = '<div style="text-align: center; padding: 40px; color: var(--text-tertiary);">正在读取备份…</div>';

  fetch('/admin/get_backups')
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        listEl.innerHTML = `<div style="text-align: center; padding: 40px; color: var(--danger-color);">Error: ${escapeHtml(data.message)}</div>`;
        return;
      }

      displayBackups(data.backups);
    })
    .catch(err => {
      listEl.innerHTML = `<div style="text-align: center; padding: 40px; color: var(--danger-color);">网络错误 ${escapeHtml(err)}</div>`;
    });
}

let backupFiles=[]
function displayBackups(files) {
  backupFiles=[...files].sort((a,b)=>String(b.created_at).localeCompare(String(a.created_at)))
  const summary=document.getElementById("backup-summary")
  summary.hidden=!files.length
  summary.innerHTML=facts([["文件数",files.length],["占用空间",files.reduce((n,f)=>n+Number(f.size_mb),0).toFixed(1)+" MB"],["最近备份",String(backupFiles[0]?.created_at).slice(0,10)]])
  sortBackups(document.querySelector("#backups-tab select").value)
}
function sortBackups(order){
  const files=[...backupFiles]
  if(order==="old")files.reverse()
  if(order==="size")files.sort((a,b)=>b.size_mb-a.size_mb)
  document.getElementById("backups-list").innerHTML=files.map(item=>`
    <div class="file-row" data-kind="backup" data-name="${escapeHtml(item.filename)}">
      ${adminIcon("archive")}
      <div><b>${escapeHtml(item.created_at)}</b><small>${escapeHtml(item.filename)}</small></div>
      <span>${Number(item.size_mb)} MB</span>
      <button class="quiet" aria-label="下载" title="下载" onclick="downloadBackup(this.parentElement.dataset.name)">${adminIcon("download")}</button>
      <button class="quiet danger" aria-label="删除" title="删除" onclick="deleteBackup(this.parentElement.dataset.name)">${adminIcon("trash")}</button>
    </div>`).join("")+'<div class="empty-state">暂无匹配备份</div>'
  filterCollection("backups-list")
}

function downloadBackup(filename) {
  window.location.href = `/admin/download_backup?file=${encodeURIComponent(filename)}`;
  showToast('正在下载 ' + filename);
}

async function deleteBackup(filename) {
  if (!await confirmAction("删除备份？",filename+"\n此操作无法撤销。")) {
    return;
  }

  fetch('/admin/delete_backup', {
    method: 'POST',
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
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
      showToast('✗ 网络错误 ' + err);
    });
}

// ==================== Background Management Functions ====================

function loadBackgrounds() {
  const grid = document.getElementById('admin-bg-grid');
  grid.innerHTML = '<div style="text-align:center; padding:30px 40px; color:var(--text-tertiary); white-space:nowrap;">正在加载…</div>';

  fetch('/admin/backgrounds')
    .then(res => res.json())
    .then(data => {
      if (!data.success) {
        grid.innerHTML = `<div style="text-align:center; padding:30px 40px; color:var(--danger-color); white-space:nowrap;">Error: ${escapeHtml(data.message)}</div>`;
        return;
      }
      displayBackgrounds(data.files);
    })
    .catch(err => {
      grid.innerHTML = `<div style="text-align:center; padding:30px 40px; color:var(--danger-color); white-space:nowrap;">网络错误 ${escapeHtml(err)}</div>`;
    });
}

function displayBackgrounds(files) {
  document.getElementById("admin-bg-count").textContent=files.length+" 张"
  document.getElementById("admin-bg-grid").innerHTML=files.map(item=>`
    <article data-kind="${item.is_user?"user":"system"}" data-name="${escapeHtml(item.name)}">
      <button class="visual" onclick="showImage(this.firstElementChild.src)" aria-label="预览图片"><img src="/static/pics/bg/${encodeURIComponent(item.name)}" loading="lazy" alt=""></button>
      <div><div><b title="${escapeHtml(item.name)}">${escapeHtml(item.name)}</b>
      <small>${item.is_user?"用户上传":"系统预设"} · ${escapeHtml(item.size)}</small></div>
      <button class="quiet danger" title="删除图片" aria-label="删除图片" onclick="deleteBackground(this.closest('article').dataset.name)">${adminIcon("trash")}</button></div>
    </article>`).join("")+'<div class="empty-state">暂无匹配图片</div>'
  filterCollection("admin-bg-grid")
}
function onAdminFileSelected(input){
  const img=document.getElementById("upload-thumb")
  if(img.src)URL.revokeObjectURL(img.src)
  img.removeAttribute("src")
  const file=input.files[0]
  document.getElementById("admin-upload-area").hidden=!file
  if(!file)return
  img.src=URL.createObjectURL(file)
  document.getElementById("admin-upload-text").textContent=file.name
}
function cancelUpload(){
  const input=document.getElementById("bg-upload-input")
  input.value=""
  onAdminFileSelected(input)
}

function uploadBackground() {
  const input = document.getElementById('bg-upload-input');
  if (!input.files.length) return;

  const file = input.files[0];
  const ext = file.name.split('.').pop().toLowerCase();
  if (!['png', 'jpg', 'jpeg', 'webp', 'heic', 'heif'].includes(ext)) {
    showToast('✗ 请选择 PNG、JPG、WebP 或 HEIC 图片');
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    showToast('✗ 图片不能超过 10 MB');
    return;
  }

  const btn = document.getElementById('admin-upload-btn');
  btn.disabled = true;
  setAdminIconButtonState(btn, 'Uploading background', true);

  const formData = new FormData();
  formData.append('file', file);

  fetch('/admin/backgrounds', {
    method: 'POST',
    headers: {'X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: formData
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ 已上传 ' + data.filename);
        cancelUpload()
        btn.disabled = false;
        setAdminIconButtonState(btn, '上传图片');
        loadBackgrounds();
      } else {
        showToast('✗ ' + (data.message || '上传失败'));
        btn.disabled = false;
        setAdminIconButtonState(btn, '上传图片');
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
      btn.disabled = false;
      setAdminIconButtonState(btn, '上传图片');
    });
}

async function deleteBackground(filename) {
  if (!await confirmAction("删除背景图片？",filename+"\n将同时移除账号中的选择记录。")) return;

  fetch('/admin/backgrounds/' + encodeURIComponent(filename), {
    method: 'DELETE', headers: {'X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken}
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ Deleted: ' + filename);
        loadBackgrounds();
      } else {
        showToast('✗ ' + (data.message || '删除失败'));
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}
