"""Examples and contracts shared by LINE, QQ and Discord. Each example is executable."""

from shared.chat_guide import label

PROGRESS = (
    (
        "-uc",
        "未达成，含未游玩|未達成，含未遊玩|未達成（未プレイを含む）|미달성 (미플레이 포함)|Not achieved, including unplayed",
    ),
    ("-up", "仅未游玩|僅未遊玩|未プレイのみ|미플레이만|Unplayed only"),
    ("-c", "仅已达成|僅已達成|達成済みのみ|달성만|Achieved only"),
)
CHARTS = (
    (
        "-lv 13+",
        "等级或定数。13 为 13.0–13.5，13+ 为 13.6–13.9，13.6 精确匹配。范围用 -lv 13.6 14.2|等級或定數。13 為 13.0–13.5，13+ 為 13.6–13.9，13.6 精確比對。範圍用 -lv 13.6 14.2|レベル・定数。13 は 13.0–13.5、13+ は 13.6–13.9、13.6 は完全一致。範囲は -lv 13.6 14.2|레벨·상수. 13은 13.0–13.5, 13+는 13.6–13.9, 13.6은 정확히 일치. 범위는 -lv 13.6 14.2|Level or constant. 13 covers 13.0–13.5, 13+ covers 13.6–13.9, 13.6 is exact. Range: -lv 13.6 14.2",
    ),
    (
        "-diff mas rem",
        "难度，多选|難度，多選|難易度・複数可|난이도 복수 선택|Difficulty, one or more",
        "bas adv exp mas rem",
    ),
    ("-tp dx", "谱面类型，多选|譜面類型，多選|譜面タイプ・複数可|채보 유형 복수 선택|Chart types", "dx std"),
    (
        "-ver buddies prism+",
        "版本名，多选。PLUS 写作 +|版本名，多選。PLUS 寫作 +|バージョン・複数可。PLUS は +|버전 복수 선택. PLUS는 +|Release names. Use + for PLUS",
    ),
    (
        "-scr 100 100.5",
        "达成率 %，单值为下限|達成率 %，單值為下限|達成率 %、1つなら下限|달성률 %, 한 값은 하한|Achievement %, one value sets a minimum",
    ),
    (
        "-ra 300 320",
        "单曲 Rating，整数。单值精确匹配|單曲 Rating，整數。單值精確比對|単曲 Rating（整数）、1つなら完全一致|단곡 Rating 정수, 한 값은 정확히 일치|Chart Rating, integer. One value is exact",
    ),
    (
        "-dx 95",
        "DX 分数占比，整数 %。单值为下限，双值为范围，留空按占比降序|DX 分數比例，整數 %。單值為下限，雙值為範圍，留空按比例降冪|DX スコア率（整数 %）。1つで下限、2つで範囲、値なしで降順|DX 점수 비율(정수 %). 하나는 하한, 둘은 범위, 생략 시 내림차순|DX ratio, whole %. One value sets a minimum, two set a range. Bare -dx sorts high to low",
    ),
    (
        "-star 4 5",
        "DX 星数 0–5。单值精确匹配|DX 星數 0–5。單值精確比對|DX 星数 0–5、1つなら完全一致|DX 별 0–5, 한 값은 정확히 일치|DX stars 0–5. One value is exact",
    ),
    (
        "-nxt",
        "无参数。仅将最新版归为新曲|無參數。僅將最新版歸為新曲|値なし。最新版のみ新曲扱い|인수 없음. 최신 버전만 신곡으로 분류|No value. Only the latest release counts as new",
    ),
    (
        "-pg 2",
        "页码，默认 1。新旧曲分别翻页|頁碼，預設 1。新舊曲分別翻頁|ページ番号、初期値 1。新旧曲別に集計|페이지 기본 1. 신곡·구곡 따로 적용|Page, starts at 1. Each pool pages separately",
    ),
    (
        "-tm 1.5",
        "条数倍率，默认 1，须大于 0，最高 2.5。各组向上取整到 5 的倍数|筆數倍率，預設 1，須大於 0，最高 2.5。各組向上取至 5 的倍數|件数倍率。初期値 1、0 より大きく最大 2.5。各組を 5 件単位で切り上げ|곡 수 배율, 기본 1, 0 초과 최대 2.5. 그룹별 5곡 단위 올림|Count multiplier, default 1, positive up to 2.5. Round each pool up to a multiple of 5",
    ),
)


def rows(options, lang):
    from shared.chat_guide import LANGS

    i = LANGS.index(lang) if lang in LANGS else 4
    for code, meaning, *values in options:
        yield code, " · ".join([meaning.split("|")[i], *values])


def progress_lines(lang):
    return [label("progress_mode", lang), *(f"{flag}  {note}" for flag, note in rows(PROGRESS, lang))]


def chart_lines(lang):
    return [
        label("chart_mode", lang),
        *(f"{code}  ·  {note}" for code, note in rows(CHARTS, lang)),
        label("exceptions", lang),
    ]


def filter_text(lang):
    return "\n".join(
        [
            label("progress", lang),
            *progress_lines(lang),
            "prog 14 sss -uc   /   plate 真極 -up",
            "",
            label("charts", lang),
            "b50 -lv 13+ -diff mas -scr 100",
            *chart_lines(lang),
        ]
    )
