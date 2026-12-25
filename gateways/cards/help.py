"""LINE's localized, copyable command reference. No login URLs or account data."""

from shared.catalog import normalize_language
from shared.channel_protocol import CHAT_COMMANDS

from .base import flex_message
from .layout import help_docs_footer

QUICK = {key: (name, arg) for name, key, arg, _ in CHAT_COMMANDS}
LANGS = ("zh", "zh-tw", "ja", "ko", "en")
TITLE = "命令指南|指令指南|コマンドガイド|명령어 안내|Command guide"
COPY = "点按示例复制，修改后发送|點選範例複製，修改後傳送|例をタップしてコピーし、編集して送信|예시를 눌러 복사한 후 수정해서 보내세요|Tap an example to copy, edit and send"
BACK = "全部命令|全部指令|一覧に戻る|전체 명령어|All commands"
# A sample is literal input, never executed by tapping a help row.
GROUPS = {
    "scores": (
        "成绩与同步|成績與同步|スコアと同期|기록 및 동기화|Scores & sync",
        [
            ("maimai_update", "update", "同步成绩|同步成績|スコアを同期|기록 동기화|Sync scores"),
            ("recent", "recent", "最近游玩|最近遊玩|プレイ履歴|최근 플레이|Recent plays"),
            ("song_record", "Last Samurai record", "单曲成绩|單曲成績|曲別スコア|곡별 기록|Song scores"),
            ("level_records", "14+ records", "等级成绩|等級成績|レベル別スコア|레벨별 기록|Scores by level"),
            ("scores", "scores", "成绩摘要|成績摘要|スコア概要|기록 요약|Score summary"),
            ("export", "export json", "导出成绩|匯出成績|スコアを書き出す|기록 내보내기|Export scores"),
        ],
    ),
    "best": (
        "成绩图|成績圖|スコア画像|기록 이미지|Score images",
        [
            ("best50", "b50", "Best 50|Best 50|Best 50|Best 50|Best 50"),
            ("best35", "b35", "Best 35|Best 35|Best 35|Best 35|Best 35"),
            ("best15", "b15", "Best 15|Best 15|Best 15|Best 15|Best 15"),
            ("best40", "b40", "Best 40|Best 40|Best 40|Best 40|Best 40"),
            ("allb50", "ab50", "全版本 50|全版本 50|全バージョン 50|전체 버전 50|All releases 50"),
            ("allb35", "ab35", "全版本 35|全版本 35|全バージョン 35|전체 버전 35|All releases 35"),
            ("apb50", "ap50", "All Perfect|All Perfect|All Perfect|All Perfect|All Perfect"),
            ("fdxb50", "fdx50", "Full Sync DX|Full Sync DX|Full Sync DX|Full Sync DX|Full Sync DX"),
            ("rct50", "r50", "最近游玩|最近遊玩|プレイ履歴|최근 기록|Recent plays"),
            ("idlb50", "idlb50", "理想成绩|理想成績|理論値|이론치|Ideal scores"),
            ("unknown", "unknown", "未知版本|未知版本|バージョン不明|버전 미상|Unknown release"),
            ("sun50", "s50", "寸止|寸止|寸止め|아쉬운 기록|Near misses"),
        ],
    ),
    "songs": (
        "曲目查询|曲目查詢|楽曲検索|곡 검색|Find a song",
        [
            ("song", "song L9", "搜索曲名|搜尋曲名|曲名で検索|제목 검색|Search by title"),
            ("song_info", "Last Samurai info", "谱面详情|譜面詳情|譜面情報|채보 정보|Chart details"),
            ("search_by_artist", "artist t+pazolite", "曲师|作曲家|アーティスト|아티스트|Artist"),
            ("search_by_designer", "designer サファ太", "谱师|譜師|譜面作者|채보 제작자|Chart designer"),
            ("search_by_bpm", "bpm 180", "指定 BPM|指定 BPM|BPM で検索|BPM 검색|Search by BPM"),
            ("random_song", "random 14 mas", "随机选曲|隨機選曲|ランダム選曲|랜덤 선곡|Random song"),
        ],
    ),
    "lists": (
        "进度与列表|進度與清單|進捗と一覧|진행도 및 목록|Progress & lists",
        [
            ("level_rank_progress", "14 sss prog", "达成进度|達成進度|達成状況|달성 현황|Rank progress"),
            ("plate", "真極 plate", "姓名框进度|名牌進度|ネームプレート進捗|플레이트 진행도|Plate progress"),
            ("level_rank_list", "13.6 levels", "指定定数|指定定數|譜面定数で検索|상수 검색|Chart constant"),
            ("version_songs", "PRiSM ver", "版本曲目|版本曲目|バージョン別楽曲|버전별 곡|Songs by release"),
        ],
    ),
    "tools": (
        "截图与计算|截圖與計算|画像認識と計算|이미지 인식 및 계산|Images & calculators",
        [
            (
                "score_recognition",
                "rec",
                "回复成绩截图|回覆成績截圖|リザルト画像に返信|결과 이미지에 답장|Reply to a score image",
            ),
            (
                "score_recognition",
                "rec -details",
                "以卡片显示|以卡片顯示|カードで表示|카드로 보기|Show as a card",
            ),
            (
                "ai_score_recognition",
                "ai-rec",
                "AI 识别（需权限）|AI 辨識（需權限）|AI 認識（要権限）|AI 인식 (권한 필요)|AI recognition (restricted)",
            ),
            (
                "crop",
                "crop",
                "回复图片裁剪|回覆圖片裁切|画像に返信して切り抜き|이미지 자르기|Reply to crop an image",
            ),
            ("rc", "rc 14.6", "计算 Rating|計算 Rating|Rating 計算|Rating 계산|Rating calculator"),
            ("calc_notes", "calc 500 50 80 20 30", "音符分值|音符分值|ノーツ配点|노트 배점|Points per note"),
        ],
    ),
    "social": (
        "游戏好友与排名|遊戲好友與排名|フレンドと順位|친구 및 순위|Friends & rankings",
        [
            ("friend_list", "friends", "游戏好友|遊戲好友|フレンド一覧|게임 친구|Game friends"),
            ("friend_rcd", "friend-rcd 1 b50", "好友成绩|好友成績|フレンドのスコア|친구 기록|Friend scores"),
            ("ranking", "rank jp", "日服排名|日服排名|日本版ランキング|일본판 순위|Japan leaderboard"),
            (
                "ranking",
                "rank intl",
                "国际服排名|國際服排名|海外版ランキング|국제판 순위|International leaderboard",
            ),
        ],
    ),
    "account": (
        "账号与设置|帳號與設定|アカウント設定|계정 및 설정|Account & settings",
        [
            ("login", "login", "登录官网|登入官網|ウェブにログイン|웹 로그인|Sign in on the web"),
            ("bind", "bind", "绑定账号|綁定帳號|アカウント連携|계정 연동|Link account"),
            ("settings", "settings", "账号设置|帳號設定|アカウント設定|계정 설정|Account settings"),
            ("lang", "lang", "切换语言|切換語言|言語を変更|언어 변경|Change language"),
            ("profile", "profile", "玩家资料|玩家資料|プレイヤー情報|플레이어 정보|Player details"),
            ("refreshmenu", "refreshmenu", "刷新菜单|重新整理選單|メニューを更新|메뉴 새로고침|Refresh menu"),
            ("status", "status", "服务状态|服務狀態|稼働状況|서비스 상태|Service status"),
        ],
    ),
}

