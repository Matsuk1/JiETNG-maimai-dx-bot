"""Wire values used by both independently packaged gateways and the core."""

PLAYER_COMMANDS = frozenset({
    "language", "lang", "scores", "login", "link", "profile", "sync",
    "b50", "recent", "song", "help", "bind", "settings",
})
SONG_ID_PATTERN = r"(?:[A-Za-z0-9_-]{6}|[0-9]{6}_[LR])"
SCREENSHOT_COMMAND = r"(?:ai-rec|rec)(?:\s+-details)?|crop|info"
SCREENSHOT_LIMIT = 8 * 1024 * 1024
