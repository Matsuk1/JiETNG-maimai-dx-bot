"""Level and plate progress images and chart entries."""

import os
import re

from modules.config_loader import PLATES_DIR
from modules.i18n import image_language, image_text
from modules.images.records import cover_html, difficulty_color
from modules.images.skins import skinnable
from modules.record_manager import achievement_value, find_chart_record, index_records_by_chart

PLATE_DIFFICULTIES = ("basic", "advanced", "expert", "master")


@skinnable
def generate_plate_image(target_data, title, img_width=1820, max_per_row=10, margin=20, headers=None):
    from modules.images.renderer import file_uri, render_template

    if max_per_row < 1:
        raise ValueError("max_per_row must be positive")
    rows = []
    for level in ("15", "14+", "14", "13+", "13", "12+", "12", "11+", "11", "10+", "10"):
        entries = sorted(
            (entry for entry in target_data if entry['level'] == level),
            key=lambda x: (not x.get('achieved', False), -x.get('achievement_rate', 0.0)),
        )
        if entries:
            rows.append((level, [entry['cover'] for entry in entries]))
    cards = [
        (
            key.upper(),
            "✓"
            if value['clear'] == value['all'] and value['all'] > 0
            else f"{value['clear']} / {value['all']}",
            difficulty_color(key),
        )
        for key, value in (headers or {}).items()
    ]
    return render_template(
        "progress.html",
        img_width,
        mode="plate",
        margin=margin,
        max_per_row=max_per_row,
        title=title,
        title_src=file_uri(os.path.join(PLATES_DIR, f"{title}.webp")),
        cards=cards,
        rows=rows,
        markup=True,
    )


def _level_group_sort_key(level):
    if str(level) == "10-":
        return (9, 0)
    match = re.match(r"^(\d+)(\+?)$", str(level))
    if not match:
        return (-1, 0)
    return (int(match.group(1)), 1 if match.group(2) else 0)


def _progress_level_group_label(level):
    match = re.match(r"^(\d+)(\+?)$", str(level))
    if match and int(match.group(1)) < 10:
        return "10-"
    return str(level)


@skinnable
def generate_level_rank_progress_image(
    target_data,
    level_name,
    rank_name,
    stats,
    img_width=1800,
    max_per_row=15,
    margin=20,
    group_by="internal_level",
    show_progress_suffix=True,
    ver="jp",
):
    """
    生成难度评级进度图片，顶部显示总体统计卡片，下方显示分组封面列表

    参数:
        target_data: 歌曲数据列表，每个元素为 {"cover": str, "level": str, "internal_level": float, "achieved": bool, "difficulty": str, "achievement_rate": float}
        level_name: 难度名称（如 "13", "13+", "14", "14+"）
        rank_name: 评级名称（如 "SSS⁺", "AP", "FDX"）
        stats: 统计信息字典 {"achieved": int, "unachieved": int, "unplayed": int, "total": int}
        img_width: 图片总宽度
        max_per_row: 每行最多显示的歌曲数量
        margin: 边距
        group_by: "internal_level" 按定数分组，"level" 按等级分组
        show_progress_suffix: 是否在进度标题末尾显示 PROGRESS
        ver: 服务器版本，决定图片使用日文或英文
    """
    language = image_language(ver)
    if max_per_row < 1:
        raise ValueError("max_per_row must be positive")

    # Group once instead of scanning every entry again for every level.
    groups = {}
    for entry in target_data:
        key = (
            _progress_level_group_label(entry.get("level", ""))
            if group_by == "level"
            else entry["internal_level"]
        )
        groups.setdefault(key, []).append(entry)
    group_values = (
        sorted(groups, key=_level_group_sort_key, reverse=True)
        if group_by == "level"
        else sorted(groups, reverse=True)
    )
    rows = []
    for group_value in group_values:
        row_entries = groups[group_value]
        if group_by == "level" and group_value == "10-":
            row_entries.sort(
                key=lambda x: (
                    -x.get("internal_level", 0.0),
                    not x["achieved"],
                    -x.get("achievement_rate", 0.0),
                )
            )
        else:
            row_entries.sort(key=lambda x: (not x["achieved"], -x.get("achievement_rate", 0.0)))
        label = str(group_value) if group_by == "level" else f"{group_value:.1f}"
        rows.append((label, row_entries))

    # 顶部布局：标题单独居中一行，统计卡片下一行横向铺满。
    if rank_name:
        suffix = f" {image_text('progress.progress_suffix', language)}" if show_progress_suffix else ""
        title_text = f"{level_name} {rank_name}{suffix}"
    else:
        title_text = f"{level_name} {image_text('progress.level_list_suffix', language)}"

    from modules.images.renderer import render_template

    cards = []
    for key, count, color in (
        ("completed", stats["achieved"], "#4caf50"),
        ("incomplete", stats["unachieved"], "#ff9800"),
        ("unplayed", stats["unplayed"], "#9e9e9e"),
        ("total", stats["total"], "#4285f4"),
    ):
        percentage = f"{count / stats['total'] * 100:.1f}%" if key != "total" and stats['total'] > 0 else ""
        cards.append((image_text(f"progress.{key}", language), str(count), percentage, color))
    segments = [
        (stats["achieved"], "#4caf50"),
        (stats["unachieved"], "#ff9800"),
        (stats["unplayed"], "#9e9e9e"),
    ]
    return render_template(
        "progress.html",
        img_width,
        mode="progress",
        title=title_text,
        margin=margin,
        max_per_row=max_per_row,
        cards=cards,
        segments=segments,
        rows=[(label, [entry['cover'] for entry in entries]) for label, entries in rows],
        markup=True,
        logical_width=2700,
        render_scale=img_width / 2700,
    )


