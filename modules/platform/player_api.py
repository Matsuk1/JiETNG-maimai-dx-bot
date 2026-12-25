"""Player-facing operations. All identities come from the validated OAuth grant."""

import random
import re

from flask import Response, current_app, jsonify, request

from modules.catalog import noteshub
from modules.commands.command_config import RANK_COMMANDS
from modules.commands.command_parsers import parse_bpm_number, parse_note_counts, resolve_progress_category
from modules.config_loader import TEMP_VERSION, read_dxdata
from modules.maimai_utils import parse_level_value
from modules.messages.results import fields
from modules.platform import service, store
from modules.platform.store import Invalid
from modules.record_manager import (
    PLATE_RULES,
    PROGRESS_RANKS,
    SUPPORTED_PROGRESS_LEVELS,
    filter_progress_entries,
    read_record,
)
from modules.record_selector import select_records
from modules.user_db import get_user

RANKS = {alias: mode for aliases, mode in RANK_COMMANDS.items() for alias in aliases}
FRIEND_FIELDS = (
    "key",
    "name",
    "rating",
    "icon_url",
    "course_rank_url",
    "class_rank_url",
    "nameplate_url",
    "trophy_content",
    "trophy_url",
)


def parameters(resource):
    """Use the same query names, defaults and limits shown in the API reference."""
    from modules.platform.web import api_spec

    path = "/api/v3/" + resource.replace("<song_id>", "{song_id}")
    spec = api_spec(current_app.static_folder)["paths"][path][
        request.method.lower() if request.method != "HEAD" else "get"
    ]
    schemas = {x["name"]: x["schema"] for x in spec["parameters"] if x["in"] == "query"}
    if request.args.keys() - schemas.keys():
        raise Invalid("参数无效")
    args = {}
    for key, schema in schemas.items():
        values = request.args.getlist(key)
        if not values:
            if "default" in schema:
                args[key] = schema["default"]
            continue
        value = values[0].strip()
        if len(values) != 1 or len(value) > schema.get("maxLength", 128) or not value.isprintable():
            raise Invalid("参数无效")
        if schema["type"] == "integer":
            if not re.fullmatch(r"[0-9]{1,9}", value):
                raise Invalid("参数无效")
            value = int(value)
            if not schema.get("minimum", 0) <= value <= schema.get("maximum", 999999999):
                raise Invalid("参数无效")
        if "enum" in schema and value not in schema["enum"]:
            raise Invalid("参数无效")
        args[key] = value
    return args


def page(p, key, items, args, **metadata):
    start, size = args["offset"], args["limit"]
    return jsonify(
        **{key: items[start : start + size]},
        **metadata,
        profile_id=p.id,
        total=len(items),
        offset=start,
        limit=size,
    )


def song_by_id(p, sid):
    song = noteshub.resolve(read_dxdata(p.region)[0], sid)
    if not song:
        raise Invalid("找不到该曲目")
    return song


def levels(text):
    if not re.fullmatch(r"\d{1,2}(?:\+|\.\d)?", text):
        raise Invalid("参数无效")
    return parse_level_value(text)


def query_songs(p, args):
    from modules.song_matcher import is_song_match

    songs, versions = read_dxdata(p.region)
    q = args.get("q", "").casefold()
    if exact := noteshub.exact_search(songs, q):
        songs, q = exact, ""
    artist = args.get("artist", "").casefold()
    designer = args.get("designer", "").casefold()
    level = levels(args["level"]) if args.get("level") else None
    bpm = args.get("bpm")
    if bpm:
        if not re.fullmatch(r"\d{1,4}(?:\.\d+)?(?:-\d{1,4}(?:\.\d+)?)?", bpm):
            raise Invalid("参数无效")
        bounds = [float(n) for n in bpm.split("-")]
    version = re.sub(r"\s*\+", " PLUS", args.get("version", "")).lower()
    version = version.replace("dx", "maimaiでらっくす").replace("deluxe", "maimaiでらっくす")
    found = []
    for s in songs:
        if version and version != s["version"].lower():
            continue
        if artist not in (s.get("artist") or "").casefold():
            continue
        if (
            q
            and q
            not in " ".join(
                [s["id"], s["title"], s.get("artist") or "", *(s.get("search_acronyms") or [])]
            ).casefold()
            and not is_song_match(q, s, 0.75)
        ):
            continue
        if bpm:
            value = parse_bpm_number(s.get("bpm"))
            if value is None or not min(bounds) <= value <= max(bounds):
                continue
        row = fields(s, "id", "title", "artist", "type", "version", "cover_name", "bpm", "category")
        if designer or level or args["random"]:
            charts = [
                fields(chart, "difficulty", "level", "internalLevelValue", "noteDesigner")
                for chart in s.get("sheets", [])
                if chart.get("regions", {}).get(p.region)
                and designer in (chart.get("noteDesigner") or "").casefold()
                and (not level or chart.get("internalLevelValue") in level)
            ]
            if not charts:
                continue
            row["matches"] = charts
        found.append(row)
    if args["random"] and found:
        found = [random.choice(found)]
    if args["format"] == "json":
        return page(p, "songs", found, args)
    if args["random"] and found:
        return song_image(p, song_by_id(p, found[0]["id"]))
    if not version or any((artist, designer, q, bpm, level, args["random"])):
        raise Invalid("参数无效")
    info = next((v for v in versions if v["version"].lower() == version), None)
    if not info:
        raise Invalid("找不到该曲目")
    from modules.images.songs import generate_version_list

    songs = [s for s in songs if s["version"] == info["version"] and s["type"] != "utage"]
    return composite(p, generate_version_list(songs, version_info=info, ver=p.region))


