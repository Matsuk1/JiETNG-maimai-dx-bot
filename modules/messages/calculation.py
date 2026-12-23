"""Note breakdowns and score calculation cards."""

from linebot.v3.messaging import FlexContainer, FlexMessage

from modules.i18n import get_user_language, select_text
from modules.messages.layout import (
    COLOR_BRAND,
    COLOR_SUCCESS,
    COLOR_TEXT_MUTED,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
    COLOR_WARNING,
    standard_header_box,
)
from modules.messages.text import MESSAGE_TEXTS

# ============================================================
# 系统错误警报 Flex Message / System Error Alert Flex Message
# ============================================================


def generate_calc_result_flex(notes, scores, difficulty=None, level=None, user_id=None):
    """
    生成计算结果 Flex Message

    Args:
        notes: dict with keys ['tap', 'hold', 'slide', 'touch', 'break']
        scores: dict with score calculations
        difficulty: 可选，难度名称 (如 'master', 'remaster')
        level: 可选，难度等级 (如 14.5)

    Returns:
        FlexMessage: 计算结果 Flex Message
    """
    lang = get_user_language(user_id)
    bubble = _build_calc_bubble(notes, scores, difficulty, level, lang)
    return FlexMessage(
        alt_text=select_text(MESSAGE_TEXTS["calc_flex_text"]['alt_single'], language=lang),
        contents=FlexContainer.from_dict(bubble),
    )


def generate_calc_carousel(calc_bubbles_data, user_id=None):
    """Use a single card for one result, otherwise retain the supplied card order."""
    if len(calc_bubbles_data) == 1:
        notes, scores, difficulty, level = calc_bubbles_data[0]
        return generate_calc_result_flex(notes, scores, difficulty, level, user_id)

    lang = get_user_language(user_id)
    bubbles = [
        _build_calc_bubble(notes, scores, difficulty, level, lang)
        for notes, scores, difficulty, level in calc_bubbles_data
    ]
    return FlexMessage(
        alt_text=select_text(MESSAGE_TEXTS["calc_flex_text"]['alt_multi'], language=lang),
        contents=FlexContainer.from_dict({"type": "carousel", "contents": bubbles}),
    )


def _build_calc_bubble(notes, scores, difficulty=None, level=None, lang="ja"):
    """Assemble note counts, judgement losses and tolerances in display order."""
    title_text, header_color = _calc_header(difficulty, level, lang)
    body_contents = []
    if not difficulty:
        body_contents.extend(_calc_note_rows(notes))
        body_contents.append({"type": "separator", "margin": "md"})
    body_contents.extend(_calc_score_rows(notes, scores))
    body_contents.extend(_calc_tolerance_rows(scores, lang))

    # 构建bubble
    bubble = {
        "type": "bubble",
        "size": "mega",
        "header": standard_header_box(
            title_text,
            select_text(MESSAGE_TEXTS["calc_flex_text"]['subtitle'], language=lang),
            accent=header_color,
        ),
        "body": {"type": "box", "layout": "vertical", "contents": body_contents, "paddingAll": "16px"},
    }

    return bubble


def _calc_note_rows(notes):
    # Note类型和数量
    note_contents = []

    for key in ['tap', 'hold', 'slide', 'touch', 'break']:
        # 跳过没有 touch 数据的情况
        if key == 'touch' and not notes.get(key):
            continue

        note_contents.append(
            {
                "type": "box",
                "layout": "horizontal",
                "contents": [
                    {
                        "type": "text",
                        "text": key.upper(),
                        "size": "sm",
                        "color": COLOR_TEXT_MUTED,
                        "flex": 0,
                        "weight": "bold",
                    },
                    {
                        "type": "text",
                        "text": str(notes[key]),
                        "size": "sm",
                        "color": COLOR_TEXT_PRIMARY,
                        "align": "end",
                    },
                ],
                "margin": "sm",
            }
        )

    return note_contents


