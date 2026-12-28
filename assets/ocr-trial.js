window.mountOcrTrial = function (root) {
  const trial = root.querySelector("[data-trial]")
  if (!trial) return
  const form = trial.querySelector(".trial-scan")
  const file = form.elements.image, allow = form.elements.training
  const drop = form.querySelector(".trial-drop"), preview = drop.querySelector("img")
  const submit = form.querySelector("button"), alert = form.querySelector(".trial-error")
  const output = trial.querySelector(".trial-output")
  let selected, previewURL
  try { if (localStorage.getItem("ocr-training") === "no") allow.checked = false } catch {}
  allow.onchange = () => {
    try { localStorage.setItem("ocr-training", allow.checked ? "yes" : "no") } catch {}
  }
  function error(text) {
    alert.textContent = text
    alert.hidden = !text
  }
  function choose(image) {
    if (!image || file.disabled) return
    URL.revokeObjectURL(previewURL)
    selected = null
    submit.disabled = true
    preview.hidden = true
    drop.querySelector(".trial-change").hidden = true
    drop.querySelector(".trial-pick").hidden = false
    if (image.size > Number(form.dataset.limit)) return error(form.dataset.size)
    if (!/^image\/(jpeg|png|webp)$/i.test(image.type)) return error(form.dataset.bad)
    error("")
    const url = previewURL = URL.createObjectURL(image)
    preview.onload = () => {
      URL.revokeObjectURL(url)
      selected = image
      submit.disabled = preview.hidden = drop.querySelector(".trial-change").hidden = false
      drop.querySelector(".trial-pick").hidden = true
      output.replaceChildren()
    }
    preview.onerror = () => { URL.revokeObjectURL(url); error(form.dataset.bad) }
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
