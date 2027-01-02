"""Built-in command names, examples and descriptions in chat language order."""

GROUPS = {
    "scores": (
        "成绩与同步|成績與同步|スコアと同期|기록 및 동기화|Scores & sync",
        [
            ("maimai_update", "sync", "同步成绩|同步成績|スコアを同期|기록 동기화|Sync scores"),
            ("recent", "recent", "最近游玩|最近遊玩|プレイ履歴|최근 플레이|Recent plays"),
            ("song_record", "rcd Last Samurai", "单曲成绩|單曲成績|曲別スコア|곡별 기록|Song scores"),
            ("level_records", "rcds 14+ 2", "等级成绩|等級成績|レベル別スコア|레벨별 기록|Scores by level"),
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
            ("sun50", "s50", "寸止|寸止|寸止め|아쉬운 기록|Near misses"),
        ],
    ),
    "songs": (
        "曲目查询|曲目查詢|楽曲検索|곡 검색|Find a song",
        [
            ("song", "song L9", "搜索曲名|搜尋曲名|曲名で検索|제목 검색|Search by title"),
            ("song_info", "info Last Samurai", "谱面详情|譜面詳情|譜面情報|채보 정보|Chart details"),
            ("search_by_artist", "artist t+pazolite", "曲师|作曲家|アーティスト|아티스트|Artist"),
            ("search_by_designer", "designer サファ太", "谱师|譜師|譜面作者|채보 제작자|Chart designer"),
            ("search_by_bpm", "bpm 180", "指定 BPM|指定 BPM|BPM で検索|BPM 검색|Search by BPM"),
            ("random_song", "rand 14+", "随机选曲|隨機選曲|ランダム選曲|랜덤 선곡|Random song"),
        ],
    ),
    "lists": (
        "进度与列表|進度與清單|進捗と一覧|진행도 및 목록|Progress & lists",
        [
            ("level_rank_progress", "prog 14 sss", "达成进度|達成進度|達成状況|달성 현황|Rank progress"),
            ("plate", "plate 真極", "姓名框进度|名牌進度|ネームプレート進捗|플레이트 진행도|Plate progress"),
            ("level_rank_list", "lv 13+", "等级列表|等級列表|レベル別一覧|레벨 목록|Charts by level"),
            ("version_songs", "ver PRiSM", "版本曲目|版本曲目|バージョン別楽曲|버전별 곡|Songs by release"),
        ],
    ),
    "tools": (
        "截图与计算|截圖與計算|画像認識と計算|이미지 인식 및 계산|Images & calculators",
        [
            (
                "score_recognition",
                "ocr",
                "识别成绩截图|辨識成績截圖|リザルト画像を読み取る|기록 이미지 인식|Read a score screenshot",
            ),
            (
                "score_recognition",
                "ocr -details",
                "以卡片显示|以卡片顯示|カードで表示|카드로 보기|Show as a card",
            ),
            ("rc", "rc 14.6", "计算 Rating|計算 Rating|Rating 計算|Rating 계산|Rating calculator"),
            ("calc_notes", "calc 500 50 80 20 30", "音符分值|音符分值|ノーツ配点|노트 배점|Points per note"),
        ],
    ),
    "social": (
        "游戏好友与排名|遊戲好友與排名|フレンドと順位|친구 및 순위|Friends & rankings",
        [
            ("friend_list", "friends", "游戏好友|遊戲好友|フレンド一覧|게임 친구|Game friends"),
            ("friend_rcd", "fr 12345654321", "好友成绩|好友成績|フレンドのスコア|친구 기록|Friend scores"),
            ("ranking", "rank", "排名|排名|ランキング|순위|Leaderboard"),
        ],
    ),
    "account": (
        "账号与设置|帳號與設定|アカウント設定|계정 및 설정|Account & settings",
        [
            ("bind", "bind", "绑定账号|綁定帳號|アカウント連携|계정 연동|Link account"),
            ("settings", "settings", "账号设置|帳號設定|アカウント設定|계정 설정|Account settings"),
            ("notice", "notice", "最新公告|最新公告|最新のお知らせ|최신 공지|Latest notice"),
            ("status", "status", "服务状态|服務狀態|稼働状況|서비스 상태|Service status"),
        ],
    ),
    "line": (
        "LINE 专属|LINE 專屬|LINE 限定|LINE 전용|LINE only",
        [
            ("refreshmenu", "menu", "刷新菜单|重新整理選單|メニューを更新|메뉴 새로고침|Refresh menu"),
        ],
    ),
}

