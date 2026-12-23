"""Shared chart and score fields on the player and friend pages."""

DIFFICULTIES = ("basic", "advanced", "expert", "master", "remaster")


def chart_type_from_icons(icon_paths, default="N/A"):
    for source in icon_paths:
        path = source.split('?', 1)[0]
        if path.endswith('standard.png'):
            return 'std'
        if path.endswith('dx.png'):
            return 'dx'
    return default


def score_record(block, difficulty, name, score, icons, dx_score=""):
    """Both score lists order icons by sync, combo and rank, with optional trailing icons."""
    tags = [icon.split('/')[-1].split('.')[0].replace("music_icon_", "") for icon in icons[:3]]
    sync, combo, rank = (tags + ["", "", ""])[:3]
    return {
        "name": name,
        "difficulty": difficulty,
        "type": chart_type_from_icons(block.xpath('.//img[contains(@class, "music_kind_icon")]/@src')),
        "score": score,
        "dx_score": dx_score.replace(",", ""),
        "score_icon": rank,
        "combo_icon": combo,
        "sync_icon": sync,
    }
