const entry = document.getElementById("entry")
if (location.pathname === "/" && location.hash === "#_") {
  history.replaceState(history.state, "", location.pathname + location.search)
}
if (entry) {
  const code = location.hash.slice(1)
  if (/^[A-Za-z0-9_-]{43}$/.test(code)) entry.value = code
  history.replaceState(null, "", location.pathname)
  document.getElementById("enter").disabled = !entry.value
  if (!entry.value) location.replace("/login")
  else if (entry.form.hasAttribute("data-qq-link")) entry.form.requestSubmit()
}
document.addEventListener("click", ev => {
  const open = ev.target.closest("[data-open-unlink]")
  if (open) {
    const dialog = open.parentElement.querySelector("dialog")
    dialog.showModal()
    dialog.querySelector("input[name=current]").focus()
    dialog.addEventListener("close", () => {
      dialog.querySelector("form").reset()
      dialog.querySelector("[role=alert]").hidden = true
    }, {once:true})
  }
  if (ev.target.closest("[data-close-unlink]")) ev.target.closest("dialog").close()
})
document.addEventListener("submit", async ev => {
  const form = ev.target
  if (ev.defaultPrevented || form.matches(".catalog-filter,.record-search,.score-filters")) return
  if (form.dataset.busy) {
    ev.preventDefault()
    return
  }
  if (form.dataset.confirm && !form.dataset.confirmed) {
    ev.preventDefault()
    if (await portalUI.ask(form.dataset.confirm, ev.submitter?.textContent.trim()) && form.isConnected) {
      form.dataset.confirmed = "1"
      try { form.requestSubmit(ev.submitter || undefined) }
      finally { delete form.dataset.confirmed }
    }
    return
  }
  const op = form.elements.op?.value
  if (window.fetch && form.matches('form[action="/player/action"],form[action^="/player/action?"]') &&
      ["account-mail","confirm-mail","edit-mail","password","developer","favorites","apply","sync","disconnect","restore","request","accept","remove","app","delete","revoke","link","unlink"].includes(op)) {
    ev.preventDefault()
    submitAction(form, op, ev.submitter)
    return
  }
  form.dataset.busy = "true"
  navigation?.abort()
})
const pageHeaders = { "X-JiETNG-Fragment": "page" }
function feedback(page, message, error = false) {
  document.querySelector(".feedback")?.remove()
  const toast = document.createElement("aside")
  toast.className = "feedback"
  toast.setAttribute("role", error ? "alert" : "status")
  toast.textContent = message
  page.append(toast)
  setTimeout(() => toast.remove(), error ? 6000 : 2200)
}

// Recompute from the server lifetime on every visit, including fragment updates.
let codeTimer
function showVerification() {
  clearTimeout(codeTimer)
  const step = document.querySelector(".verification-step")
  if (!step) return
  const resend = step.querySelector("[data-resend]")
  const expires = Date.now() + Number(step.dataset.remaining) * 1000
  function tick() {
    if (!step.isConnected) return
    const seconds = Math.ceil((expires - Date.now()) / 1000)
    if (seconds <= 0) {
      step.querySelector(".verify-code")?.remove()
      const status = step.querySelector("[data-code-status]")
      status.textContent = status.dataset.expired
    }
    const wait = seconds - 540
    if (resend && !resend.form.dataset.busy) {
      resend.disabled = wait > 0
      resend.querySelector("span").textContent = wait > 0 ? " (" + wait + "s)" : ""
    }
    if (seconds > 0) codeTimer = setTimeout(tick, wait > 0 ? 1000 : seconds * 1000)
  }
  tick()
}
showVerification()

