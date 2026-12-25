// Keep confirmations in the current webview. No action runs until the affirmative button is pressed.
const portalUI = (() => {
  const copy = {
    zh: ["取消", "确认", "操作未完成，请重试", "放弃未保存的更改？", "放弃更改"],
    "zh-tw": ["取消", "確認", "操作未完成，請重試", "捨棄尚未儲存的變更？", "捨棄變更"],
    ja: ["キャンセル", "確認", "処理に失敗しました。もう一度お試しください。", "保存していない変更を破棄しますか？", "変更を破棄"],
    ko: ["취소", "확인", "처리하지 못했어요. 다시 시도해 주세요.", "저장하지 않은 변경 사항을 버릴까요?", "변경 취소"],
    en: ["Cancel", "Confirm", "Couldn’t complete this action. Try again.", "Discard unsaved changes?", "Discard"]
  }
  function text() {
    const lang = document.documentElement.lang.toLowerCase()
    return copy[lang === "zh-cn" ? "zh" : lang] || copy.en
  }
  function ask(message, label) {
    if (document.querySelector(".portal-confirm")) return Promise.resolve(false)
    if (!window.HTMLDialogElement) return Promise.resolve(window.confirm(message))
    const dialog = document.createElement("dialog")
    dialog.className = "portal-confirm"
    dialog.setAttribute("aria-labelledby", "action-prompt")
    dialog.innerHTML = '<p id="action-prompt"></p><div><button type="button" autofocus></button><button type="button"></button></div>'
    dialog.querySelector("p").textContent = message
    const [cancel, ok] = dialog.querySelectorAll("button")
    cancel.textContent = text()[0]
    ok.textContent = label || text()[1]
    return new Promise(resolve => {
      cancel.onclick = () => dialog.close()
      ok.onclick = () => dialog.close("yes")
      dialog.onclose = () => {
        dialog.remove()
        resolve(dialog.returnValue === "yes")
      }
      document.body.append(dialog)
      dialog.showModal()
    })
  }
  function error(message) {
    document.querySelector(".portal-failure")?.remove()
    const warning = document.createElement("div")
    warning.className = "portal-failure"
    warning.setAttribute("role", "alert")
    warning.textContent = message || text()[2]
    document.body.append(warning)
    setTimeout(() => warning.remove(), 6000)
  }
  return {ask, error, discard: () => ask(text()[3], text()[4])}
})()
