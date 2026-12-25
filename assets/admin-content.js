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
        showToast('✗ 公告加载失败: ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}

function editLocale(form, language) {
  form.querySelectorAll('[data-language]').forEach(field=>field.hidden=field.dataset.language!==language)
}

function openComposer(id) {
  const modal=document.getElementById(id)
  const select=modal.querySelector('[aria-label="编辑语言"]')
  const first=[...modal.querySelectorAll("textarea")].find(el=>el.value.trim())
  select.value=first?.dataset.language||defaultLanguage
  if(!select.value)select.selectedIndex=0
  editLocale(select.form,select.value)
  modal.classList.add("show")
  modal.querySelector(".modal-content").scrollTop=0
}

function displayNotices(items){ renderMessages(items||[],true) }
function displayTipAds(items){ renderMessages(items||[],false) }

function renderMessages(items, notice) {
  const id=notice?"notices-list":"tipadList"
  const host=document.getElementById(id)
  host.innerHTML=items.map(item=>{
    const body=notice?item.content:item.text
    const content=typeof body==="string"?{[defaultLanguage]:body}:body||{}
    const available=languageOptions.filter(lang=>content[lang.code])
    const draft=item.status==="draft"
    const live=notice?!draft:item.enabled
    const label=notice?(draft?"草稿":"已发布"):(item.enabled?"启用中":"已停用")
    const kind=notice?(draft?"draft":"published"):item.type
    const selected=available.find(l=>l.code===defaultLanguage)||available[0]
    const entry="this.closest('article').dataset.id"
    return `<article class="entry" data-kind="${escapeHtml(kind)}" data-id="${escapeHtml(item.id)}">
      <div class="entry-meta">
        ${notice?"":`<b>${item.type==="ad"?"推广":"提示"}</b>`}
        <span class="tag ${live?"live":""}">${label}</span>
        ${item.voting_enabled?"<small>投票</small>":""}
        <time>${escapeHtml(item.date||item.created_at||"")}</time>
      </div>
      <p>${escapeHtml(content[selected?.code]||"暂无正文")}</p>
      <details><summary>${available.length} 种语言${item.button?" · 含按钮":""}</summary>
        <dl>${available.map(lang=>`<dt>${escapeHtml(lang.label)}</dt><dd>${escapeHtml(content[lang.code])}</dd>`).join("")}
          ${item.button?`<dt>${item.button.type==="uri"?"链接":"消息"}</dt><dd>${escapeHtml(item.button.value||"")}</dd>`:""}
          <dt>编号</dt><dd>${escapeHtml(item.id)}</dd>
        </dl>
      </details>
      <div class="row-actions">
        ${notice?`<button class="act" onclick="${draft?"publishDraft":"showNoticeStats"}(${entry})">${adminIcon(draft?"send":"chart")}${draft?"发布":"统计"}</button>`:""}
        <button class="act" onclick="${notice?"editNotice":"editTipAd"}(${entry})">${adminIcon("edit")}编辑</button>
        <button class="quiet danger" title="删除" aria-label="删除" onclick="${notice?"deleteNoticeConfirm":"deleteTipAd"}(${entry})">${adminIcon("trash")}</button>
      </div>
    </article>`
  }).join("")+'<div class="empty-state">暂无匹配内容</div>'
  filterCollection(id)
}

function toggleNoticeButtonFields() {
  const hasButton = document.getElementById('notice-has-button').checked;
  document.getElementById('noticeButtonFields').style.display = hasButton ? 'block' : 'none';
}

function showCreateNoticeModal() {
  document.getElementById('notice-modal-title').textContent = '新建公告';
  document.getElementById('notice-id').value = '';
  setLocalizedValues('.notice-content-input');
  document.getElementById('notice-voting-enabled').checked = false;
  document.getElementById('notice-status').value = 'draft';
  document.getElementById('notice-has-button').checked = false;
  document.getElementById('noticeButtonFields').style.display = 'none';
  document.getElementById('notice-button-type').value = 'uri';
  setLocalizedValues('.notice-button-label-input');
  document.getElementById('notice-button-value').value = '';
  setAdminIconButtonState(document.getElementById('notice-save-btn'), '保存公告', false, 'check');
  openComposer('noticeModal');
}

function editNotice(noticeId) {
  fetch('/admin/get_notices')
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        const notice = data.notices.find(n => n.id === noticeId);
        if (notice) {
          document.getElementById('notice-modal-title').textContent = '编辑公告';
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

          setAdminIconButtonState(document.getElementById('notice-save-btn'), '保存公告', false, 'check');
          openComposer('noticeModal');
        }
      }
    });
}

