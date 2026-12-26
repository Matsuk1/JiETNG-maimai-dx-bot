// The dashboard only uses the administrator's same-origin browser session.
(() => {
  const $ = (selector, root=document) => root.querySelector(selector)
  const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))
  const providers = Object.fromEntries(["line","discord","qq","wechat"].filter(id=>window.JIETNG_ADMIN_CONFIG.providers?.[id]).map(id=>[id,window.JIETNG_ADMIN_CONFIG.providers[id]]))
  const editor = $("#hub-editor")
  const when = value => value ? new Date(value*1000).toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}) : "暂无消息"
  const blank = text => `<div class="hub-empty">${esc(text)}</div>`
  const button = (action,label,cls="") => `<button type="button" data-do="${action}" class="${cls}">${esc(label)}</button>`
  const option = (k,v,current) => `<option value="${esc(k)}" ${k===current?"selected":""}>${esc(v)}</option>`
  const options = (values,current) => Object.entries(values).map(([k,v])=>option(k,v,current)).join("")
  const state = {provider:Object.keys(providers)[0]||"",filter:"pending",scope:"",channel:"",q:"",key:"",offset:0,search:""}
  let host, tab, version=0, rules, reviews, chats=[], threadSeq=0
  const toast=showToast
  async function api(route, data) {
    const config = {cache:"no-store"}
    if (data) Object.assign(config,{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":window.JIETNG_ADMIN_CONFIG.csrfToken},body:JSON.stringify(data)})
    const response=await fetch("/admin/core/"+route,config)
    if (response.status===401) location.replace(location.pathname)
    const json=await response.json().catch(()=>({}))
    if(!response.ok) throw new Error(json.error || "加载失败，请刷新重试")
    return json
  }
  const head = (title,sub,action="")=>`<header><div>${title?"<h2>"+esc(title)+"</h2>":""}<p>${esc(sub)}</p></div>${action}</header>`
  function badge(n) {
    const el=$("#pending-count")
    el.hidden=!n
    el.textContent=n
  }
  const glyph = name => `<svg class="dash-icon" aria-hidden="true" viewBox="0 0 24 24"><use href="#icon-${name}"/></svg>`
  const tool = (action,label,svg) => `<button class="dash-tool" data-do="${action}" type="button" aria-label="${label}" title="${label}">${glyph(svg)}</button>`
  const reload = () => tool("reload","刷新","refresh")
  const tabs = (label,values,field,current) => `<div class="panel-intro"><p>${label}</p><nav>${Object.entries(values).map(([key,name])=>
    `<a href="#${tab}" data-${field}="${key}" ${key===current?'aria-current="page"':""}>${esc(name)}</a>`).join("")}</nav></div>`
  const marks = {
    line:'<path fill="currentColor" d="M20 6C10 6 3 12 3 20c0 6 5 11 13 13l-1 5c7-2 22-10 22-18 0-8-7-14-17-14Z"/><path d="M10 17v6h3m3-6v6m4 0v-6l4 6v-6m6 0h-3v6h3m-3-3h3" stroke="white" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" fill="none"/>',
    discord:'<path fill="currentColor" d="M8 10q4-2 8-2l1 3q3-1 6 0l1-3q4 0 8 2 5 8 5 18-4 3-9 4l-2-4 4-2q-10 4-20 0l4 2-2 4q-5-1-9-4 0-10 5-18Z"/><g fill="white"><ellipse cx="14" cy="20" rx="2.8" ry="3.4"/><ellipse cx="26" cy="20" rx="2.8" ry="3.4"/></g>'
  }
  function platformMark(id) {
    const symbol=marks[id]
    return `<i class="network ${id}" aria-hidden="true">${symbol?`<svg viewBox="0 0 40 40">${symbol}</svg>`:esc(providers[id])}</i>`
  }
  function overview(data) {
    const t=data.totals
    badge(t.pending)
    const stats=[["统一账号",t.accounts,"users"],["开发者",t.developers,"developers"],["OAuth 应用",t.apps,"apps"],["待审核",t.pending,"pending"]]
    const days=data.series||[]
    const peak=Math.max(1,...days.flatMap(d=>[d.incoming,d.replies]))
    const sum=key=>days.reduce((total,d)=>total+d[key],0)
    const date=stamp=>new Date(stamp*1000).toLocaleDateString("zh-CN",{month:"numeric",day:"numeric"})
    const legend=(day)=>`<span>收到 <b>${(day?.incoming??sum("incoming")).toLocaleString()}</b></span><span>回复 <b>${(day?.replies??sum("replies")).toLocaleString()}</b></span>`
    host.innerHTML=`<div class="account-counts">${stats.map(([name,count,go])=>{
      const value=`<small>${name}${go?glyph("next"):""}</small><strong>${count.toLocaleString()}</strong>`
      return go?`<button data-go="${go}">${value}</button>`:`<div>${value}</div>`
    }).join("")}</div>
    <section class="activity-panel">
      <header><h2>消息趋势</h2><span class="period">近 7 天</span>${reload()}</header>
      <div class="volume-legend">${legend()}</div>
      <div class="volume-chart">${days.map((d,i)=>`<button type="button" data-day="${i}" aria-label="截至 ${when(d.end)} 的 24 小时，收到 ${d.incoming}，回复 ${d.replies}">
        <span>${[d.incoming,d.replies].map(n=>`<i style="height:${100*n/peak}%"></i>`).join("")}</span>
        <small>${date(d.end)}</small></button>`).join("")}</div>
    </section>
    <section class="network-panel"><header><h2>接入平台</h2><button data-go="chats" class="all-chats">全部会话 ${glyph("next")}</button></header>
    <div class="network-list">${data.platforms.map(p=>`<div class="network-row">
      <button class="network-main" data-go="chats" data-provider="${p.id}" aria-label="${p.name} 会话">
        ${platformMark(p.id)}<span><b>${p.name}</b><small>${p.chats} 个会话</small></span>
        <span><b>${p.messages-p.replies}</b><small>收到</small></span>
        <span><b>${p.replies}</b><small>回复</small></span>
        <span class="custom-count"><b>${p.overrides}</b><small>自定义命令</small></span>${glyph("next")}
      </button>
      <button class="dash-tool" data-go="rules" data-provider="${p.id}" aria-label="配置 ${p.name}" title="配置 ${p.name}">${glyph("sliders")}</button>
    </div>`).join("")||blank("暂无已接入平台")}</div></section>
    ${data.active?"":blank("尚未启用平台策略和会话记录")}`
    const chart=$(".volume-chart",host)
    const show=d=>{
      $(".volume-legend",host).innerHTML=legend(d)
      $(".period",host).textContent=d?date(d.end)+" · 24 小时":"近 7 天"
      chart.querySelectorAll("button").forEach((el,i)=>el.classList.toggle("picked",days[i]===d))
    }
    chart.querySelectorAll("button").forEach((el,i)=>{
      el.onpointerenter=e=>{if(e.pointerType==="mouse")show(days[i])}
      el.onfocus=()=>show(days[i])
      el.onclick=()=>show(days[i])
    })
    chart.onpointerleave=e=>{if(e.pointerType==="mouse")show()}
    chart.onfocusout=()=>show()
    host.onpointerdown=e=>{if(chart.isConnected&&!chart.contains(e.target))show()}
  }

  function ruleRows(){
    const filter=state.search.toLowerCase()
    const list=rules.commands.filter(c=>[c.key,c.title,c.pattern,...(rules.rules[c.key]?.aliases||[])].join(" ").toLowerCase().includes(filter))
    $("#rule-list").innerHTML=list.map(c=>{
      const r=rules.rules[c.key]||rules.defaults
      const scope=[r.private?"私聊":"",r.group?(r.mention?"群聊需 @":"群聊"):"",r.cooldown? r.cooldown+"s":""].filter(Boolean)
      return `<div class="rule-row">
        <button class="rule-main" aria-expanded="false" aria-controls="rule-${c.key}" data-edit="${c.key}"><b>${esc(c.title)}</b>
        <small>${esc([r.builtin && c.pattern || "",...r.aliases].filter(Boolean).map(x=>r.prefix+x).join(" · ") || "平台事件")}</small></button>
        <small>${esc(scope.join(" / ") || "无可用会话")}</small>
        <input class="hub-switch" type="checkbox" aria-label="启用 ${esc(c.title)}" data-switch="${c.key}" ${r.enabled?"checked":""}>
        <button aria-expanded="false" aria-controls="rule-${c.key}" data-edit="${c.key}" class="expand-rule" aria-label="展开或收起 ${esc(c.title)}"><svg viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></svg></button>
      </div><div id="rule-${c.key}" class="rule-details" hidden></div>`
    }).join("") || blank("没有匹配的命令")
  }
  function policy(data){
    rules=data
    host.innerHTML=tabs("按平台管理命令、触发方式和帮助文案",providers,"channel",state.provider)+
      head("命令配置","仅更改当前平台，保存后对新消息生效",button("test","测试触发","primary"))+
      `<div id="rule-preview" class="paper" hidden></div><input id="rule-search" type="search" placeholder="搜索命令或触发词" value="${esc(state.search)}"><section class="hub-card" id="rule-list"></section>`
    $("#rule-search").oninput=e=>{state.search=e.target.value;ruleRows()}
    ruleRows()
  }
  function modal(title,content){
    editor.innerHTML=`<form>${head(title,providers[state.provider],button("close","关闭"))}${content}<p role="alert"></p></form>`
    editor.showModal()
    return $("form",editor)
  }
  const toggle=(key,title,checked)=>`<label class="toggle">${title}<input type="checkbox" class="hub-switch" name="${key}" ${checked?"checked":""}></label>`
  function test(){
    const box=$("#rule-preview")
    box.hidden=!box.hidden
    if(box.hidden)return
    box.innerHTML=`<form><label>测试消息<input name="text" required maxlength="5000" placeholder="b50"></label>
      ${toggle("private","私聊",true)}${toggle("mentioned","已 @ 机器人",false)}
      <p>仅测试已保存的匹配规则，不执行命令或消耗冷却时间。</p><button class="primary">检查</button><output></output><p role="alert"></p></form>`
    const form=$("form",box)
    form.onsubmit=async e=>{
      e.preventDefault()
      try {
        const x=await api("preview/"+state.provider,{text:form.elements.text.value,private:form.elements.private.checked,mentioned:form.elements.mentioned.checked})
        $("output",form).textContent=x.name ? (x.allowed?"触发 · ":"已阻止 · ")+x.name+"　"+(x.reply||x.text) : "未匹配"
      }catch(err){$("[role=alert]",form).textContent=err.message}
    }
  }
  async function save(key,rule){
    const v=version
    const result=await api("rules/"+state.provider,{revision:rules.revision,rules:{...rules.rules,[key]:rule}})
    if(v!==version)return
    rules=result
    const current=$("#rule-list .rule-details:not([hidden])")
    if(current && (current.id!=="rule-"+key || $('input[data-switch="'+key+'"]').disabled)){
      const el=$('[data-switch="'+key+'"]')
      el.disabled=false
      return
    }
    const previous=$('[data-edit="'+key+'"]').getBoundingClientRect().top
    ruleRows()
    const next=$('[data-edit="'+key+'"]')
    if(previous<60) next.scrollIntoView({block:"center"})
    toast("已保存 "+providers[state.provider]+" 命令设置")
  }
  function edit(key){
    const c=rules.commands.find(x=>x.key===key)
    const r=rules.rules[key]||rules.defaults
    const box=$("#rule-"+key)
    const closing=!box.hidden
    for(const panel of document.querySelectorAll(".rule-details:not([hidden])")){
      panel.hidden=true
      panel.replaceChildren()
    }
    for(const el of document.querySelectorAll("[data-edit]"))el.setAttribute("aria-expanded",String(!closing && el.dataset.edit===key))

    if(closing)return
    box.hidden=false
    box.innerHTML=`<form><div class="toggle-grid">${[["private","允许私聊"],["group","允许群聊"],["mention","群聊需 @"]].map(([k,t])=>toggle(k,t,r[k])).join("")}</div>
      ${c.pattern?`${toggle("builtin","保留默认触发方式",r.builtin)}
        <p>默认格式　<code>${esc(c.pattern)}</code></p>
        <label>文字命令前缀<input name="prefix" maxlength="8" value="${esc(r.prefix)}" placeholder="留空或填写 /、! 等"></label>
        <label>自定义触发词<textarea name="aliases" rows="3" placeholder="每行一个，最多 12 个">${esc(r.aliases.join("\n"))}</textarea></label>
        <small>${c.pattern.includes("{arg}")?"用 {arg} 接收参数，例如「查 {arg}」或「{arg} 的成绩」。":"填写完整的替代命令。"}</small>`:""}
      <label>每人冷却时间（秒）<input type="number" min="0" max="3600" name="cooldown" value="${r.cooldown}" required></label>
      <label>帮助文案<select id="help-lang">${options({zh:"简体中文","zh-tw":"繁體中文",ja:"日本語",ko:"한국어",en:"English"},"zh")}</select></label>
      <textarea id="help-content" maxlength="1600" rows="4" placeholder="留空时使用简中或内置帮助">${esc(r.help.zh)}</textarea>
      <footer>${button("reset","恢复默认")}<button class="primary">保存设置</button></footer><p role="alert"></p></form>`
    const form=$("form",box)
    const row=box.previousElementSibling
    if(row.getBoundingClientRect().top>innerHeight*.45 || row.getBoundingClientRect().top<58)row.scrollIntoView({block:"start"})
    let locale="zh"
    const copy={...r.help}
    const content=$("#help-content")
    $("#help-lang").onchange=e=>{copy[locale]=content.value;locale=e.target.value;content.value=copy[locale]||""}
    const commit=async value=>{
      try {await save(key,value)}catch(err){$("[role=alert]",form).textContent=err.message}
    }
    $('[data-do="reset"]',form).onclick=()=>commit(rules.defaults)
    form.onsubmit=e=>{
      e.preventDefault()
      copy[locale]=content.value
      const rule={...r,enabled:rules.rules[key]?.enabled??rules.defaults.enabled,help:Object.fromEntries(Object.entries(copy).filter(([,v])=>v.trim()))}
      for(const field of form.querySelectorAll("input[type=checkbox]")) rule[field.name]=field.checked
      rule.cooldown=Number(form.elements.cooldown.value)
      if(c.pattern){
        rule.prefix=form.elements.prefix.value
        rule.aliases=form.elements.aliases.value.split("\n").map(x=>x.trim()).filter(Boolean)
      }
      commit(rule)
    }
  }
  function approvals(data){
    reviews=data
    badge(data.items.filter(i=>i.status==="pending").length)
    const list=data[state.filter]||data.items.filter(i=>i.status===state.filter)
    host.innerHTML=tabs("管理开发者资格与应用写入权限",{pending:"待审核",developers:"开发者",apps:"应用",approved:"已通过",rejected:"未通过"},"filter",state.filter)+
    head(({developers:"开发者",apps:"OAuth 应用"})[state.filter]||"申请记录",list.length+" 条",reload())
    if(state.filter==="developers"||state.filter==="apps"){
      const developer=state.filter==="developers"
      host.insertAdjacentHTML("beforeend", list.map(x=>`<section class="hub-card request">
        ${head(x.name||x.handle||"开发者 · "+x.account.slice(0,8),x.account,developer?`<small>${Number(x.apps)} 个应用</small>`:"")}
        ${developer?`<small>加入时间　${new Date(x.created*1000).toLocaleString("zh-CN")}</small>
          ${x.purpose?`<p>${esc(x.purpose)}</p>`:""}`:
          `<dl><dt>应用 ID</dt><dd>${esc(x.client)}</dd><dt>回调地址</dt><dd>${esc(x.uri)}</dd></dl>`}
      </section>`).join("")||blank(developer?"暂无开发者":"暂无 OAuth 应用"))
      return
    }
    host.insertAdjacentHTML("beforeend",
    (list.map(x=>`<section class="hub-card request">${head(x.name||x.handle||"开发者申请",x.account,`<small>${when(x.created)}</small>`)}
       <b>${esc(x.capability||"开发者资格")}</b> ${x.uri?`<code>${esc(x.uri)}</code>`:""}
       <p>${esc(x.purpose)}</p>
       ${state.filter==="pending"?`<footer data-review="${data.items.indexOf(x)}">${button("rejected","拒绝")}${button("approved","批准","primary")}</footer>`:""}</section>`).join("")||blank("此分类暂无申请")))
  }
  function icon(url,name,group=false){
    return `<i class="avatar ${group?"group":""}">${esc(Array.from(name)[0]||"·")}${url?`<img src="${esc(url)}" alt="" referrerpolicy="no-referrer" loading="lazy">`:""}</i>`
  }
  const types={attachment:"附件",image:"图片",sticker:"贴图",audio:"语音",video:"视频",file:"文件",location:"位置",flex:"卡片",export:"导出文件",account:"账号操作",message:"消息"}
  const messageLabel=text=>String(text||"").replace(/\[(\w+)\]/g,(match,k)=>types[k]?"["+types[k]+"]":match)
  const clock=new Intl.DateTimeFormat("zh-CN",{hour:"2-digit",minute:"2-digit",hourCycle:"h23"})
  const calendar=new Intl.DateTimeFormat("zh-CN",{month:"long",day:"numeric",weekday:"short"})
  function bubble(m,key){
    const date=new Date(m.created*1000)
    const sender=m.outgoing?"JiETNG":m.sender
    return `<article class="bubble${m.outgoing?" out":""}" data-day="${date.toDateString()}">
      ${icon(m.outgoing?"/static/pics/logo.png":m.avatar,sender)}
      <div class="message-content">
        <div class="message-meta"><b dir="auto">${esc(sender)}</b><time datetime="${date.toISOString()}" title="${when(m.created)}">${clock.format(date)}</time></div>
        ${messageHtml(m,key)}
      </div></article>`
  }
  function messageHtml(m,key){
    const previews=m.previews||[]
    const text=messageLabel(m.body).replace(/\[图片\]/g,()=>previews.length?"":"图片 · 无可用预览").trim()
    return (text?`<p dir="auto">${esc(text)}</p>`:"")+previews.map(slot=>
      `<button class="visual" aria-label="放大图片"><img src="/admin/core/chats/${encodeURIComponent(key)}/${Number(m.id)}/${Number(slot)}" alt="图片暂不可用" loading="lazy"></button>`).join("")
  }
  function chatLabel(c){
    const parts=c.provider==="discord"&&c.scope==="group"?c.title.split(" · #"):[c.title]
    return `<span class="chat-title"><b>${esc(parts[0])}</b><time>${when(c.created)}</time></span>
      <small>${esc(messageLabel(c.preview))}</small><em>${esc(providers[c.provider])} · ${parts.length>1?"#"+esc(parts.slice(1).join(" · #")):c.scope==="user"?"私聊":"群聊"}</em>`
  }
  async function thread(key,before=null){
    const n=++threadSeq
    const item=chats.find(x=>x.key===key)
    if(!item)return
    state.key=key
    const view=$("#hub-thread")
    if(!before){
      view.innerHTML=`<header>${tool("back","返回会话","back")}<b>${esc(item.title)}</b>${tool("refresh","刷新","refresh")}</header><div class="transcript" aria-label="会话消息">${blank("加载中…")}</div>`
      host.classList.add("reading")
      host.querySelectorAll("[data-key]").forEach(el=>el.setAttribute("aria-pressed",el.dataset.key===key))
    }
    let x
    try {x=await api("chats/"+encodeURIComponent(key)+(before?"?before="+before:""))}
    catch(err){
      if(n!==threadSeq||!view.isConnected)return
      if(before) toast(err.message)
      else $(".transcript",view).innerHTML=blank(err.message)
      return
    }
    if(n!==threadSeq||!view.isConnected)return
    const body=$(".transcript",view)
    const anchor=before && $(".bubble",body)
    const top=anchor && anchor.getBoundingClientRect().top
    const earlier=x.more && x.messages.length?`<button data-before="${Number(x.messages[0].id)}">更早的消息</button>`:""
    if(before){
      $("[data-before]",body)?.remove()
      $(".day-marker",body)?.remove()
    }else body.replaceChildren()
    body.insertAdjacentHTML("afterbegin",earlier+x.messages.map(m=>bubble(m,key)).join(""))
    // Rebuild the join between pages so a day is labelled only once.
    let previous
    for(const row of body.querySelectorAll(".bubble")){
      if(row.dataset.day!==previous && !row.previousElementSibling?.matches(".day-marker")){
        const marker=document.createElement("div")
        marker.className="day-marker"
        marker.textContent=calendar.format(new Date($("time",row).dateTime))
        row.before(marker)
      }
      previous=row.dataset.day
    }
    if(!$(".bubble",body))body.innerHTML=blank("暂无消息")
    if(anchor)body.scrollTop+=anchor.getBoundingClientRect().top-top
    else body.scrollTop=body.scrollHeight
    // Keep the latest message in view as lazy previews acquire their natural size.
    let pinned=!anchor
    body.onscroll=()=>{pinned=body.scrollHeight-body.scrollTop-body.clientHeight<24}
    body.querySelectorAll(".visual img").forEach(img=>{
      img.onload=()=>{if(pinned)body.scrollTop=body.scrollHeight}
    })
  }
  function inbox(data){
    chats=data.chats
    host.classList.remove("reading")
    host.innerHTML=`<form class="hub-filters">
       <label class="find-field">${glyph("search")}<input name="q" type="search" maxlength="80" value="${esc(state.q)}" placeholder="搜索近 7 天的会话、成员或消息" aria-label="搜索会话"></label>
       <select aria-label="平台" name="channel">${options({"":"全部平台",...providers},state.channel)}</select>
       <select aria-label="类型" name="scope">${options({"":"全部类型",user:"私聊",group:"群聊",room:"多人会话"},state.scope)}</select>
       <button type="submit" title="查询" aria-label="查询" class="dash-tool">${glyph("refresh")}</button></form>
      <div class="inbox hub-card"><div class="chat-list">${chats.map(c=>
        `<button data-key="${esc(c.key)}">${icon(c.picture,c.title,c.scope!=="user")}<span>
          ${chatLabel(c)}</span></button>`).join("")||blank("暂无匹配会话")}
        <footer>${state.offset?button("prev","上一页"):""}${data.more?button("next","下一页"):""}</footer></div>
       <section id="hub-thread">${blank("选择会话查看消息")}</section></div>`
    const form=$(".hub-filters")
    form.onchange=e=>{if(e.target.tagName==="SELECT")form.requestSubmit()}
    form.onsubmit=e=>{
      e.preventDefault()
      clearTimeout(searchTimer)
      restoreSearch=document.activeElement===form.elements.q
      Object.assign(state,Object.fromEntries(new FormData(form)),{offset:0,key:""})
      load()
    }
    form.elements.q.oninput=e=>{
      clearTimeout(searchTimer)
      version++
      if(!e.isComposing) searchTimer=setTimeout(()=>{if(form.isConnected) form.requestSubmit()},350)
    }
    if(restoreSearch){form.elements.q.focus({preventScroll:true});restoreSearch=false}
    if(innerWidth<=800)return
    if(chats.some(x=>x.key===state.key))thread(state.key).catch(e=>toast(e.message))
    else if(chats.length && innerWidth>800)thread(chats[0].key).catch(e=>toast(e.message))
  }
  async function load(){
    const n=++version
    const query=new URLSearchParams({provider:state.channel,scope:state.scope,q:state.q,offset:state.offset})
    const route={core:"overview",chats:"chats?"+query,rules:"rules/"+state.provider,reviews:"reviews"}[tab]
    if(!route)return
    host=$("#"+tab+"-tab")
    if(!state.provider && ["rules","chats"].includes(tab)){host.innerHTML=blank("暂无已接入平台");return}
    host.setAttribute("aria-busy","true")
    try{
      const data=await api(route)
      if(n===version) ({core:overview,rules:policy,reviews:approvals,chats:inbox})[tab](data)
    }catch(err){
      if(n===version)host.innerHTML=blank(err.message)+button("reload","重试")
    }finally{if(n===version)host.removeAttribute("aria-busy")}
  }
  let listY=0,searchTimer,restoreSearch=false
  window.restoreInbox=()=>{
    if(location.hash!=="#chats"||tab!=="chats"||history.state?.inThread||!host.classList.contains("reading")||innerWidth>800)return false
    host.classList.remove("reading")
    host.querySelectorAll("[data-key]").forEach(el=>el.removeAttribute("aria-pressed"))
    state.key=""
    threadSeq++
    window.scrollTo(0,listY)
    return true
  }
  window.openCoreTab=(name,filter)=>{
    if(name==="reviews")state.filter=["developers","apps","approved","rejected"].includes(filter)?filter:"pending"
    clearTimeout(searchTimer)
    if(host){host.onpointerdown=null;host.classList.remove("reading");host.replaceChildren()}
    tab=name;threadSeq++;load()
  }
  document.addEventListener("error",e=>{if(e.target.matches?.(".avatar img"))e.target.remove()
    if(e.target.matches?.(".bubble .visual img")){
      const fallback=document.createElement("p")
      fallback.textContent="图片暂不可用"
      e.target.parentElement.replaceWith(fallback)
    }},true)
  document.addEventListener("change",async e=>{
    const el=e.target
    if(!el.dataset.switch)return
    const key=el.dataset.switch
    el.disabled=true
    try{await save(key,{...(rules.rules[key]||rules.defaults),enabled:el.checked})}
    catch(err){el.checked=!el.checked;el.disabled=false;toast(err.message)}
  })
  document.addEventListener("click",async e=>{
    const el=e.target.closest(".hub button,.hub .panel-intro a")
    if(el?.tagName==="A")e.preventDefault()
    if(!el)return
    const {go,provider,channel,edit:key,filter,do:action,before}=el.dataset
    try{
      if(el.matches(".visual"))showImage(el.querySelector("img").src)
      if(go){
        if(go==="chats"&&!provider)Object.assign(state,{channel:"",scope:"",q:"",offset:0,key:""})
        if(provider)Object.assign(state,{channel:provider,provider,offset:0,key:"",scope:"",q:"",search:""})
        switchTab(["developers","apps","pending"].includes(go)?"reviews/"+go:go)
      }
      if(channel){state.provider=channel;state.search="";load()}
      if(filter){state.filter=filter;history.replaceState(null,"","#reviews/"+filter);approvals(reviews)}
      if(key)edit(key)
      if(el.dataset.key){
        if(innerWidth<=800){
          listY=scrollY
          history.pushState({inThread:true},"","#chats")
          window.scrollTo(0,0)
        }
        await thread(el.dataset.key)
      }
      if(before)await thread(state.key,before)
      if(action==="back"){if(history.state?.inThread)history.back();else window.restoreInbox()}
      if(action==="refresh")await thread(state.key)
      if(action==="reload")load()
      if(action==="close")editor.close()
      if(action==="test")test()
      if(["next","prev"].includes(action)){state.offset+=action==="next"?50:-50;state.key="";load()}
      if(action==="approved"||action==="rejected"){
        const x=reviews.items[Number(el.closest("footer").dataset.review)]
        const form=modal(action==="approved"?"确认批准申请？":"确认拒绝申请？",
          `<strong>${esc(x.name||x.handle||x.account)}</strong><p>${esc(x.capability||"开发者资格")}</p><p>${esc(x.purpose)}</p><button class="primary">确认</button>`)
        $("header p",form).textContent=x.account
        form.onsubmit=async event=>{
          event.preventDefault()
          try{
            await api("reviews",{kind:x.kind,account:x.account,revision:x.revision,decision:action,client:x.client,capability:x.capability})
            editor.close()
            load()
          }catch(err){$("[role=alert]",form).textContent=err.message}
        }
      }
    }catch(err){toast(err.message)}
  })
})()
