"""Regression checks without production services or OCR model initialization."""

import copy
import logging
import threading
import time
import unittest
from io import BytesIO
from types import SimpleNamespace

from flask import Flask, request
from PIL import Image

from modules.api.admin_users import create_edit_user_handler
from modules.commands.command_router import CommandContext
from modules.messages.results import recognition
from modules.score_recognition.recognizer import score_recognition_needs_manual_fix
from modules.task_runtime import execute_task, task_context

LOGGER = logging.getLogger("priority-tests")


def valid_result():
    return {
        "parsed": {
            "achievement": 101.0,
            "sub_judgement": {
                row: {"critical_perfect": 1, "perfect": 0, "great": 0, "good": 0, "miss": 0}
                for row in ("tap", "hold", "slide", "touch", "break")
            },
        },
        "validation": {
            "song_id": "test",
            "achievement_calc": {
                "consistent": True,
                "complete": True,
            },
        },
    }


class TaskTests(unittest.TestCase):
    def run_task(self, func, semaphore, **kwargs):
        return execute_task(
            func,
            (),
            semaphore,
            tracking={"queued": [], "running": [], "completed": []},
            tracking_lock=threading.Lock(),
            logger=LOGGER,
            **kwargs,
        )

    def test_timeout_keeps_capacity_until_actual_exit(self):
        release = threading.Event()
        started = threading.Event()
        semaphore = threading.Semaphore(1)
        completed = []
        errors = []

        def blocking():
            started.set()
            release.wait(2)

        try:
            before = time.monotonic()
            result = self.run_task(
                blocking,
                semaphore,
                timeout=0.05,
                on_complete=lambda *a: completed.append(a),
                on_error=lambda *a: errors.append(a),
            )
            self.assertTrue(started.is_set())
            self.assertEqual(result.status, "timed_out")
            self.assertLess(time.monotonic() - before, 1)
            self.assertFalse(semaphore.acquire(blocking=False))
            forbidden = threading.Event()
            result = self.run_task(forbidden.set, semaphore, timeout=0.02)
            self.assertEqual(result.status, "timed_out")
            self.assertFalse(forbidden.is_set())
        finally:
            release.set()
        self.assertTrue(semaphore.acquire(timeout=1))
        semaphore.release()
        self.assertEqual(len(completed), 1)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0][1], TimeoutError)
        self.assertIn("Stack snapshot at timeout", errors[0][3])
        self.assertIn("blocking", errors[0][3])
        self.assertEqual(self.run_task(lambda: None, semaphore, timeout=1).status, "completed")

    def test_capacity_timeout_explains_that_task_did_not_start(self):
        semaphore = threading.Semaphore(0)
        errors = []

        result = self.run_task(
            lambda: None,
            semaphore,
            timeout=0.01,
            on_error=lambda *args: errors.append(args),
        )

        self.assertEqual(result.status, "timed_out")
        self.assertEqual(len(errors), 1)
        self.assertIn("did not start", errors[0][3])

    def test_failure_releases_capacity_and_reports_once(self):
        semaphore = threading.Semaphore(1)
        errors = []

        def fail():
            raise ValueError("expected test failure")

        result = self.run_task(fail, semaphore, timeout=1, on_error=lambda *a: errors.append(a))
        self.assertEqual(result.status, "failed")
        self.assertEqual(len(errors), 1)
        self.assertTrue(semaphore.acquire(blocking=False))


def test_maimai_service_timeout_uses_query_failure_without_admin_notification(monkeypatch):
    from modules.commands import tasks as workers
    from modules.maimai.transport import MaimaiServiceTimeout

    notifications = []
    replies = []
    monkeypatch.setattr(workers, "notify_admins_error", lambda **kwargs: notifications.append(kwargs))
    monkeypatch.setattr(workers, "status", lambda *args, **kwargs: (args, kwargs))
    monkeypatch.setattr(workers, "language_catalog", lambda key: key)
    monkeypatch.setattr(workers, "system_error", lambda user_id: ("system_error", user_id))
    monkeypatch.setattr(workers, "smart_reply", lambda *args, **kwargs: replies.append((args, kwargs)))

    context = SimpleNamespace(user_id="U-test", reply_token="reply", source_type="user")
    workers._handle_task_error(
        lambda: None,
        MaimaiServiceTimeout("Maimai login and score fetch operation exceeded 10s"),
        context,
        "traceback",
    )

    assert notifications == []
    assert len(replies) == 1
    message = replies[0][0][2]
    assert message[0][:2] == (
        "main.query_failed_title",
        "main.maimai_service_busy_body",
    )
    assert message[1]["tone"] == "danger"
    assert replies[0][1]["addition"] is False

    replies.clear()
    workers._handle_task_error(
        lambda: None,
        RuntimeError("real application failure"),
        context,
        "traceback",
    )
    assert len(notifications) == 1
    assert replies[0][0][2] == ("system_error", "U-test")


