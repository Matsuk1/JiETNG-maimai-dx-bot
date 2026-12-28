"""Public browser OCR, raw cell previews, and consent-scoped sample lifecycle."""

import base64
import json
import os
import time
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

import pytest
from lxml import html
from PIL import Image

from modules.application import create_app
from modules.platform import ocr_trial as trial
from modules.score_recognition import judgement_reader, trial_samples


def photo():
    out = BytesIO()
    exif = Image.Exif()
    exif[270] = "secret caption"
    Image.new("RGB", (140, 70), "blue").save(out, "JPEG", exif=exif)
    return out.getvalue()


def reading():
    table, samples = {}, []
    for row, field in trial.SLOTS:
        table.setdefault(row, {})[field] = 0
        samples.append(dict(row=row, column=field, text="0", confidence=0.99, image="YWJj"))
    return dict(
        parsed=dict(title="<b>title</b>", achievement=100.5, sub_judgement=table),
        validation=dict(song_id="123", chart_metadata_confirmed=True,
                        achievement_calc=dict(consistent=True, complete=True)),
        cell_samples=samples,
    )


@pytest.fixture
def browser(tmp_path, monkeypatch):
    monkeypatch.setattr(trial_samples, "ROOT", tmp_path / "samples")
    monkeypatch.setattr(trial.store, "limit", Mock())
    monkeypatch.setattr(trial.recognizer, "recognize_score_image_bytes", Mock(side_effect=lambda *a, **kw: reading()))
    monkeypatch.setattr(trial.recognizer, "validate_recognized_judgement", lambda raw, **kw: raw)
    app = create_app()
    app.testing = True
    client = app.test_client()
    page = html.fromstring(client.get("/player/ocr").text)
    csrf, = page.xpath('//input[@name="csrf_token"]/@value')
    return client, csrf


def scan(browser, **extra):
    client, csrf = browser
    result = client.post("/player/ocr", data=dict(csrf_token=csrf, image=(BytesIO(photo()), "private.jpg"), **extra))
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    return html.fromstring(result.text)


def test_anonymous_trial_page_and_fragment(browser):
    client, _ = browser
    names = set()
    for language in ("zh", "zh-TW", "ja", "en", "ko"):
        r = client.get("/player/ocr", headers={"Accept-Language": language})
        assert r.cache_control.no_store and r.cache_control.no_transform
        assert "script-src 'self';" in r.headers["Content-Security-Policy"]
        doc = html.fromstring(r.text)
        assert doc.xpath('//a[@href="/player/ocr"][@aria-current="page"]')
        assert doc.xpath('//a[@href="https://zenodo.org/records/25712716"]')
        assert doc.xpath('//input[@name="training"][@checked]')
        names.add(doc.xpath("//main/@data-title")[0])
    assert len(names) == 5
    partial = client.get("/player/ocr", headers={"X-JiETNG-Fragment": "page"})
    assert "<html" not in partial.text and 'class="trial-scan"' in partial.text


@pytest.mark.parametrize("args", [{}, {"training": "no"}, {"training": ["no", "yes"]}])
def test_scan_only_does_not_store_photos_or_predictions(browser, args):
    doc = scan(browser, **args)
    assert len(doc.xpath("//td/label/img")) == 25
    assert doc.xpath('//div[contains(@class,"passed")]')
    assert doc.xpath("//h2/text()") == ["<b>title</b>"]
    assert not doc.xpath('//input[@name="receipt"]')
    assert not trial_samples.ROOT.exists()
    assert trial.recognizer.recognize_score_image_bytes.call_args.kwargs["include_cells"]


def test_consent_wrong_cell_archive_and_withdrawal(browser):
    client, csrf = browser
    doc = scan(browser, training="yes")
    token, = doc.xpath('//input[@name="receipt"]/@value')
    path, = (trial_samples.ROOT / "pending").glob("*.zip")
    submitted = path.stat().st_mtime
    assert token not in path.name
    url = "/player/ocr/review"
    form = dict(receipt=token, csrf_token=csrf, verdict="errors")
    assert client.post(url, data=dict(form, receipt="../../x")).status_code == 404
    assert client.post(url, data=dict(form, mistake="not-a-cell")).status_code == 400
    assert client.post(url, data=dict(form, mistake="great.miss")).status_code == 400
    assert client.post(url, data=dict(form, mistake="tap.great")).json["ok"]
    assert not path.exists()
    path, = (trial_samples.ROOT / "errors").glob("*.zip")
    assert abs(path.stat().st_mtime - submitted) < 0.01
    with ZipFile(path) as archive:
        assert len([x for x in archive.namelist() if x.startswith("cells/")]) == 25
        assert not Image.open(BytesIO(archive.read("photo.jpg"))).getexif()
        assert json.loads(archive.read("review.json"))["mistakes"] == [dict(row="tap", column="great")]
        assert json.loads(archive.read("result.json"))["cells"][0]["text"] == "0"
    assert client.post(url, data=dict(form, verdict="correct")).status_code == 404
    assert client.post(url, data=dict(form, verdict="delete")).json["ok"]
    assert not path.exists()


