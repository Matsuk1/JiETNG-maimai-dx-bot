"""AI monitor job lifecycle, rendered answers and attachments."""

import json
import logging
import os
import re
import secrets
import threading
import time
from contextlib import closing
from dataclasses import dataclass
from io import BytesIO
from typing import Callable

from flask import jsonify, request, send_file, session
from markdown_it import MarkdownIt
from PIL import Image, UnidentifiedImageError

from modules.api import json_body
from modules.monitoring.codex_agent import (
    ask_codex,
    cancel_codex_session,
    get_generated_image,
    release_codex_session,
)
from modules.monitoring.codex_response import (
    CodexMonitorBusy,
    CodexMonitorCancelled,
    CodexMonitorError,
    CodexMonitorTimeout,
)
from modules.monitoring.file_access import is_asset_image, resolve_allowed_path

logger = logging.getLogger(__name__)

_markdown_renderer = (
    MarkdownIt("commonmark", {"breaks": True, "html": False, "linkify": False})
    .enable("table")
    .enable("strikethrough")
)


def render_markdown(source: str) -> str:
    return _markdown_renderer.render(source)


@dataclass
class _AIMonitorJob:
    session_id: str
    created_at: float
    status: str = "running"
    result: dict | None = None
    error: str = ""
    status_code: int = 500
    answer: str = ""
    reasoning: str = ""
    activity: str = "Starting"
    images: list[str] | None = None
    cancel_requested: bool = False


_ai_monitor_jobs: dict[str, _AIMonitorJob] = {}
_ai_monitor_jobs_lock = threading.Lock()
_AI_MONITOR_JOB_TTL_SECONDS = 3600
_AI_MONITOR_MAX_JOBS = 100
_AI_MONITOR_JOB_ID = re.compile(r"^[A-Za-z0-9_-]{16,80}$")
_AI_MONITOR_CONVERSATION_ID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_AI_MONITOR_MAX_CONVERSATIONS = 20
_AI_MONITOR_EMBEDDED_CONVERSATION = "embedded-panel"


def _ai_monitor_session(conversation_id: str, *, register=False):
    conversation_id = str(conversation_id or "").strip()
    if not _AI_MONITOR_CONVERSATION_ID.fullmatch(conversation_id):
        return None
    owner_id = session.setdefault("ai_monitor_owner_id", secrets.token_urlsafe(18))
    if register:
        conversations = list(session.get("ai_monitor_conversations", []))
        if conversation_id not in conversations:
            conversations.append(conversation_id)
            session["ai_monitor_conversations"] = conversations[-_AI_MONITOR_MAX_CONVERSATIONS:]
    return f"{owner_id}:{conversation_id}"


def _ai_monitor_job_belongs_to_admin(job):
    owner_id = session.get("ai_monitor_owner_id", "")
    return bool(owner_id) and job.session_id.startswith(f"{owner_id}:")


def _ai_monitor_images():
    uploads = request.files.getlist("images")
    if len(uploads) > 3:
        raise ValueError("At most 3 images are allowed")

    validated = []
    suffixes = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
    if any(
        upload.mimetype in {"image/heic", "image/heif"}
        or os.path.splitext(upload.filename or "")[1].lower() in {".heic", ".heif"}
        for upload in uploads
    ):
        from pillow_heif import register_heif_opener

        register_heif_opener()
    for uploaded in uploads:
        image_data = uploaded.read(5 * 1024 * 1024 + 1)
        if len(image_data) > 5 * 1024 * 1024:
            raise ValueError("Each image must be 5MB or smaller")
        if not image_data:
            raise ValueError("Attached image is empty")
        try:
            with Image.open(BytesIO(image_data)) as image:
                detected_format = image.format
                width, height = image.size
                if width < 1 or height < 1 or width * height > 40_000_000:
                    raise ValueError("Image dimensions are not supported")
                image.load()
                if detected_format in {"HEIC", "HEIF"}:
                    with BytesIO() as converted, closing(image.convert("RGB")) as rgb:
                        rgb.save(converted, format="JPEG", quality=90)
                        image_data = converted.getvalue()
                    detected_format = "JPEG"
        except (Image.DecompressionBombError, UnidentifiedImageError, OSError) as exc:
            raise ValueError("Only valid PNG, JPEG, WebP, or HEIC images are allowed") from exc
        if detected_format not in suffixes:
            raise ValueError("Only PNG, JPEG, WebP, or HEIC images are allowed")
        validated.append((suffixes[detected_format], image_data))
    return validated


