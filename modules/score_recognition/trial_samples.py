"""Private, expiring OCR trial samples. Neither account IDs nor source filenames are stored."""

import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PIL import Image, ImageOps

ROOT = Path("data/ocr-training")
BUCKETS = ("pending", "errors", "correct")
RETENTION = 30 * 86400
QUOTA = 2 * 1024**3
_lock = threading.Lock()


def cleanup():
    """Prune only trial archives created by this module, including unreviewed samples."""
    cutoff = time.time() - RETENTION
    with _lock:
        for bucket in BUCKETS:
            for path in (ROOT / bucket).glob("*.zip"):
                if re.fullmatch(r"[0-9a-f]{64}", path.stem) and path.stat().st_mtime < cutoff:
                    path.unlink(missing_ok=True)


def _name(token):
    return hashlib.sha256(token.encode()).hexdigest() + ".zip"


def save(data, report):
    """Write a metadata-free photo, original cell crops and predictions as a single unit."""
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    for bucket in BUCKETS:
        (ROOT / bucket).mkdir(mode=0o700, exist_ok=True)
    token = secrets.token_hex(24)
    bucket = "errors" if report["failed"] else "pending"
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        with ZipFile(path, "w") as archive:
            with Image.open(BytesIO(data)) as photo:
                ImageOps.exif_transpose(photo, in_place=True)
                photo.thumbnail((3072, 3072))
                with photo.convert("RGB") as rgb, archive.open("photo.jpg", "w") as output:
                    rgb.info.clear()
                    rgb.save(output, "JPEG", quality=96)
            cells = []
            for slot in report["cells"]:
                cell = dict(slot)
                png = cell.pop("image", None)
                if png:
                    archive.writestr(f"cells/{cell['row']}_{cell['column']}.png", base64.b64decode(png))
                cells.append(cell)
            archive.writestr("result.json", json.dumps(dict(report, cells=cells, consent="ocr-training-v1"),
                                                       ensure_ascii=False))
        with _lock:
            size = sum(p.stat().st_size for b in BUCKETS for p in (ROOT / b).glob("*.zip"))
            if size + path.stat().st_size > QUOTA or shutil.disk_usage(ROOT).free < 1024**3:
                return None
            path.rename(ROOT / bucket / _name(token))
        return token
    finally:
        path.unlink(missing_ok=True)


def feedback(token, action, mistakes):
    """The random receipt grants only classification or deletion, never read access."""
    if not re.fullmatch(r"[a-f0-9]{48}", token) or action not in ("errors", "correct", "delete"):
        return False
    name = _name(token)
    with _lock:
        path = next((ROOT / b / name for b in BUCKETS if (ROOT / b / name).is_file()), None)
        if not path:
            return False
        if action == "delete":
            path.unlink()
            return True
        created = path.stat().st_mtime
        with ZipFile(path, "a") as archive:
            if "review.json" in archive.namelist():
                return False
            archive.writestr("review.json", json.dumps({"verdict": action, "mistakes": mistakes}))
        os.utime(path, (created, created))  # Feedback must not extend retention.
        path.rename(ROOT / action / name)
        return True