def build_plate_entries(songs, records, versions, target_type, target_icons, region, *, with_covers=True):
    record_index = index_records_by_chart(records)
    headers = {difficulty: {'all': 0, 'clear': 0} for difficulty in PLATE_DIFFICULTIES}
    entries = []
    for song in songs:
        if song['version'] not in versions or song['type'] == 'utage':
            continue
        title, chart_type = song['title'], song['type']
        for sheet in song['sheets']:
            difficulty = sheet['difficulty']
            if not sheet['regions'].get(region, False) or difficulty not in headers:
                continue
            headers[difficulty]['all'] += 1
            record = find_chart_record(record_index, title, difficulty, chart_type)
            icon = record[f'{target_type}_icon'] if record else 'back'
            achieved = icon in target_icons
            headers[difficulty]['clear'] += achieved
            if difficulty != 'master':
                continue
            complete_info = {
                diff: bool(item := find_chart_record(record_index, title, diff, chart_type))
                and item[f'{target_type}_icon'] in target_icons
                for diff in PLATE_DIFFICULTIES
            }
            entries.append(
                {
                    'song_id': song.get('id'),
                    'title': title,
                    'type': chart_type,
                    'cover': cover_html(
                        song['cover_url'],
                        chart_type,
                        icon,
                        target_type,
                        cover_name=song.get('cover_name'),
                        complete_info=complete_info,
                        achieved=achieved,
                    ) if with_covers else None,
                    'difficulties': complete_info,
                    'level': sheet['level'],
                    'achieved': achieved,
                    'achievement_rate': achievement_value(record.get('score')) if record else 0.0,
                }
            )
    return entries, headers


def build_progress_entries(songs, records, level, category, rank, region, rank_rule, *, with_covers=True):
    record_index = index_records_by_chart(records)
    target_type, target_icons = rank_rule if rank_rule else (None, ())
    entries = []
    stats = {'achieved': 0, 'unachieved': 0, 'unplayed': 0, 'total': 0}
    for song in songs:
        if song['type'] == 'utage' or category and song.get('category') != category:
            continue
        title, chart_type = song['title'], song['type']
        for sheet in song['sheets']:
            if not sheet['regions'].get(region, False):
                continue
            if level and sheet['level'] not in (("14+", "15") if level == "14+" else (level,)):
                continue
            difficulty = sheet['difficulty']
            stats['total'] += 1
            record = find_chart_record(record_index, title, difficulty, chart_type)
            icon = record.get(f'{target_type}_icon', 'back') if record and rank else 'back'
            achieved = bool(record) and (not rank or icon in target_icons)
            status = 'unplayed' if not record else 'achieved' if achieved else 'unachieved'
            stats[status] += 1
            entries.append(
                {
                    'song_id': song.get('id'),
                    'title': title,
                    'type': chart_type,
                    'cover': cover_html(
                        song['cover_url'],
                        chart_type,
                        icon if rank else None,
                        target_type if rank else None,
                        cover_name=song.get('cover_name'),
                        difficulty=difficulty,
                        achieved=achieved if rank else None,
                        song_title=title,
                    ) if with_covers else None,
                    'level': sheet['level'],
                    'internal_level': sheet['internalLevelValue'],
                    'achieved': achieved,
                    'difficulty': difficulty,
                    'achievement_rate': achievement_value(record.get('score')) if record else 0.0,
                }
            )
    return entries, stats
