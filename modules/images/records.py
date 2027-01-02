"""Record cards, covers, thumbnails and record lists."""

import logging
from pathlib import Path

from modules.config_loader import (
    ICON_BASE_DIR,
    ICON_COMBO_DIR,
    ICON_COMBO_RCD_DIR,
    ICON_DX_STAR_DIR,
    ICON_SCORE_DIR,
    ICON_SYNC_DIR,
    ICON_SYNC_RCD_DIR,
    ICON_TYPE_DIR,
)
from modules.i18n import image_language, image_text
from modules.images import cache as image_cache
from modules.images.skins import DEFAULT_USER_SKIN, skinnable
from modules.maimai_utils import get_rating_image_path
from shared.score_rules import DIFFICULTY_STYLES

logger = logging.getLogger(__name__)


def _format_rating_value(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def create_thumbnail_in_line(song, skin=None):
    from modules.images.renderer import render_html

    return render_html(thumbnail_html(song, inline=True, skin=skin), 600, 180)


def create_thumbnail(song, skin=None):
    from modules.images.renderer import render_html

    return render_html(thumbnail_html(song, skin=skin), 300, 150)


def generate_records_picture(
    up_songs=None, down_songs=None, title="RECORD", ver="jp", details=None, skin=None
):
    from modules.images.renderer import file_uri, render_template

    up_songs, down_songs = up_songs or [], down_songs or []
    # B50 at 2.5x rounds its two groups up to 90 + 40 cards. Check before
    # loading or embedding even the first cover, well before browser layout.
    if len(up_songs) + len(down_songs) > 130:
        raise ValueError("Too many records for one image")
    records = up_songs + down_songs
    if not records:
        return None
    language = image_language(ver)
    up_ra = sum(record['ra'] for record in up_songs)
    down_ra = sum(record['ra'] for record in down_songs)
    all_ra = round(up_ra + down_ra, 2)
    stats = [
        (
            image_text('records.avg_level', language),
            f"{sum(r['internalLevelValue'] for r in records) / len(records):.2f}",
        ),
        (
            image_text('records.avg_achievement', language),
            f"{sum(float(r['score'][:-1]) for r in records) / len(records):.4f}%",
        ),
        (image_text('records.avg_rating', language), f"{all_ra / len(records):.2f}"),
    ]
    detail_rows = [
        (
            key,
            [
                (token, difficulty_color(token.lower()) if token.lower() in DIFFICULTY_STYLES else None)
                for token in str(value).split()
            ],
        )
        for key, value in (details or {}).items()
    ]
    return render_template(
        "records.html",
        1580,
        skin=skin,
        title=title,
        stats=stats,
        subtotals=(_format_rating_value(up_ra), _format_rating_value(down_ra)),
        texts={key: image_text(f"records.{key}", language) for key in ("heading", "tracks", "best_slot")},
        rating=str(int(all_ra)).rjust(5),
        rating_src=file_uri(get_rating_image_path(int(all_ra))),
        equation=f"= {_format_rating_value(up_ra)} + {_format_rating_value(down_ra)}"
        if up_ra and down_ra
        else "",
        details=detail_rows,
        up=[thumbnail_html(song, skin=skin, language=language) for song in up_songs],
        down=[thumbnail_html(song, skin=skin, language=language) for song in down_songs],
    )


@skinnable
def generate_cover(
    cover_url,
    type,
    icon=None,
    icon_type=None,
    cover_name=None,
    complete_info=None,
    difficulty=None,
    achieved=None,
    song_title=None,
):
    from modules.images.renderer import render_html

    body = cover_html(
        cover_url, type, icon, icon_type, cover_name, complete_info, difficulty, achieved, song_title
    )
    return render_html(body, 150, 180 if complete_info is not None or difficulty is not None else 150)


def difficulty_color(difficulty):
    style = DIFFICULTY_STYLES.get(str(difficulty).lower())
    return style["background"].lower() if style else "#c8c8c8"


def icon_uri(value, directory, url):
    from modules.images.renderer import file_uri, image_uri

    if not value:
        return ''
    path = Path(directory) / f'{value}.png'
    cached = file_uri(path)
    if cached:
        return cached
    image = image_cache.download_and_cache_icon(url, str(path))
    if image is None:
        return ''
    try:
        return image_uri(image)
    finally:
        image.close()


def cover_html(
    cover_url,
    type,
    icon=None,
    icon_type=None,
    cover_name=None,
    complete_info=None,
    difficulty=None,
    achieved=None,
    song_title=None,
    skin=None,
    show_type=True,
):
    from modules.images.renderer import file_uri, image_uri, template

    path = Path(image_cache.cover_cache_path(cover_name)) if cover_name else None
    cover_src = file_uri(path) if path else ''
    if not cover_src:
        cover = image_cache.get_cover_image(cover_url, cover_name)
        try:
            cover_src = image_uri(cover) if cover is not None else ''
        finally:
            if cover is not None:
                cover.close()
    type_src = (
        icon_uri(
            type,
            ICON_TYPE_DIR,
            'https://maimaidx.jp/maimai-mobile/img/music_standard.png'
            if type == 'std'
            else 'https://maimaidx.jp/maimai-mobile/img/music_dx.png',
        )
        if show_type
        else ''
    )
    status = (
        icon_uri(
            icon,
            str(Path(ICON_BASE_DIR) / str(icon_type)),
            f'https://maimaidx.jp/maimai-mobile/img/music_icon_{icon}.png',
        )
        if icon and icon_type and icon != 'back'
        else ''
    )
    footer = complete_info is not None or difficulty is not None
    return template(
        'cover.html',
        skin=skin,
        cover=cover_src,
        type_src=type_src,
        status=status,
        color=difficulty_color(difficulty),
        difficulty=difficulty,
        achieved=achieved,
        footer=footer,
        plate=complete_info is not None,
        blocks=[
            difficulty_color(d) if (complete_info or {}).get(d) else 'white'
            for d in ('basic', 'advanced', 'expert', 'master')
        ],
        title=song_title or '',
        text_color='#72148d' if difficulty == 'remaster' else 'white',
    )


def thumbnail_html(song, inline=False, skin=None, language="ja"):
    from modules.images.renderer import template

    icons = {}
    for key, directory, name in (
        ('score_icon', ICON_SCORE_DIR, lambda v: 'playlog/' + v.replace('p', 'plus')),
        (
            'combo_icon',
            ICON_COMBO_RCD_DIR if inline else ICON_COMBO_DIR,
            lambda v: (
                'playlog/' + v.replace('back', 'fc_dummy').replace('fcp', 'fcplus').replace('app', 'applus')
                if inline
                else 'music_icon_' + v
            ),
        ),
        (
            'sync_icon',
            ICON_SYNC_RCD_DIR if inline else ICON_SYNC_DIR,
            lambda v: (
                'playlog/' + v.replace('back', 'sync_dummy').replace('fdx', 'fsd').replace('p', 'plus')
                if inline
                else 'music_icon_' + v
            ),
        ),
        ('dx_star', ICON_DX_STAR_DIR, lambda v: 'music_icon_dxstar_detail_' + v),
    ):
        value = song.get(key)
        if key == 'sync_icon' and value == 'back' and not inline:
            directory = ICON_COMBO_DIR
        icons[key] = (
            icon_uri(value, directory, f'https://maimaidx.jp/maimai-mobile/img/{name(str(value))}.png')
            if value
            else ''
        )
    # Thumbnail owns the rounded crop. Use the plain generated cover so its
    # artwork and built-in type badge fill that crop without a second glass frame.
    cover = (
        ''
        if inline
        else cover_html(
            song.get('cover_url'), song.get('type'), cover_name=song.get('cover_name'), skin=DEFAULT_USER_SKIN
        )
    )
    return template(
        'thumbnail.html',
        skin=skin,
        song=song,
        inline=inline,
        icons=icons,
        cover=cover,
        play_count_label=image_text('records.play_count', language),
        color=difficulty_color(song.get('difficulty')),
        text_color='#72148d' if song.get('difficulty') == 'remaster' else 'white',
        version=str(song.get('version', '')).replace(' PLUS', '+').replace('でらっくす', 'DX'),
    )
