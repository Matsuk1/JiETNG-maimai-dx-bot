/* global adminIcon, setAdminIconButtonState */

const _aiMonitorMessages = [];
const MAX_MONITOR_MESSAGES = 100;
let _aiMonitorPendingImages = [];
let _aiMonitorBusy = false;
const _AI_MONITOR_JOB_KEY = 'jietng.admin.aiMonitorJob';
const _AI_MONITOR_HEIGHT_KEY = 'jietng.admin.aiMonitorHeight';
let _aiMonitorActiveJobId = '';
let _aiMonitorPollTimer = null;
let _aiMonitorPollFailures = 0;
let _aiMonitorComposing = false;
let _aiMonitorCompositionEndedAt = 0;
let _aiMonitorStreamingMessage = null;
let _aiMonitorStopRequested = false;
let _aiMonitorJobAccepted = false;
try {
  _aiMonitorActiveJobId = localStorage.getItem(_AI_MONITOR_JOB_KEY) || '';
} catch { /* Storage may be unavailable in private browsing. */ }

function aiMonitorHeightBounds() {
  const mobile = window.matchMedia('(max-width: 768px), (pointer: coarse)').matches;
  return {
    min: 96,
    max: Math.max(96, Math.min(mobile ? 620 : 760, window.innerHeight * (mobile ? 0.62 : 0.7)))
  };
}

function setAIMonitorHeight(value, persist = false) {
  const messages = document.getElementById('ai-monitor-messages');
  const handle = document.getElementById('ai-monitor-resize-handle');
  if (!messages || !handle) return;
  const bounds = aiMonitorHeightBounds();
  const height = Math.round(Math.min(bounds.max, Math.max(bounds.min, Number(value) || bounds.min)));
  messages.style.height = `${height}px`;
  handle.setAttribute('aria-valuemin', String(Math.round(bounds.min)));
  handle.setAttribute('aria-valuemax', String(Math.round(bounds.max)));
  handle.setAttribute('aria-valuenow', String(height));
  if (persist) {
    try {
      localStorage.setItem(_AI_MONITOR_HEIGHT_KEY, String(height));
    } catch { /* Storage may be unavailable in private browsing. */ }
  }
}

function initializeAIMonitorResize() {
  const messages = document.getElementById('ai-monitor-messages');
  const handle = document.getElementById('ai-monitor-resize-handle');
  if (!messages || !handle) return;
  let savedHeight = 0;
  try {
    savedHeight = Number(localStorage.getItem(_AI_MONITOR_HEIGHT_KEY)) || 0;
  } catch { /* Storage may be unavailable in private browsing. */ }
  if (savedHeight) setAIMonitorHeight(savedHeight);

  let drag = null;
  handle.addEventListener('pointerdown', function(event) {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    event.preventDefault();
    drag = {
      pointerId: event.pointerId,
      startY: event.clientY,
      startHeight: messages.getBoundingClientRect().height
    };
    handle.classList.add('dragging');
    document.body.classList.add('ai-monitor-resizing');
    handle.setPointerCapture?.(event.pointerId);
  });
  handle.addEventListener('pointermove', function(event) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    event.preventDefault();
    setAIMonitorHeight(drag.startHeight + event.clientY - drag.startY);
  });
  const finishDrag = function(event) {
    if (!drag || event.pointerId !== drag.pointerId) return;
    const height = messages.getBoundingClientRect().height;
    drag = null;
    handle.classList.remove('dragging');
    document.body.classList.remove('ai-monitor-resizing');
    setAIMonitorHeight(height, true);
  };
  handle.addEventListener('pointerup', finishDrag);
  handle.addEventListener('pointercancel', finishDrag);
  handle.addEventListener('lostpointercapture', finishDrag);
  handle.addEventListener('keydown', function(event) {
    const bounds = aiMonitorHeightBounds();
    let height = messages.getBoundingClientRect().height;
    if (event.key === 'ArrowUp') height -= event.shiftKey ? 72 : 24;
    else if (event.key === 'ArrowDown') height += event.shiftKey ? 72 : 24;
    else if (event.key === 'Home') height = bounds.min;
    else if (event.key === 'End') height = bounds.max;
    else return;
    event.preventDefault();
    setAIMonitorHeight(height, true);
  });
  if (!savedHeight) {
    handle.setAttribute('aria-valuenow', String(Math.round(messages.getBoundingClientRect().height)));
  }
}

