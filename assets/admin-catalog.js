/* global adminIcon, escapeHtml, setAdminIconButtonState, showToast */

function updateDXData() {
  const btn = document.getElementById('update-dxdata-btn');
  setAdminIconButtonState(btn, 'Updating and checking DXData', true);
  btn.disabled = true;
  fetch('/admin/update_dxdata', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'}
  })
  .then(res => res.json())
  .then(data => {
    setAdminIconButtonState(btn, 'Update and check DXData');
    btn.disabled = false;
    if (data.success) {
      const added = data.sheets_added || 0;
      showToast(added > 0 ? `✓ +${added} charts` : '✓ DXData up to date');
      loadDXDataStatus();
      startDXDataAudit();
    } else {
      showToast('✗ ' + (data.message || 'Failed to update DXData'), 'error');
    }
  })
  .catch(err => {
    setAdminIconButtonState(btn, 'Update and check DXData');
    btn.disabled = false;
    showToast('✗ Network error: ' + err, 'error');
  });
}

// ==================== DxData Functions ====================

function loadDXDataStatus() {
  const container = document.getElementById('dxdata-status-container');
  container.innerHTML = '<div style="text-align: center; padding: 40px; opacity: 0.5;">Loading...</div>';

  fetch('/admin/dxdata_status')
    .then(res => res.json())
    .then(data => {
      displayDXDataStatus(data);
    })
    .catch(err => {
      container.innerHTML = '<div style="text-align: center; padding: 40px; color: var(--danger-color);">Network error: ' + err + '</div>';
    });
}

function toggleVersionList() {
  const list = document.getElementById('version-list');
  const chevron = document.getElementById('version-chevron');
  if (!list) return;
  const open = list.style.display === 'none';
  list.style.display = open ? 'block' : 'none';
  chevron.style.transform = open ? 'rotate(90deg)' : '';
}

function displayDXDataStatus(data) {
  const container = document.getElementById('dxdata-status-container');

  const html = `
        <div class="list-panel" style="margin-bottom: 12px;">
          <div class="list-item" onclick="toggleVersionList()" style="cursor: pointer; user-select: none;">
            <span style="color: var(--text-secondary);">Versions</span>
            <div style="display: flex; align-items: center; gap: 8px;">
              <span style="font-weight: 600; font-family: monospace;">${data.versions}</span>
              <span id="version-chevron" style="font-size: 11px; color: var(--text-tertiary); transition: transform 0.2s;">▶</span>
            </div>
          </div>
          <div id="version-list" style="display: none;">
            ${(data.version_names || []).map((v, i) => `
              <div class="list-item" style="padding-left: 20px;">
                <span style="color: var(--text-tertiary); font-size: 12px; font-family: monospace;">${String(i + 1).padStart(2, '0')}</span>
                <span style="font-size: 13px; color: var(--text-secondary);">${escapeHtml(v)}</span>
              </div>`).join('')}
          </div>
        </div>
        <div class="list-panel" style="margin-bottom: 12px;">
          <div class="list-panel-header">Songs</div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">Total</span>
            <span style="font-weight: 600; font-family: monospace;">${data.songs.total}</span>
          </div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">Standard</span>
            <span style="font-weight: 600; font-family: monospace;">${data.songs.std}</span>
          </div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">DX</span>
            <span style="font-weight: 600; font-family: monospace;">${data.songs.dx}</span>
          </div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">UTAGE</span>
            <span style="font-weight: 600; font-family: monospace;">${data.songs.utage}</span>
          </div>
        </div>
        <div class="list-panel">
          <div class="list-panel-header">Charts</div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">Total</span>
            <span style="font-weight: 600; font-family: monospace;">${data.sheets.total}</span>
          </div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">JP</span>
            <span style="font-weight: 600; font-family: monospace;">${data.sheets.jp}</span>
          </div>
          <div class="list-item">
            <span style="color: var(--text-secondary);">INTL</span>
            <span style="font-weight: 600; font-family: monospace;">${data.sheets.intl}</span>
          </div>
        </div>
      `;

  container.innerHTML = html;
}

