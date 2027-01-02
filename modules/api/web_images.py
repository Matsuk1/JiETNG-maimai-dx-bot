"""Score cards for browser sessions and the public demo."""

import asyncio
import logging
import os
from contextlib import closing
from datetime import datetime
from io import BytesIO

from flask import Blueprint, current_app, jsonify, request, send_file

from modules.api.api_auth import maimai_session_cors
from modules.images.composition import compose_images
from modules.images.profile import generate_profile
from modules.images.records import generate_records_picture
from modules.images.upload import _encode_jpeg
from modules.maimai import jp_access
from modules.maimai.records import get_maimai_info, get_maimai_records
from modules.maimai_manager import login_to_maimai
from modules.maimai_utils import get_rating_image_path
from modules.record_manager import get_detailed_info
from modules.record_selector import select_records

logger = logging.getLogger(__name__)
web_image_api = Blueprint("web_image_api", __name__)
VALID_CMD_TYPES = {
    "best50",
    "best40",
    "best35",
    "best15",
    "allb35",
    "allb50",
    "apb50",
    "fdxb50",
    "idlb50",
    "sun50",
}


def _compose_score_card(user_info, up, down, title, ver, details, timezone_offset):
    with closing(generate_profile(user_info)) as profile:
        records = generate_records_picture(up, down, title=title, ver=ver, details=details)
        if records is None:
            raise ValueError("No records matched the selected filters.")
        with closing(records):
            return compose_images([profile, records], timezone_offset=timezone_offset)


DEMO_CORS_DEFAULT_ORIGINS = {
    "https://jietng.org",
    "https://jietng.matsuk1.com",
    "https://my-aime-webpage.pages.dev",
    "https://maiscore.matsuk1.com",
}
DEMO_CORS_ORIGIN = ",".join(sorted(DEMO_CORS_DEFAULT_ORIGINS))
DEMO_CORS_ORIGINS = {
    origin.strip() for origin in os.getenv("DEMO_CORS_ORIGINS", DEMO_CORS_ORIGIN).split(",") if origin.strip()
}


def _demo_cors(response):
    origin = request.headers.get("Origin")
    if "*" in DEMO_CORS_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = "*"
    elif origin in DEMO_CORS_ORIGINS:
        response.headers["Access-Control-Allow-Origin"] = origin
    response.headers["Vary"] = "Origin"
    response.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


def _normalize_session_profile(profile: dict, ver: str) -> dict:
    base = "https://maimaidx-eng.com/maimai-mobile" if ver == "intl" else "https://maimaidx.jp/maimai-mobile"
    rating = str(profile.get("rating", "0")).strip() or "0"
    try:
        rating_int = int(rating)
    except (TypeError, ValueError):
        rating_int = 0

    return {
        "name": str(profile.get("name") or "").strip()[:64],
        "rating": rating,
        "rating_block_path": get_rating_image_path(rating_int),
        "cource_rank_url": profile.get("cource_rank_url") or profile.get("course_rank_url") or "N/A",
        "class_rank_url": profile.get("class_rank_url") or "N/A",
        "icon_url": profile.get("icon_url") or "N/A",
        "nameplate_url": profile.get("nameplate_url") or "N/A",
        "trophy_url": profile.get("trophy_url") or f"{base}/img/trophy_rainbow.png",
        "trophy_content": str(profile.get("trophy_content", "N/A")).strip()[:80] or "N/A",
    }


def _normalize_session_records(records: list) -> list:
    valid_difficulties = {"basic", "advanced", "expert", "master", "remaster"}
    valid_types = {"std", "dx", "utage"}
    normalized = []

    for record in records[:3000]:
        if not isinstance(record, dict):
            continue
        name = str(record.get("name", "")).strip()
        score = str(record.get("score", "")).strip()
        difficulty = str(record.get("difficulty", "")).strip().lower()
        music_type = str(record.get("type", "")).strip().lower()
        if not name or not score or difficulty not in valid_difficulties or music_type not in valid_types:
            continue

        normalized.append(
            {
                "name": name[:160],
                "difficulty": difficulty,
                "type": music_type,
                "score": score if score.endswith("%") else f"{score}%",
                "dx_score": str(record.get("dx_score", "N/A")).replace(",", "").strip(),
                "score_icon": str(record.get("score_icon", "")).strip().lower(),
                "combo_icon": str(record.get("combo_icon", "")).strip().lower(),
                "sync_icon": str(record.get("sync_icon", "")).strip().lower(),
            }
        )

    return normalized