MORE = {
    "export": ["export xml"],
    "recent": ["recent 2"],
    "level_records": ["13.6 records 2"],
    "level_rank_progress": ["13ap prog -uc"],
    "plate": ["真極 plate -uc"],
    "random_song": ["random 13+ dx"],
    "level_rank_list": ["14+ levels"],
    "ai_score_recognition": ["ai-rec -details"],
    "lang": ["lang zh", "lang zh-tw", "lang ja", "lang ko", "lang en"],
}
NOTES = {
    "account": "在账号设置中可更换或解除游戏绑定。|在帳號設定中可更換或解除遊戲綁定。|アカウント設定でゲーム連携の変更・解除ができます。|계정 설정에서 게임 연동을 변경하거나 해제할 수 있어요.|Change or remove your game link in account settings.",
    "tools": "回复截图发送 rec。需要校正时，编辑识别结果中的 fix-rcd 再发送。|回覆截圖傳送 rec。需要校正時，編輯辨識結果中的 fix-rcd 再傳送。|画像に rec と返信。修正するには認識結果の fix-rcd を編集して送信します。|스크린샷에 rec로 답장하세요. 수정하려면 결과의 fix-rcd를 편집해 보내세요.|Reply to a screenshot with rec. To correct a result, edit and send its fix-rcd command.",
    "lists": "在 prog 或 plate 后加 -uc，只看未达成的曲目。|在 prog 或 plate 後加 -uc，只看未達成的曲目。|prog・plate の末尾に -uc を付けると未達成の曲だけ表示します。|prog 또는 plate 뒤에 -uc를 붙이면 미달성 곡만 표시합니다.|Add -uc after prog or plate to see only unfinished songs.",
    "social": "先查好友列表，再把 1 换成好友编号。|先查好友清單，再把 1 換成好友編號。|先に一覧でフレンド番号を確認し、1 をその番号に置き換えます。|친구 목록에서 번호를 확인한 후 1을 해당 번호로 바꾸세요.|Check your friend list, then replace 1 with the friend’s number.",
    "best": "定数 -lv　难度 -diff　达成率 -scr　版本 -ver|定數 -lv　難度 -diff　達成率 -scr　版本 -ver|定数 -lv　難易度 -diff　達成率 -scr　バージョン -ver|상수 -lv　난이도 -diff　달성률 -scr　버전 -ver|Constant -lv · Difficulty -diff · Score -scr · Release -ver",
}
INDEX = {topic: key for key, (_, items) in GROUPS.items() for topic, *_ in items}
ALIASES = {"search": "songs", "b_records": "best"}
INK, GRAY, ACCENT, TINT = "#242220", "#706B66", "#A35535", "#FAF0EB"