def _calc_score_rows(notes, scores):
    # 判定分数
    score_contents = []
    note_groups = [
        ('tap', ['tap_great', 'tap_good', 'tap_miss']),
        ('hold', ['hold_great', 'hold_good', 'hold_miss']),
        ('slide', ['slide_great', 'slide_good', 'slide_miss']),
        ('touch', ['touch_great', 'touch_good', 'touch_miss']),
        (
            'break',
            [
                'break_high_perfect',
                'break_low_perfect',
                'break_high_great',
                'break_middle_great',
                'break_low_great',
                'break_good',
                'break_miss',
            ],
        ),
    ]

    def get_judgement_color(score_name):
        if 'perfect' in score_name:
            return COLOR_WARNING
        elif 'great' in score_name:
            return COLOR_BRAND
        elif 'good' in score_name:
            return COLOR_SUCCESS
        elif 'miss' in score_name:
            return COLOR_TEXT_MUTED
        return COLOR_TEXT_SECONDARY

    first_group = True
    for note_type, judgements in note_groups:
        # 跳过没有 touch 数据的情况
        if note_type == 'touch' and not notes.get('touch'):
            continue

        if not first_group:
            score_contents.append({"type": "separator", "margin": "md"})
        first_group = False

        for score_name in judgements:
            if score_name in scores:
                score_value = scores[score_name]
                score_contents.append(
                    {
                        "type": "box",
                        "layout": "horizontal",
                        "contents": [
                            {
                                "type": "text",
                                "text": score_name.replace('_', ' ').title(),
                                "size": "xs",
                                "color": COLOR_TEXT_SECONDARY,
                                "flex": 3,
                            },
                            {
                                "type": "text",
                                "text": f"-{score_value:.7f}%",
                                "size": "xs",
                                "color": get_judgement_color(score_name),
                                "align": "end",
                                "flex": 2,
                            },
                        ],
                        "margin": "sm",
                    }
                )

    return score_contents


def _calc_header(difficulty, level, lang):
    # 难度映射和颜色
    difficulty_map = {
        'basic': {'name': 'BASIC'},
        'advanced': {'name': 'ADVANCED'},
        'expert': {'name': 'EXPERT'},
        'master': {'name': 'MASTER'},
        'remaster': {'name': 'Re:MASTER'},
        'utage': {'name': 'UTAGE'},
    }

    # 生成标题文本
    if difficulty:
        diff_info = difficulty_map.get(difficulty, {'name': difficulty.upper()})
        title_text = diff_info['name']
        if level:
            title_text += f" (Lv. {level:.1f})"
        header_color = COLOR_BRAND
    else:
        title_text = select_text(MESSAGE_TEXTS["calc_flex_text"]['title_distribution'], language=lang)
        header_color = COLOR_BRAND

    return title_text, header_color


def _calc_tolerance_rows(scores, lang):
    if not ("tap_great" in scores and scores["tap_great"] > 0):
        return []
    tap_great = scores["tap_great"]

    rows = []
    label = select_text(MESSAGE_TEXTS["calc_flex_text"]['max_tap_great'], language=lang)
    for index, (achievement, allowed_loss) in enumerate((("100.5000%", 0.5), ("100.0000%", 1.0))):
        row = {
            "type": "box",
            "layout": "horizontal",
            "contents": [
                {
                    "type": "text",
                    "text": achievement,
                    "size": "xs",
                    "color": COLOR_TEXT_SECONDARY,
                    "flex": 3,
                    "weight": "bold",
                },
                {
                    "type": "text",
                    "text": label.format(count=int(allowed_loss / tap_great)),
                    "size": "xs",
                    "color": COLOR_BRAND,
                    "align": "end",
                    "flex": 4,
                    "weight": "bold",
                },
            ],
        }
        if index:
            row["margin"] = "sm"
        rows.append(row)
    return [
        {"type": "separator", "margin": "lg"},
        {
            "type": "box",
            "layout": "vertical",
            "contents": rows,
            "paddingTop": "10px",
            "paddingBottom": "4px",
            "margin": "md",
        },
    ]
