"""Private snapshots of the signed-in player's in-game friends."""

import asyncio
import json
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

from modules.maimai import friends, jp_access
from modules.maimai_utils import get_rating_image_path
from modules.platform import store
from modules.record_manager import get_detailed_info
from modules.user_db import get_user
from modules.user_manager import has_full_account

CACHE_SECONDS = 1800


class GameFriends:
    def __init__(self, p):
        self.player = p
        self.data = get_user(p.uid) or {}
        self.available = has_full_account(self.data)
        self.binding = store.digest(json.dumps([p.region, self.data.get("sega_id"), self.data.get("aime")]))
        self.roster, self.roster_time = self._load("") if self.available else (None, 0)

    def _load(self, member):
        row = store.one(
            """SELECT payload,expires FROM game_friend_cache WHERE profile_id=%s AND binding=%s
               AND member=%s AND expires>UNIX_TIMESTAMP()""", (self.player.id, self.binding, member)
        )
        return (json.loads(row[0]), row[1] - CACHE_SECONDS) if row else (None, 0)

    def _save(self, member, payload):
        store.change(
            """INSERT INTO game_friend_cache (profile_id,binding,member,payload,expires)
               VALUES (%s,%s,%s,%s,UNIX_TIMESTAMP()+%s)
               ON DUPLICATE KEY UPDATE payload=VALUES(payload),expires=VALUES(expires)""",
            (self.player.id, self.binding, member, json.dumps(payload, ensure_ascii=False), CACHE_SECONDS),
        )

    @classmethod
    def for_chat(cls, uid):
        from modules.accounts import account_id_for

        return cls(store.profile(account_id_for(uid)))

    def chat_roster(self, rows=None):
        # Keep chat pagination stable across independent website refreshes.
        if not self.available:
            return []
        if rows is not None:
            snapshot = [{k: row[k] for k in ("friend_id", "name", "rating")} for row in rows]
            self._save("chat", snapshot)
            return snapshot
        return self._load("chat")[0] or []

    def lookup(self, member):
        return next((r for r in self.roster or [] if r["key"] == member), None)

    def detail(self, member):
        if not self.lookup(member):
            return None
        saved, timestamp = self._load(member)
        if saved:
            saved["timestamp"] = timestamp
            saved["scores"] = get_detailed_info(saved["scores"], self.player.region)
        return saved

    async def _fetch(self, row):
        from modules.maimai_manager import login_to_maimai

        region = self.player.region
        cookies = await login_to_maimai(self.data["sega_id"], self.data["sega_pwd"], ver=region,
                                        aime=self.data.get("aime", 0))
        if cookies == "RATE_LIMITED":
            raise store.TooMany("操作过于频繁，请稍后再试")
        if cookies == "MAINTENANCE":
            raise store.Invalid("游戏服务器维护中")
        if not cookies:
            raise store.Invalid("请更新游戏绑定后重试")
        if not row:
            return await friends.get_friends_list(cookies, region, strict=True)
        # Only query IDs supplied by this binding's own game roster.
        idx = row["friend_id"]
        info = await friends.get_friend_info(cookies, idx, region, strict=True)
        if info.get("error") == "MAINTENANCE":
            return "MAINTENANCE"
        if not info.get("name"):
            return None
        scores = await friends.get_friend_records(cookies, idx, region, strict=True)
        if not isinstance(scores, list):
            return scores
        return {"profile": info, "scores": scores}

    def refresh(self, member=""):
        if not self.available:
            raise store.Invalid("绑定游戏账号后即可查看游戏好友。")
        row = self.lookup(member)
        if member and not row:
            raise store.Invalid("请刷新游戏好友列表")
        # Reloading a freshly fetched roster should not open another game session.
        if not member and self.roster is not None and 0 <= time.time() - self.roster_time < 10:
            return
        if jp_access.paused(self.player.region):
            raise store.TooMany(jp_access.MESSAGE)
        if row:
            store.limit("game-scores:" + self.player.id, 8, 60)
        else:
            store.limit("game-favorites:" + self.player.id, 3, 60)

        async def bounded():
            return await asyncio.wait_for(self._fetch(row), timeout=40)

        try:
            result = asyncio.run(bounded())
            jp_access.require_open(self.player.region)
        except jp_access.JPAccessRestricted as exc:
            raise store.TooMany(jp_access.MESSAGE) from exc
        except store.Invalid:
            raise
        except Exception as exc:
            raise store.Invalid("无法读取游戏好友，请稍后重试") from exc
        if result == "MAINTENANCE":
            raise store.Invalid("游戏服务器维护中")
        if result is None:
            raise store.Invalid("无法读取游戏好友，请稍后重试")
        if not member:
            keys = {r["friend_id"]: r["key"] for r in self.roster or []}
            for friend in result:
                friend["key"] = keys.get(friend["friend_id"]) or secrets.token_urlsafe(16)
        self._save(member, result)

    def _card(self, row, details=None, timestamp=0):
        # A newer roster may have fresher names and ratings than the score snapshot.
        card = dict(row)
        if details:
            for key, value in details.items():
                if value and (timestamp >= self.roster_time or not card.get(key)):
                    card[key] = value
        card["rating_image"] = Path(get_rating_image_path(card["rating"])).name
        if timestamp:
            card["saved_at"] = datetime.fromtimestamp(timestamp, timezone.utc).isoformat()
        return card

    def context(self, member):
        if not member:
            if not self.roster:
                return dict(game_tab=True, favorites=self.roster)
            # Do not load entire score sets or make per-friend requests for the list.
            rows = store.rows(
                """SELECT member,JSON_EXTRACT(payload,'$.profile'),expires FROM game_friend_cache
                   WHERE profile_id=%s AND binding=%s AND member<>'' AND expires>UNIX_TIMESTAMP()""",
                (self.player.id, self.binding),
            )
            saved = {key: (json.loads(data), expires - CACHE_SECONDS) for key, data, expires in rows if data}
            return dict(game_tab=True, favorites=[self._card(row, *saved.get(row["key"], ())) for row in self.roster])
        row = self.lookup(member)
        if not row:
            return dict(game_tab=True, game_expired=True)
        snapshot = self.detail(member) or {}
        art = self._card(row, snapshot.get("profile"), snapshot.get("timestamp", 0))
        return dict(game_tab=True, game_key=member, friend=art["name"], title=art["name"],
                    game_profile=art, game_scores=snapshot.get("scores"))