def box(items, layout="vertical", **kw):
    return dict(type="box", layout=layout, contents=items, **kw)


def text(value, size="sm", color=INK, **kw):
    return dict(type="text", text=value, size=size, color=color, wrap=True, **kw)


def nav(topic):
    return dict(type="postback", data="help " + topic)


def command_help_message(help_key, locale=None, policy=None):
    lang = normalize_language(locale)
    i = LANGS.index(lang) if lang in LANGS else 4
    policy = policy or {}

    def tr(value):
        return value.split("|")[i]

    def example(topic, value, *, primary=False):
        rule = policy.get(topic, {})
        if rule.get("hidden"):
            return None
        alias = rule.get("alias")
        if alias:
            value = alias.replace(
                "{arg}", value.partition(" ")[2] if rule.get("prefix_arg", True) else value.rpartition(" ")[0]
            ).strip()
        elif primary and topic in QUICK:
            name, arg = QUICK[topic]
            value = f"{name} {arg}".strip()
        return rule.get("prefix", "") + value

    def row(label, hint, action):
        return box(
            [
                box([text(label, weight="bold"), text(hint, "xs", GRAY)], spacing="xs", flex=1),
                dict(type="text", text="›", size="xl", flex=0, color=ACCENT),
            ],
            "horizontal",
            alignItems="center",
            spacing="md",
            paddingAll="11px",
            backgroundColor="#F8F7F6",
            cornerRadius="9px",
            action=action,
        )

    def sample(code, note):
        action = dict(type="clipboard", clipboardText=code, label=code[:20])
        return box(
            [text(note, "xs", GRAY), text(code, "md", ACCENT, weight="bold")],
            spacing="xs",
            paddingAll="10px",
            backgroundColor=TINT,
            cornerRadius="9px",
            action=action,
        )

    key = ALIASES.get(help_key, help_key)
    homepage = key == "help_index"
    if not homepage and key not in GROUPS and key not in INDEX:
        return None
    group = INDEX.get(key, key) if key not in GROUPS else key
    title = tr(TITLE) if homepage else tr(GROUPS[group][0])
    rows = []
    for topic, (label, items) in GROUPS.items():
        if not homepage and topic != group:
            continue
        visible = []
        seen = set()
        for cmd, raw, desc in items:
            if homepage and (cmd not in QUICK or cmd in seen):
                continue
            if not homepage and key != group and cmd != key:
                continue
            if code := example(cmd, raw, primary=cmd not in seen):
                visible.append((code, tr(desc), cmd))
            seen.add(cmd)
        if not visible:
            continue
        if homepage:
            rows.append(row(tr(label), "  ·  ".join(code for code, *_ in visible[:2]), nav(topic)))
        else:
            if key != group:
                title = visible[0][1]
            cells = [sample(code, desc) for code, desc, _ in visible]
            if group == "best":
                for cell in cells:
                    cell.update(flex=1)
                rows.extend(
                    box(cells[j : j + 2], "horizontal", spacing="sm") for j in range(0, len(cells), 2)
                )
            else:
                rows.extend(cells)
            if key != group:
                for raw in MORE.get(key, ()):
                    if code := example(key, raw):
                        rows.append(sample(code, visible[0][1]))
            if group == "best":
                for raw in ("b50 -lv 14 14.9", "ab50 -ver prism+"):
                    if code := example("best50" if raw.startswith("b") else "allb50", raw):
                        rows.append(sample(code, tr("筛选示例|篩選範例|絞り込み例|필터 예시|Filter example")))
            hint = {
                "settings": "account",
                "score_recognition": "tools",
                "friend_rcd": "social",
                "plate": "lists",
                "level_rank_progress": "lists",
            }.get(key, key)
            refs = {
                "account": ("settings",),
                "social": ("friend_rcd", "friend_list"),
                "tools": ("score_recognition", "fix"),
                "lists": ("level_rank_progress", "plate"),
            }
            if key == "tools" and not policy.get("nearby", {}).get("hidden"):
                rows.append(text(tr("发送位置消息即可查找附近机厅。|傳送位置訊息即可尋找附近機廳。|位置情報を送信すると近くの店舗を探せます。|위치 정보를 보내면 근처 오락실을 찾을 수 있어요.|Share your location to find nearby arcades."), "xs", GRAY))
            if hint in NOTES and not any(policy.get(k) for k in refs.get(hint, ())):
                rows.append(text(tr(NOTES[hint]), "xs", GRAY))
            if (
                group == "tools"
                and key in ("tools", "calc_notes")
                and not policy.get("calc_notes", {}).get("hidden")
            ):
                rows.append(text("TAP / HOLD / SLIDE / TOUCH / BREAK", "xs", GRAY))
    body = [text(title, "xl", weight="bold")]
    if not homepage:
        if rows:
            body.append(text(tr(COPY), "xs", GRAY))
        rows.append(
            box(
                [text("‹  " + tr(BACK), color=ACCENT, weight="bold")],
                paddingAll="9px",
                action=nav("help_index"),
            )
        )
    if not rows or (not homepage and len(rows) == 1):
        body.append(
            text(
                tr(
                    "暂无可用命令|暫無可用指令|利用できるコマンドがありません|사용 가능한 명령어가 없습니다|No commands available"
                ),
                color=GRAY,
            )
        )
    body.extend(rows)
    return flex_message(
        title,
        dict(
            type="bubble",
            size="mega" if homepage or len(rows) > 4 else "kilo",
            body=box(body, spacing="sm", paddingAll="16px"),
            footer=help_docs_footer(lang),
        ),
    )


def generate_help_index_flex(locale=None):
    return command_help_message("help_index", locale)