def test_incomplete_scans_keep_missing_cells_empty_and_expire(browser):
    result = reading()
    result["cell_samples"] = result["cell_samples"][5:]
    trial.recognizer.recognize_score_image_bytes.side_effect = lambda *a, **kw: result
    doc = scan(browser, training="yes")
    assert len(doc.xpath("//td/label/img")) == 20
    assert doc.xpath("//tbody/tr[1]/td/label/b/text()") == ["—"] * 5
    assert not doc.xpath('//div[contains(@class,"passed")]')
    path, = (trial_samples.ROOT / "errors").glob("*.zip")
    os.utime(path, (0, time.time() - trial_samples.RETENTION - 10))
    trial_samples.cleanup()
    assert not path.exists()


def test_invalid_input_csrf_and_storage_quota(browser, monkeypatch):
    client, csrf = browser
    assert client.post("/player/ocr", data={"training": "yes"}).status_code == 400
    resp = client.post("/player/ocr", data=dict(csrf_token=csrf, training="yes", image=(BytesIO(b"bad"), "a.jpg")))
    assert resp.status_code == 400
    trial.recognizer.recognize_score_image_bytes.assert_not_called()
    assert not trial_samples.ROOT.exists()
    monkeypatch.setattr(trial_samples, "QUOTA", 0)
    doc = scan(browser, training="yes")
    assert len(doc.xpath("//td/label/img")) == 25
    assert not doc.xpath('//input[@name="receipt"]') and not list(trial_samples.ROOT.rglob("*.zip"))


def test_corrected_digit_keeps_its_first_reading_and_original_crop():
    samples = []
    engine = Mock()
    engine.read_digit_cells.side_effect = [[dict(text="289", score=0.4)], [dict(text="299", score=0.99)]]
    original = Image.new("RGB", (56, 20), "blue")
    values, _ = judgement_reader.recognize_pose_cells({("tap", "critical_perfect"): original}, engine, samples)
    assert values["tap"]["critical_perfect"] == 299
    assert len(samples) == 1 and samples[0]["text"] == "289"
    assert Image.open(BytesIO(base64.b64decode(samples[0]["image"]))).tobytes() == original.tobytes()


def test_net_trial_scans_25_crops_in_one_batch():
    engine, samples = Mock(), []
    engine.read_cropped_lines.return_value = [dict(text=str(i), score=1) for i in range(25)]
    judgement_reader.read_table_samples(Image.new("RGB", (720, 210)), engine, "dxnet", samples)
    engine.read_cropped_lines.assert_called_once()
    assert [(s["row"], s["column"]) for s in samples] == trial.SLOTS
    assert [s["text"] for s in samples] == list(map(str, range(25)))


def heic_photo():
    import pillow_heif

    out = BytesIO()
    photo = Image.new("RGB", (144, 256), "blue")
    photo.getexif()[270] = "private caption"
    pillow_heif.from_pillow(photo).save(out)
    return out.getvalue()


@pytest.mark.parametrize("brand", [b"heic", b"mif1"])
def test_trial_accepts_heif_without_filename_or_mime(browser, brand):
    client, csrf = browser
    data = heic_photo()
    image = BytesIO(data[:8] + brand + data[12:])
    resp = client.post("/player/ocr", data=dict(csrf_token=csrf, image=(image, "score", "application/octet-stream")))
    assert resp.status_code == 200 and resp.text.count('name="mistake"') == 25
    normalized = trial.recognizer.recognize_score_image_bytes.call_args.args[0]
    with Image.open(BytesIO(normalized)) as decoded:
        assert decoded.format == "JPEG" and decoded.size == (144, 256)
        assert not decoded.getexif()
        assert decoded.getpixel((40, 50))[2] > 220
    assert not trial_samples.ROOT.exists()


