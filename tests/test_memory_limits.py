"""Regression tests for resource bounds. No network, service startup, or real database."""

import base64
import gc
import queue
import time
import weakref
from contextlib import nullcontext
from io import BytesIO, StringIO
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask
from PIL import Image

from modules import notification_manager, task_runtime, user_db
from modules.api import admin_api, admin_operations, backgrounds, web_images
from modules.images import inputs, renderer
from modules.logging_config import read_log_tail
from modules.monitoring import codex_agent, codex_media
from modules.score_recognition import image_input, judgement_inference, recognizer
from modules.score_recognition.results import InvalidScoreImageError


def png(color="red"):
    with Image.new("RGB", (12, 10), color) as image, BytesIO() as output:
        image.save(output, "PNG")
        return output.getvalue()


def test_log_suffix_is_bounded_even_for_one_long_line(tmp_path):
    path = tmp_path / "service.log"
    path.write_bytes(b"X" * 100000 + "\n前\r\n後\n".encode())
    assert read_log_tail(path, 2, max_bytes=32) == "前\n後\n"
    path.write_bytes(b"X" * 100000)
    assert read_log_tail(path, max_bytes=64) == "X" * 64
    path.write_bytes(b"one\ntwo\nthree")
    assert read_log_tail(path, 2) == "two\nthree"


def test_streaming_asset_stops_on_first_excess_chunk():
    response = Mock()

    def chunks():
        yield b"123"
        yield b"456"
        pytest.fail("over-limit download continued")

    response.iter_content.return_value = chunks()
    with pytest.raises(ValueError, match="byte limit"):
        inputs.read_asset(response, max_bytes=5)
    response.raise_for_status.assert_called_once()


def test_large_assets_are_not_retained_in_icon_cache(monkeypatch, tmp_path):
    path = tmp_path / "background.png"
    path.write_bytes(png())
    monkeypatch.setattr(renderer, "MAX_CACHED_IMAGE_BYTES", 1)
    before = renderer._file_uri.cache_info()
    assert renderer.file_uri(path).startswith("data:image/png;base64,")
    assert renderer._file_uri.cache_info() == before


def test_render_size_rejected_before_browser_start():
    with pytest.raises(ValueError, match="size limit"):
        renderer.render_html("", 10000, 10000)


@pytest.mark.parametrize("operation", [image_input.verify_score_image, image_input.decode_score_image])
def test_score_input_rejected_before_decode(operation, monkeypatch):
    monkeypatch.setattr(image_input, "MAX_SCORE_IMAGE_PIXELS", 100)
    data = png()
    with pytest.raises(InvalidScoreImageError, match="pixel limit"):
        operation(data)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    with pytest.raises(InvalidScoreImageError):
        operation(data)


def test_ocr_lock_includes_decode_and_cleanup_on_failure(monkeypatch):
    image = Image.new("RGB", (10, 10))

    def decode(*args, **kwargs):
        assert recognizer._OCR_LOCK.locked()
        return image

    monkeypatch.setattr(recognizer, "decode_score_image", decode)
    monkeypatch.setattr(recognizer, "_recognize_decoded_image", Mock(side_effect=RuntimeError("fail")))
    with pytest.raises(RuntimeError, match="fail"):
        recognizer.recognize_score_image_bytes(b"test")
    assert not recognizer._OCR_LOCK.locked()
    with pytest.raises(ValueError, match="closed"):
        image.getpixel((0, 0))


@pytest.fixture
def warm_models(monkeypatch):
    from modules.score_recognition import cropper

    monkeypatch.setattr(cropper, "_CROPPER_MODEL", object())
    monkeypatch.setattr(cropper, "_MAIN_SCREEN_MODEL", object())
    monkeypatch.setattr(recognizer, "_ENGINE", object())
    monkeypatch.setattr(recognizer, "_ENGINE_REQUEST_COUNT", 59)
    monkeypatch.setattr(recognizer, "_OCR_LAST_USED", 0)
    monkeypatch.setattr(recognizer, "_process_rss_mb", lambda: 2900)
    monkeypatch.setattr(recognizer, "_available_memory_mb", lambda: 2551)
    monkeypatch.setattr(recognizer, "_load_ocr_module", Mock(side_effect=AssertionError("unexpected load")))
    monkeypatch.setattr(recognizer, "_recognize_decoded_image", lambda *_: {"parsed": {}})
    monkeypatch.setattr(recognizer.gc, "collect", Mock(return_value=0))
    return cropper


