// Keep the origin page mounted, including its live filters, scroll and focus.
const scoreSheets = (() => {
  let active, pending, refreshList
  const headers = {"X-JiETNG-Fragment":"score"}
  const quiet = () => matchMedia("(prefers-reduced-motion: reduce)").matches

  function fit(panel) {
    const grid = panel.querySelector(".rec-grid-detail")
    const resize = () => {
      grid.style.setProperty("--rec-row-scale", String(grid.clientWidth / 848))
      const focus = grid.querySelector("[data-focus]")
      const body = panel.querySelector(".rec-sheet-body")
      if (focus && body.scrollHeight > body.clientHeight) {
        const row = focus.getBoundingClientRect()
        body.scrollTop += row.top - body.getBoundingClientRect().top - (body.clientHeight-row.height)/2
      }
    }
    resize()
    if (!window.ResizeObserver) return
    let width = grid.clientWidth
    const observer = new ResizeObserver(() => {
      if (width !== grid.clientWidth) { width = grid.clientWidth; resize() }
    })
    observer.observe(grid)
    return () => observer.disconnect()
  }

  async function load(url, init) {
    const response = await fetch(url, {headers, ...init})
    if (response.redirected || response.status === 401) {
      location.replace("/login")
      return
    }
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new Error(data.error || "")
    }
    return new DOMParser().parseFromString(await response.text(), "text/html").querySelector(".score-panel")
  }

  async function open(url, trigger, restoring=false) {
    if (active) return
    pending?.abort()
    const controller = pending = new AbortController()
    trigger?.setAttribute("aria-busy","true")
    try {
      const panel = await load(url, {signal:controller.signal})
      if (!panel || controller.signal.aborted || (trigger && !trigger.isConnected)) return
      const dialog = document.createElement("dialog")
      dialog.className = "rec-layer rec-sheet rec-song-sheet"
      dialog.setAttribute("aria-labelledby","score-title")
      dialog.append(panel)
      document.body.append(dialog)
      const frame = active = {dialog, trigger, origin:location.href, changed:false}
      if (!restoring) {
        history.replaceState({...history.state,scrollY}, "", location.href)
        history.pushState({scoreURL:url}, "", location.href)
      }
      dialog.addEventListener("cancel", e => { e.preventDefault(); back() })
      dialog.addEventListener("click", e => {
        if (e.target === dialog || e.target.closest(".score-close")) {
          e.preventDefault()
          back()
        }
      })
      let drag
      dialog.addEventListener("pointerdown", e => {
        if (!e.target.closest(".rec-grabber,.rec-sheet-head") || e.target.closest("a,button")) return
        drag = e.clientY
        dialog.setPointerCapture(e.pointerId)
      })
      dialog.addEventListener("pointerup", e => {
        if (drag != null && e.clientY - drag > 55) back()
        drag = null
      })
      dialog.onpointercancel = () => { drag=null }
      dialog.showModal()
      frame.stop = fit(panel)
    } catch {
      if (!controller.signal.aborted) {
        portalUI.error()
        if (restoring && history.state?.scoreURL) history.back()
      }
    } finally {
      if (controller === pending) pending = null
      trigger?.removeAttribute("aria-busy")
    }
  }

  function back() {
    if (!active || active.closing) return
    active.closing = true
    history.back()
  }
  async function close() {
    const frame = active
    active = null
    frame.stop?.()
    const panel = frame.dialog.querySelector(".score-panel")
    if (!quiet() && panel.animate) {
      frame.dialog.classList.add("is-closing")
      panel.inert = true
      const mobile = innerWidth < 720
      await panel.animate([
        {transform:getComputedStyle(panel).transform, opacity:getComputedStyle(panel).opacity},
        {transform:mobile ? "translateY(100%)" : "scale(.97)", opacity:mobile ? 1 : 0}
      ],{duration:190,easing:"ease-in",fill:"forwards"}).finished.catch(()=>{})
    }
    frame.dialog.close()
    frame.dialog.remove()
    if (!active && location.href === frame.origin) {
      frame.trigger?.focus({preventScroll:true})
      if (frame.changed) refreshList()
    }
  }

  document.addEventListener("submit", async event => {
    const form = event.target
    if (!form.matches(".score-panel .rec-fetch")) return
    event.preventDefault()
    const btn = form.querySelector("button")
    if (btn.disabled) return
    const frame = active
    btn.disabled = true
    const label = form.querySelector("p")
    label.textContent = document.querySelector("main.rec-page")?.dataset.syncing || "…"
    try {
      const next = await load(form.action, {method:"POST",body:new FormData(form)})
      if (!next) return
      if (frame && frame !== active) {
        if (!active && location.href === frame.origin) refreshList()
        return
      }
      // The sheet owns the entrance animation and the grid's resize observer.
      // Keep both nodes mounted so sync does not animate or re-centre the sheet.
      const body = form.closest(".rec-sheet-body")
      const top = body.scrollTop
      const rows = next.querySelector(".rec-grid-detail")
      body.querySelector(".rec-grid-detail").replaceChildren(...rows.children)
      label.textContent = next.querySelector(".rec-fetch p").textContent
      body.scrollTop = top
      if (frame) frame.changed = true
    } catch (err) {
      label.textContent = err.message || document.querySelector("main.rec-page")?.dataset.failure || "!"
    } finally { btn.disabled = false }
  })

  document.addEventListener("click", event => {
    const share = event.target.closest(".score-share")
    if (share) exportScore(share)
  })
  const standalone = document.querySelector(".standalone-score .score-panel")
  if (standalone) fit(standalone)
  return {
    start(refresh) {
      refreshList = refresh
      if (history.state?.scoreURL) open(history.state.scoreURL,null,true)
    },
    show(link) { open(link.href,link) },
    cancel() { pending?.abort() },
    restore() {
      pending?.abort()
      if (active) {
        const same = active.origin === location.href
        close()
        return same
      }
      if (history.state?.scoreURL) {
        open(history.state.scoreURL,null,true)
        return true
      }
      return false
    }
  }
})()