let dxdataAuditReport = null;
let dxdataAuditTimer = null;
let dxdataAuditPage = 0;
let dxdataNotePage = 0;
let dxdataNoteSaving = false;

function appendAuditText(parent, tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  parent.append(node);
  return node;
}

async function postDXDataAudit(path, payload, fallbackMessage) {
  const response = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify(payload)
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.message || fallbackMessage);
  return data;
}

function renderAuditPagination(container, page, pages, setPage) {
  for (const [label, offset] of [['上一页', -1], ['下一页', 1]]) {
    const button = appendAuditText(container, 'button', label);
    button.className = 'btn';
    button.disabled = page + offset < 0 || page + offset >= pages;
    button.onclick = () => setPage(page + offset);
  }
  appendAuditText(container, 'span', `${page + 1} / ${pages} 页`);
}

async function startDXDataAudit() {
  const id = document.getElementById('dxdata-audit-id');
  const password = document.getElementById('dxdata-audit-password');
  const status = document.getElementById('dxdata-audit-status');
  if (!id.value.trim() || !password.value) {
    status.textContent = '数据更新与官网检查是两个步骤。请输入 SEGA ID 和密码，然后点击「检查当前数据」。';
    document.getElementById('dxdata-audit-setup').open = true;
    document.getElementById('dxdata-audit-panel').scrollIntoView({block: 'center'});
    (id.value.trim() ? password : id).focus();
    return;
  }
  const button = document.getElementById('dxdata-audit-start');
  button.disabled = true;
  try {
    const payload = {sega_id: id.value.trim(), password: password.value,
      aime: Number(document.getElementById('dxdata-audit-aime').value)};
    password.value = '';
    await postDXDataAudit('/admin/dxdata_audit', payload, '无法开始检查');
    dxdataAuditPage = 0;
    await loadDXDataAudit();
  } catch (error) {
    status.textContent = error.message;
    button.disabled = false;
  }
}

async function startDXDataNoteAudit() {
  const button = document.getElementById('dxdata-note-start');
  button.disabled = true;
  document.getElementById('dxdata-note-status').textContent = '正在启动音符检查…';
  try {
    await postDXDataAudit('/admin/dxdata_audit', {mode: 'notes'}, '无法开始检查');
    dxdataNotePage = 0;
    await loadDXDataAudit();
  } catch (error) {
    document.getElementById('dxdata-note-status').textContent = error.message;
  } finally {
    button.disabled = dxdataAuditReport?.status === 'running';
  }
}

async function loadDXDataAudit() {
  clearTimeout(dxdataAuditTimer);
  try {
    const response = await fetch('/admin/dxdata_audit');
    if (!response.ok) throw new Error('无法读取检查结果');
    dxdataAuditReport = await response.json();
    renderDXDataAudit();
    if (dxdataAuditReport.status === 'running') dxdataAuditTimer = setTimeout(loadDXDataAudit, 2500);
  } catch (error) {
    document.getElementById('dxdata-audit-status').textContent = error.message;
    document.getElementById('dxdata-note-status').textContent = error.message;
  }
}

async function approveDXDataVersions() {
  const report = dxdataAuditReport;
  const region = document.getElementById('dxdata-audit-region').value;
  const button = document.getElementById('dxdata-audit-approve-versions');
  if (!report || report.stale || report.status !== 'complete' || button.disabled) return;
  button.disabled = true;
  setAdminIconButtonState(button, '正在保存版本修正', true);
  try {
    const data = await postDXDataAudit(
      '/admin/dxdata_audit/versions', {revision: report.revision, region}, '保存失败');
    dxdataAuditReport = data.report;
    dxdataAuditPage = 0;
    showToast(`${region.toUpperCase()} 版本修正已全部保存`, 'success');
  } catch (error) {
    showToast(error.message, 'error');
  } finally {
    setAdminIconButtonState(button, '一键通过全部版本修正');
    renderDXDataAudit();
  }
}

