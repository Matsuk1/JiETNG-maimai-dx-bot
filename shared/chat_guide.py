"""Shared chat labels and the public command reference."""

LANGS = ("zh", "zh-tw", "ja", "ko", "en")
COPY = {
    "qq_bind": "在 QQ 查询和同步成绩|在 QQ 查詢和同步成績|QQ でスコアを確認・同期|QQ에서 기록 조회 및 동기화|View and sync scores in QQ",
    "commands": "查看命令列表|查看指令列表|コマンド一覧を開く|명령어 목록 보기|View commands",
    "bind_hint": "关联账号后即可同步和查询成绩。|連結帳號後即可同步及查詢成績。|アカウントを連携すると、スコアの同期と確認ができます。|계정 연동 후 기록을 동기화하고 조회할 수 있습니다.|Link your account to sync and view scores.",
    "settings_hint": "管理绑定、客户端和偏好设置。|管理綁定、用戶端和偏好設定。|連携先や表示設定を管理できます。|계정 연동과 환경설정을 관리하세요.|Manage connections and preferences.",
    "owner_hint": "仅发起人可操作。请发送 /bind 获取自己的入口。|僅限發起人操作。請傳送 /bind 取得自己的連結。|本人専用です。/bind でご自身のリンクを取得してください。|요청자만 사용할 수 있습니다. /bind로 본인의 링크를 받으세요.|Only the requester can use this button. Run /bind for your own link.",
    "title": "命令指南|指令指南|コマンドガイド|명령어 안내|Command guide",
    "play": "成绩与好友|成績與好友|スコアとフレンド|기록 및 친구|Scores & friends",
    "filters": "筛选参数|篩選參數|絞り込み|필터 옵션|Filters",
    "chart_mode": "参数可叠加，须同时满足。同项多选匹配任一值。数值范围从小到大，含两端。默认按 Rating 降序。|參數可疊加，須同時滿足。同項多選符合任一值。數值範圍從小到大，含兩端。預設按 Rating 降冪。|条件間は AND、同じ項目の複数候補は OR。範囲は下限・上限を含む昇順。通常は Rating 降順。|조건 간 AND, 같은 항목 내 복수 선택은 OR. 범위는 작은 값부터 양끝 포함. 기본 Rating 내림차순.|Combine flags with spaces. Match all flags and any listed choice. Ranges include both ends, low first. Default sort is Rating descending.",
    "exceptions": "r50 不分页、不扩容。r50 和 s50 不支持 -dx 排序。|r50 不分頁、不擴充。r50 與 s50 不支援 -dx 排序。|r50 はページ・件数指定不可。r50 と s50 は -dx で並べ替え不可。|r50은 페이지·배율 미지원. r50과 s50은 -dx 정렬 미지원.|r50 ignores -pg and -tm. Neither r50 nor s50 supports sorting with -dx.",
    "progress_mode": "末尾选一项，省略显示全部|末尾選一項，省略顯示全部|末尾に1つ指定。省略時は全件|끝에 하나만 지정. 생략 시 전체|Append one flag or omit for all",
    "manual": "命令介绍|指令介紹|コマンド一覧|명령어 안내|Command reference",
    "goal": "目标|目標|目標|목표|Goal",
    "chart_args": "填入 options，例如 -lv 13+ -diff mas|填入 options，例如 -lv 13+ -diff mas|options に入力、例 -lv 13+ -diff mas|options 입력 예시 -lv 13+ -diff mas|In options, enter e.g. -lv 13+ -diff mas",
    "charts": "成绩图|成績圖|スコア画像|기록 이미지|Score images",
    "songs": "曲目查询|曲目查詢|楽曲検索|곡 검색|Find a song",
    "progress": "达成进度|達成進度|達成状況|달성 현황|Progress",
    "account": "账号与公告|帳號與公告|アカウント・お知らせ|계정 및 공지|Account & news",
    "news": "公告|公告|お知らせ|공지|Notice",
    "support": "支持|支持|賛成|찬성|Support",
    "oppose": "反对|反對|反対|반대|Oppose",
    "open": "查看详情|檢視詳情|詳細を見る|자세히 보기|View details",
    "ocr": "在发送 ocr 前后各 30 秒内发送成绩截图，或直接回复截图发送 ocr。|在傳送 ocr 前後各 30 秒內傳送成績截圖，或直接回覆截圖傳送 ocr。|ocr の送信前後 30 秒以内にリザルト画像を送るか、画像に ocr と返信してください。|ocr 명령 전후 30초 이내에 결과 이미지를 보내거나 이미지에 ocr로 답장하세요.|Send a score screenshot up to 30 seconds before or after ocr, or reply to the screenshot with ocr.",
    "attach": "附上成绩截图|附上成績截圖|リザルト画像を添付|기록 이미지 첨부|Attach a score image",
    "location": "附近机厅|附近機廳|近くの店舗|주변 매장|Nearby arcades",
    "location_hint": "发送位置消息即可查找附近机厅。|傳送位置訊息即可尋找附近機廳。|位置情報を送信して近くの店舗を探せます。|위치를 보내 주변 매장을 찾아보세요.|Share your location to find nearby arcades.",
    "try": "点击生成成绩图|點選產生成績圖|タップして画像を作成|눌러서 이미지 생성|Tap to generate an image",
    "more": "更多命令|更多指令|その他のコマンド|기타 명령어|More commands",
}


def label(key, lang):
    return COPY[key].split("|")[LANGS.index(lang) if lang in LANGS else 4]


def command_link(lang):
    """One public destination for all gateways, without a sign-in or tracking token."""
    lang = lang if lang in LANGS else "en"
    return label("commands", lang), f"https://jietng.org/player/commands?lang={lang}"
