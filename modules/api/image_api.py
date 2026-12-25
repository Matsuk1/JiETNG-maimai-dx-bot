import base64
import logging
from dataclasses import dataclass
from io import BytesIO
from typing import Callable

from flask import jsonify, request, send_file

from modules.commands.command_config import RANK_COMMANDS
from modules.event_tracker import track_event
from modules.images.composition import compose_generated_images
from modules.images.records import generate_records_picture
from modules.images.skins import user_image
from modules.record_manager import read_record
from modules.user_manager import get_user_timezone

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImageApiServices:
    background_filter: Callable
    generate_profile: Callable
    select_records: Callable


_services: ImageApiServices | None = None


def configure_image_api(*, background_filter, generate_profile, select_records):
    global _services
    _services = ImageApiServices(background_filter, generate_profile, select_records)


def _send_image_response(buf):
    if request.args.get("format", "png").strip().lower() == "base64":
        img_data = base64.b64encode(buf.getvalue()).decode()
        buf.close()
        return jsonify({"success": True, "format": "base64", "image": img_data})
    return send_file(buf, mimetype="image/png")


def _png_buffer(image):
    buf = BytesIO()
    try:
        image.save(buf, "PNG")
        buf.seek(0)
        return buf
    except Exception:
        buf.close()
        raise
    finally:
        image.close()


@user_image
def record_response(user_id, _udata, command, actor):
    command = command.strip().lower()
    first_word, _, rest_text = command.partition(" ")
    ver = _udata.get("version", "jp")
    record_type = next(
        (
            mode
            for aliases, mode in RANK_COMMANDS.items()
            if first_word in (aliases if isinstance(aliases, tuple) else (aliases,))
        ),
        None,
    )
    if not record_type:
        available = [
            alias
            for aliases in RANK_COMMANDS
            for alias in (aliases if isinstance(aliases, tuple) else (aliases,))
        ]
        return jsonify({"error": f"Unknown command: {command}", "available": available}), 400

    song_record = read_record(
        user_id,
        record_type == "rct50",
        record_type == "best40",
        ver=ver,
    )
    if not song_record:
        return jsonify({"error": "No records found, please sync first"}), 404

    up_songs, down_songs, details = _services.select_records(song_record, record_type, rest_text, ver)
    if not up_songs and not down_songs:
        return jsonify({"error": "No matching records for this command"}), 404

    return render_records(user_id, _udata, command, actor, record_type, up_songs, down_songs, details, ver)


@user_image
def render_records(user_id, _udata, command, actor, record_type, up_songs, down_songs, details, ver):
    display_type = "未だ知らず" if record_type == "unknown" else record_type
    record_img = generate_records_picture(up_songs, down_songs, display_type.upper(), ver, details)
    profile_img = _services.generate_profile(_udata['personal_info'], user_id=user_id)
    img = compose_generated_images(
        [profile_img, record_img],
        timezone_offset=get_user_timezone(user_id),
        bg_filter=_services.background_filter(user_id),
    )
    buf = _png_buffer(img)
    logger.debug(
        "[API] Record image generated: user_id=%s, command=%s, actor=%s",
        user_id,
        command,
        actor,
    )
    track_event('image_gen', user_id=user_id, metadata={'command': command, 'source': 'api'})
    return _send_image_response(buf)