function renderDXDataNoteAudit() {
  const report = dxdataAuditReport;
  if (!report) return;
  document.getElementById('dxdata-note-start').disabled = report.status === 'running';
  const stateNames = {running: '检查中', complete: '完成', failed: '失败', unavailable: '未找到谱面库'};
  document.getElementById('dxdata-note-status').textContent =
    (stateNames[report.notes?.status] || '尚未检查') +
    (report.notes?.checked_at ? ` · 检查于 ${new Date(report.notes.checked_at).toLocaleString()}` : '') +
    (report.notes?.stale ? ' · 结果已过期' : '');
  const container = document.getElementById('dxdata-note-results');
  const pagination = document.getElementById('dxdata-note-pagination');
  container.replaceChildren(); pagination.replaceChildren();
  const text = appendAuditText;
  const notes = report.notes;
  if (!notes || notes.status !== 'complete') {
    text(container, 'p', notes?.message || (notes?.status === 'running' ? '正在解析 Simai 谱面…' : '尚未检查音符数量'));
    return;
  }
  const n = notes.summary;
  text(container, 'div', `${n.charts} 份来源谱面 · ${n.equal} 份一致 · ${n.mismatches} 份数量差异 · ${n.unmatched} 份未匹配 · ${n.parse_errors} 个解析错误 · ${n.dxdata_uncovered} 份 dxdata 谱面未覆盖`).className = 'audit-summary';
  text(container, 'p', notes.stale ? '数据或谱面库已变化，请重新检查。' : '核对后点击「修改」，将该谱面的差异写入自动修正文件。');
  const issues = notes.issues.map((issue, index) => ({issue, index}));
  const pages = Math.max(1, Math.ceil(issues.length / 20));
  dxdataNotePage = Math.min(dxdataNotePage, pages - 1);
  const names = {note_mismatch: '数量差异', note_unmatched: '未匹配', note_parse_error: '解析失败'};
  for (const {issue, index} of issues.slice(dxdataNotePage * 20, (dxdataNotePage + 1) * 20)) {
    const card = document.createElement('article'); card.className = 'audit-compact-card'; container.append(card);
    const chart = issue.chart;
    text(card, 'strong', chart.title.trim() || '（全角空格曲名）').className = 'audit-compact-title';
    text(card, 'small', `${(chart.type || '').toUpperCase()} · ${(chart.difficulty || '').toUpperCase()} · ${names[issue.kind]}`).className = 'audit-compact-meta';
    text(card, 'small', `${chart.source} · inote_${chart.slot ?? '?'}`).className = 'audit-compact-meta';
    if (issue.differences) {
      for (const [key, values] of Object.entries(issue.differences)) {
        const comparison = text(card, 'div', ''); comparison.className = 'audit-compact-values';
        const oldValue = text(comparison, 'div', '');
        text(oldValue, 'small', `DXData ${key.toUpperCase()}`); text(oldValue, 'strong', values.dxdata ?? '缺失');
        text(comparison, 'span', '→').className = 'audit-compact-arrow';
        const newValue = text(comparison, 'div', '');
        text(newValue, 'small', `Simai ${key.toUpperCase()}`); text(newValue, 'strong', values.simai);
      }
      const form = document.createElement('form'); form.className = 'audit-compact-actions'; card.append(form);
      const prompt = text(form, 'span', '是否修改？');
      const savingThisChart = dxdataNoteSaving && dxdataNoteSaving.songId === chart.song_id && dxdataNoteSaving.difficulty === chart.difficulty;
      const yes = text(form, 'button', savingThisChart ? '保存中…' : '修改'); yes.type = 'submit'; yes.className = 'btn btn-success';
      const no = text(form, 'button', '不修改'); no.type = 'button'; no.className = 'btn btn-cancel';
      yes.disabled = no.disabled = report.status !== 'complete' || notes.stale || dxdataNoteSaving || !chart.song_id;
      no.onclick = () => {
        const skipped = card.classList.toggle('audit-skipped');
        prompt.textContent = skipped ? '已跳过' : '是否修改？';
        yes.disabled = skipped;
        no.textContent = skipped ? '重新选择' : '不修改';
      };
      form.onsubmit = async event => {
        event.preventDefault();
        if (dxdataNoteSaving || report.status !== 'complete' || notes.stale || yes.disabled) return;
        dxdataNoteSaving = {songId: chart.song_id, difficulty: chart.difficulty};
        renderDXDataNoteAudit();
        try {
          const data = await postDXDataAudit('/admin/dxdata_audit/correction', {
            revision: report.revision, issue_index: index, song_id: chart.song_id,
            difficulty: chart.difficulty, field: 'noteCounts'
          }, '保存失败');
          dxdataAuditReport = data.report;
          showToast(`${chart.title} · ${chart.difficulty.toUpperCase()} 音符修正已保存`, 'success');
        } catch (error) {
          showToast(error.message, 'error');
        } finally {
          dxdataNoteSaving = false;
          renderDXDataAudit();
        }
      };
    } else text(card, 'p', issue.message);
  }
  if (!issues.length) text(container, 'p', '本次检查没有发现问题。');
  renderAuditPagination(pagination, dxdataNotePage, pages, page => {
    dxdataNotePage = page;
    renderDXDataNoteAudit();
  });
}