def test_trial_rejects_invalid_and_oversized_heic(browser, monkeypatch):
    from modules.score_recognition import image_input

    client, csrf = browser
    photo = heic_photo()
    monkeypatch.setattr(image_input, "MAX_SCORE_IMAGE_PIXELS", 100)
    for data, expected in [(photo[:32], 400), (photo, 413)]:
        resp = client.post("/player/ocr", data=dict(csrf_token=csrf, training="yes", image=(BytesIO(data), "IMG.HEIC")))
        assert resp.status_code == expected
    trial.recognizer.recognize_score_image_bytes.assert_not_called()
    assert not trial_samples.ROOT.exists()


def test_multi_picture_jpeg_uses_only_primary_image(browser):
    client, csrf = browser
    data = BytesIO()
    Image.new("RGB", (256, 144), "blue").save(
        data, "MPO", save_all=True, append_images=[Image.new("RGB", (128, 72), "red")]
    )
    data.seek(0)
    resp = client.post("/player/ocr", data=dict(csrf_token=csrf, image=(data, "chat.jpg")))
    assert resp.status_code == 200
    with Image.open(BytesIO(trial.recognizer.recognize_score_image_bytes.call_args.args[0])) as image:
        assert image.format == "JPEG" and image.size == (256, 144)
        assert image.getpixel((10, 40))[2] > 220


def test_retry_is_limited_to_input_decode_before_inference(browser):
    client, csrf = browser
    png = BytesIO()
    Image.new("RGB", (144, 256), "blue").save(png, "PNG")
    broken = png.getvalue()[:-12]  # Complete pixels but missing the IEND chunk.
    resp = client.post("/player/ocr", data=dict(csrf_token=csrf, image=(BytesIO(broken), "score"), training="yes"))
    assert resp.status_code == 400 and resp.json["code"] == "image_decode_failed"
    trial.recognizer.recognize_score_image_bytes.assert_not_called()
    assert not trial_samples.ROOT.exists()
    missing = client.post("/player/ocr", data=dict(csrf_token=csrf))
    assert missing.status_code == 400 and "code" not in missing.json


def test_upload_is_session_scoped_single_use_and_separate_from_training(browser):
    client, csrf = browser
    resp = client.post("/player/ocr/upload", data=dict(csrf_token=csrf, image=(BytesIO(photo()), "test.jpg"), training="yes"))
    token = resp.json["upload"]
    assert resp.cache_control.no_store
    trial.recognizer.recognize_score_image_bytes.assert_not_called()
    assert not trial_samples.ROOT.exists()
    other = client.application.test_client()
    page = html.fromstring(other.get("/player/ocr").text)
    csrf2, = page.xpath('//input[@name="csrf_token"]/@value')
    assert other.post("/player/ocr", data=dict(csrf_token=csrf2, upload=token)).status_code == 410
    form = dict(csrf_token=csrf, upload=token)
    assert client.post("/player/ocr", data=form).status_code == 200
    assert not trial_samples.ROOT.exists()
    assert client.post("/player/ocr", data=form).status_code == 410
    trial.recognizer.recognize_score_image_bytes.assert_called_once()


@pytest.mark.parametrize("cancel", [True, False])
def test_replaced_and_expired_uploads_never_scanned(browser, monkeypatch, cancel):
    client, csrf = browser
    if not cancel:
        monkeypatch.setattr(trial, "UPLOAD_TTL", 0)
    upload = client.post("/player/ocr/upload", data=dict(csrf_token=csrf, image=(BytesIO(photo()), "test.jpg")))
    form = dict(csrf_token=csrf, upload=upload.json["upload"])
    if cancel:
        assert client.delete("/player/ocr/upload", data=form).status_code == 204
    assert client.post("/player/ocr", data=form).status_code == 410
    trial.recognizer.recognize_score_image_bytes.assert_not_called()


def test_upload_limits_and_scan_consent(browser, monkeypatch):
    client, csrf = browser

    def upload():
        return client.post("/player/ocr/upload", data=dict(csrf_token=csrf, image=(BytesIO(photo()), "test.jpg")))
    with monkeypatch.context() as limited:
        limited.setattr(trial, "UPLOAD_BUDGET", 0)
        assert upload().status_code == 503
    token = upload().json["upload"]
    assert not trial_samples.ROOT.exists()
    resp = client.post("/player/ocr", data=dict(csrf_token=csrf, upload=token, training="yes"))
    assert 'name="receipt"' in resp.text
