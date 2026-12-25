/* global loadBackgrounds, loadBackups, loadDXDataStatus */
/* global loadNotices, loadTipAds, loadUsers, refreshNotifications, scrollLogsToBottom */
/* global setRawLogs */

const adminPageTitles = {
  core:'控制台', rules:'命令与帮助', chats:'会话记录', reviews:'开发者审核',
  stats: '运行状态',
  operations: '任务与日志',
  users: '用户管理',
  content: '公告',
  tipad: '提示与推广',
  dxdata: '曲库数据',
  backups: '数据备份',
  backgrounds: '素材管理',
};

const adminTabGroups = {
  core:['core'], rules:['rules'], chats:['chats'], reviews:['reviews'],
  stats: ['stats'],
  operations: ['operations'],
  users: ['users'],
  content: ['notices'],
  tipad: ['tipad'],
  dxdata: ['dxdata'],
  backups: ['backups'],
  backgrounds: ['backgrounds'],
};

function normalizeAdminTab(tabName) {
  if (tabName === 'logs' || tabName === 'notifications') return 'operations';
  if (tabName === 'notices') return 'content';
  if (tabName === 'maintenance') return 'dxdata';
  return tabName || 'core';
}

function activateAdminTab(tabName, tabButton) {
  const panes = adminTabGroups[tabName] || [tabName];
  document.querySelectorAll('.tab-content').forEach(tab => {
    tab.classList.remove('active');tab.removeAttribute('aria-current');
  });
  document.querySelectorAll('.tab').forEach(tab => {
    tab.classList.remove('active');tab.removeAttribute('aria-current');
  });
  panes.forEach(pane => {
    document.getElementById(pane + '-tab')?.classList.add('active');
  });
  const activeButton = tabButton || document.querySelector('.tab[data-tab="' + tabName + '"]');
  if (activeButton) activeButton.setAttribute('aria-current','page');
  document.title = adminPageTitles[tabName] + ' · JiETNG';
  const pageTitle = document.getElementById('admin-page-title');
  if (pageTitle) pageTitle.textContent = adminPageTitles[tabName] || 'Admin Console';
}

function loadAdminTabData(tabName,filter) {
  window.openCoreTab?.(tabName,filter)
  if (tabName === 'operations') {
    refreshNotifications();
    openToolSection(document.querySelector('#operations-tab [data-section][aria-pressed=true]'));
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
  }
  if (tabName === 'backups') {
    loadBackups();
  }
  if (tabName === 'backgrounds') {
    loadBackgrounds();
  }
}

function menu(open) {
  document.body.classList.toggle('menu-open',open)
  document.querySelector('.desk-toggle').setAttribute('aria-expanded',String(open))
  document.querySelector('.desk-mask').hidden=!open
}
function switchTab(name, button, push=true) {
  const [base,filter]=name.split("/")
  const key=normalizeAdminTab(base)
  const tab=Object.hasOwn(adminTabGroups,key)?key:'core'
  menu(false)
  activateAdminTab(tab,button)
  if(["logs","notifications"].includes(name)){
    document.querySelectorAll("#operations-tab [data-section]").forEach(el=>el.setAttribute("aria-pressed",String(el.dataset.section===(name==="logs"?"logs":"events"))))
  }
  const hash='#'+tab+(tab==='reviews'&&filter?'/'+filter:'')
  if(push && location.hash!==hash) history.pushState(null,'',hash)
  localStorage.setItem('admin_active_tab',tab)
  window.scrollTo(0,0)
  loadAdminTabData(tab,filter)
}
window.addEventListener('DOMContentLoaded',()=>{
  const toggle=document.querySelector('.desk-toggle')
  toggle.onclick=()=>menu(toggle.getAttribute('aria-expanded')!=='true')
  document.querySelector('.desk-mask').onclick=()=>menu(false)
  document.addEventListener('keydown',e=>{if(e.key==='Escape')menu(false)})
  document.querySelectorAll('.desk-side [data-tab]').forEach(link=>{
    link.onclick=e=>{e.preventDefault();switchTab(link.dataset.tab,link)}
  })
  const open=()=>switchTab(location.hash.slice(1)||'core',null,false)
  window.addEventListener('popstate',()=>{if(!window.restoreInbox?.())open()})
  const logs=document.getElementById('log-viewer')
  if(logs?.textContent)setRawLogs(logs.textContent)
  open()
})
let toastTimer
function showToast(message,type) {
  const notice=document.getElementById("hub-note")
  notice.textContent=message
  notice.hidden=false
  notice.classList.toggle("error",type==="error"||String(message).startsWith("✗"))
  clearTimeout(toastTimer)
  toastTimer=setTimeout(()=>notice.hidden=true,3200)
}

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

function confirmAction(title, detail, accept="确认删除", danger=true) {
  const dialog=document.getElementById("decision")
  if(dialog.open)return Promise.resolve(false)
  dialog.querySelector("h2").textContent=title
  dialog.querySelector("p").textContent=detail
  const button=dialog.querySelector("[value=yes]")
  button.textContent=accept
  button.className="act "+(danger?"danger":"primary")
  dialog.returnValue=""
  return new Promise(resolve=>{
    dialog.onclose=()=>resolve(dialog.returnValue==="yes")
    dialog.showModal()
  })
}

function showImage(src) {
  const dialog=document.getElementById("lightbox")
  const image=dialog.querySelector("img")
  image.src=src
  dialog.onclose=()=>image.removeAttribute("src")
  dialog.onclick=e=>{if(e.target===dialog)dialog.close()}
  dialog.showModal()
}

function filterCollection(id,button){
  const list=document.getElementById(id)
  const pane=list.closest(".tab-content")
  if(button)pane.querySelectorAll("[data-value]").forEach(el=>el.setAttribute("aria-pressed",String(el===button)))
  const query=pane.querySelector("[type=search]").value.toLowerCase().trim()
  const value=pane.querySelector("[data-value][aria-pressed=true]")?.dataset.value ??
    (id==="admin-bg-grid"?pane.querySelector("select").value:"")
  let count=0
  for(const row of list.querySelectorAll("[data-kind]")){
    row.hidden=Boolean((value&&row.dataset.kind!==value) || !row.textContent.toLowerCase().includes(query))
    if(!row.hidden)count++
  }
  const empty=list.querySelector(".empty-state")
  if(empty)empty.hidden=count>0
}

function facts(entries){
  return entries.map(([label,n])=>`<div><small>${escapeHtml(label)}</small><b>${escapeHtml(n??"—")}</b></div>`).join("")
}

function openToolSection(el) {
  const page=el.closest(".tab-content")
  page.querySelectorAll("[data-section]").forEach(btn=>btn.setAttribute("aria-pressed",String(btn===el)))
  page.querySelectorAll("[data-view]").forEach(view=>view.hidden=view.dataset.view!==el.dataset.section)
  if(el.dataset.section==="logs")refreshLogs()
  if(el.dataset.section==="tasks")loadTasks()
  if(el.dataset.section==="events")refreshNotifications()
}
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&!document.querySelector("dialog[open]"))document.querySelector(".modal.show")?.classList.remove("show")
})
document.addEventListener("click", e=>{
  for(const el of document.querySelectorAll(".manage-menu[open]"))if(!el.querySelector("summary").contains(e.target))el.open=false
})
