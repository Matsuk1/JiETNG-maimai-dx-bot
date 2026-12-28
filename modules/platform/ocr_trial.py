"""Browser-only OCR trial. No account write, no implicit training consent on the wire."""

import logging
import secrets
import threading
import time

from flask import jsonify, render_template, request, session

from modules.platform import service, store
from modules.platform.locale import translate
from modules.score_recognition import recognizer, trial_samples
from modules.score_recognition.image_input import normalize_trial_photo, verify_score_image
from modules.score_recognition.results import ScoreImageTooLargeError
from shared.score_rules import JUDGEMENT_ROWS, JUDGEMENT_VALUES

logger = logging.getLogger(__name__)
_slot = threading.Lock()
_upload_slot = threading.Lock()
_pending_lock = threading.Lock()
# One core worker, bounded private RAM only. No uploaded file is a training
# sample until the visitor explicitly requests a scan with training enabled.
_pending = {}
UPLOAD_TTL = 300
UPLOAD_BUDGET = 96 * 1024**2
SLOTS = [(row, field) for row in JUDGEMENT_ROWS for field in JUDGEMENT_VALUES]


def report_for(result):
    validation = result.get("validation") or {}
    parsed = result.get("parsed") or {}
    table = parsed.get("sub_judgement") or {}
    samples = {(x["row"], x["column"]): x for x in result.get("cell_samples", [])}
    cells = []
    for row, column in SLOTS:
        cell = samples.get((row, column), {})
        text = cell.get("text", "")
        value = (table.get(row) or {}).get(column)
        check = not text or cell.get("confidence", 0) < 0.9 or str(value) != text
        cells.append(dict(cell, row=row, column=column, text=text, check=check, validated_value=value))
    calc = validation.get("achievement_calc") or {}
    passed = bool(validation.get("song_id") and validation.get("chart_metadata_confirmed")
                  and calc.get("consistent") and calc.get("complete")
                  and not recognizer.score_recognition_needs_manual_fix(result)
                  and not any(c["check"] for c in cells))
    return dict(
        title=parsed.get("title"), achievement=parsed.get("achievement"), difficulty=validation.get("difficulty"),
        cells=cells, passed=passed, failed=len(samples) < len(SLOTS) or calc.get("consistent") is False,
        layout=(result.get("crop_metadata") or {}).get("layout"), count=len(samples),
    )


def _key(token):
    return store.digest(session["csrf_token"] + ":" + token)


def _remove(key):
    with _pending_lock:
        entry = _pending.pop(key, None)
        if entry:
            entry[2].cancel()
            if entry[0] > time.monotonic():
                return entry[1]
    return None


def _receive():
    from modules.application import SCORE_RECOGNITION_API_MAX_IMAGE_BYTES as maximum

    uploaded = request.files.get("image")
    if not uploaded or len(request.files.getlist("image")) != 1:
        return jsonify(error=translate("请选择一张成绩图")), 400
    if not _upload_slot.acquire(blocking=False):
        return jsonify(error=translate("识别服务正忙，请稍后重试。")), 503
    try:
        data = uploaded.stream.read(maximum + 1)
        if len(data) > maximum:
            return jsonify(error="payload_too_large"), 413
        data = normalize_trial_photo(data)
        verify_score_image(data)
        return data
    except ScoreImageTooLargeError:
        return jsonify(error="payload_too_large"), 413
    except (ValueError, EOFError) as exc:
        logger.info("OCR trial input rejected (%s)", type(exc).__name__)
        return jsonify(code="image_decode_failed", error=translate("图片解码失败，请重新保存图片或上传截图。")), 400
    finally:
        _upload_slot.release()


def upload():
    if request.method == "DELETE":
        _remove(_key(request.form.get("upload", "")))
        return "", 204
    try:
        store.limit("trial-upload:" + str(request.remote_addr), 12, 60)
    except store.TooMany:
        return jsonify(error=translate("操作过于频繁，请稍后再试")), 429
    data = _receive()
    if not isinstance(data, bytes):
        return data
    token = secrets.token_urlsafe(32)
    key = _key(token)
    with _pending_lock:
        if len(_pending) >= 32 or sum(len(item[1]) for item in _pending.values()) + len(data) > UPLOAD_BUDGET:
            return jsonify(error=translate("识别服务正忙，请稍后重试。")), 503
        timer = threading.Timer(UPLOAD_TTL, _remove, args=(key,))
        timer.daemon = True
        _pending[key] = (time.monotonic() + UPLOAD_TTL, data, timer)
        timer.start()
    return jsonify(upload=token)


def scan():
    try:
        store.limit("trial-ocr:" + str(request.remote_addr), 5, 60)
    except store.TooMany:
        return jsonify(error=translate("操作过于频繁，请稍后再试")), 429
    if not _slot.acquire(blocking=False):
        return jsonify(error=translate("识别服务正忙，请稍后重试。")), 503
    try:
        if "upload" in request.form:
            data = _remove(_key(request.form["upload"]))
            if data is None:
                return jsonify(code="upload_expired"), 410
        else:
            # Pages opened before the split still submit their image on click.
            data = _receive()
            if not isinstance(data, bytes):
                return data
        aid = service.require_session()
        region = store.profile(aid).region if aid else "jp"
        try:
            raw = recognizer.recognize_score_image_bytes(data, ver=region, include_cells=True)
            result = recognizer.validate_recognized_judgement(raw, ver=region, image_bytes=data)
            report = report_for(result)
        except ValueError:
            report = report_for({})
        except Exception:
            logger.exception("OCR trial unavailable")
            return jsonify(error=translate("识别服务正忙，请稍后重试。")), 503

        consent = request.form.getlist("training") == ["yes"]
        receipt = None
        if consent:
            try:
                receipt = trial_samples.save(data, report)
            except Exception:
                logger.exception("OCR training sample could not be saved")
        return render_template("player/ocr_result.html", report=report, consent=consent, receipt=receipt)
    finally:
        _slot.release()


def review():
    store.limit("trial-feedback:" + str(request.remote_addr), 40, 60)
    action = request.form.get("verdict", "")
    selected = set(request.form.getlist("mistake"))
    mistakes = [dict(row=r, column=c) for r, c in SLOTS if f"{r}.{c}" in selected]
    if len(selected) != len(mistakes) or (selected and action == "correct"):
        return jsonify(ok=False), 400
    if not trial_samples.feedback(request.form.get("receipt", ""), action, mistakes if action == "errors" else []):
        return jsonify(ok=False), 404
    return jsonify(ok=True)