class ResponseTests(unittest.TestCase):
    def test_rejects_failed_or_incomplete_validation(self):
        for key in ("consistent", "complete"):
            for value in (False, None):
                result = valid_result()
                result["validation"]["achievement_calc"][key] = value
                with self.subTest(key=key, value=value):
                    self.assertTrue(score_recognition_needs_manual_fix(result))
        for key, value in (("uncertain_cells", [{"row": "tap"}]), ("unmatched_notes", {"tap": 1})):
            result = valid_result()
            result["validation"][key] = value
            with self.subTest(key=key):
                self.assertTrue(score_recognition_needs_manual_fix(result))

    def test_achievement_bounds_and_valid_response(self):
        self.assertFalse(score_recognition_needs_manual_fix(valid_result()))
        for value in (True, float("nan"), float("inf"), -1, 102):
            result = valid_result()
            result["parsed"]["achievement"] = value
            with self.subTest(value=value):
                self.assertTrue(score_recognition_needs_manual_fix(result))

    def test_inferred_note_counts_do_not_publish_candidate_chart_metadata(self):
        result = valid_result()
        result["validation"].update(
            difficulty="master",
            level="14+",
            internal_level=14.8,
            inferred_note_count_rows=["tap", "hold", "slide", "touch", "break"],
        )

        validation = recognition(result)["items"][0]["validation"]
        self.assertIsNone(validation["difficulty"])
        self.assertIsNone(validation["internal_level"])
        self.assertFalse(validation["chart_metadata_confirmed"])

    def test_admin_save_failure_and_success(self):
        for saved in (False, True):
            handler = create_edit_user_handler(
                check_admin_auth=lambda: True,
                read_body=lambda: {"user_id": "test", "user_data": {"nickname": "new"}},
                user_exists=lambda _: True,
                update_user_fields=lambda *a, saved=saved: saved,
            )
            app = Flask(__name__)
            app.add_url_rule("/edit", view_func=handler, methods=["POST"])
            response = app.test_client().post("/edit")
            self.assertEqual(response.status_code, 200 if saved else 500)
            self.assertEqual(response.json["success"], saved)

def test_v3_recognition_correction_and_image_share_candidates(monkeypatch):
    from modules.platform import player_api
    from modules.score_recognition import recognizer

    app = Flask(__name__)
    current = valid_result()
    current["validation"]["achievement_calc"]["consistent"] = False
    rendered = []

    def render(result, **kwargs):
        rendered.append(result)
        return Image.new("RGB", (2, 2))

    monkeypatch.setattr(player_api.store, "limit", lambda *a: None)
    monkeypatch.setattr(player_api, "image_settings", lambda p: {})
    monkeypatch.setattr(recognizer, "recognize_score_image_bytes", lambda *a, **kw: current)
    monkeypatch.setattr(recognizer, "validate_recognized_judgement", lambda r, **kw: r)
    monkeypatch.setattr("modules.images.recognition.generate_score_recognition_picture", render)
    player = SimpleNamespace(id="test", uid="test", region="jp")

    @app.post("/api/v3/recognition")
    def recognize():
        return player_api.recognize(player, dict(mode="ocr", format=request.args["format"], candidate=0))

    def post(fmt="json", image=None):
        if image is None:
            image = BytesIO()
            Image.new("RGB", (600, 800)).save(image, "PNG")
            image.seek(0)
        return app.test_client().post(
            "/api/v3/recognition?format=" + fmt,
            data={"image": (image, "score.png")},
        )

    assert post(image=BytesIO(b"invalid")).status_code == 400
    assert post().json["needs_correction"]
    assert not rendered
    candidate = copy.deepcopy(current["parsed"]["sub_judgement"])
    candidate["tap"]["critical_perfect"] = 2
    current["validation"]["calc_completion_candidates"] = [{"judgement": candidate}]
    response = post()
    assert not response.json["needs_correction"]
    assert post("png").mimetype == "image/png"
    assert response.json["items"][0]["parsed"]["sub_judgement"] == rendered[0]["parsed"]["sub_judgement"] == candidate
    monkeypatch.setattr("modules.application.SCORE_RECOGNITION_API_MAX_IMAGE_BYTES", 10)
    assert post().status_code == 413


class CommandTaskContextTests(unittest.TestCase):
    def test_context_keeps_sender_for_error_reporting(self):
        ctx = CommandContext(
            event=None,
            text='record song',
            user_id='sender',
            source_type='group',
            reply_token='reply',
            mentioned_user_id='target',
            has_other_mention=True,
            id_use='target',
            mai_ver='jp',
            mai_ver_use='intl',
        )
        task = task_context((ctx,))
        self.assertEqual((task.user_id, task.reply_token, task.source_type), ('sender', 'reply', 'group'))

    def test_interaction_has_queue_context(self):
        event = SimpleNamespace(user_id='sender', source_type='user', reply_token='reply')
        self.assertEqual(task_context((event,)).user_id, 'sender')