async function submitAction(form, op, submitter) {
  const page = form.closest("main")
  if (page.querySelector("form[data-busy]")) return
  const button = form.querySelector("button")
  const label = button.innerHTML
  const data = new FormData(form)
  if (submitter?.name) data.set(submitter.name, submitter.value)
  const alert = form.querySelector('[role="alert"]')
  if (alert) alert.hidden = true
  form.dataset.busy = "true"
  button.disabled = true
  if (op === "sync" || op === "favorites") {
    const icon = button.querySelector("svg")
    button.textContent = op === "sync" ? page.dataset.syncing : ""
    if (icon) button.prepend(icon)
  }
  try {
    const endpoint = new URL(form.action)
    if (["records","friends"].includes(page.dataset.page)) endpoint.search = location.search
    const response = await fetch(endpoint, { method: "POST", body: data, headers: pageHeaders })
    // A tab change can detach the submitting form while keeping the page alive.
    if (!form.isConnected) return
    if (response.status === 401 || response.redirected) return location.replace("/login")
    if (!response.ok) {
      const body = await response.json().catch(() => ({}))
      if (!form.isConnected) return
      if (op === "favorites" && body.reload_friends) {
        // Recover with a safe GET, never replay a rejected POST.
        return location.replace("/player/friends?tab=game")
      }
      if (alert && form.isConnected) {
        alert.textContent = body.error || page.dataset.failure
        alert.hidden = false
      } else if (page.isConnected) feedback(page, body.error || page.dataset.failure, true)
      return
    }
    const doc = new DOMParser().parseFromString(await response.text(), "text/html")
    const next = doc.querySelector("main.rec-page")
    if (!form.isConnected || navigation) return
    if (!next || next.dataset.page !== page.dataset.page) throw new Error()
    const notice = next.querySelector("aside[role=status]")
    notice?.remove()
    // Keep the surrounding page, scroll position and expanded details intact.
    for (const panel of page.querySelectorAll("details[open]")) {
      const name = panel.querySelector('input[name="op"]')?.value
      if (op === "password" || op === "confirm-mail") continue
      if (name === "app" || name === "link" || op === "app" || panel.matches(".app-info")) continue
      const match = name ? [...next.querySelectorAll("details")].find(
        el => el.querySelector('input[name="op"]')?.value === name
      ) : next.querySelector("details." + (panel.classList[0] || "unused"))
      if (match) match.open = true
    }
    const y = scrollY
    const roster = rosterState(page)
    if (op === "favorites") {
      page.dataset.title = next.dataset.title
      page.dataset.extra = next.dataset.extra
      document.title = next.dataset.title + " · JiETNG"
      document.querySelector(".topbar h1").textContent = next.dataset.title
      if (op === "verify") document.querySelector('.desk-extra a[href="/player/developer"]').lastChild.textContent = next.dataset.title
    }
    if (!updateFriendPanel(page, next)) page.replaceChildren(...next.childNodes)
    formatPageDates()
    showVerification()
    restoreRoster(page, roster)
    const delayed = roster && form.hasAttribute("data-auto") && history.state?.roster
    window.scrollTo({top:delayed ? history.state.scrollY : y,behavior:"instant"})
    if (op === "account-mail") page.querySelector("#login-email [name=otp]")?.focus()
    if (op === "edit-mail") page.querySelector("#login-email input[type=email]")?.focus()
    if (op === "app") page.querySelector("[data-created]")?.scrollIntoView({block:"nearest"})
    if (notice && op !== "account-mail") feedback(page, notice.textContent)
  } catch {
    if (form.isConnected) feedback(page, page.dataset.failure, true)
  } finally {
    if (op === "favorites" && page.isConnected && form.isConnected) {
      const status = page.querySelector(".favorites-loading")
      if (status) status.textContent = page.querySelector(".feedback")?.textContent || page.dataset.failure
    }
    delete form.dataset.busy
    button.disabled = false
    button.innerHTML = label
  }
}

