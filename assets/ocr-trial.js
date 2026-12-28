window.mountOcrTrial = function (root) {
  const trial = root.querySelector("[data-trial]")
  if (!trial) return
  const form = trial.querySelector(".trial-scan")
  const file = form.elements.image, allow = form.elements.training
  const drop = form.querySelector(".trial-drop"), preview = drop.querySelector("img")
  const submit = form.querySelector("button"), alert = form.querySelector(".trial-error")
  const output = trial.querySelector(".trial-output")
  const fallback = drop.querySelector(".trial-ready")
  let selected, previewURL, selection = 0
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
    URL.revokeObjectURL(previewURL)
    preview.onload = preview.onerror = null
    preview.removeAttribute("src")
    selected = null
    submit.disabled = true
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
      selected = image
      preview.hidden = !show
      fallback.hidden = show
      submit.disabled = drop.querySelector(".trial-change").hidden = false
      drop.querySelector(".trial-pick").hidden = true
    }
    preview.onload = () => ready(true)
    preview.onerror = () => ready(false)
    preview.src = url
  }
  file.required = false
  file.onchange = () => { choose(file.files[0]); file.value = "" }
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over") }
  drop.ondragleave = () => drop.classList.remove("over")
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); choose(e.dataTransfer.files[0]) }
  const headers = {"X-JiETNG-Fragment":"ocr"}
  form.onsubmit = async e => {
    e.preventDefault()
    if (!selected || submit.disabled) return
    const data = new FormData(form)
    data.set("image", selected, "score")
    file.disabled = allow.disabled = submit.disabled = true
    submit.setAttribute("aria-busy","true")
    const [idle, busy] = submit.querySelectorAll("span")
    idle.hidden = true
    busy.hidden = false
    output.replaceChildren()
    error("")
    try {
      const response = await fetch(form.action, {method:"POST", body:data, headers, redirect:"error"})
      if (!trial.isConnected) return
      if (response.status === 413) return error(form.dataset.size)
      if (!response.ok) return error((await response.json()).error || form.dataset.error)
      const doc = new DOMParser().parseFromString(await response.text(), "text/html")
      const result = doc.querySelector(".trial-review")
      if (!result) throw new Error()
      output.replaceChildren(result)
      result.scrollIntoView({block:"start", behavior:matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth"})
    } catch { error(form.dataset.error) }
    finally {
      file.disabled = allow.disabled = submit.disabled = false
      submit.removeAttribute("aria-busy")
      idle.hidden = false
      busy.hidden = true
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
