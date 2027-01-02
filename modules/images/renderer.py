"""Offline HTML/CSS image rendering on one bounded, thread-confined browser worker.

The public boundary remains a Pillow image for upload/encoding compatibility.
No application data is interpreted as HTML; Jinja templates autoescape by default.
"""

import atexit
import base64
import gc
import hashlib
import logging
import os
import threading
import time
from concurrent.futures import Future
from contextlib import contextmanager, suppress
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from queue import Empty, Full, Queue

import psutil
from jinja2 import Environment, FileSystemLoader, select_autoescape
from PIL import Image

# Large user backgrounds should not occupy every entry in the shared icon cache.
MAX_CACHED_IMAGE_BYTES = 256 * 1024
MAX_RENDER_PIXELS = 40_000_000
MAX_RENDER_EDGE = 32767
ROOT = Path(__file__).resolve().parents[2]
_ENV = Environment(
    loader=FileSystemLoader(ROOT / 'templates' / 'images'),
    autoescape=select_autoescape(['html']),
    trim_blocks=True,
    lstrip_blocks=True,
)
MAX_PENDING = 8
RENDER_TIMEOUT = 30
REQUEST_TIMEOUT = 45
_queue = Queue(maxsize=MAX_PENDING)
_worker_thread = None
_worker_lock = threading.Lock()
_slots = threading.BoundedSemaphore(MAX_PENDING)
_playwright = None
_browser = None
_page = None
RENDERER_IDLE_SECONDS = max(0, float(os.getenv('JIETNG_RENDERER_IDLE_SECONDS', '300')))


def image_uri(image):
    with BytesIO() as buffer:
        # Intermediate transport: favor encoding speed; pixels remain lossless.
        image.save(buffer, format='PNG', compress_level=1)
        return 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')


def file_uri(path):
    """Embed local assets, including fonts, so Chromium needs no network access."""
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    if not path.is_file():
        return ''
    stat = path.stat()
    if stat.st_size > MAX_CACHED_IMAGE_BYTES and path.suffix.lower() != ".ttf":
        return _encode_file_uri(path)
    return _file_uri(str(path), stat.st_mtime_ns)


@lru_cache(maxsize=128)
def _file_uri(path, modified):
    return _encode_file_uri(path)


def _encode_file_uri(path):
    import mimetypes

    from modules.images.inputs import MAX_BACKGROUND_PIXELS, open_image

    mime = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    if mime.startswith('image/'):
        try:
            with open_image(path, max_pixels=MAX_BACKGROUND_PIXELS) as asset:
                asset.verify()
        except (OSError, ValueError):
            logging.getLogger(__name__).warning('Invalid optional image asset: %s', path)
            return ''
    return f'data:{mime};base64,' + base64.b64encode(Path(path).read_bytes()).decode('ascii')


def template(name, skin=None, **data):
    from modules.images.skins import current_skin, resolve_template

    skin = current_skin() if skin is None else skin
    return _ENV.get_template(resolve_template(name, skin)).render(**data)


@contextmanager
def _browser_deadline():
    """Playwright's default timeout does not cover evaluate() or a crashed page.

    Interrupt only this worker's browser. Let its owning thread handle the
    disconnect and launch a clean browser on the next request. Never replay.
    """
    stopped = threading.Event()

    def interrupt():
        logging.getLogger(__name__).error("[Renderer] Browser deadline exceeded; recycling Chromium")
        # The pinned sync Playwright transport owns a dedicated Node driver.
        # Never select processes by name or touch another worker's browser.
        try:
            driver = psutil.Process(_playwright._impl_obj._connection._transport._proc.pid)
            if driver.ppid() != os.getpid():
                return
            for child in driver.children():
                with suppress(psutil.NoSuchProcess):
                    child.kill()
            if not stopped.wait(3):
                driver.kill()
        except (AttributeError, psutil.Error):
            logging.getLogger(__name__).warning("[Renderer] Driver unavailable during recovery")

    timer = threading.Timer(RENDER_TIMEOUT, interrupt)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        stopped.set()
        timer.cancel()
        timer.join()


def _close_browser():
    global _browser, _playwright, _page
    try:
        if _browser is not None:
            _browser.close()
    finally:
        _browser = None
        _page = None
        if _playwright is not None:
            try:
                _playwright.stop()
            finally:
                _playwright = None