window.addEventListener("pageshow", event => {
  if (event.persisted && entry?.form.dataset.busy) location.replace("/")
  document.querySelectorAll("form").forEach(el => delete el.dataset.busy)
})
// Decide once per new document. :active-view-transition stops matching
// when the browser finishes, which would start a second entrance animation.
const root = document.documentElement
if ("onpagereveal" in window) {
  window.addEventListener("pagereveal", event => {
    if (!event.viewTransition) root.classList.add("page-arrival")
  }, { once: true })
} else {
  root.classList.add("page-arrival")
}
document.addEventListener("change",async ev=>{
  const control=ev.target
  if (!control.matches("[data-language]")) return
  control.disabled=true
  try {
    const response=await fetch("/player/language",{method:"POST",body:new URLSearchParams({language:control.value,csrf_token:control.dataset.csrf})})
    if (!response.ok) throw new Error()
    if (!control.isConnected) return
    if (document.querySelector(".page-guide,.page-bookmarklet,.page-privacy")) {
      location.replace("/player/" + document.querySelector("main.rec-page").dataset.page)
    } else if (refreshPortal) {
      await refreshPortal()
    } else {
      if(entry?.value) history.replaceState(null, "", location.pathname+"?lang="+encodeURIComponent(control.value)+"#"+entry.value)
      location.reload()
    }
  } catch {
    control.selectedIndex = [...control.options].findIndex(option => option.defaultSelected)
    portalUI.error()
  } finally {control.disabled=false}
})

const reduced = matchMedia("(prefers-reduced-motion: reduce)")
let navigation, library, refreshPortal
function mountCatalog(catalog) {
  if (!catalog || !window.HTMLDialogElement) return
  const form = catalog.querySelector(".catalog-filter")
  form.querySelector("button").hidden = true
  const dialog = document.createElement("dialog")
  dialog.className = "song-dialog"
  dialog.setAttribute("aria-labelledby", "song-name")
  catalog.append(dialog)
  let pending, timer, listUrl = listKey(location.href)
  function cancelRequest() {
    clearTimeout(timer)
    pending?.abort()
  }
  let opening, closing = false, returning = false
  function openSong(article) {
    cancelAnimationFrame(opening)
    closing = returning = false
    dialog.classList.remove("is-closing")
    article.querySelector("h2").id = "song-name"
    dialog.replaceChildren(article)
    if (!dialog.open) dialog.showModal()
    dialog.scrollTop = 0
    // Establish the starting position before transitioning into the top layer.
    dialog.getBoundingClientRect()
    opening = requestAnimationFrame(() => dialog.classList.add("is-open"))
  }
  async function dismiss() {
    if (!dialog.open || closing) return
    closing = true
    cancelAnimationFrame(opening)
    dialog.classList.remove("is-open")
    dialog.classList.add("is-closing")
    if (!reduced.matches && dialog.getAnimations) {
      await Promise.allSettled(dialog.getAnimations().map(a => a.finished))
    }
    if (closing) {
      dialog.close()
      dialog.classList.remove("is-closing")
      closing = returning = false
    }
  }
  function backToList() {
    if (closing || returning || !dialog.open) return
    returning = true
    if (history.state?.songDetail) history.back()
    else {
      history.replaceState(null, "", dialog.querySelector(".return-songs").href)
      dismiss()
    }
  }
  dialog.addEventListener("cancel", ev => { ev.preventDefault(); backToList() })
  // A swipe that starts inside the sheet must not become a backdrop tap.
  function outside(ev) {
    const r = dialog.getBoundingClientRect()
    return ev.target === dialog && (ev.clientX < r.left || ev.clientX > r.right ||
      ev.clientY < r.top || ev.clientY > r.bottom)
  }
  let backdropPointer, backdropTap
  dialog.addEventListener("pointerdown", ev => {
    backdropPointer = ev.isPrimary && outside(ev) ? ev.pointerId : null
    backdropTap = false
  })
  dialog.addEventListener("pointerup", ev => {
    backdropTap = ev.pointerId === backdropPointer && outside(ev)
    backdropPointer = null
  })
  dialog.addEventListener("click", ev => {
    if ((backdropTap && outside(ev)) || ev.target.closest(".return-songs")) {
      ev.preventDefault()
      backToList()
    }
    backdropTap = false
  })
  const initial = catalog.querySelector(".song-detail")
  if (initial) openSong(initial)

  async function display(url, mode) {
    cancelRequest()
    if (navigation || !catalog.isConnected) return
    const controller = pending = new AbortController()
    catalog.setAttribute("aria-busy", "true")
    try {
      const response = await fetch(url, {
        signal: controller.signal,
        headers: { "X-JiETNG-Fragment": "catalog" }
      })
      const doc = new DOMParser().parseFromString(await response.text(), "text/html")
      if (controller.signal.aborted || !catalog.isConnected) return
      const results = doc.querySelector("#catalog-results")
      if (!response.ok || !results) return location.assign(url)
      const detail = results.querySelector(".song-detail")
      if (detail) {
        if (mode === "open") history.pushState({ songDetail: true }, "", url)
        openSong(detail)
      } else {
        results.classList.add("is-new")
        catalog.querySelector("#catalog-results").replaceWith(results)
        listUrl = listKey(url)
        history.replaceState(null, "", url)
        if (mode === "page" && form.getBoundingClientRect().top < 0) {
          form.scrollIntoView({ block: "start", behavior: reduced.matches ? "instant" : "smooth" })
        }
      }
    } catch (err) {
      if (!controller.signal.aborted) location.assign(url)
    } finally {
      if (pending === controller) catalog.removeAttribute("aria-busy")
    }
  }
  function filter() {
    const url = new URL(form.action)
    for (const [key, value] of new FormData(form)) if (value) url.searchParams.set(key, value)
    display(url, "filter")
  }
  form.addEventListener("submit", ev => { ev.preventDefault(); filter() })
  form.addEventListener("input", ev => {
    cancelRequest()
    if (!ev.isComposing) timer = setTimeout(filter, ev.target.tagName === "SELECT" ? 0 : 230)
  })
  form.addEventListener("compositionend", () => { cancelRequest(); timer = setTimeout(filter, 230) })
  catalog.addEventListener("click", ev => {
    const link = ev.target.closest("#catalog-results a")
    if (!link || ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return
    ev.preventDefault()
    const url = new URL(link.href)
    if (link.matches(".song-card")) return display(url, "open")
    for (const field of ["kind", "level", "q"]) form.elements[field].value = url.searchParams.get(field) || ""
    display(url, "page")
  })
  return {
    cancel: cancelRequest,
    restore() {
      if (listUrl !== listKey(location.href)) return false
      cancelRequest()
      if (new URL(location.href).searchParams.has("song")) display(location.href, "restore")
      else dismiss()
      return true
    }
  }
}

function listKey(href) {
  const url = new URL(href)
  url.searchParams.delete("song")
  return url.pathname + url.search
}

// Stay on the current document for player GETs. All data still comes from
// Flask, including the current profile, localized text and form tokens.
document.addEventListener("click", async event => {
  const control = event.target.closest("[data-copy]")
  if (!control) return
  const code = control.closest(".share-id").querySelector("code")
  try {
    await navigator.clipboard.writeText(code.textContent)
    const message = document.createElement("span")
    message.setAttribute("role", "status")
    message.textContent = control.dataset.done
    control.querySelector("[role=status]")?.remove()
    control.append(message)
    setTimeout(() => message.remove(), 1600)
  } catch {
    const range = document.createRange()
    range.selectNodeContents(code)
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)
  }
})