def image_response(image):
    from modules.api.image_api import _png_buffer, _send_image_response

    return _send_image_response(_png_buffer(image))


def image_settings(p):
    from modules.images.profile import get_user_bg_filter
    from modules.user_manager import get_user_timezone

    return dict(timezone_offset=get_user_timezone(p.uid), bg_filter=get_user_bg_filter(p.uid))


def composite(p, image, profile=None):
    from modules.images.composition import compose_generated_images
    from modules.images.profile import generate_profile

    layers = [image]
    try:
        if profile:
            layers.insert(0, generate_profile(profile))
        return image_response(compose_generated_images(layers, **image_settings(p)))
    finally:
        for layer in layers:
            layer.close()


def song_image(p, song, played=None):
    from modules.images.songs import song_info_generate

    return image_response(song_info_generate(song, played, ver=p.region, **image_settings(p)))


def select_scores(p, args, rows=None):
    """Share the selector, including all B-series aliases, with the chat client."""
    kind = args["kind"]
    mode = RANKS.get(kind)
    if rows is None:
        rows = read_record(p.uid, kind == "recent" or mode == "rct50", mode == "best40", ver=p.region)
    if args.get("song_id"):
        song = song_by_id(p, args["song_id"])
        rows = [r for r in rows if r["name"] == song["title"] and r["type"] == song["type"]]
    if args.get("level"):
        values = levels(args["level"])
        rows = [r for r in rows if r.get("internalLevelValue") in values]
    options = args.get("options", "").lower()
    if not mode:
        if options:
            raise Invalid("参数无效")
        return rows, [], {}
    if mode == "best50":
        rows = [r for r in rows if r["type"] != "utage"]
    try:
        return select_records(rows, mode, options, p.region)
    except (IndexError, ValueError, OverflowError) as exc:
        raise Invalid("参数无效") from exc


def scores(p, args, *, image=False, friend=None):
    if image and args.get("song_id"):
        if args.get("options") or "kind" in request.args or args.get("level"):
            raise Invalid("参数无效")
        rows, _, _ = select_scores(p, dict(args, kind="best"), friend["scores"] if friend else None)
        if not rows:
            raise Invalid("没有符合条件的成绩")
        return song_image(p, song_by_id(p, args["song_id"]), rows)
    upper, lower, details = select_scores(p, args, friend["scores"] if friend else None)
    if not image:
        extra = (
            dict(friend=fields(friend["profile"], *FRIEND_FIELDS), timestamp=friend["timestamp"])
            if friend
            else {}
        )
        return page(
            p,
            "records",
            service.public_records(upper + lower, p.region),
            args,
            kind=args["kind"],
            groups=[len(upper), len(lower)],
            **extra,
        )
    from modules.images.records import generate_records_picture

    mode = RANKS.get(args["kind"])
    if not mode:
        raise Invalid("参数无效")
    if not upper and not lower:
        raise Invalid("没有符合条件的成绩")
    profile = friend["profile"] if friend else personal_info(p)
    title = "未だ知らず" if mode == "unknown" else mode.upper()
    return composite(p, generate_records_picture(upper, lower, title, p.region, details), profile)


def personal_info(p):
    info = (get_user(p.uid) or {}).get("personal_info")
    if not info:
        raise Invalid("请先同步成绩")
    return info