async function saveNotice(event) {
  event.preventDefault();

  const noticeId = document.getElementById('notice-id').value;
  const content = localizedValues('.notice-content-input');
  const votingEnabled = document.getElementById('notice-voting-enabled').checked;
  const status = document.getElementById('notice-status').value;

  // Validate at least one language
  if (!Object.values(content).some(Boolean)) {
    showToast('✗ 请至少填写一种语言的正文');
    return;
  }

  if (status==="published" && !await confirmAction("确认发布？","保存后所有用户均可看到此公告。","发布",false))return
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
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify(payload)
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      showToast('公告已保存');
      closeNoticeModal();
      loadNotices();
    } else {
      showToast('✗ ' + data.message);
    }
    btn.disabled = false;
    setAdminIconButtonState(btn, isUpdate ? '保存公告' : '保存公告');
  })
  .catch(err => {
    showToast('✗ 网络错误 ' + err);
    btn.disabled = false;
    setAdminIconButtonState(btn, isUpdate ? '保存公告' : '保存公告');
  });
}

async function deleteNoticeConfirm(noticeId) {
  if (!await confirmAction("删除公告？", "公告 "+noticeId+" 将被永久删除。")) {
    return;
  }

  fetch('/admin/delete_notice', {
    method: 'POST',
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({notice_id: noticeId})
  })
  .then(res => res.json())
  .then(data => {
    if (data.success) {
      showToast('✓ 公告已删除');
      loadNotices();
    } else {
      showToast('✗ ' + data.message);
    }
  })
  .catch(err => {
    showToast('✗ 网络错误 ' + err);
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
        showToast('✗ 统计加载失败');
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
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

  container.innerHTML=`<div class="facts">${facts([["阅读率",stats.read_percentage+"%"],["已读 / 总人数",stats.read_count+" / "+stats.total_users],["参与率",stats.vote_percentage+"%"]])}</div>
    <dl><dt>支持</dt><dd>${Number(stats.support_count)} · ${supportPct}%</dd><dt>反对</dt><dd>${Number(stats.oppose_count)} · ${opposePct}%</dd><dt>未投票</dt><dd>${Number(stats.no_vote_count)}</dd></dl>`
}

function closeStatsModal() {
  document.getElementById('noticeStatsModal').classList.remove('show');
}

async function publishDraft(noticeId) {
  if (!await confirmAction("发布公告？","所有用户将收到这条公告。","确认发布",false)) {
    return;
  }

  fetch('/admin/publish_notice', {
    method: 'POST',
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({notice_id: noticeId})
  })
    .then(res => res.json())
    .then(data => {
      if (data.success) {
        showToast('✓ 公告已发布');
        loadNotices();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}

// Close modals when clicking outside
window.addEventListener('click', function(event) {
  const noticeModal = document.getElementById('noticeModal');
  if (event.target === noticeModal) {
    closeNoticeModal();
  }
});

function loadTipAds() {
  fetch('/admin/tip_ads')
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        displayTipAds(data.tip_ads);
      } else {
        showToast('✗ 提示与推广加载失败');
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}

function showCreateTipAdForm() {
  document.getElementById('tipadFormTitle').textContent = '新建内容';
  document.getElementById('tipadForm').reset();
  document.getElementById('tipad_id').value = '';
  document.getElementById('tipad_enabled').checked = true;
  document.getElementById('tipad_has_button').checked = false;
  document.getElementById('buttonFields').style.display = 'none';
  openComposer('tipadFormModal');
}

function editTipAd(tipAdId) {
  fetch(`/admin/tip_ads/${tipAdId}`)
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        const tipad = data.tip_ad;
        if (tipad) {
          document.getElementById('tipadFormTitle').textContent = '编辑内容';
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

          openComposer('tipadFormModal');
        }
      }
    })
    .catch(err => {
      showToast('✗ 内容加载失败: ' + err);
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
    showToast('✗ 请至少填写一种语言的正文');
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
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify(data)
  })
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        showToast('✓ 内容已保存');
        closeTipAdForm();
        loadTipAds();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}

async function deleteTipAd(tipAdId) {
  if (!await confirmAction("删除内容？", "删除后无法恢复。")) {
    return;
  }

  fetch(`/admin/tip_ads/${tipAdId}`, {
    method: 'DELETE',
    headers: {'Content-Type': 'application/json','X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken},
    body: JSON.stringify({id: tipAdId})
  })
    .then(response => response.json())
    .then(data => {
      if (data.success) {
        showToast('✓ 内容已删除');
        loadTipAds();
      } else {
        showToast('✗ ' + data.message);
      }
    })
    .catch(err => {
      showToast('✗ 网络错误 ' + err);
    });
}