# Parameters are shown in the same order as the chat parser consumes them.
SPECS = {
    "recent": "[page]",
    "rcd": "[title]",
    "rcds": "<level> [page]",
    "export": "<format>",
    "song": "<title>",
    "info": "[title]",
    "artist": "<name> [page]",
    "designer": "<name> [page]",
    "bpm": "<min>[-max] [page]",
    "rand": "[level]",
    "prog": "<target> <goal> [mode]",
    "plate": "<plate> [mode]",
    "lv": "<target>",
    "ver": "<version>",
    "ocr": "[-details]",
    "rc": "<constant>",
    "calc": "<tap> <hold> <slide> [touch] <break>",
    "friends": "[page]",
    "fr": "<friend> [kind] [options]",
    "rank": "[region]",
}
EXAMPLES = {
    "rank": ("rank jp", "rank intl"),
    "prog": ("prog 14 sss -uc", "prog touhou fc+ -c"),
    "plate": ("plate 真極 -up", "plate 檄将 -c"),
    "recent": ("recent 2",),
    "lv": ("lv touhou",),
    "rcds": ("rcds 13.6",),
    "bpm": ("bpm 120-180 2",),
    "fr": ("fr 12345654321 b50 -lv 13+",),
    "rand": ("rand", "rand 13.6"),
    "help": ("filters -help", "prog -help", "rand -help"),
    "export": ("export xml",),
}
EXTRA = {
    "account": [
        ("help", "help", "命令介绍|指令介紹|コマンド一覧|명령어 안내|Command reference"),
    ],
}
PARAMETERS = {
    "level": "等级或定数。13 对应 13.0–13.5，13+ 对应 13.6–13.9，小数精确匹配|等級或定數。13 對應 13.0–13.5，13+ 對應 13.6–13.9，小數精確比對|13 は 13.0–13.5、13+ は 13.6–13.9、小数は定数の完全一致|13은 13.0–13.5, 13+는 13.6–13.9, 소수는 상수 일치|13 covers 13.0–13.5, 13+ covers 13.6–13.9. Decimals match an exact constant",
    "target": "等级或分类，14+ 包含 15|等級或分類，14+ 包含 15|レベルまたはカテゴリ。14+ は 15 を含む|레벨 또는 분류. 14+는 15 포함|Level or category. 14+ includes level 15",
    "goal": "最低达成目标，达到或超过即计入|最低達成目標，達到或超過即計入|指定以上で達成|해당 목표 이상 달성|Minimum goal, including higher grades",
    "plate": "版本简称加目标，如 真極|版本簡稱加目標，如 真極|バージョン略称と目標、例 真極|버전 약칭과 목표, 예 真極|Release symbol followed by a goal, e.g. 真極",
    "page": "从 1 开始，省略取第 1 页|從 1 開始，省略取第 1 頁|1 から開始。既定値 1|1부터 시작, 기본 1|One-based page, default 1",
    "name": "名称关键词，可含空格|名稱關鍵字，可含空格|名前の一部、空白可|이름 키워드, 공백 허용|Name keyword, spaces allowed",
    "title": "曲名，可含空格|曲名，可含空格|空白を含む曲名も可|곡명, 공백 허용|Song title, spaces allowed",
    "friend": "游戏好友码，点击 friends 列表中的好友即可填入|遊戲好友碼，點選 friends 清單中的好友即可填入|フレンドコード。friends で選択すると入力されます|친구 코드. friends 목록에서 선택하면 입력됩니다|Game friend code. Select a player in friends to fill it in.",
    "kind": "成绩图命令，默认 b50。好友不支持 r50。使用筛选时必填|成績圖指令，預設 b50。好友不支援 r50。使用篩選時必填|既定値 b50。フレンドは r50 非対応。絞り込み時は指定必須|기본 b50. 친구 기록은 r50 미지원. 필터 사용 시 필수|Score image command, default b50. Friends do not support r50. Required before filters",
    "version": "版本名，PLUS 写作 +|版本名，PLUS 寫作 +|バージョン名。PLUS は +|버전명, PLUS는 +|Release name. Use + for PLUS",
    "min": "BPM 单值或区间下限|BPM 單值或區間下限|指定 BPM または下限|BPM 단일 값 또는 하한|Exact BPM or lower bound",
    "max": "BPM 上限，使用连字符连接|BPM 上限，使用連字號連接|BPM 上限。ハイフンで連結|BPM 상한, 하이픈으로 연결|Upper BPM bound, separated by a hyphen",
    "region": "默认使用绑定区服|預設使用綁定區服|既定は連携中の地域|기본은 연동 지역|Defaults to the linked region",
    "-details": "附加判定详情|附加判定詳情|判定詳細を表示|판정 세부 정보 표시|Include judgement details",
}
VALUES = {
    "target": "11 11+ 12 12+ 13 13+ 14 14+ 15 vocaloid popani touhou gekichu game maimai",
    "goal": "s s+ ss ss+ sss sss+ fc fc+ ap ap+ fdx fdx+",
    "plate": "極=FC 将=SSS 神=AP 舞舞=FDX",
    "format": "json xml",
    "region": "jp intl",
    "constant": "1.0–15.0",
}
NOTES = {
    "song": "群聊无需注册即可搜索曲目。|群組無需註冊即可搜尋曲目。|グループでは登録なしで楽曲を検索できます。|그룹에서는 가입 없이 곡을 검색할 수 있습니다.|Search songs in groups without registering.",
    "help": "单独发送 help 打开命令指南。在命令后加 -help 查看用法。|單獨傳送 help 開啟指令指南。在指令後加 -help 查看用法。|help でガイドを開きます。コマンドの末尾に -help を付けると使い方を確認できます。|help로 안내를 열거나 명령어 뒤에 -help를 붙여 사용법을 확인하세요.|Send help to open the guide. Append -help to a command to see its usage.",
    "recent": "每页 5 条，页码 1–10|每頁 5 筆，頁碼 1–10|1 ページ 5 件、1–10 ページ|페이지당 5개, 1–10페이지|5 plays per page, pages 1–10",
    "prog": "14 sss -uc 包含低于 SSS 和未玩过的谱面。|14 sss -uc 包含低於 SSS 和未玩過的譜面。|14 sss -uc は SSS 未満と未プレイの譜面を表示。|14 sss -uc는 SSS 미만 및 미플레이 채보를 표시합니다.|14 sss -uc includes charts below SSS and unplayed charts.",
    "plate": "真極 -up 只列出尚未游玩的目标谱面。|真極 -up 只列出尚未遊玩的目標譜面。|真極 -up は対象の未プレイ譜面のみ表示。|真極 -up는 미플레이 대상 채보만 표시합니다.|真極 -up lists only unplayed charts for this plate.",
    "rcds": "查看个人成绩。查询全部谱面请用 lv。|查看個人成績。查詢全部譜面請用 lv。|個人スコアを表示。譜面一覧は lv。|개인 기록 조회. 전체 채보는 lv 사용.|Personal scores. Use lv for the chart list.",
    "rand": "省略等级时从当前区服随机选曲。|省略等級時從目前區服隨機選曲。|省略時は現在の地域からランダムに選曲。|생략 시 현재 지역에서 무작위 선택.|Omit the level to draw from all songs in this region.",
    "ocr": "群聊无需注册。优先识别同一会话中你在命令前 30 秒内发的最后一张图。没有图片时，自动识别你在命令后 30 秒内发的第一张图。QQ 群和 Discord 频道发图时请 @机器人。Discord 也可直接在 /ocr 中附图。|群組無需註冊。優先辨識同一對話中你在指令前 30 秒內傳送的最後一張圖。沒有圖片時，自動辨識你在指令後 30 秒內傳送的第一張圖。QQ 群組與 Discord 頻道傳圖時請 @機器人。Discord 也可直接在 /ocr 附圖。|グループでは登録不要です。同じチャットでコマンド送信前の 30 秒以内に自分が送った最新の画像を読み取ります。なければ送信後 30 秒以内に自分が送る最初の画像を読み取ります。QQ グループと Discord チャンネルでは画像送信時にボットをメンションしてください。Discord では /ocr に画像を添付することもできます。|그룹에서는 가입 없이 사용할 수 있습니다. 같은 채팅에서 명령 전 30초 이내에 본인이 보낸 마지막 이미지를 인식합니다. 없으면 명령 후 30초 이내에 본인이 보낸 첫 이미지를 인식합니다. QQ 그룹과 Discord 채널에서는 이미지를 보낼 때 봇을 멘션하세요. Discord에서는 /ocr에 이미지를 첨부할 수도 있습니다.|No registration required in groups. Uses your latest screenshot in this chat from the 30 seconds before ocr. If none is available, it reads your first screenshot in the next 30 seconds. Mention the bot when posting an image in a QQ group or Discord channel. You can also attach the image directly to /ocr on Discord.",
    "bind": "LINE 请私聊。Discord 频道使用 /bind，回复仅本人可见。QQ 群内 @机器人发送 bind，点击本人专属按钮，按官网提示回到原群确认。|LINE 請使用私訊。Discord 頻道使用 /bind，回覆僅本人可見。在 QQ 群 @機器人傳送 bind，點選專屬按鈕，再依官網指示回到原群確認。|LINE は個別チャットで送信します。Discord の /bind の返信は本人だけに表示されます。QQ グループでは Bot をメンションして bind を送り、専用ボタンからサイトを開いて元のグループで認証します。|LINE은 개인 채팅을 이용하세요. Discord 채널의 /bind 응답은 본인만 볼 수 있습니다. QQ 그룹에서는 봇을 멘션해 bind를 보내고 전용 버튼으로 웹사이트를 연 후 같은 그룹에서 인증하세요.|Use a DM on LINE. In Discord channels, /bind replies privately. In a QQ group, mention the bot with bind, open your personal button and follow the site instructions to confirm in that group.",
    "settings": "打开账号设置，更换或解除游戏绑定。|開啟帳號設定，更換或解除遊戲綁定。|アカウント設定でゲーム連携を変更・解除。|계정 설정에서 게임 연동 변경 또는 해제.|Open account settings to change or remove the game link.",
    "calc": "音符数量须为非负整数。四个值时省略 TOUCH。|音符數量須為非負整數。四個值時省略 TOUCH。|各ノーツ数は非負整数。4 個の場合は TOUCH を省略。|노트 수는 음이 아닌 정수. 값이 4개면 TOUCH 생략.|Use nonnegative note counts. With four values, TOUCH is omitted.",
    "sync": "绑定游戏账号后，私聊和群聊均可同步自己的成绩。群聊仅显示同步结果。|綁定遊戲帳號後，私訊和群組均可同步自己的成績。群組僅顯示同步結果。|連携後は個別チャットとグループで自分のスコアを同期できます。グループには同期結果のみ表示します。|연동 후 개인 및 그룹 채팅에서 본인 기록을 동기화할 수 있습니다. 그룹에는 동기화 결과만 표시됩니다.|Sync your linked game account in a DM or group. Groups only show the sync status.",
}