def friends(p, args):
    from modules.platform.game_friends import GameFriends

    game = GameFriends(p)
    key = args.get("key")
    if not game.available:
        raise Invalid("绑定游戏账号后即可查看游戏好友。")
    if not key:
        if args["format"] != "json" or any(
            k in request.args for k in ("kind", "options", "level", "song_id")
        ):
            raise Invalid("参数无效")
        if game.roster is None or args["refresh"]:
            game.refresh()
            game = GameFriends(p)
        return page(
            p,
            "friends",
            [fields(r, *FRIEND_FIELDS) for r in game.roster or []],
            args,
            timestamp=game.roster_time,
        )
    if not game.lookup(key):
        raise Invalid("请刷新游戏好友列表")
    data = None if args["refresh"] else game.detail(key)
    if not data:
        game.refresh(key)
        data = game.detail(key)
    if not data:
        raise Invalid("请刷新游戏好友列表")
    if RANKS.get(args["kind"]) == "best40":
        from modules.record_manager import get_detailed_info

        data["scores"] = get_detailed_info(data["scores"], p.region, True)
    if args["format"] != "json" and "kind" not in request.args:
        args["kind"] = "b50"
    return scores(p, args, image=args["format"] != "json", friend=data)


def progress(p, args):
    from modules.images.progress import (
        build_plate_entries,
        build_progress_entries,
        generate_level_rank_progress_image,
        generate_plate_image,
    )

    songs, versions = read_dxdata(p.region)
    records = read_record(p.uid, ver=p.region)
    image = args["format"] != "json"
    title, level, rank = args.get("plate"), args.get("level"), args.get("rank")
    if bool(title) == bool(level) or (title and rank):
        raise Invalid("参数无效")
    if title:
        title = title.replace("晓", "暁").replace("极", "極")
        targets = [v["version"] for v in versions if title[0] in v["abbr"]]
        if title[0] in TEMP_VERSION["abbr"]:
            targets.insert(0, TEMP_VERSION["title"])
        if not targets or title[1:] not in PLATE_RULES:
            raise Invalid("参数无效")
        rows, stats = build_plate_entries(
            songs, records, targets, *PLATE_RULES[title[1:]], p.region, with_covers=image
        )
    else:
        category = resolve_progress_category(level)
        if not category and level not in SUPPORTED_PROGRESS_LEVELS:
            raise Invalid("参数无效")
        rows, stats = build_progress_entries(
            songs,
            records,
            None if category else level,
            category,
            rank,
            p.region,
            PROGRESS_RANKS.get(rank),
            with_covers=image,
        )
    rows = filter_progress_entries(rows, args.get("filter"))
    if not image:
        for row in rows:
            row.pop("cover", None)
        return page(p, "entries", rows, args, stats=stats)
    profile = personal_info(p)
    if not rows:
        raise Invalid("没有符合条件的成绩")
    if title:
        img = generate_plate_image(rows, title, headers=stats)
    else:
        img = generate_level_rank_progress_image(
            rows,
            category or level.replace("+", "⁺"),
            (rank or "").upper().replace("+", "⁺"),
            stats,
            ver=p.region,
            group_by="level" if category else "internal_level",
            show_progress_suffix=not category,
        )
    return composite(p, img, profile)


def calculate(p, args):
    from modules import query_handlers
    from modules.score_calculator import get_note_score

    if len(args) != 1:
        raise Invalid("参数无效")
    if args.get("song_id"):
        song_by_id(p, args["song_id"])
        return jsonify(query_handlers.calc_by_id(p.uid, args["song_id"], p.region))
    if args.get("constant"):
        value = args["constant"]
        if not re.fullmatch(r"\d{1,2}(?:\.\d)?", value) or not 1 <= float(value) <= 15:
            raise Invalid("参数无效")
        return jsonify(query_handlers.get_rc(float(value), p.uid))
    notes = parse_note_counts(args.get("notes", ""))
    if not notes or max(notes.values()) > 9999 or not notes["break"]:
        raise Invalid("参数无效")
    return jsonify(type="calculation", items=[dict(notes=notes, scores=get_note_score(notes))])