initializeAIMonitorResize();

async function optimizeAIMonitorImage(file) {
  if (file.size <= 850 * 1024 || !['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
    return file;
  }
  const source = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = source;
    await image.decode();
    const scale = Math.min(1, 1600 / Math.max(image.naturalWidth, image.naturalHeight));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
    const context = canvas.getContext('2d');
    context.fillStyle = '#fff';
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);

    let blob = null;
    for (const quality of [0.82, 0.68, 0.55]) {
      blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
      if (blob && blob.size <= 850 * 1024) break;
    }
    if (!blob) return file;
    const name = file.name.replace(/\.[^.]+$/, '') + '.jpg';
    return new File([blob], name, {type: 'image/jpeg', lastModified: file.lastModified});
  } catch (_) {
    return file;
  } finally {
    URL.revokeObjectURL(source);
  }
}

async function copyAIMonitorText(value, button) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
    } else {
      const fallback = document.createElement('textarea');
      fallback.value = value;
      fallback.style.position = 'fixed';
      fallback.style.opacity = '0';
      document.body.appendChild(fallback);
      fallback.select();
      document.execCommand('copy');
      fallback.remove();
    }
    button.classList.add('is-copied');
    button.setAttribute('aria-label', 'Copied');
    button.title = 'Copied';
  } catch (_) {
    button.setAttribute('aria-label', 'Copy failed');
    button.title = 'Copy failed';
  }
  setTimeout(() => {
    button.classList.remove('is-copied');
    button.setAttribute('aria-label', button.dataset.copyLabel || 'Copy');
    button.title = button.dataset.copyLabel || 'Copy';
  }, 1400);
}

function makeAIMonitorCopyButton(value, label, className = '') {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = `ai-monitor-copy btn-icon ${className}`.trim();
  button.innerHTML = adminIcon('copy', 'icon-copy') + adminIcon('check', 'icon-check');
  button.title = label;
  button.dataset.copyLabel = label;
  button.setAttribute('aria-label', label);
  button.addEventListener('click', () => copyAIMonitorText(value, button));
  return button;
}

