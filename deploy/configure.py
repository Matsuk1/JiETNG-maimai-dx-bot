"""Prepare separate files for the core and each enabled gateway. Never emit secrets to stdout."""

import argparse
import json
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        for name, value in data.items():
            if not value or any(c in value for c in "\r\n'"):
                raise ValueError(f"Missing or unsupported value for {name}")
            f.write(f"{name}='{value}'\n")


def validate_origin(url):
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
    ):
        raise ValueError("Set an HTTPS origin without a path")
    return url.rstrip("/")


def configure(root, url, enable, api_origin=None, site=False):
    url = validate_origin(url)
    config = json.loads((root / "config.json").read_text())
    credentials = config.pop("line_channel", {})
    menu = config.pop("rich_menu", {})
    liff = config.pop("liff", {})
    # Attachments and exports use the public site's host, never the API issuer.
    config["domain"] = urlsplit(url).netloc
    if site:
        help_url = url + "/guide/getting-started"
        config.setdefault("urls", {})["support_page"] = help_url
        menu["support_url"] = help_url
    # The core config is mounted read-only. Provide its empty defaults up front
    # so loading it never tries to persist missing gateway-only fields.
    config["line_channel"] = {"account_id": ""}
    config["liff"] = {"enabled": False, "id": ""}
    config["rich_menu"] = {
        "enabled": bool(menu.get("enabled")),
        "default_language": menu.get("default_language", "zh"),
        "menus": {code: {} for code in menu.get("menus", {})},
        "unbound_id": "",
        "bound_id": "",
        "support_url": "",
        "aliases": {},
    }
    core = {"JIETNG_PUBLIC_URL": url}
    if api_origin:
        core["JIETNG_API_URL"] = validate_origin(api_origin)
    if site:
        core["JIETNG_SITE_ENABLED"] = "1"
    channels = {}
    for provider in ("line", "qq", "wechat", "discord"):
        channels[provider] = {}
        if provider not in enable:
            continue
        key = secrets.token_urlsafe(48)
        core["JIETNG_" + provider.upper() + "_KEY"] = key
        settings = {"PROVIDER": provider, "CHANNEL_KEY": key, "CORE_URL": "http://127.0.0.1:5000"}
        if provider == "line":
            core["JIETNG_LINE_GATEWAY_URL"] = "http://127.0.0.1:5010"
            settings.update(LINE_SECRET=credentials["secret"], LINE_ACCESS_TOKEN=credentials["access_token"])
            if credentials.get("account_id"):
                settings["LINE_ACCOUNT_ID"] = credentials["account_id"]
            if config.get("urls", {}).get("support_page"):
                settings["SUPPORT_PAGE"] = config["urls"]["support_page"]
            settings["LINE_MENUS"] = json.dumps(menu, separators=(",", ":"))
            if liff.get("enabled") and liff.get("id"):
                core["JIETNG_WEB_LINE_LOGIN"] = "1"
                settings.update(
                    LIFF_ID=liff["id"],
                    LIFF_CHANNEL_ID=str(liff.get("channel_id") or liff["id"].split("-", 1)[0]),
                )
            if add_url := config.get("urls", {}).get("line_adding"):
                settings["LINE_ADDING_URL"] = add_url
        elif provider == "discord":
            token = os.environ.get("DISCORD_BOT_TOKEN", "")
            if not token or any(c.isspace() or c == "'" for c in token):
                raise ValueError("Missing or unsupported value for DISCORD_BOT_TOKEN")
            settings["DISCORD_BOT_TOKEN"] = token
            if guild := os.getenv("JIETNG_DISCORD_GUILD_ID"):
                if not guild.isascii() or not guild.isdigit():
                    raise ValueError("Invalid JIETNG_DISCORD_GUILD_ID")
                settings["JIETNG_DISCORD_GUILD_ID"] = guild
        else:
            prefix = "WX" if provider == "wechat" else "QQ"
            for suffix in ("_SECRET", "_APP_ID"):
                name = prefix + suffix
                value = os.environ[name]
                if not value.strip() or value != value.strip() or any(c in value for c in "\r\n'"):
                    raise ValueError(f"Missing or unsupported value for {name}")
                settings[name] = value
        channels[provider] = settings
    os.umask(0o077)
    destination = Path("private")
    destination.mkdir(mode=0o700, exist_ok=False)
    (destination / "core.json").write_text(json.dumps(config, ensure_ascii=False, indent=2))
    write(destination / "core.env", core)
    for provider, config in channels.items():
        write(destination / (provider + ".env"), config)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("/root/jietng_linebot"))
    parser.add_argument("--origin", required=True)
    parser.add_argument("--api-origin")
    parser.add_argument("--site", action="store_true", help="Serve the integrated site with nginx.site.conf")
    parser.add_argument("--enable", nargs="*", choices=("line", "qq", "wechat", "discord"), default=["line"])
    args = parser.parse_args()
    configure(args.root, args.origin, args.enable, args.api_origin, args.site)