def _ensure_page(width, height):
    global _playwright, _browser, _page
    from playwright.sync_api import sync_playwright

    if _browser is None or not _browser.is_connected():
        _close_browser()
        _playwright = sync_playwright().start()
        _browser = _playwright.chromium.launch(headless=True)
    if _page is None or _page.is_closed():
        _page = _browser.new_page(
            viewport={'width': width, 'height': height or 800}, device_scale_factor=1, reduced_motion='reduce'
        )
        _page.route('**/*', lambda route: route.abort())
        _page.set_default_timeout(30000)
        _page.set_content(
            template(
                'document.html',
                body='',
                width=width,
                height=height,
                font=file_uri('assets/fonts/line_seed_jietng.ttf'),
            )
        )


def _check_dimensions(width, height):
    if min(width, height) < 1:
        raise ValueError("Image dimensions must be positive")
    if max(width, height) > MAX_RENDER_EDGE or width * height > MAX_RENDER_PIXELS:
        raise ValueError("Image exceeds the rendering size limit")


def _screenshot(body, width, height):
    global _page
    started = time.perf_counter()
    try:
        _ensure_page(width, height)
        ready = time.perf_counter()
        _page.set_viewport_size({'width': width, 'height': min(height or 800, 2000)})
        _page.evaluate(
            """({body,width,height}) => {
            const root = document.getElementById('image-root');
            root.style.width = width + 'px';
            root.style.height = height ? height + 'px' : 'auto';
            root.innerHTML = body;
        }""",
            dict(body=body, width=width, height=height),
        )
        measured_height = _page.evaluate("""async () => {
            await document.fonts.ready;
            await Promise.all([...document.images].map(img => img.decode()));
            // Binary-search all overflowing labels together. Each round writes
            // every size before reading layout, avoiding per-label reflows.
            let pending = [...document.querySelectorAll('[data-fit]')].map(el => ({
                el, maximum: parseFloat(getComputedStyle(el).fontSize),
                minimum: Number(el.dataset.fit) || 12,
                overflow: el.scrollWidth > el.clientWidth,
            })).filter(item => item.overflow && item.maximum > item.minimum)
              .map(item => ({...item, low: 1,
                  high: Math.ceil(item.maximum - item.minimum)}));
            while (pending.length) {
                for (const item of pending) {
                    item.mid = Math.floor((item.low + item.high) / 2);
                    item.el.style.fontSize = `${item.maximum - item.mid}px`;
                }
                const measured = pending.map(item => ({item,
                    overflow: item.el.scrollWidth > item.el.clientWidth}));
                for (const {item, overflow} of measured) {
                    if (overflow) item.low = item.mid + 1;
                    else item.high = item.mid;
                }
                const finished = pending.filter(item => item.low >= item.high);
                for (const item of finished) {
                    item.el.style.fontSize = `${item.maximum - item.high}px`;
                }
                pending = pending.filter(item => item.low < item.high);
            }
            return Math.ceil(document.getElementById('image-root').getBoundingClientRect().height);
        }""")
        _check_dimensions(width, measured_height)
        laid_out = time.perf_counter()
        png = _page.locator('#image-root').screenshot(type='png', omit_background=True, animations='disabled')
        logging.getLogger(__name__).info(
            '[Renderer] render: width=%s height=%s browser=%.3fs layout_assets=%.3fs screenshot=%.3fs png_kb=%.1f',
            width,
            height or 'auto',
            ready - started,
            laid_out - ready,
            time.perf_counter() - laid_out,
            len(png) / 1024,
        )
        _page.evaluate("document.getElementById('image-root').replaceChildren()")
        return png
    except Exception:
        try:
            _close_browser()
        except Exception:
            logging.getLogger(__name__).warning("[Renderer] Disconnected during reset")
        raise


def render_html(body, width, height=None, *, reuse_layer=None):
    width = int(width)
    height = int(height) if height is not None else None
    _check_dimensions(width, height if height is not None else 1)
    deadline = time.monotonic() + REQUEST_TIMEOUT
    if not _slots.acquire(timeout=REQUEST_TIMEOUT):
        raise TimeoutError('Image renderer is busy; retry later')
    try:
        global _worker_thread
        with _worker_lock:
            if _worker_thread is None or not _worker_thread.is_alive():
                _worker_thread = threading.Thread(target=_work, name='image-renderer', daemon=True)
                _worker_thread.start()
            # Submit under the shutdown lock so the sentinel cannot overtake this job.
            future = Future()
            future.render_enqueued_at = time.perf_counter()
            future.deadline = deadline
            future.reuse_layer = reuse_layer
            try:
                _queue.put_nowait((future, body, width, height))
            except Full:
                raise TimeoutError("Image renderer queue is full") from None
        try:
            png = future.result(timeout=max(0, deadline - time.monotonic()))
        except TimeoutError:
            future.cancel()
            raise TimeoutError("Image render deadline exceeded") from None
        with BytesIO(png) as buffer, Image.open(buffer) as image:
            return image.convert('RGBA')
    finally:
        _slots.release()