function renderSafeAIHtml(container, renderedHtml, fallbackText) {
  if (!renderedHtml) {
    container.textContent = fallbackText;
    return;
  }
  const template = document.createElement('template');
  template.innerHTML = renderedHtml;
  const allowedTags = new Set([
    'A', 'BLOCKQUOTE', 'BR', 'CODE', 'DEL', 'EM', 'H1', 'H2', 'H3',
    'H4', 'H5', 'H6', 'HR', 'LI', 'OL', 'P', 'PRE', 'S', 'STRONG', 'TABLE',
    'TBODY', 'TD', 'TH', 'THEAD', 'TR', 'UL'
  ]);
  Array.from(template.content.querySelectorAll('*')).forEach((element) => {
    if (!allowedTags.has(element.tagName)) {
      if (['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'TEMPLATE'].includes(element.tagName)) {
        element.remove();
      } else {
        element.replaceWith(document.createTextNode(element.textContent || ''));
      }
      return;
    }
    Array.from(element.attributes).forEach((attribute) => {
      const keep = element.tagName === 'A' && ['href', 'title'].includes(attribute.name);
      if (!keep) element.removeAttribute(attribute.name);
    });
    if (element.tagName === 'A') {
      const href = element.getAttribute('href') || '';
      let allowed = href.startsWith('#');
      try {
        const target = new URL(href, window.location.origin);
        allowed = allowed || ['http:', 'https:', 'mailto:'].includes(target.protocol);
        if (allowed && target.origin !== window.location.origin && target.protocol !== 'mailto:') {
          element.target = '_blank';
          element.rel = 'noopener noreferrer';
        }
      } catch (_) {
        allowed = false;
      }
      if (!allowed) element.removeAttribute('href');
    }
  });
  template.content.querySelectorAll('table').forEach((table) => {
    const scroll = document.createElement('div');
    scroll.className = 'ai-monitor-table-scroll';
    table.replaceWith(scroll);
    scroll.appendChild(table);
  });
  container.replaceChildren(template.content);
  container.querySelectorAll('pre').forEach((pre) => {
    const code = pre.querySelector('code');
    const value = (code || pre).textContent || '';
    if (!value) return;
    pre.classList.add('ai-monitor-code-block');
    pre.appendChild(makeAIMonitorCopyButton(value, 'Copy code', 'ai-monitor-code-copy'));
  });
}

function renderAIMonitorReasoning(body, reasoning, renderedHtml) {
  let details = body.querySelector('.ai-monitor-reasoning');
  if (!reasoning) {
    details?.remove();
    return;
  }
  if (!details) {
    details = document.createElement('details');
    details.className = 'ai-monitor-reasoning';
    details.open = true;
    const summary = document.createElement('summary');
    summary.textContent = 'Reasoning summary';
    const text = document.createElement('div');
    text.className = 'ai-monitor-reasoning-text';
    details.append(summary, text);
    const answer = body.querySelector('.ai-monitor-message-text');
    answer ? body.insertBefore(details, answer) : body.appendChild(details);
  }
  renderSafeAIHtml(
    details.querySelector('.ai-monitor-reasoning-text'),
    renderedHtml,
    reasoning
  );
}

function renderAIMonitorReplyActions(body, content) {
  body.querySelector('.ai-monitor-message-actions')?.remove();
  if (!content) return;
  const actions = document.createElement('div');
  actions.className = 'ai-monitor-message-actions';
  actions.appendChild(makeAIMonitorCopyButton(content, 'Copy response'));
  body.appendChild(actions);
}

function renderAIMonitorMedia(body, images) {
  const signature = images.map((image) => image.src).join('\n');
  const existing = body.querySelector('.ai-monitor-message-media');
  if (existing?.dataset.signature === signature) return;
  existing?.remove();
  if (!images.length) return;
  const media = document.createElement('div');
  media.className = 'ai-monitor-message-media';
  media.dataset.signature = signature;
  images.forEach((image) => {
    const element = document.createElement('img');
    element.src = image.src;
    element.alt = image.alt || 'AI monitor image';
    element.loading = 'lazy';
    media.appendChild(element);
  });
  const actions = body.querySelector('.ai-monitor-message-actions');
  actions ? body.insertBefore(media, actions) : body.appendChild(media);
}

function appendAIMonitorMessage(
  role,
  content,
  images = [],
  renderedHtml = '',
  reasoning = '',
  reasoningHtml = '',
  remember = true
) {
  const container = document.getElementById('ai-monitor-messages');
  const empty = document.getElementById('ai-monitor-empty');
  if (!container) return;
  empty?.remove();

  const message = document.createElement('div');
  message.className = 'ai-monitor-message ' + role;
  const body = document.createElement('div');
  body.className = 'ai-monitor-message-body';
  const text = document.createElement('div');
  text.className = 'ai-monitor-message-text';
  if (role === 'assistant') {
    renderSafeAIHtml(text, renderedHtml, content);
  } else {
    text.textContent = content;
  }
  if (role === 'assistant') renderAIMonitorReasoning(body, reasoning, reasoningHtml);
  body.appendChild(text);

  renderAIMonitorMedia(body, images);
  if (role === 'assistant') renderAIMonitorReplyActions(body, content);
  message.appendChild(body);
  container.appendChild(message);
  while (container.childElementCount > MAX_MONITOR_MESSAGES) {
    const oldest = container.firstElementChild;
    oldest.querySelectorAll('img[src^="blob:"]').forEach(image => URL.revokeObjectURL(image.src));
    oldest.remove();
  }
  container.scrollTop = container.scrollHeight;

  if (remember && (role === 'user' || role === 'assistant')) {
    const imageNote = images.length
      ? `\n[Images: ${images.map((image) => image.alt || 'image').join(', ')}]`
      : '';
    _aiMonitorMessages.push({role, content: content + imageNote});
    if (_aiMonitorMessages.length > 20) _aiMonitorMessages.shift();
  }
  return message;
}

function renderAIMonitorAttachments() {
  const container = document.getElementById('ai-monitor-attachments');
  if (!container) return;
  container.replaceChildren();
  container.hidden = _aiMonitorPendingImages.length === 0;
  _aiMonitorPendingImages.forEach((item, index) => {
    const preview = document.createElement('div');
    preview.className = 'ai-monitor-attachment';
    const image = document.createElement('img');
    image.src = item.url;
    image.alt = item.file.name;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = '×';
    remove.setAttribute('aria-label', `Remove ${item.file.name}`);
    remove.addEventListener('click', () => removeAIMonitorImage(index));
    preview.append(image, remove);
    container.appendChild(preview);
  });
}

function selectAIMonitorImages(event) {
  const selected = Array.from(event.target.files || []);
  let rejected = false;
  for (const file of selected) {
    if (_aiMonitorPendingImages.length >= 3) {
      rejected = true;
      break;
    }
    if (file.size > 5 * 1024 * 1024) {
      rejected = true;
      continue;
    }
    _aiMonitorPendingImages.push({file, url: URL.createObjectURL(file)});
  }
  event.target.value = '';
  renderAIMonitorAttachments();
  if (rejected) {
    appendAIMonitorMessage('error', 'Use up to 3 PNG, JPEG, WebP, or HEIC images, 5MB each.');
  }
}

function removeAIMonitorImage(index) {
  const removed = _aiMonitorPendingImages.splice(index, 1)[0];
  if (removed) URL.revokeObjectURL(removed.url);
  renderAIMonitorAttachments();
}

function setAIMonitorBusy(busy) {
  _aiMonitorBusy = busy;
  const input = document.getElementById('ai-monitor-input');
  const button = document.getElementById('ai-monitor-send');
  const imageInput = document.getElementById('ai-monitor-images');
  const attach = document.getElementById('ai-monitor-attach');
  if (input) input.disabled = busy;
  if (imageInput) imageInput.disabled = busy;
  attach?.classList.toggle('disabled', busy);
  if (button) {
    button.disabled = false;
    button.classList.toggle('stop', busy);
    setAdminIconButtonState(button, busy ? 'Stop diagnosis' : 'Send diagnosis', false, busy ? 'stop' : 'send');
  }
  setAIMonitorStatus(busy ? 'Checking' : 'Ready', busy);
}

function renderAIMonitorStatus(element, text, animated) {
  if (!element) return;
  const label = String(text || '').trim().replace(/[.\u2026]+$/, '') || 'Working';
  const animationState = animated ? 'true' : 'false';
  if (
    element.dataset.statusLabel === label
    && element.dataset.statusAnimated === animationState
  ) {
    return;
  }
  element.dataset.statusLabel = label;
  element.dataset.statusAnimated = animationState;
  element.replaceChildren(document.createTextNode(label));
  if (animated) {
    const dots = document.createElement('span');
    dots.className = 'ai-monitor-dots';
    dots.setAttribute('aria-hidden', 'true');
    for (let index = 0; index < 3; index += 1) {
      const dot = document.createElement('span');
      dot.textContent = '.';
      dots.appendChild(dot);
    }
    element.appendChild(dots);
  }
  element.setAttribute('aria-label', animated ? `${label}...` : label);
}

function setAIMonitorStatus(text, animated = _aiMonitorBusy) {
  const status = document.getElementById('ai-monitor-status');
  renderAIMonitorStatus(status, text, animated);
}

function rememberAIMonitorJob(jobId) {
  _aiMonitorActiveJobId = jobId;
  try {
    localStorage.setItem(_AI_MONITOR_JOB_KEY, jobId);
  } catch { /* Storage may be unavailable in private browsing. */ }
}

function clearAIMonitorJob() {
  if (_aiMonitorPollTimer) clearTimeout(_aiMonitorPollTimer);
  _aiMonitorPollTimer = null;
  _aiMonitorActiveJobId = '';
  _aiMonitorPollFailures = 0;
  _aiMonitorStopRequested = false;
  _aiMonitorJobAccepted = false;
  try {
    localStorage.removeItem(_AI_MONITOR_JOB_KEY);
  } catch { /* Storage may be unavailable in private browsing. */ }
}

function clearAIMonitorProgress() {
  _aiMonitorStreamingMessage?.remove();
  _aiMonitorStreamingMessage = null;
}

function updateAIMonitorProgress(data) {
  const answer = data.answer || '';
  const reasoning = data.reasoning || '';
  if (!_aiMonitorStreamingMessage) {
    _aiMonitorStreamingMessage = appendAIMonitorMessage(
      'assistant', '', [], '', '', '', false
    );
  }
  const body = _aiMonitorStreamingMessage.querySelector('.ai-monitor-message-body');
  let activity = body.querySelector('.ai-monitor-activity');
  if (!activity) {
    activity = document.createElement('div');
    activity.className = 'ai-monitor-activity';
    body.prepend(activity);
  }
  renderAIMonitorStatus(
    activity,
    data.activity || (answer ? 'Responding' : 'Thinking'),
    true
  );
  renderAIMonitorReasoning(body, reasoning, data.reasoning_html || '');
  renderSafeAIHtml(
    body.querySelector('.ai-monitor-message-text'),
    data.answer_html || '',
    answer
  );
  renderAIMonitorMedia(body, aiMonitorResponseImages(data.images));
  const container = document.getElementById('ai-monitor-messages');
  container.scrollTop = container.scrollHeight;
}

function aiMonitorResponseImages(images) {
  return (images || []).map((reference) => {
    const generated = reference.startsWith('generated:');
    const value = generated ? reference.slice('generated:'.length) : reference;
    return {
      src: generated
        ? `/admin/api/ai-monitor/image?token=${encodeURIComponent(value)}`
        : `/admin/api/ai-monitor/image?path=${encodeURIComponent(value)}`,
      alt: generated ? 'Generated image' : (value.split('/').pop() || 'AI monitor image')
    };
  });
}

function scheduleAIMonitorPoll(jobId, delay = 400) {
  if (_aiMonitorPollTimer) clearTimeout(_aiMonitorPollTimer);
  _aiMonitorPollTimer = setTimeout(() => pollAIMonitorJob(jobId), delay);
}

async function pollAIMonitorJob(jobId) {
  if (!jobId || jobId !== _aiMonitorActiveJobId) return;
  if (document.hidden) {
    setAIMonitorStatus('Waiting');
    return;
  }
  try {
    const response = await fetch(`/admin/api/ai-monitor/query/${encodeURIComponent(jobId)}`, {
      cache: 'no-store'
    });
    const data = await response.json().catch(() => ({}));
    _aiMonitorPollFailures = 0;
    if (response.status === 202) {
      _aiMonitorJobAccepted = true;
      updateAIMonitorProgress(data);
      setAIMonitorStatus(data.activity || 'Checking');
      scheduleAIMonitorPoll(jobId);
      return;
    }
    if (!response.ok || !data.success) {
      clearAIMonitorProgress();
      clearAIMonitorJob();
      setAIMonitorBusy(false);
      appendAIMonitorMessage('error', data.message || `HTTP ${response.status}`);
      return;
    }
    appendAIMonitorMessage(
      'assistant',
      data.answer || '',
      aiMonitorResponseImages(data.images),
      data.answer_html || '',
      data.reasoning || '',
      data.reasoning_html || ''
    );
    clearAIMonitorProgress();
    clearAIMonitorJob();
    setAIMonitorBusy(false);
    document.getElementById('ai-monitor-input')?.focus();
  } catch (_) {
    _aiMonitorPollFailures += 1;
    setAIMonitorStatus('Reconnecting');
    if (_aiMonitorPollFailures >= 8) {
      clearAIMonitorProgress();
      clearAIMonitorJob();
      setAIMonitorBusy(false);
      appendAIMonitorMessage('error', 'Could not reconnect to the diagnosis.');
    } else {
      scheduleAIMonitorPoll(jobId, 2000);
    }
  }
}

async function stopAIMonitor() {
  if (!_aiMonitorActiveJobId) return;
  _aiMonitorStopRequested = true;
  const button = document.getElementById('ai-monitor-send');
  if (button) button.disabled = true;
  setAIMonitorStatus('Stopping');
  if (!_aiMonitorJobAccepted) return;
  try {
    const response = await fetch(
      `/admin/api/ai-monitor/query/${encodeURIComponent(_aiMonitorActiveJobId)}`,
      {method: 'DELETE', headers: {'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken}}
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) throw new Error(data.message || `HTTP ${response.status}`);
    scheduleAIMonitorPoll(_aiMonitorActiveJobId, 100);
  } catch (error) {
    _aiMonitorStopRequested = false;
    if (button) button.disabled = false;
    setAIMonitorStatus('Stop failed', false);
    appendAIMonitorMessage('error', error.message || 'Could not stop the operation.');
  }
}

async function askAIMonitor(event) {
  event.preventDefault();
  if (_aiMonitorBusy) {
    stopAIMonitor();
    return;
  }

  const input = document.getElementById('ai-monitor-input');
  const question = input?.value.trim() || '';
  if (!question && !_aiMonitorPendingImages.length) return;

  const recentMessages = _aiMonitorMessages.slice(-20);
  const history = recentMessages.map(({role, content}) => ({role, content}));
  const currentImages = _aiMonitorPendingImages;
  appendAIMonitorMessage(
    'user',
    question,
    currentImages.map((item) => ({src: item.url, alt: item.file.name}))
  );
  _aiMonitorPendingImages = [];
  renderAIMonitorAttachments();
  input.value = '';
  clearAIMonitorProgress();
  _aiMonitorStopRequested = false;
  _aiMonitorJobAccepted = false;
  setAIMonitorBusy(true);

  const jobId = typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : Array.from(crypto.getRandomValues(new Uint8Array(18)), byte => byte.toString(16).padStart(2, '0')).join('');
  rememberAIMonitorJob(jobId);
  try {
    const payload = new FormData();
    payload.append('job_id', jobId);
    payload.append('question', question);
    payload.append('history', JSON.stringify(history));
    const uploadImages = [];
    for (const {file} of currentImages) {
      if (_aiMonitorStopRequested) break;
      uploadImages.push(await optimizeAIMonitorImage(file));
    }
    if (_aiMonitorStopRequested) {
      clearAIMonitorJob();
      setAIMonitorBusy(false);
      return;
    }
    uploadImages.forEach((file) => payload.append('images', file, file.name));
    const response = await fetch('/admin/api/ai-monitor/query', {
      method: 'POST',
      headers: {
        'X-CSRFToken': window.JIETNG_ADMIN_CONFIG.csrfToken
      },
      body: payload
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) {
      clearAIMonitorJob();
      setAIMonitorBusy(false);
      appendAIMonitorMessage('error', data.message || `HTTP ${response.status}`);
      return;
    }
    rememberAIMonitorJob(data.job_id || jobId);
    _aiMonitorJobAccepted = true;
    if (_aiMonitorStopRequested) {
      stopAIMonitor();
      return;
    }
    pollAIMonitorJob(_aiMonitorActiveJobId);
  } catch (_) {
    setAIMonitorStatus('Reconnecting');
    scheduleAIMonitorPoll(jobId, 1200);
  }
}

function handleAIMonitorKeydown(event) {
  const mobileInput = window.matchMedia('(max-width: 768px), (pointer: coarse)').matches;
  if (mobileInput) return;
  const selectingCandidate = _aiMonitorComposing
    || event.isComposing
    || event.keyCode === 229
    || Date.now() - _aiMonitorCompositionEndedAt < 150;
  if (event.key === 'Enter' && !event.shiftKey && !selectingCandidate) {
    event.preventDefault();
    document.getElementById('ai-monitor-form')?.requestSubmit();
  }
}

function useAIMonitorPrompt(prompt) {
  const input = document.getElementById('ai-monitor-input');
  if (!input || _aiMonitorBusy) return;
  input.value = prompt;
  input.focus();
  input.setSelectionRange(input.value.length, input.value.length);
}

const _aiMonitorInput = document.getElementById('ai-monitor-input');
_aiMonitorInput?.addEventListener('compositionstart', function() {
  _aiMonitorComposing = true;
});
_aiMonitorInput?.addEventListener('compositionend', function() {
  _aiMonitorComposing = false;
  _aiMonitorCompositionEndedAt = Date.now();
});

document.addEventListener('visibilitychange', function() {
  if (document.hidden) return;
  if (!_aiMonitorActiveJobId) return;
  setAIMonitorBusy(true);
  pollAIMonitorJob(_aiMonitorActiveJobId);
});

if (_aiMonitorActiveJobId) {
  _aiMonitorJobAccepted = true;
  setAIMonitorBusy(true);
  pollAIMonitorJob(_aiMonitorActiveJobId);
}