function renderDXDataAudit() {
  const report = dxdataAuditReport;
  if (!report) return;
  const running = report.status === 'running';
  document.getElementById('dxdata-audit-start').disabled = running;
  renderDXDataNoteAudit();
  document.getElementById('update-dxdata-btn').disabled = running;
  const stateNames = {unavailable: '未找到谱面库', pending: '等待', running: '检查中', complete: '完成', failed: '失败'};
  document.getElementById('dxdata-audit-status').textContent = report.status === 'idle' ? '尚未检查' :
    ['jp', 'intl'].map(r => `${r.toUpperCase()}: ${stateNames[report.regions?.[r]?.status] || '未检查'}`).join(' · ') +
    (report.stale ? ' · 数据已变化，请重新检查后保存。' : '');
  const region = document.getElementById('dxdata-audit-region').value;
  const result = report.regions?.[region];
  const approve = document.getElementById('dxdata-audit-approve-versions');
  approve.hidden = true;
  const container = document.getElementById('dxdata-audit-results');
  const pagination = document.getElementById('dxdata-audit-pagination');
  container.replaceChildren(); pagination.replaceChildren();
  const text = appendAuditText;
  if (!result || result.status !== 'complete') {
    text(container, 'p', result?.error || (['pending', 'running'].includes(result?.status) ? '正在抓取官网列表，请稍候…' : '此版本暂无结果'));
    return;
  }
  const summary = text(container, 'div', `${result.summary.issues} 项待核对 · ${result.summary.charts} 个谱面 · 检查于 ${result.fetched_at ? new Date(result.fetched_at).toLocaleString() : '—'}`);
  summary.className = 'audit-summary';
  const filter = document.getElementById('dxdata-audit-filter').value;
  const issues = result.issues.map((issue, index) => ({issue, index})).filter(({issue}) => issue.kind === (filter === 'version' ? 'version_mismatch' : 'order_conflict'));
  approve.hidden = filter !== 'version' || !issues.length;
  approve.disabled = report.status !== 'complete' || report.stale;
  approve.textContent = `一键通过全部版本修正（${issues.length}）`;
  const pages = Math.max(1, Math.ceil(issues.length / 20));
  dxdataAuditPage = Math.min(dxdataAuditPage, pages - 1);
  if (!issues.length) text(container, 'p', '当前筛选没有问题。');
  for (const {issue, index} of issues.slice(dxdataAuditPage * 20, (dxdataAuditPage + 1) * 20)) {
    const isVersion = issue.kind === 'version_mismatch';
    let charts = isVersion ? [issue.chart] : (issue.correction_candidates ?? [issue.before, issue.after].filter(chart => {
      const inference = chart?.inference;
      return inference && ['exact', 'range'].includes(inference.status) &&
        (chart.internalLevelValue < inference.min || chart.internalLevelValue > inference.max);
    }));
    const needsManualReview = !isVersion && !charts.length;
    if (needsManualReview) charts = [issue.before, issue.after];
    for (const chart of charts.filter(Boolean)) {
      const card = document.createElement('article'); card.className = 'audit-compact-card'; container.append(card);
      const title = chart.title.trim() || '（全角空格曲名）';
      text(card, 'strong', title).className = 'audit-compact-title';
      text(card, 'small', `${region.toUpperCase()} · ${chart.type.toUpperCase()} · ${chart.difficulty.toUpperCase()}`).className = 'audit-compact-meta';
      const inference = chart.inference;
      const manual = !isVersion && (needsManualReview || !inference || inference.status === 'level_only');
      const current = isVersion ? (chart.version || '未知') : chart.internalLevelValue;
      const predicted = isVersion ? issue.official_version : manual ? '无法确定' : inference.min === inference.max ?
        inference.min.toFixed(1) : `${inference.min.toFixed(1)}～${inference.max.toFixed(1)}`;
      const comparison = document.createElement('div'); comparison.className = 'audit-compact-values'; card.append(comparison);
      const oldValue = document.createElement('div'); comparison.append(oldValue);
      text(oldValue, 'small', isVersion ? '文件内版本' : '文件内定数'); text(oldValue, 'strong', current);
      text(comparison, 'span', '→').className = 'audit-compact-arrow';
      const newValue = document.createElement('div'); comparison.append(newValue);
      text(newValue, 'small', isVersion ? '官网版本' : '推测定数'); text(newValue, 'strong', predicted);
      const form = document.createElement('form'); form.className = 'audit-compact-actions'; card.append(form);
      let chosenValue = isVersion ? issue.official_version : manual ? '' : inference.min.toFixed(1);
      if (manual) {
        const input = document.createElement('input');
        input.type = 'number'; input.step = '0.1'; input.min = '1'; input.max = '15.9'; input.required = true;
        input.className = 'form-input'; input.placeholder = '手动输入修正定数';
        input.setAttribute('aria-label', `${title} 修正值`);
        input.oninput = () => { chosenValue = input.value; };
        form.append(input);
      } else if (!isVersion && inference.min !== inference.max) {
        const select = document.createElement('select');
        select.className = 'form-input';
        select.setAttribute('aria-label', `${title} 修正值`); select.required = true;
        select.add(new Option('选择区间内的值', ''));
        for (let value = Math.round(inference.min * 10); value <= Math.round(inference.max * 10); value++) {
          select.add(new Option((value / 10).toFixed(1), (value / 10).toFixed(1)));
        }
        chosenValue = '';
        select.onchange = () => { chosenValue = select.value; };
        form.append(select);
      }
      const prompt = text(form, 'span', '是否修改？');
      const yes = document.createElement('button'); yes.type = 'submit'; yes.className = 'btn btn-success btn-icon'; yes.innerHTML = adminIcon('check');
      setAdminIconButtonState(yes, '应用修正');
      const no = document.createElement('button'); no.type = 'button'; no.className = 'btn btn-cancel btn-icon'; no.innerHTML = adminIcon('x');
      setAdminIconButtonState(no, '跳过修正');
      yes.disabled = running || report.stale || !chart.song_id;
      form.append(yes, no);
      no.onclick = () => {
        const skipped = card.classList.toggle('audit-skipped');
        prompt.textContent = skipped ? '已跳过' : '是否修改？';
        yes.disabled = skipped || running || report.stale || !chart.song_id;
        setAdminIconButtonState(no, skipped ? '重新选择' : '跳过修正', false, skipped ? 'refresh' : 'x');
      };
      form.onsubmit = async event => {
        event.preventDefault();
        if (!chosenValue) return;
        yes.disabled = true; no.disabled = true; setAdminIconButtonState(yes, '正在保存修正', true);
        try {
          const data = await postDXDataAudit('/admin/dxdata_audit/correction', {
            revision: report.revision, region, issue_index: index, song_id: chart.song_id,
            difficulty: chart.difficulty, field: isVersion ? 'version' : 'internalLevelValue',
            value: chosenValue
          }, '保存失败');
          dxdataAuditReport = data.report; renderDXDataAudit(); showToast('已修改', 'success');
        } catch (error) {
          showToast(error.message, 'error'); yes.disabled = false; no.disabled = false; setAdminIconButtonState(yes, '应用修正');
        }
      };
    }
  }
  renderAuditPagination(pagination, dxdataAuditPage, pages, page => {
    dxdataAuditPage = page;
    renderDXDataAudit();
  });
}
