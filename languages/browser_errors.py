"""Copy for both app and offline proxy error pages, without a database dependency."""

LANGS = ("zh", "zh-tw", "ja", "ko", "en")
HOME = ("返回首页", "回到首頁", "ホームへ", "홈으로", "Go home")
LOGIN = ("重新登录", "重新登入", "ログイン", "다시 로그인", "Sign in")
GUIDE = ("使用指南", "使用指南", "使い方", "사용 가이드", "User guide")
MESSAGES = {
    400: (
        ("操作未完成", "操作未完成", "操作を完了できませんでした", "작업을 완료하지 못했어요", "Couldn’t finish this request"),
        ("请重新打开页面后再试。", "請重新開啟頁面後再試。", "ページを開き直して、もう一度お試しください。", "페이지를 다시 열고 시도해 주세요.", "Open the page again and retry."),
    ),
    401: (
        ("请重新登录", "請重新登入", "もう一度ログインしてください", "다시 로그인해 주세요", "Sign in again"),
        ("登录已过期，请登录后继续。", "登入已過期，請登入後繼續。", "ログインの有効期限が切れました。", "로그인이 만료되었습니다.", "Your session has expired."),
    ),
    403: (
        ("无法访问", "無法存取", "アクセスできません", "접근할 수 없어요", "Access denied"),
        ("请确认当前账号是否有访问权限。", "請確認目前帳號是否有存取權限。", "現在のアカウントのアクセス権を確認してください。", "현재 계정의 접근 권한을 확인해 주세요.", "Check that you’re signed in with the right account."),
    ),
    404: (
        ("找不到这个页面", "找不到這個頁面", "ページが見つかりません", "페이지를 찾을 수 없어요", "Page not found"),
        ("链接可能有误，或页面已移至其他位置。", "連結可能有誤，或頁面已移至其他位置。", "リンクが間違っているか、ページが移動した可能性があります。", "주소가 잘못되었거나 페이지가 이동했습니다.", "Check the link. The page may have moved."),
    ),
    410: (
        ("链接已失效", "連結已失效", "リンクの有効期限が切れました", "링크가 만료됐어요", "Link expired"),
        ("请从首页重新打开此功能。", "請從首頁重新開啟此功能。", "ホームから開き直してください。", "홈에서 다시 열어 주세요.", "Open this feature again from Home."),
    ),
    413: (
        ("文件太大", "檔案太大", "ファイルが大きすぎます", "파일이 너무 커요", "File too large"),
        ("请减小文件大小后重新上传。", "請縮小檔案後重新上傳。", "サイズを小さくしてから再度アップロードしてください。", "크기를 줄인 후 다시 업로드해 주세요.", "Reduce the file size and try uploading again."),
    ),
    429: (
        ("操作过于频繁", "操作過於頻繁", "リクエストが多すぎます", "요청이 너무 많아요", "Too many requests"),
        ("请稍等片刻再试。", "請稍候再試。", "少し待ってからもう一度お試しください。", "잠시 후 다시 시도해 주세요.", "Wait a moment before trying again."),
    ),
    500: (
        ("服务暂时不可用", "服務暫時無法使用", "一時的に利用できません", "일시적으로 이용할 수 없어요", "Temporarily unavailable"),
        ("请稍后重新打开页面。", "請稍後重新開啟頁面。", "しばらくしてからページを開き直してください。", "잠시 후 페이지를 다시 열어 주세요.", "Please open the page again in a few minutes."),
    ),
    504: (
        ("连接超时", "連線逾時", "接続がタイムアウトしました", "연결 시간이 초과됐어요", "Connection timed out"),
        ("请检查网络，稍后再试。", "請檢查網路，稍後再試。", "通信環境を確認し、時間をおいてお試しください。", "네트워크를 확인하고 다시 시도해 주세요.", "Check your connection and try again shortly."),
    ),
}


def error_copy(status):
    title, hint = MESSAGES.get(504 if status == 408 else status, MESSAGES[500 if status >= 500 else 400])
    return {lang: dict(title=title[i], hint=hint[i], home=HOME[i], login=LOGIN[i], guide=GUIDE[i])
            for i, lang in enumerate(LANGS)}
