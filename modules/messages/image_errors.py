"""Recovery instructions for score image commands in the user's language."""

from modules.i18n import language_catalog, select_text
from modules.messages.results import status
from modules.score_recognition.results import (
    InvalidScoreImageError,
    ScoreImageTooLargeError,
    ScoreImageUnavailableError,
)
from shared.channel_protocol import SCREENSHOT_LIMIT


def failure_reason(error, stage):
    if isinstance(error, ScoreImageUnavailableError):
        return "unavailable"
    if isinstance(error, ScoreImageTooLargeError):
        return "too_large"
    if isinstance(error, InvalidScoreImageError):
        return "invalid"
    return stage


def image_failure(reason, command, provider, language, *, group=False):
    def tr(key):
        return select_text(language_catalog("main." + key), language=language)

    if reason == "recognition":
        return status(tr("recognition_failed_title"), tr("recognition_failed_body"), tone="danger")
    key = "score_image_" + reason
    if provider == "discord" and command == "ocr":
        action = "discord"
    elif provider in ("discord", "qq"):
        action = "group" if group else "attach"
    else:
        action = "reply"
    retry = tr("score_retry_" + action).format(command_text=command)
    text = tr(key + "_body").format(
        retry=retry, size=20 if provider == "line" else SCREENSHOT_LIMIT // 1024**2
    )
    return status(tr(key + "_title"), text, tone="danger" if reason in ("download", "result") else "warning")