// Export only the visible, authorized rows. Works without an upload or a share service.
async function exportScore(button) {
  const panel = button.closest(".score-panel")
  if (button.disabled) return
  button.disabled = true
  try {
    const rows = [...panel.querySelectorAll(".cl-song")]
    const canvas = document.createElement("canvas")
    canvas.width = 960
    canvas.height = 322 + rows.length * 168
    const ctx = canvas.getContext("2d")
    const title = panel.querySelector("h3").textContent
    const font = getComputedStyle(panel.querySelector("h3")).fontFamily
    const ink = "#20201d", muted = "#737168"
    const text = (s,x,y,size,width,color=ink,align="left",family=font) => {
      ctx.font = size+"px "+family
      ctx.fillStyle = color
      ctx.textAlign = align
      ctx.fillText(s,x,y,width)
    }
    const rect = (x,y,w,h,color) => {
      ctx.beginPath()
      ctx.roundRect(x,y,w,h,22)
      ctx.fillStyle = color
      ctx.fill()
    }
    const draw = (source,x,y,w,h) => {
      if (!source?.naturalWidth) return
      const scale = Math.min(w/source.naturalWidth,h/source.naturalHeight)
      const sw=source.naturalWidth*scale, sh=source.naturalHeight*scale
      ctx.drawImage(source, x+(w-sw)/2,y+(h-sh)/2,sw,sh)
    }
    await Promise.allSettled([...panel.querySelectorAll("img")].map(img => img.decode()))
    ctx.fillStyle = "#f4f1e9"
    ctx.fillRect(0,0,canvas.width,canvas.height)
    ctx.save()
    rect(50,46,156,156,"white")
    ctx.clip()
    draw(panel.querySelector(".rec-cover img"),50,46,156,156)
    ctx.restore()
    text(title,238,102,46,675)
    text(panel.querySelector(".rec-song-artist")?.textContent||"",238,148,26,670,muted)
    text([...panel.querySelectorAll(".rec-song-meta dd")].map(el=>el.previousElementSibling?.textContent==="BPM"?"BPM "+el.textContent:el.textContent).join(" · "),238,192,23,680,muted)
    rows.forEach((row,i) => {
      const y=238+i*168
      const tile=row.querySelector(".song-result-difficulty"), style=getComputedStyle(tile)
      const label=selector=>row.querySelector(selector)?.textContent || ""
      rect(50,y,148,148,style.backgroundColor)
      text(label(".song-result-difficulty span"),124,y+61,20,136,style.color,"center")
      text(label(".song-result-difficulty strong"),124,y+108,38,132,style.color,"center")
      rect(210,y,700,148,"white")
      const empty=row.querySelector(".song-result-empty")
      if (empty) {
        text(empty.textContent.trim(),560,y+84,26,650,muted,"center",getComputedStyle(empty).fontFamily)
        return
      }
      text(label(".inline-record-score"),232,y+63,46,336)
      text(label(".inline-record-dx"),232,y+101,20,247,muted)
      draw(row.querySelector(".inline-record-star"),479,y+79,80,22)
      text(label(".inline-record-history"),232,y+130,18,340,muted)
      draw(row.querySelector(".inline-record-rank"),594,y+16,150,55)
      row.querySelectorAll(".inline-record-status").forEach((img,j)=>draw(img,598+j*73,y+73,69,62))
      text(label(".inline-record-ra-label"),830,y+62,19,115,muted,"center")
      text(label(".inline-record-ra-value"),830,y+106,37,115,"#c96442","center")
    })
    text(panel.dataset.profile,52,canvas.height-37,23,560,muted)
    text("JiETNG",908,canvas.height-37,24,150,ink,"right")
    const blob = await new Promise(resolve => canvas.toBlob(resolve,"image/png"))
    if (!blob) throw new Error()
    const file = new File([blob], "JiETNG-score.png", {type:blob.type})
    if (navigator.canShare?.({files:[file]})) {
      try { await navigator.share({files:[file],title}); return }
      catch (e) { if (e.name==="AbortError") return }
    }
    const a = document.createElement("a")
    a.href = URL.createObjectURL(file)
    a.download = file.name
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
  } catch { portalUI.error() }
  finally { button.disabled = false }
}