document.addEventListener("input", event => {
  if (!event.target.matches("[data-api-search]")) return
  const section = event.target.closest(".api-reference")
  const terms = event.target.value.trim().toLowerCase().split(/\s+/)
  let found = false
  for (const endpoint of section.querySelectorAll(".endpoint")) {
    const text = endpoint.textContent.toLowerCase()
    endpoint.hidden = !terms.every(term => text.includes(term))
    if (!endpoint.hidden) found = true
  }
  section.querySelector(".no-api").hidden = found
})

// Keep the live tab strip in place across navigation and the follow-up roster fetch.
function updateFriendPanel(page, next) {
  const intro = page.querySelector(".page-friends > .panel-intro")
  const incoming = next.querySelector(".page-friends > .panel-intro")
  if (!intro || !incoming || page.dataset.lang !== next.dataset.lang ||
      page.dataset.parent || next.dataset.parent) return false
  const selected = incoming.querySelector("[aria-current]").getAttribute("href")
  for (const link of intro.querySelectorAll("a")) {
    if (link.getAttribute("href") === selected) link.setAttribute("aria-current", "page")
    else link.removeAttribute("aria-current")
  }
  intro.querySelector("p").replaceWith(incoming.querySelector("p"))
  while (intro.nextSibling) intro.nextSibling.remove()
  incoming.remove()
  page.append(...next.childNodes)
  return true
}