def render_template(name, width, height=None, **data):
    # Repeated score requests often come from two channels. Only reuse the
    # score grid or its backing layer; never cache the final upload or URL.
    layer = name if name in ("records.html", "composition.html") else None
    return render_html(template(name, **data), width, height, reuse_layer=layer)


def _render_layer(recent, layer, body, width, height):
    """Worker-local, at most two compressed layers. Hash the actual embedded assets too."""
    now = time.monotonic()
    for name in list(recent):
        if recent[name][0] <= now:
            del recent[name]
    if not layer:
        return _screenshot(body, width, height)
    key = (width, height, hashlib.sha256(body.encode()).digest())
    cached = recent.get(layer)
    if cached and cached[1] == key:
        logging.getLogger(__name__).info("[Renderer] Reusing %s", layer)
        return cached[2]
    png = _screenshot(body, width, height)
    if len(png) <= 4 * 1024 * 1024:
        recent[layer] = (time.monotonic() + 60, key, png)
    return png


def warm_renderer():
    """Start the render worker and exercise its browser before serving jobs."""
    image = render_html('', 1, 1)
    image.close()


def _work():
    recent = {}
    try:
        while True:
            try:
                item = _queue.get(timeout=RENDERER_IDLE_SECONDS or None)
            except Empty:
                recent.clear()
                # Playwright handles belong to this thread. Never close them
                # from the application's periodic cleanup thread.
                try:
                    if _browser is not None or _playwright is not None:
                        with _browser_deadline():
                            _close_browser()
                            _file_uri.cache_clear()
                            gc.collect()
                            _ensure_page(800, 800)
                        logging.getLogger(__name__).info('[Renderer] Rebuilt idle browser')
                except Exception:
                    logging.getLogger(__name__).exception(
                        '[Renderer] Idle browser rebuild failed; next render will retry'
                    )
                    try:
                        _close_browser()
                    except Exception:
                        logging.getLogger(__name__).exception(
                            '[Renderer] Failed to close browser after rebuild error'
                        )
                continue
            if item is None:
                _queue.task_done()
                return
            future, body, width, height = item
            if not future.set_running_or_notify_cancel():
                del item, future, body
                _queue.task_done()
                continue
            queued_at = getattr(future, 'render_enqueued_at', None)
            if queued_at is not None:
                logging.getLogger(__name__).info(
                    '[Renderer] queue_wait=%.3fs', time.perf_counter() - queued_at
                )
            try:
                if time.monotonic() >= getattr(future, "deadline", float("inf")):
                    raise TimeoutError("Render expired in queue")
                with _browser_deadline():
                    png = _render_layer(recent, getattr(future, "reuse_layer", None), body, width, height)
                future.set_result(png)
                del png
            except Exception as exc:
                future.set_exception(exc)
            finally:
                # A waiting worker must not retain the previous HTML or PNG
                # through its Future, including after inference errors.
                del item, future, body
                _queue.task_done()
    finally:
        _close_browser()


def shutdown_renderer():
    global _worker_thread
    with _worker_lock:
        if _worker_thread is not None:
            try:
                _queue.put(None, timeout=1)
            except Full:
                return
            _worker_thread.join(timeout=5)
            if _worker_thread.is_alive():
                return
            _worker_thread = None


atexit.register(shutdown_renderer)


def _after_fork():
    # A prefork server must never reuse its parent's thread or Playwright pipes.
    global _queue, _worker_thread, _worker_lock, _slots, _playwright, _browser, _page
    _queue = Queue(maxsize=MAX_PENDING)
    _worker_thread = None
    _worker_lock = threading.Lock()
    _slots = threading.BoundedSemaphore(MAX_PENDING)
    _playwright = _browser = _page = None


if hasattr(os, 'register_at_fork'):
    os.register_at_fork(after_in_child=_after_fork)