def test_ocr_stays_resident_past_old_request_and_rss_limits(warm_models, monkeypatch):
    engine = recognizer._ENGINE
    model = warm_models._CROPPER_MODEL
    for available in (2551, 768, None):
        monkeypatch.setattr(recognizer, "_available_memory_mb", Mock(return_value=available))
        recognizer.recognize_score_image_bytes(png())
        assert not recognizer.cleanup_score_recognizer_memory()
        assert recognizer._engine() is engine
        assert warm_models._CROPPER_MODEL is model
    assert recognizer._ENGINE_REQUEST_COUNT == 62
    recognizer.gc.collect.assert_not_called()


def test_pressure_skips_active_ocr_then_drops_models_without_reloading(warm_models, monkeypatch):
    monkeypatch.setattr(recognizer, "_available_memory_mb", lambda: 512)
    monkeypatch.setattr(recognizer, "OCR_IDLE_SECONDS", 1)
    monkeypatch.setattr(warm_models, "CROPPER_IDLE_SECONDS", 1)
    with recognizer._OCR_LOCK:
        assert not recognizer.cleanup_score_recognizer_memory()
        assert warm_models._MAIN_SCREEN_MODEL is not None
        assert recognizer._ENGINE is not None
    assert recognizer.cleanup_score_recognizer_memory()
    assert recognizer._ENGINE is warm_models._MAIN_SCREEN_MODEL is warm_models._CROPPER_MODEL is None
    assert recognizer._ENGINE_REQUEST_COUNT == 0
    assert not recognizer.cleanup_score_recognizer_memory()
    recognizer.gc.collect.assert_called_once()
    recognizer._load_ocr_module.assert_not_called()


@pytest.mark.parametrize("failure", [True, False])
def test_pressure_check_runs_after_frame_closes(warm_models, monkeypatch, failure):
    frame = Image.new("RGB", (1, 1))
    monkeypatch.setattr(recognizer, "decode_score_image", lambda *a, **kw: frame)

    def available():
        with pytest.raises(ValueError, match="closed"):
            frame.getpixel((0, 0))
        return 128

    monkeypatch.setattr(recognizer, "_available_memory_mb", available)
    if failure:
        monkeypatch.setattr(recognizer, "_recognize_decoded_image", Mock(side_effect=RuntimeError("fail")))
        with pytest.raises(RuntimeError, match="fail"):
            recognizer.recognize_score_image_bytes(b"test")
    else:
        assert recognizer.recognize_score_image_bytes(b"test") == {"parsed": {}}
    assert recognizer._ENGINE is warm_models._CROPPER_MODEL is None


def test_ocr_container_headroom(tmp_path):
    read = recognizer._container_available_bytes
    assert read(tmp_path) is None
    v1 = tmp_path / "memory"
    v1.mkdir()
    (v1 / "memory.limit_in_bytes").write_text("1000")
    (v1 / "memory.usage_in_bytes").write_text("900")
    (v1 / "memory.stat").write_text("total_inactive_file 300\n")
    assert read(tmp_path) == 400
    (tmp_path / "memory.max").write_text("max\n")
    assert read(tmp_path) is None
    (tmp_path / "memory.max").write_text("1000")
    (tmp_path / "memory.current").write_text("950")
    assert read(tmp_path) == 50
    (tmp_path / "memory.stat").write_text("file 450\ninactive_file 250\n")
    assert read(tmp_path) == 300


def test_ocr_uses_smaller_of_container_and_host_headroom(monkeypatch):
    monkeypatch.setattr(recognizer.sys, "platform", "linux")
    monkeypatch.setattr("psutil.virtual_memory", lambda: SimpleNamespace(available=2048 * 1024**2))
    for mb in (512, 4096):
        monkeypatch.setattr(recognizer, "_container_available_bytes", Mock(return_value=mb * 1024**2))
        assert recognizer._available_memory_mb() == min(mb, 2048)


def test_candidate_search_keeps_stable_best_matches(monkeypatch):
    module = judgement_inference
    monkeypatch.setattr(module, "calc_judgement_achievement_range", lambda *_: {"minimum": 99, "maximum": 99})
    monkeypatch.setattr(module, "infer_break_judgement_detail", lambda *_: {"calculated_achievement": 99})
    monkeypatch.setattr(module, "attach_break_loss_percentages", lambda _, detail: detail)
    args = ({}, {"tap": {}, "hold": {}}, {"tap": 2, "hold": 2}, 99)
    all_matches = module.find_calc_completion_candidates(*args, limit=500)
    assert len(all_matches) > 3
    assert module.find_calc_completion_candidates(*args, limit=3) == all_matches[:3]
    monkeypatch.setattr(module, "MAX_CALC_COMPLETION_SEARCH_VISITS", 2)
    assert len(module.find_calc_completion_candidates(*args)) <= 2


