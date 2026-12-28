window.mountOcrTrial = function (root) {
  const trial = root.querySelector("[data-trial]")
  if (!trial) return
  const form = trial.querySelector(".trial-scan")
  const file = form.elements.image, allow = form.elements.training
  const drop = form.querySelector(".trial-drop"), preview = drop.querySelector("img")
  const submit = form.querySelector("button"), alert = form.querySelector(".trial-error")
  const output = trial.querySelector(".trial-output")
  const fallback = drop.querySelector(".trial-ready")
  const [idle, busy, progress] = submit.querySelectorAll("span")
  const headers = {"X-JiETNG-Fragment":"ocr"}
  const csrf = form.elements.csrf_token.value
  let selected, previewURL, transfer, token, selection = 0
  function state(name, percent = 0) {
    submit.dataset.state = name
    submit.disabled = name !== "ready"
    submit.setAttribute("aria-busy", String(name === "uploading" || name === "scanning"))
    idle.hidden = name === "scanning" || name === "uploading"
    busy.hidden = name !== "scanning"
    progress.hidden = name !== "uploading"
    if (!progress.hidden) {
      progress.textContent = form.dataset.uploading + " " + percent + "%"
      submit.dataset.progress = progress.textContent
      submit.style.setProperty("--progress", percent + "%")
    }
  }
  function discard() {
    transfer?.abort()
    if (!token) return
    const body = new URLSearchParams({csrf_token:csrf, upload:token})
    token = null
    fetch(form.dataset.upload, {method:"DELETE", body, headers, keepalive:true}).catch(() => {})
  }
  try { if (localStorage.getItem("ocr-training") === "no") allow.checked = false } catch {}
  allow.onchange = () => {
    try { localStorage.setItem("ocr-training", allow.checked ? "yes" : "no") } catch {}
  }
  function error(text) {
    alert.textContent = text
    alert.hidden = !text
  }
  async function choose(image) {
    if (!image || file.disabled) return
    const current = ++selection
    discard()
    state("idle")
    URL.revokeObjectURL(previewURL)
    preview.onload = preview.onerror = null
    preview.removeAttribute("src")
    selected = null
    fallback.hidden = preview.hidden = true
    drop.querySelector(".trial-change").hidden = true
    drop.querySelector(".trial-pick").hidden = false
    output.replaceChildren()
    if (image.size > Number(form.dataset.limit)) return error(form.dataset.size)
    error("")
    // Files and Photos may omit the MIME type or supply a generic one.
    let signature
    try {
      signature = String.fromCharCode(...new Uint8Array(await image.slice(0,12).arrayBuffer()))
    } catch { if (current === selection) error(form.dataset.bad); return }
    if (current !== selection) return
    const heif = /^ftyp(hei[cxms]|hev[cxms]|mif1|msf1)$/.test(signature.slice(4))
    if (!heif && !/^(\xff\xd8\xff|\x89PNG\r\n\x1a\n|RIFF[\s\S]{4}WEBP)/.test(signature)) return error(form.dataset.bad)
    const url = previewURL = URL.createObjectURL(image)
    function ready(show) {
      URL.revokeObjectURL(url)
      if (current !== selection) return
      if (!show && !heif) return error(form.dataset.bad)
      selected = {image, heif, png: signature.startsWith("\x89PNG")}
      preview.hidden = !show
      fallback.hidden = show
      drop.querySelector(".trial-change").hidden = false
      drop.querySelector(".trial-pick").hidden = true
      prepare(current)
    }
    preview.onload = () => ready(true)
    preview.onerror = () => ready(false)
    preview.src = url
  }
  file.required = false
  file.onclick = () => { file.value = "" }
  file.onchange = () => choose(file.files[0])
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over") }
  drop.ondragleave = () => drop.classList.remove("over")
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); choose(e.dataTransfer.files[0]) }
  // Use full decoded pixels, not the scaled CSS preview. The canvas also drops
  // container metadata that can prevent strict server decoders reading a photo.
  async function flattenPreview(lossless = false) {
    const w = preview.naturalWidth, h = preview.naturalHeight
    if (preview.hidden || !w || !h) return null
    const canvas = document.createElement("canvas")
    try {
      const scale = Math.min(1, 4096 / Math.max(w,h), Math.sqrt(12000000 / (w*h)))
      canvas.width = Math.max(1,Math.round(w*scale))
      canvas.height = Math.max(1,Math.round(h*scale))
      const ctx = canvas.getContext("2d")
      if (!ctx) return null
      ctx.fillStyle = "#fff"
      ctx.fillRect(0,0,canvas.width,canvas.height)
      ctx.drawImage(preview,0,0,canvas.width,canvas.height)
      const encode = type => new Promise(resolve => canvas.toBlob(resolve,type,0.97))
      if (lossless) {
        const png = await encode("image/png")
        if (png?.size && png.size <= Number(form.dataset.limit)) return png
      }
      const blob = await encode("image/jpeg")
      return blob?.size && blob.size <= Number(form.dataset.limit) ? blob : null
    } catch { return null }
    finally { canvas.width = canvas.height = 0 }
  }
  function upload(image, current) {
    return new Promise((resolve, reject) => {
      const body = new FormData()
      body.set("csrf_token", csrf)
      body.set("image", image, "score")
      const xhr = transfer = new XMLHttpRequest()
      xhr.upload.onprogress = e => {
        if (current === selection && e.lengthComputable && e.total) {
          state("uploading", Math.min(99, Math.floor(100 * e.loaded / e.total)))
        }
      }
      xhr.open("POST", form.dataset.upload)
      xhr.responseType = "json"
      xhr.timeout = 90000
      xhr.onload = () => resolve({status:xhr.status, result:xhr.response || {}})
      xhr.onerror = xhr.onabort = xhr.ontimeout = reject
      xhr.onloadend = () => { if (transfer === xhr) transfer = null }
      xhr.send(body)
    })
  }
  async function prepare(current) {
    state("uploading")
    error("")
    try {
      const large = preview.naturalWidth * preview.naturalHeight > 40000000
      const prepared = large || selected.png || selected.heif ? await flattenPreview(selected.png) : null
      if (current !== selection || !trial.isConnected) return
      let reply = await upload(prepared || selected.image, current)
      if (current !== selection || !trial.isConnected) return
      if (!prepared && reply.status === 400 && reply.result.code === "image_decode_failed") {
        const copy = await flattenPreview()
        if (current !== selection || !trial.isConnected) return
        if (copy) reply = await upload(copy, current)
      }
      if (current !== selection || !trial.isConnected) return
      if (reply.status !== 200 || !reply.result.upload) {
        state("idle")
        return error(reply.status === 413 ? form.dataset.size : reply.result.error || form.dataset.failed)
      }
      token = reply.result.upload
      state("uploading", 100)
      // Let the fill reach the right edge before changing the label.
      await new Promise(resolve => setTimeout(resolve, 180))
      if (current === selection && token) state("ready")
    } catch {
      if (current !== selection) return
      state("idle")
      error(form.dataset.failed)
    }
  }
  form.onsubmit = async e => {
    e.preventDefault()
    if (!token || submit.disabled || !trial.isConnected) return
    const data = new URLSearchParams({csrf_token:csrf, upload:token})
    if (allow.checked) data.set("training","yes")
    file.disabled = allow.disabled = true
    state("scanning")
    output.replaceChildren()
    error("")
    try {
      const response = await fetch(form.action, {method:"POST", body:data, headers, redirect:"error"})
      if (!trial.isConnected) return
      if (response.status === 410) {
        token = null
        return prepare(selection)
      }
      if (!response.ok) return error((await response.json()).error || form.dataset.error)
      token = null
      const doc = new DOMParser().parseFromString(await response.text(), "text/html")
      const result = doc.querySelector(".trial-review")
      if (!result) throw new Error()
      output.replaceChildren(result)
      result.scrollIntoView({block:"start", behavior:matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"})
    } catch { error(form.dataset.error) }
    finally {
      file.disabled = allow.disabled = false
      if (submit.dataset.state === "scanning") state(token ? "ready" : "idle")
    }
  }
  output.onchange = e => {
    const review = e.target.form
    review.querySelector('[value="correct"]').disabled = !!review.querySelector("[name=mistake]:checked")
  }
  output.onsubmit = async e => {
    e.preventDefault()
    const review = e.target, button = e.submitter
    if (!button || review.dataset.sending) return
    const message = review.querySelector("[role=status]")
    const data = new FormData(review)
    data.set("verdict", button.value)
    review.dataset.sending = "1"
    const controls = review.querySelectorAll("input:enabled,button:enabled")
    controls.forEach(control => control.disabled = true)
    try {
      if (review.elements.receipt) {
        const response = await fetch(review.action, {method:"POST", body:data, headers, redirect:"error"})
        if (!response.ok || !(await response.json()).ok) throw new Error()
      }
      if (button.value === "delete") {
        review.querySelector(".trial-sample").remove()
        review.elements.receipt.remove()
        message.textContent = review.dataset.removed
      } else {
        review.querySelector(".trial-verdict").remove()
        message.textContent = review.dataset[button.value] + (review.elements.receipt ? "" : " · " + review.dataset.local)
        review.dataset.reviewed = "1"
      }
    } catch { message.textContent = review.dataset.error }
    finally {
      delete review.dataset.sending
      controls.forEach(control => control.disabled = !!review.dataset.reviewed && control.name === "mistake")
    }
  }
}
window.mountOcrTrial(document)
