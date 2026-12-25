/* global escapeHtml, facts, showToast */
let catalogTimer, catalogRequest = 0

async function loadDXDataStatus(start=false) {
  const id=++catalogRequest
  clearTimeout(catalogTimer)
  const btn=document.getElementById('update-dxdata-btn')
  const note=document.getElementById('catalog-progress')
  const host=document.getElementById('dxdata-status-container')
  btn.disabled=true
  if(start) note.textContent="正在提交更新…"
  try {
    if(start){
      const res=await fetch('/admin/update_dxdata',{
        method:'POST',headers:{'X-CSRFToken':window.JIETNG_ADMIN_CONFIG.csrfToken}
      })
      if(!res.ok && res.status!==409) throw new Error()
    }
    const res=await fetch('/admin/dxdata_status',{cache:'no-store'})
    if(!res.ok) throw new Error()
    const data=await res.json()
    if(id!==catalogRequest) return
    const {status,message,finished_at}=data.update||{}
    const running=status==='running'
    btn.disabled=running
    btn.textContent=running?'更新中…':'更新曲库'
    note.textContent=(finished_at?new Date(finished_at).toLocaleString('zh-CN')+' · ':'')+(message||'')
    note.hidden=!note.textContent
    if(!running||!host.childElementCount) displayDXDataStatus(data)
    if(running) catalogTimer=setTimeout(()=>{
      if(document.getElementById('dxdata-tab').classList.contains('active')) loadDXDataStatus()
    },2500)
  } catch {
    if(id!==catalogRequest) return
    btn.disabled=false
    btn.textContent='更新曲库'
    note.hidden=false
    note.textContent="无法获取更新状态，请刷新后重试"
  }
}
function updateDXData(){return loadDXDataStatus(true)}

function displayDXDataStatus(data){
  const {songs,sheets}=data
  const host=document.getElementById("dxdata-status-container")
  const group=(label,items)=>`<section class="block"><h3>${label}</h3>
    ${items.map(([name,n])=>`<div class="volume-row"><span>${name}</span><meter min="0" max="${Math.max(1,...items.map(i=>Number(i[1])))}" value="${Number(n)}"></meter><b>${Number(n).toLocaleString()}</b></div>`).join("")}</section>`
  host.innerHTML=`<div class="facts">${facts([["曲目",songs.total],["谱面",sheets.total],["版本",data.versions]])}</div>
    <div class="two-up">${group("曲目分类",[["标准",songs.std],["DX",songs.dx],["宴",songs.utage]])}
    ${group("区服谱面",[["日服",sheets.jp],["国际服",sheets.intl]])}</div>
    <details class="block"><summary>版本列表</summary><ol>${(data.version_names||[]).map(v=>`<li>${escapeHtml(v)}</li>`).join("")}</ol></details>`
}