function loadFavorites() {
  const form = document.querySelector(".load-favorites[data-auto]")
  if (form) form.requestSubmit()
}
function formatPageDates() {
  for (const node of document.querySelectorAll("time[data-fetched]")) {
    const date = new Date(node.dateTime).toLocaleString(root.lang, { dateStyle:"medium", timeStyle:"short" })
    node.textContent = node.dataset.fetched.replace("{date}", date)
  }
  const grid = document.querySelector(".months")
  if (grid) grid.scrollLeft = grid.scrollWidth
}
formatPageDates()
// A tap pins the day until the next tap. Mouse hover and keyboard focus
// are transient. The output element retains the localized initial value.
function showRatingDay(day) {
  const previous = document.querySelector(".months .is-selected")
  if (previous === day) return
  previous?.classList.remove("is-selected")
  day?.classList.add("is-selected")
  const output = (day || previous)?.closest(".activity").querySelector("output")
  if (output) output.value = day ? day.getAttribute("aria-label") : output.defaultValue
}
document.addEventListener("pointerover", event => {
  if (event.pointerType !== "mouse") return
  const day = event.target.closest("[data-day]")
  if (day) showRatingDay(day)
})
document.addEventListener("pointerout", event => {
  if (event.pointerType === "mouse" && event.target.closest("[data-day]")) showRatingDay(null)
})
document.addEventListener("pointerdown", event => {
  if (event.pointerType !== "mouse" && !event.target.closest("[data-day]")) showRatingDay(null)
})
document.addEventListener("click", event => showRatingDay(event.target.closest("[data-day]")))
document.addEventListener("focusin", event => {
  const day = event.target.closest("[data-day]")
  if (day) showRatingDay(day)
})
document.addEventListener("focusout", event => {
  if (event.target.closest("[data-day]")) showRatingDay(null)
})
function filterFriends(input) {
  const query = input.value.trim().toLocaleLowerCase()
  for (const row of input.closest("main").querySelectorAll("[data-member]")) {
    row.hidden = !row.dataset.member.toLocaleLowerCase().includes(query)
  }
}
function sortFriends(order, direction) {
  const list = order.closest("main").querySelector(".friend-list")
  order.dataset.direction = direction
  order.setAttribute("aria-pressed", String(direction === 1))
  if (!list) return
  list.append(...[...list.children].sort((a,b) =>
    direction * a.dataset.member.localeCompare(b.dataset.member, root.lang)))
}
function rosterState(page) {
  const tools = page.querySelector(".game-tools")
  if (!tools) return
  return {
    query:tools.querySelector("[data-filter-friends]").value,
    direction:Number(tools.querySelector("[data-order-friends]").dataset.direction || 0)
  }
}
function restoreRoster(page, state) {
  const input = page.querySelector(".game-tools [data-filter-friends]")
  if (!input || !state) return
  input.value = state.query
  filterFriends(input)
  if (state.direction) sortFriends(page.querySelector("[data-order-friends]"), state.direction)
}
document.addEventListener("input", event => {
  if (event.target.matches("[data-filter-friends]")) filterFriends(event.target)
})
document.addEventListener("click", event => {
  const add = event.target.closest("[data-add-friend]")
  if (add) {
    const panel = document.querySelector(".add-panel")
    panel.hidden = !panel.hidden
    add.setAttribute("aria-expanded", String(!panel.hidden))
  }
  const order = event.target.closest("[data-order-friends]")
  if (order) sortFriends(order, order.getAttribute("aria-pressed") === "false" ? 1 : -1)
})