def test_idle_worker_releases_completed_payload():
    work = queue.Queue()
    item = Mock()
    ref = weakref.ref(item)
    work.put(item)
    del item

    def get():
        if not work.empty():
            return work.get_nowait()
        gc.collect()
        assert ref() is None
        raise queue.Empty

    with pytest.raises(queue.Empty):
        task_runtime.queue_worker(SimpleNamespace(get=get, task_done=work.task_done), lambda _: None)


def test_push_burst_uses_one_bounded_worker(monkeypatch):
    module = notification_manager
    monkeypatch.setattr(module, "_notifications", [])
    monkeypatch.setattr(module, "_push_queue", module.deque(maxlen=2))
    monkeypatch.setattr(module, "_push_worker", None)
    monkeypatch.setattr(module, "_subscriptions", {"test": {}})
    monkeypatch.setattr(module, "_push_dependency_missing", False)
    worker = Mock()
    monkeypatch.setattr(module, "threading", SimpleNamespace(Thread=worker))
    for title in ("a", "b", "c"):
        module.record_notification(title, "body")
    worker.assert_called_once()
    assert [item[0] for item in module._push_queue] == ["b", "c"]


def test_monitor_reader_stops_at_limit_and_isolates_restarts(monkeypatch):
    server = codex_agent._CodexAppServer()
    process = SimpleNamespace(stdout=StringIO('{"id":1}\n' + "x" * 40))
    monkeypatch.setattr(codex_agent, "MAX_EVENT_CHARS", 16)
    server._process = process
    messages = server._messages
    server._read_stdout(process, messages)
    assert messages.get_nowait() == ({"id": 1}, 9)
    assert messages.get_nowait() == ({"_transport_overflow": True}, 0)
    assert messages.get_nowait() == ({"_transport_closed": True}, 0)
    server._process = None
    server._read_stdout(process, messages)
    assert messages.empty()


@pytest.mark.parametrize(("max_events", "max_chars"), [(2, 100), (100, 20)])
def test_monitor_unmatched_events_cannot_accumulate(monkeypatch, max_events, max_chars):
    server = codex_agent._CodexAppServer()
    monkeypatch.setattr(codex_agent, "MAX_BUFFERED_EVENTS", max_events)
    monkeypatch.setattr(codex_agent, "MAX_BUFFERED_CHARS", max_chars)
    for i in range(3):
        server._messages.put_nowait(({"id": i}, 9))
    with pytest.raises(codex_agent.CodexMonitorError, match="buffered"):
        server._wait_for(lambda _: False, time.monotonic() + 1, preserve_unmatched=True)
    assert not server._pending and server._messages.empty()


def test_media_cache_evicts_only_when_adding_another_image(monkeypatch):
    monkeypatch.setattr(codex_media, "MAX_GENERATED_IMAGES", 1)
    store = codex_media._GeneratedImageStore()
    try:
        token = store.add_bytes(png())
        assert token and store.get(token).exists()
        assert store.add_bytes(png()) == token
        assert store.add_bytes(png("blue")) != token
        assert store.get(token) is None
    finally:
        store.close()


def test_admin_user_page_streams_matches_and_respects_offset(monkeypatch):
    cursor = Mock()
    cursor.fetchone.side_effect = [
        ("A", '{"nickname":"Alice"}', 'uuid', None),
        ("B", '{}', 'uuid', None),
        ("C", '{"nickname":"AL"}', 'uuid', None),
        None,
    ]
    db = Mock(return_value=nullcontext((None, cursor)))
    monkeypatch.setattr(user_db, "database_cursor", db)
    rows, total = user_db.load_user_page(offset=1, limit=1, query="al", fallback_nickname=lambda _: "Alan")
    db.assert_called_once_with(stream=True)
    assert total == 3 and rows == [("B", "Alan", {}, "uuid", None)]
    cursor.fetchall.assert_not_called()


def test_admin_user_page_fetches_only_requested_rows(monkeypatch):
    cursor = Mock()
    cursor.fetchone.side_effect = [(100,), ("A", '{"nickname":"Alice"}', 'uuid', None), None]
    db = Mock(return_value=nullcontext((None, cursor)))
    monkeypatch.setattr(user_db, "database_cursor", db)
    rows, total = user_db.load_user_page(offset=50, limit=1, query="", fallback_nickname=Mock())
    assert cursor.execute.call_args.args[1] == (1, 50)
    assert total == 100 and rows[0][1] == "Alice"