def recognize(p, args):
    from modules.application import SCORE_RECOGNITION_API_MAX_IMAGE_BYTES as maximum
    from modules.commands.command_config import can_use_command
    from modules.commands.command_parsers import parse_fix_record_command
    from modules.images.recognition import generate_score_recognition_picture
    from modules.messages.results import recognition
    from modules.score_recognition import recognizer
    from modules.score_recognition.image_input import verify_score_image
    from modules.score_recognition.results import expand_score_recognition_calc_variants

    mode = args["mode"]
    if mode == "ai" and not can_use_command(p.uid, "ai-rec"):
        return jsonify(error="access_denied"), 403
    store.limit("ocr:" + p.id, 5, 60)
    if mode == "ai":
        store.limit("ai-rec:" + p.id, 2, 60)
    if mode == "manual":
        request.max_content_length = 8192
        body = request.get_json(silent=True)
        correction = body.get("correction") if isinstance(body, dict) else None
        if not isinstance(correction, str):
            raise Invalid("参数无效")
        try:
            parsed = parse_fix_record_command("fix-rcd " + correction)
        except ValueError as exc:
            raise Invalid("参数无效") from exc
        if not parsed:
            raise Invalid("参数无效")
        title, achievement, judgement = parsed
        result = recognizer.validate_recognized_judgement(
            dict(
                source="manual",
                parsed=dict(title=title, achievement=achievement, sub_judgement=judgement, raw={}),
            ),
            ver=p.region,
            allow_ocr_alignment=False,
            preserve_input=True,
        )
    else:
        uploaded = request.files.get("image")
        if not uploaded:
            raise Invalid("参数无效")
        data = uploaded.stream.read(maximum + 1)
        if len(data) > maximum:
            return jsonify(error="payload_too_large"), 413
        try:
            verify_score_image(data)
        except ValueError:
            return jsonify(error="invalid_image"), 400
        try:
            if mode == "crop":
                return image_response(
                    recognizer.build_score_crop_preview_image(data, ver=p.region, **image_settings(p))
                )
            if mode == "ai":
                result = recognizer.recognize_score_with_ai(data, ver=p.region)
            elif mode == "title":
                result = recognizer.recognize_score_image_bytes(data, fields=("main_title",), ver=p.region)
                return jsonify(title=(result.get("parsed") or {}).get("title"))
            else:
                result = recognizer.validate_recognized_judgement(
                    recognizer.recognize_score_image_bytes(data, ver=p.region, line_like_preprocess=True),
                    ver=p.region,
                    image_bytes=data,
                )
        except ValueError:
            return jsonify(error="recognition_failed"), 422
    variants = expand_score_recognition_calc_variants(result)
    if args["format"] == "json":
        return jsonify(
            **recognition(variants),
            needs_correction=all(recognizer.score_recognition_needs_manual_fix(v) for v in variants),
        )
    index = args["candidate"]
    if index >= len(variants):
        raise Invalid("参数无效")
    return image_response(
        generate_score_recognition_picture(variants[index], ver=p.region, **image_settings(p))
    )


def notices(p, args):
    from modules import notice_manager
    from modules.messages.results import notice
    from modules.user_manager import record_notice_vote

    published = notice_manager.get_all_notices()
    if request.method == "GET":
        return page(p, "notices", [notice(n)["notice"] for n in published], args)
    request.max_content_length = 2048
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("vote") not in ("support", "oppose"):
        raise Invalid("参数无效")
    item = next((n for n in published if n["id"] == body.get("notice_id") and n.get("voting_enabled")), None)
    if not item:
        raise Invalid("参数无效")
    store.limit("vote:" + p.id, 5, 60)
    if not record_notice_vote(p.uid, item["id"], body["vote"]):
        raise Invalid("参数无效")
    return jsonify(success=True)


def respond(resource, p, client, song_id):
    args = parameters(resource)
    if resource == "me":
        return jsonify(sub=p.owner, profile=service.summary(p))
    if resource == "me/history":
        return jsonify(profile_id=p.id, history=service.history(p))
    if resource == "me/import":
        return jsonify(service.import_scores(p, request.get_json(silent=True), "oauth:" + client))
    if resource == "me/export":
        if args["format"] == "xml":
            from modules.export_manager import build_payload, to_xml_bytes

            payload = build_payload(p.uid)
            payload["user_id"] = p.id
            payload["profile"].pop("line_nickname", None)
            return Response(to_xml_bytes(payload), mimetype="application/xml")
        return jsonify(
            profile=service.summary(p),
            version=p.region,
            records=dict(best=service.records(p), recent=service.records(p, "recent")),
        )
    if resource == "me/sync":
        if args.get("song_id"):
            from modules.platform.score_sheet import sync_song

            song = song_by_id(p, args["song_id"])
            sync_song(p, song["title"], song["type"])
        else:
            service.sync(p)
        return jsonify(success=True)
    if resource in ("notices", "notices/vote"):
        return notices(p, args)
    if resource == "ranking":
        from modules.query_handlers import get_ranking

        data = get_ranking(p.uid, p.uid, args.get("region"))
        if data["type"] != "ranking":
            return jsonify(region=args.get("region", p.region), leaders=[], nearby=[])
        return jsonify(data)
    if resource == "calculate":
        return calculate(p, args)
    from contextlib import nullcontext

    from modules.images.skins import user_image_context

    image = args.get("format", "json") != "json" or args.get("mode") == "crop"
    if image:
        store.limit("render:" + p.id, 5, 30)
    with user_image_context(p.uid) if image else nullcontext():
        if resource == "songs":
            return query_songs(p, args)
        if resource == "songs/<song_id>/charts":
            if image:
                return song_image(p, song_by_id(p, song_id))
            return jsonify(service.charts(p.region, song_id))
        if resource in ("me/records", "me/image"):
            return scores(p, args, image=image)
        if resource == "me/progress":
            return progress(p, args)
        if resource == "me/friends":
            return friends(p, args)
        if resource == "recognition":
            return recognize(p, args)
    raise Invalid("参数无效")