const deskToggle = document.querySelector(".desk-toggle")
if (deskToggle) {
  const mask = document.querySelector(".desk-mask")
  const side = document.querySelector(".desk-side")
  const narrow = matchMedia("(max-width: 900px)")
  const showMenu = (open, restore = false) => {
    deskToggle.setAttribute("aria-expanded", String(open))
    mask.hidden = !open
    root.classList.toggle("menu-open", open)
    if (restore) deskToggle.focus({preventScroll: true})
  }
  deskToggle.addEventListener("click", () => showMenu(mask.hidden))
  side.addEventListener("click", event => {
    if (event.target.closest("a")) showMenu(false)
  })
  mask.addEventListener("click", () => showMenu(false, true))
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !mask.hidden) showMenu(false, true)
  })
  document.addEventListener("focusin", event => {
    if (!mask.hidden && !side.contains(event.target) && event.target !== deskToggle) showMenu(false)
  })
  narrow.addEventListener("change", () => showMenu(false))
}
const playerLinks = document.querySelector(".topbar .links")
const nav = playerLinks || (document.querySelector("main.rec-page") && document.querySelector(".topbar .guest-links"))
const helpTab = document.querySelector(".desk-help")
if (nav && !document.querySelector(".account-editor") && window.fetch && window.AbortController) {
  const tabs = playerLinks ? [...playerLinks.querySelectorAll("a")] : []
  const sections = [...document.querySelectorAll(".desk-side [data-section]")]
  let selected = document.querySelector(".desk-side [aria-current=page]")
  function select(tab) {
    if (!tab || selected === tab) return
    selected?.classList.remove("active")
    selected?.removeAttribute("aria-current")
    selected = tab
    selected.classList.add("active")
    selected.setAttribute("aria-current", "page")
  }
  selected?.setAttribute("aria-current", "page")
  root.classList.add("interactive")
  restoreRoster(document, history.state?.roster)
  loadFavorites()
  library = mountCatalog(document.querySelector("#catalog"))
  document.addEventListener("click", ev => {
    const summary = ev.target.closest(".rec-page details > summary")
    if (!summary || ev.defaultPrevented) return
    ev.preventDefault()
    togglePanel(summary.parentElement)
  })
  function tabFor(url) {
    let path = url.pathname
    if (path === "/") path = "/player/overview"
    if (path === "/player/privacy" || /\/more\/privacy(?:\.html|\/)?$/.test(path)) return helpTab
    if (path === "/player/bookmarklet" || path === "/player/guide" || path.endsWith("/guide/getting-started") || path === "/bookmarklet" || /^\/(?:zh|zh-tw|en|ko|ja)\/bookmarklet$/.test(path)) return helpTab
    if (!playerLinks) return null
    if (path === "/player/apps") path = "/player/security"
    return tabs.find(tab => tab.pathname === path) || sections.find(link => link.pathname === path)
  }
  refreshPortal = () => visit(new URL(location.href), false, false, true)
  scoreSheets.start(() => visit(new URL(location.href), true))
  let searchTimer
  async function visit(url, restore = false, keepSearch = false, replace = false) {
    clearTimeout(searchTimer)
    scoreSheets.cancel()
    navigation?.abort()
    library?.cancel()
    const controller = navigation = new AbortController()
    const oldPage = document.querySelector("main.rec-page")
    const tab = tabFor(url)
    if (!tab) return location.assign(url)
    select(tab)
    oldPage.setAttribute("aria-busy", "true")
    try {
      const response = await fetch(url, { signal: controller.signal, redirect: "error", headers: pageHeaders })
      const html = await response.text()
      if (controller.signal.aborted) return
      const doc = new DOMParser().parseFromString(html, "text/html")
      const next = doc.querySelector("main.rec-page")
      if (!response.ok || !next) {
        location.assign(url)
        return
      }
      if (replace) {
        history.replaceState(history.state, "", url)
      } else if (!restore) {
        const roster = rosterState(oldPage)
        history.replaceState({ ...history.state, scrollY, roster }, "", location.href)
        const state = {parent:location.pathname, songDetail:url.searchParams.has("song")}
        // The toolbar back button also skips pagination inside this member's scores.
        if (next.querySelector(".game-profile") && (roster || history.state.gameDepth)) {
          state.gameDepth = roster ? 1 : history.state.gameDepth + 1
        }
        history.pushState(state, "", url)
      }
      library?.cancel()
      document.title = next.dataset.title + " · JiETNG"
      document.querySelector(".topbar h1").textContent = next.dataset.title
      const back = document.querySelector(".topbar .go-back")
      back.hidden = !next.dataset.parent
      back.href = next.dataset.parent
      back.setAttribute("aria-label", next.dataset.back)
      document.querySelector(".topbar .brand").hidden = !back.hidden
      const extra = JSON.parse(next.dataset.extra)
      for (const link of sections) link.lastChild.textContent = extra[link.dataset.section]
      if (next.dataset.lang !== root.lang) {
        root.lang = next.dataset.lang
        const labels = JSON.parse(next.dataset.tabs)
        tabs.forEach((link, i) => { link.querySelector("span").textContent = labels[i] })
        deskToggle.setAttribute("aria-label", next.dataset.menu)
        if (helpTab) {
          const prefix = root.lang.startsWith("zh") ? "/zh" : root.lang === "ja" ? "" : "/en"
          helpTab.href = prefix + "/guide/getting-started"
        }
        keepSearch = false
      }
      // Keep the live input and its composition state when the view changes.
      if (keepSearch && next.querySelector(".record-results")) {
        const results = next.querySelector(".record-results")
        results.classList.add("is-new")
        for (const selector of [".record-state", ".record-tools"]) {
          oldPage.querySelector(selector).replaceWith(next.querySelector(selector))
        }
        oldPage.querySelector(".record-results").replaceWith(results)
        return
      }
      root.classList.remove("page-arrival")
      if (restore) restoreRoster(next, history.state?.roster)
      if (updateFriendPanel(oldPage, next)) {
        loadFavorites()
        formatPageDates()
        if (restore) window.scrollTo({top:history.state?.scrollY || 0, behavior:"instant"})
        return
      }
      if (!restore || !history.state?.roster) next.classList.add("page-change")
      oldPage.replaceWith(next)
      const installer = next.querySelector("[data-bookmarklet]")
      if (installer) installBookmarklet(installer)
      showVerification()
      loadFavorites()
      formatPageDates()
      window.scrollTo({top: restore ? history.state?.scrollY || 0 : 0, behavior: "instant"})
      library = mountCatalog(next.querySelector("#catalog"))
      if (!next.querySelector("dialog[open]") && !nav.contains(document.activeElement)) {
        next.tabIndex = -1
        next.focus({preventScroll: true})
      }
    } catch (error) {
      if (!controller.signal.aborted) location.assign(url)
    } finally {
      if (navigation === controller) {
        oldPage.removeAttribute("aria-busy")
        navigation = null
      }
    }
  }
  document.addEventListener("click", ev => {
    if (ev.defaultPrevented || ev.button || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return
    const link = ev.target.closest("a[href]")
    if (!link || link.target || link.hasAttribute("download") || link.closest("#catalog")) return
    const url = new URL(link.href)
    if (link.matches("[data-score-sheet]") && window.HTMLDialogElement) {
      ev.preventDefault()
      clearTimeout(searchTimer)
      if (!navigation) scoreSheets.show(link)
      return
    }
    if (url.origin !== location.origin || url.hash || !tabFor(url)) return
    ev.preventDefault()
    if (link.matches(".go-back") && history.state?.gameDepth && document.querySelector(".game-profile")) {
      history.go(-history.state.gameDepth)
      return
    }
    if (link.matches(".go-back") && history.state?.parent &&
        ((!url.search && history.state.parent === url.pathname) || document.querySelector(".page-guide,.page-bookmarklet,.page-privacy"))) {
      history.back()
      return
    }
    if (url.href === location.href && !navigation) {
      if (link.closest(".page-friends .panel-intro")) return
      window.scrollTo({top:0,behavior:reduced.matches ? "instant" : "smooth"})
      return
    }
    visit(url)
  })
  document.addEventListener("click", event => {
    const btn = event.target.closest("[data-picker]")
    if (btn) {
      const picker = document.getElementById(btn.dataset.picker)
      picker.showModal()
      return
    }
    const dialog = event.target.closest(".board-sheet")
    if (dialog && (event.target === dialog || event.target.closest(".close-view,a:not([download])"))) {
      dialog.close()
    }
  })
  document.addEventListener("submit", event => {
    const form = event.target
    if (!form.matches(".score-filters")) return
    event.preventDefault()
    const url = new URL(form.action)
    for (const [key,value] of new FormData(form)) if (value) url.searchParams.append(key,value)
    form.closest("dialog").close()
    visit(url)
  })
  function searchRecords(form) {
    if (!form.isConnected) return
    const url = new URL(form.action)
    url.search = new URLSearchParams(new FormData(form))
    const q = form.elements.q.value.trim()
    if (!q) url.searchParams.delete("q")
    visit(url, false, true, true)
  }
  function scheduleSearch(event) {
    const form = event.target.closest(".record-search")
    if (!form) return
    clearTimeout(searchTimer)
    scoreSheets.cancel()
    navigation?.abort()
    if (!event.isComposing) searchTimer = setTimeout(() => searchRecords(form), 240)
  }
  document.addEventListener("input", scheduleSearch)
  document.addEventListener("compositionend", scheduleSearch)
  document.addEventListener("submit", event => {
    if (event.defaultPrevented || !event.target.matches(".record-search")) return
    event.preventDefault()
    searchRecords(event.target)
  })
  window.addEventListener("popstate", () => {
    navigation?.abort()
    const url = new URL(location.href)
    if (scoreSheets.restore()) return
    if (library?.restore()) select(tabFor(url))
    else visit(url, true)
  })
  window.addEventListener("pagehide", () => {
    navigation?.abort()
    library?.cancel()
  })
  window.addEventListener("pageshow", ev => {
    if (ev.persisted) select(tabFor(new URL(location.href)))
  })
}


// Keep details open until the exit finishes. A second tap reverses the
// current animation instead of jumping back to one of the endpoints.
const panels = new WeakMap()
function togglePanel(details) {
  const content = details.querySelector("summary + *")
  const opening = !details.open || details.classList.contains("collapsing")
  const current = panels.get(details)
  if (reduced.matches || !content?.animate) {
    current?.cancel()
    panels.delete(details)
    details.classList.remove("collapsing")
    details.open = opening
    return
  }
  details.classList.toggle("collapsing", !opening)
  if (current) {
    current.reverse()
    return
  }
  details.open = true
  const animation = content.animate([
    { opacity: 0, height: "0px", overflow: "hidden" },
    { opacity: 1, height: content.offsetHeight + "px", overflow: "hidden" }
  ], {
    duration: 240, easing: "cubic-bezier(.25,.1,.25,1)",
    direction: opening ? "normal" : "reverse"
  })
  panels.set(details, animation)
  animation.onfinish = () => {
    if (panels.get(details) !== animation) return
    panels.delete(details)
    if (details.classList.contains("collapsing")) details.open = false
    details.classList.remove("collapsing")
  }
}

async function installBookmarklet(panel) {
  const link = panel.querySelector("a")
  const button = panel.querySelector("button")
  const status = panel.querySelector("[role=status]")
  const field = panel.querySelector("textarea")
  try {
    const response = await fetch("/bookmarklet/maimai-session-image.txt", { cache:"no-store" })
    if (!response.ok) throw new Error()
    const code = (await response.text()).trim()
    if (!code.startsWith("javascript:(")) throw new Error()
    link.href = code
    link.removeAttribute("aria-disabled")
    link.addEventListener("click", event => { event.preventDefault(); button.click() })
    button.disabled = false
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(code)
        status.textContent = panel.dataset.success
      } catch {
        field.value = code
        field.hidden = false
        field.focus()
        field.select()
      }
    })
  } catch {
    status.textContent = panel.dataset.error
  }
}
const bookmarklet = document.querySelector("[data-bookmarklet]")
if (bookmarklet) installBookmarklet(bookmarklet)