def test_background_upload_checks_size_and_pixels_before_saving(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(backgrounds.background_api)
    monkeypatch.setattr("modules.accounts.account_id_for", lambda uid: "ac91a8bc-44b8-440e-9e79-68580363ef95")

    monkeypatch.setattr(backgrounds, "BG_DIR", str(tmp_path))
    monkeypatch.setattr(backgrounds, "settings_owner", lambda: "test")
    client = app.test_client()
    path = "/account/settings/custom_bg"
    payload = {"filename": "test.png", "data": base64.b64encode(png()).decode()}
    with monkeypatch.context() as context:
        context.setattr(backgrounds, "MAX_REQUEST_BYTES", 16)
        assert client.post(path, json=payload).status_code == 413
    with monkeypatch.context() as context:
        context.setattr(inputs, "MAX_BACKGROUND_PIXELS", 100)
        assert client.post(path, json=payload).status_code == 400
    assert not list(tmp_path.iterdir())
    response = client.post(path, json=payload)
    assert response.status_code == 201
    with Image.open(tmp_path / response.json["filename"]) as stored:
        assert stored.format == "WEBP"


def test_admin_upload_byte_limit(monkeypatch, tmp_path):
    app = Flask(__name__)
    app.register_blueprint(admin_api.admin_api)
    monkeypatch.setattr(admin_operations, "BG_DIR", str(tmp_path))
    monkeypatch.setattr(admin_api, "check_admin_auth", lambda: True)
    monkeypatch.setattr(admin_operations, "MAX_ADMIN_BACKGROUND_BYTES", 12)
    response = app.test_client().post("/admin/backgrounds", data={"file": (BytesIO(png()), "test.png")})
    assert response.status_code == 400 and "too large" in response.json["message"]
    assert not list(tmp_path.iterdir())


def test_web_image_routes_preserve_cors_and_close_partial_results(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(web_images.web_image_api)
    client = app.test_client()
    for path, origin in (
        ("/api/web/session-image", "https://maimaidx.jp"),
        ("/linebot/demo", "https://jietng.matsuk1.com"),
    ):
        response = client.options(path, headers={"Origin": origin})
        assert response.status_code == 204
        assert response.headers["Access-Control-Allow-Origin"] == origin
    assert client.post("/api/web/session-image", json=[]).status_code == 400
    profile = Mock()
    monkeypatch.setattr(web_images, "generate_profile", Mock(return_value=profile))
    monkeypatch.setattr(web_images, "generate_records_picture", Mock(side_effect=RuntimeError("failed")))
    with pytest.raises(RuntimeError, match="failed"):
        web_images._compose_score_card({}, [], [], "B50", "jp", {}, 9)
    profile.close.assert_called_once()


@pytest.mark.parametrize("fails", [False, True])
def test_yolo_releases_last_photo_after_prediction(fails):
    from modules.score_recognition import cropper

    photo = object()
    predictor = SimpleNamespace(dataset=[photo], batch=[photo], results=[photo], plotted_img=photo)
    model = Mock(predictor=predictor)
    if fails:
        model.predict.side_effect = ValueError("invalid input")
    else:
        model.predict.return_value = [SimpleNamespace(keypoints="points")]

    result = cropper._predict_keypoints(lambda: model, photo)

    assert result == (None if fails else "points")
    assert model.predictor is predictor
    assert all(value is None for value in vars(predictor).values())


def test_unknown_regions_share_japanese_catalog(monkeypatch, tmp_path):
    from modules import config_loader

    path = tmp_path / "dxdata.json"
    path.write_text('{"songs":[],"versions":[]}', encoding="utf-8")
    monkeypatch.setattr(config_loader, "DXDATA_FILE", path)
    monkeypatch.setattr(config_loader, "_dxdata_cache", {})
    monkeypatch.setattr(config_loader, "apply_override", Mock())
    catalog, _ = config_loader.read_dxdata("jp")
    for index in range(100):
        assert config_loader.read_dxdata(f"other-{index}")[0] is catalog
    assert config_loader.read_dxdata("intl")[0] is not catalog
    assert len(config_loader._dxdata_cache) == 2


def test_line_image_download_stops_at_limit(monkeypatch):
    from modules.clients.line import profile as line_client

    response = Mock()
    response.iter_content.return_value = iter([b"x" * 65536] * 321)
    get = Mock(return_value=nullcontext(response))
    monkeypatch.setattr(line_client, "request_delivery", get)
    with pytest.raises(InvalidScoreImageError, match="20 MiB"):
        line_client.download_line_message_content("123")
    assert get.call_args.kwargs["stream"] is True
    response.raise_for_status.assert_called_once()