def _generate_session_image_from_payload(data: dict):
    ver = data.get("version", "jp")
    if ver not in ("jp", "intl"):
        raise ValueError("Invalid version")

    cmd_type = str(data.get("cmd_type", data.get("type", "best50"))).strip().lower()
    if cmd_type not in VALID_CMD_TYPES:
        cmd_type = "best50"

    command = str(data.get("command", "")).strip()
    try:
        timezone_offset = int(data.get("timezone", 9))
        timezone_offset = max(-12, min(14, timezone_offset))
    except (TypeError, ValueError):
        timezone_offset = 9

    profile = data.get("profile")
    records_payload = data.get("records", {})
    raw_records = records_payload.get("best") if isinstance(records_payload, dict) else None
    if not isinstance(profile, dict) or not isinstance(raw_records, list):
        raise ValueError("Missing profile or records.best")

    records = _normalize_session_records(raw_records)
    if not records:
        raise ValueError("No valid records")

    user_info = _normalize_session_profile(profile, ver)
    song_record = get_detailed_info(records, ver=ver, recent_type=(cmd_type == "best40"))
    up_songs, down_songs, details = select_records(song_record, type=cmd_type, command=command, ver=ver)
    if not up_songs and not down_songs:
        raise ValueError("No records matched")

    matched_count = sum(1 for record in song_record if record.get("version") != "UNKNOWN")
    new_count = sum(1 for record in song_record if record.get("new_song") is True)
    old_count = sum(1 for record in song_record if record.get("new_song") is False)
    logger.info(
        "[SessionImage] Records selected: ver=%s, type=%s, raw=%s, normalized=%s, matched=%s, old=%s, new=%s, up=%s, down=%s",
        ver,
        cmd_type,
        len(raw_records),
        len(records),
        matched_count,
        old_count,
        new_count,
        len(up_songs),
        len(down_songs),
    )

    result = _compose_score_card(
        user_info, up_songs, down_songs, cmd_type.upper(), ver, details, timezone_offset
    )
    filename = f"jietng_{ver}_{cmd_type}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jpg"
    return result, filename


@web_image_api.route("/api/web/session-image", methods=["POST", "OPTIONS"])
def api_web_session_image():
    if request.method == "OPTIONS":
        return maimai_session_cors(current_app.make_response(("", 204)))

    data = request.get_json(silent=True, cache=False)
    if not isinstance(data, dict):
        return maimai_session_cors(jsonify({"error": "Missing profile or records.best"})), 400
    try:
        result, filename = _generate_session_image_from_payload(data)
        with closing(result):
            buf = BytesIO(_encode_jpeg(result))
        response = send_file(buf, mimetype="image/jpeg", as_attachment=False, download_name=filename)
        return maimai_session_cors(response)
    except ValueError as e:
        return maimai_session_cors(jsonify({"error": str(e)})), 400
    except Exception as e:
        logger.exception(f"[SessionImage] ✗ Failed to generate image: {e}")
        return maimai_session_cors(jsonify({"error": "Failed to generate image"})), 500


@web_image_api.route("/linebot/demo", methods=["POST", "OPTIONS"])
def demo_page():
    if request.method == "OPTIONS":
        return _demo_cors(current_app.make_response(("", 204)))

    segaid = request.form.get("segaid", "").strip()
    password = request.form.get("password", "").strip()
    ver = request.form.get("ver", "jp")
    cmd_type = request.form.get("cmd_type", "best50").strip()
    params = request.form.get("params", "").strip()
    try:
        tz = int(request.form.get("timezone", "9"))
        tz = max(-12, min(14, tz))
    except (ValueError, TypeError):
        tz = 9
    try:
        aime = int(request.form.get("aime", "0"))
        aime = max(0, min(2, aime))
    except (ValueError, TypeError):
        aime = 0

    if not segaid or not password:
        return _demo_cors(jsonify({"error": "Please fill in SEGA ID and password."})), 400
    if ver not in ("jp", "intl"):
        return _demo_cors(jsonify({"error": "Invalid version."})), 400

    if cmd_type not in VALID_CMD_TYPES:
        cmd_type = "best50"
    title = cmd_type.upper()

    async def _pipeline():
        cookies = await login_to_maimai(segaid, password, ver=ver, aime=aime)
        if not cookies or cookies in ("MAINTENANCE", "RATE_LIMITED"):
            return cookies
        user_info, raw_records = await asyncio.gather(
            get_maimai_info(cookies, ver=ver), get_maimai_records(cookies, ver=ver)
        )
        if not raw_records:
            raise ValueError("No records found for this Aime card.")
        song_record = get_detailed_info(raw_records, ver=ver)
        up_songs, down_songs, details = select_records(song_record, type=cmd_type, command=params, ver=ver)
        if not up_songs and not down_songs:
            raise ValueError("No records matched the selected filters.")
        return _compose_score_card(user_info, up_songs, down_songs, title, ver, details, tz)

    try:
        result = asyncio.run(_pipeline())
        if result == "RATE_LIMITED":
            return _demo_cors(
                jsonify({"error": "The JP login rate limit was reached. Please try again later."})
            ), 429
        if result == "MAINTENANCE":
            return _demo_cors(
                jsonify({"error": "The official website is under maintenance. Please try again later."})
            ), 503
        if not result:
            return _demo_cors(
                jsonify({"error": "Login failed. Please check your SEGA ID and password."})
            ), 401
        with closing(result):
            buf = BytesIO(_encode_jpeg(result))
        return _demo_cors(send_file(buf, mimetype="image/jpeg"))
    except jp_access.JPAccessRestricted:
        return _demo_cors(jsonify(error="JP access is restricted. Updates are paused. Please try again later.")), 429
    except ValueError as e:
        return _demo_cors(jsonify({"error": str(e)})), 400
    except Exception as e:
        logger.exception(f"[Demo] Pipeline error: {e}")
        return _demo_cors(jsonify({"error": "An error occurred while generating your score card."})), 500