def _cleanup_ai_monitor_jobs(now: float) -> None:
    expired = [
        job_id
        for job_id, job in _ai_monitor_jobs.items()
        if job.status != "running" and now - job.created_at >= _AI_MONITOR_JOB_TTL_SECONDS
    ]
    for job_id in expired:
        _ai_monitor_jobs.pop(job_id, None)


def _run_ai_monitor_job(
    job_id: str,
    session_id: str,
    question: str,
    history: list[dict[str, str]],
    image_inputs: list[tuple[str, bytes]],
    overview: Callable,
) -> None:
    def finish_if_cancelled() -> bool:
        with _ai_monitor_jobs_lock:
            job = _ai_monitor_jobs.get(job_id)
            if job is None or not job.cancel_requested:
                return False
            job.status = "stopped"
            job.status_code = 200
            job.activity = "Stopped"
            job.result = {
                "answer": job.answer,
                "answer_html": render_markdown(job.answer) if job.answer else "",
                "images": list(job.images or []),
            }
            return True

    def report_progress(progress: dict) -> None:
        with _ai_monitor_jobs_lock:
            job = _ai_monitor_jobs.get(job_id)
            if job is None or job.status != "running":
                return
            job.answer = progress.get("text", job.answer)
            job.reasoning = progress.get("reasoning", job.reasoning)
            job.activity = progress.get("activity", job.activity)
            images = progress.get("images")
            if isinstance(images, list):
                job.images = [str(image) for image in images[:4]]

    try:
        if finish_if_cancelled():
            return
        try:
            runtime_snapshot = overview(force_refresh=False)
        except Exception as exc:
            logger.warning("[AIMonitor] In-process snapshot unavailable: %s", exc)
            runtime_snapshot = {"available": False, "error": type(exc).__name__}
        if finish_if_cancelled():
            return
        response = ask_codex(
            question,
            session_id=session_id,
            runtime_snapshot=runtime_snapshot,
            history=history,
            image_inputs=image_inputs,
            progress_callback=report_progress,
        )
        update = {
            "status": "completed",
            "result": {
                "answer": response["text"],
                "answer_html": render_markdown(response["text"]),
                "images": response["images"],
            },
            "status_code": 200,
            "reasoning": response.get("reasoning", ""),
        }
    except CodexMonitorBusy as exc:
        update = {"status": "failed", "error": str(exc), "status_code": 429}
    except CodexMonitorCancelled:
        update = {"status": "stopped", "status_code": 200}
    except CodexMonitorTimeout as exc:
        logger.warning("[AIMonitor] Diagnosis timed out")
        update = {"status": "failed", "error": str(exc), "status_code": 504}
    except CodexMonitorError as exc:
        logger.warning("[AIMonitor] Diagnosis unavailable: %s", exc)
        update = {"status": "failed", "error": str(exc), "status_code": 503}
    except Exception as exc:
        logger.exception("[AIMonitor] Background diagnosis failed")
        update = {
            "status": "failed",
            "error": f"Diagnosis failed: {type(exc).__name__}",
            "status_code": 500,
        }
    with _ai_monitor_jobs_lock:
        job = _ai_monitor_jobs.get(job_id)
        if job is not None:
            job.status = update["status"]
            job.result = update.get("result")
            job.error = update.get("error", "")[:500]
            job.status_code = update["status_code"]
            if update.get("reasoning"):
                job.reasoning = update["reasoning"]
            if job.status == "completed" and job.result is not None:
                job.answer = job.result.get("answer", job.answer)
                job.images = list(job.result.get("images", []))
                job.activity = "Complete"
            elif job.status == "stopped":
                job.activity = "Stopped"
                job.result = {
                    "answer": job.answer,
                    "answer_html": render_markdown(job.answer) if job.answer else "",
                    "images": list(job.images or []),
                }


def submit_query(overview):

    if request.content_length and request.content_length > 16 * 1024 * 1024:
        return jsonify({"success": False, "message": "Request is too large"}), 413

    data = request.form if request.form or request.files else json_body()
    raw_history = data.get("history", [])
    if isinstance(raw_history, str):
        try:
            raw_history = json.loads(raw_history)
        except (TypeError, json.JSONDecodeError):
            raw_history = []
    try:
        image_inputs = _ai_monitor_images()
    except ValueError as exc:
        return jsonify({"success": False, "message": str(exc)}), 400

    question = str(data.get("question") or "").strip()
    if not question and image_inputs:
        question = "Analyze the attached image or images."
    if not question:
        return jsonify({"success": False, "message": "Question is required"}), 400
    if len(question) > 2000:
        return jsonify({"success": False, "message": "Question is too long"}), 400

    job_id = str(data.get("job_id") or secrets.token_urlsafe(24))
    if not _AI_MONITOR_JOB_ID.fullmatch(job_id):
        return jsonify({"success": False, "message": "Invalid job ID"}), 400
    conversation_id = str(data.get("conversation_id") or _AI_MONITOR_EMBEDDED_CONVERSATION).strip()
    session_id = _ai_monitor_session(conversation_id, register=True)
    if session_id is None:
        return jsonify({"success": False, "message": "Invalid conversation ID"}), 400

    history = []
    if isinstance(raw_history, list):
        for item in raw_history[-20:]:
            if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
                continue
            content = str(item.get("content", "")).strip()
            if content:
                history.append({"role": item["role"], "content": content[:4000]})

    with _ai_monitor_jobs_lock:
        _cleanup_ai_monitor_jobs(time.monotonic())
        existing = _ai_monitor_jobs.get(job_id)
        if existing is not None:
            if existing.session_id != session_id:
                return jsonify({"success": False, "message": "Job ID is already in use"}), 409
            return jsonify({"success": True, "job_id": job_id, "status": existing.status}), 202
        active = next(
            (
                active_id
                for active_id, job in _ai_monitor_jobs.items()
                if job.session_id == session_id and job.status == "running"
            ),
            None,
        )
        if active:
            return jsonify({"success": True, "job_id": active, "status": "running"}), 202
        if len(_ai_monitor_jobs) >= _AI_MONITOR_MAX_JOBS:
            oldest = next((key for key, item in _ai_monitor_jobs.items() if item.status != "running"), None)
            if oldest is None:
                return jsonify(success=False, message="AI monitor is busy"), 429
            _ai_monitor_jobs.pop(oldest)
        _ai_monitor_jobs[job_id] = _AIMonitorJob(session_id, time.monotonic())

    threading.Thread(
        target=_run_ai_monitor_job,
        args=(job_id, session_id, question, history, image_inputs, overview),
        name=f"ai-monitor-{job_id[:8]}",
        daemon=True,
    ).start()
    return jsonify({"success": True, "job_id": job_id, "status": "running"}), 202


def admin_ai_monitor_result(job_id: str):
    with _ai_monitor_jobs_lock:
        _cleanup_ai_monitor_jobs(time.monotonic())
        job = _ai_monitor_jobs.get(job_id)
        if job is None or not _ai_monitor_job_belongs_to_admin(job):
            return jsonify({"success": False, "message": "Diagnosis not found"}), 404
        session_id = job.session_id
        if request.method == "DELETE":
            if job.status != "running":
                return jsonify({"success": True, "job_id": job_id, "status": job.status})
            job.cancel_requested = True
            job.activity = "Stopping"
            cancel_codex_session(session_id)
            return jsonify({"success": True, "job_id": job_id, "status": "stopping"}), 202
        status = job.status
        result = dict(job.result or {})
        error = job.error
        status_code = job.status_code
        answer = job.answer
        reasoning = job.reasoning
        activity = job.activity
        images = list(job.images or [])
    progress = {
        "job_id": job_id,
        "status": status,
        "reasoning": reasoning,
        "reasoning_html": render_markdown(reasoning) if reasoning else "",
        "activity": activity,
    }
    if status in {"completed", "stopped"}:
        return jsonify({"success": True, **progress, **result})

    progress.update(answer=answer, answer_html=render_markdown(answer) if answer else "", images=images)
    if status == "running":
        return jsonify({"success": True, **progress}), 202
    return jsonify({"success": False, "message": error, **progress}), status_code


def admin_ai_monitor_reset_session():
    conversation_id = request.args.get("conversation_id", "")
    session_id = _ai_monitor_session(conversation_id)
    if session_id is None:
        return jsonify({"success": False, "message": "Invalid conversation ID"}), 400
    conversations = list(session.get("ai_monitor_conversations", []))
    session["ai_monitor_conversations"] = [item for item in conversations if item != conversation_id]
    cancel_codex_session(session_id)
    release_codex_session(session_id)
    return jsonify({"success": True})


def admin_ai_monitor_image():
    token = request.args.get("token", "")
    if token:
        generated = get_generated_image(token)
        if generated is None:
            return jsonify({"error": "Image not found"}), 404
        return send_file(generated, conditional=True, max_age=3600)
    path, error = resolve_allowed_path(request.args.get("path", ""))
    if error or path is None or not is_asset_image(path):
        return jsonify({"error": "Image not found"}), 404
    return send_file(path, conditional=True, max_age=3600)
