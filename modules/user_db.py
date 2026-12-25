"""MySQL-backed storage for JiETNG user documents."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from modules.dbpool_manager import database_cursor

logger = logging.getLogger(__name__)


def _decode_json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _encode_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def init_users_table() -> None:
    """Create the users table when it does not already exist."""
    try:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute("SHOW TABLES LIKE 'users'")
            if cursor.fetchone():
                logger.info("[UserDB] users table ready")
                return
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id VARCHAR(64) PRIMARY KEY,
                    data JSON NOT NULL,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                        ON UPDATE CURRENT_TIMESTAMP
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                """)
            logger.info("[UserDB] users table created")
    except Exception:
        logger.exception("[UserDB] Failed to initialize users table")


def migrate_legacy_image_skins() -> int:
    """Replace retired Claude/default user selections with Origin."""
    try:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute(
                "UPDATE users SET data = JSON_SET(data, %s, CAST(%s AS JSON)), "
                "updated_at = CURRENT_TIMESTAMP "
                "WHERE JSON_UNQUOTE(JSON_EXTRACT(data, %s)) IN (%s, %s)",
                ('$.image_skin', _encode_json('origin'), '$.image_skin', 'claude', 'default'),
            )
            migrated = cursor.rowcount
        logger.info("[UserDB] Migrated %s legacy image skin selections to Origin", migrated)
        return migrated
    except Exception:
        logger.exception("[UserDB] Failed to migrate legacy image skin selections")
        return 0


def load_all_users() -> dict:
    """Load all users as a ``{user_id: data}`` mapping."""
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT user_id, data FROM users")
            users = {user_id: _decode_json(data) for user_id, data in cursor.fetchall()}
        logger.info("[UserDB] Loaded %s users", len(users))
        return users
    except Exception:
        logger.exception("[UserDB] Failed to load users")
        raise


def user_region_counts() -> tuple[int, int, int]:
    """Return total, Japanese and international user counts without loading user documents."""
    with database_cursor() as (_, cursor):
        cursor.execute("""
            SELECT COUNT(*),
                   COUNT(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(data, '$.version')) = 'jp' THEN 1 END),
                   COUNT(CASE WHEN JSON_UNQUOTE(JSON_EXTRACT(data, '$.version')) = 'intl' THEN 1 END)
            FROM users
        """)
        return cursor.fetchone()


def load_user_page(*, offset, limit, query, fallback_nickname):
    """Keep at most one page of user documents, including during a nickname search."""
    page = []
    total = 0
    with database_cursor(stream=bool(query)) as (_, cursor):
        # Binary order matches the Python string sort used by the admin panel.
        sql = """
            SELECT u.user_id, u.data, a.account_id, i.subject
            FROM users u LEFT JOIN accounts a ON a.user_id=u.user_id
            LEFT JOIN account_identities i ON i.account_id=a.account_id AND i.provider='line'
            ORDER BY BINARY u.user_id
        """
        if query:
            # Match the same derived nicknames and Unicode lowercasing as the UI.
            cursor.execute(sql)
        else:
            cursor.execute("SELECT COUNT(*) FROM users")
            total = cursor.fetchone()[0]
            if offset >= total:
                return page, total
            cursor.execute(sql + " LIMIT %s OFFSET %s", (limit, offset))
        while row := cursor.fetchone():
            user_id, data, account_id, line_id = row
            user = _decode_json(data)
            nickname = user.get("nickname") or fallback_nickname(user_id)
            if query:
                if not any(
                    query in str(value).lower() for value in (user_id, nickname, account_id, line_id) if value
                ):
                    continue
                total += 1
                if total <= offset or len(page) >= limit:
                    continue
            page.append((user_id, nickname, user, account_id, line_id))
    return page, total


def _save_user(cursor: Any, user_id: str, user_data: dict) -> None:
    data_json = _encode_json(user_data)
    cursor.execute(
        "INSERT INTO users (user_id, data) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE data = %s, updated_at = CURRENT_TIMESTAMP",
        (user_id, data_json, data_json),
    )


def save_user(
    user_id: str,
    user_data: dict,
    *,
    cursor: Any = None,
    raise_on_error: bool = False,
) -> bool:
    """Insert or replace one user document, optionally within an existing transaction."""
    try:
        if cursor is not None:
            _save_user(cursor, user_id, user_data)
        else:
            with database_cursor(write=True) as (_, own_cursor):
                _save_user(own_cursor, user_id, user_data)
        return True
    except Exception:
        if raise_on_error:
            raise
        logger.exception("[UserDB] Failed to save user: user_id=%s", user_id)
        return False


def update_user_fields(user_id: str, fields: dict, *, revision: str | None = None) -> bool:
    """Atomically replace supplied top-level fields, preserving concurrent edits."""
    if not isinstance(fields, dict) or not fields:
        raise ValueError("At least one user field is required")
    arguments = []
    for field, value in fields.items():
        # Quoted JSON path members keep dots and quotes inside literal keys.
        arguments.extend(("$." + json.dumps(field, ensure_ascii=False), _encode_json(value)))
    pairs = ", ".join("%s, CAST(%s AS JSON)" for _ in fields)
    try:
        with database_cursor(write=True) as (_, cursor):
            if revision is not None:
                current = lock_user(cursor, user_id)
                if not current or current.get("game_revision", "legacy") != revision:
                    return False
            cursor.execute(
                f"UPDATE users SET data = JSON_SET(data, {pairs}), "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = %s",
                (*arguments, user_id),
            )
            if cursor.rowcount:
                return True
            # An unchanged document can report zero affected rows.
            cursor.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
            return cursor.fetchone() is not None
    except Exception:
        logger.exception("[UserDB] Failed to update user fields: user_id=%s", user_id)
        return False


class ProtectedAccount(ValueError):
    pass


def delete_user_from_db(user_id: str) -> None:
    """A legacy delete can never cascade through a unified account or extra profile."""
    with database_cursor(write=True) as (_, cursor):
        cursor.execute(
            """SELECT p.account_id,p.profile_id,l.handle FROM game_profiles p
            JOIN player_logins l ON p.account_id=l.account_id WHERE p.user_id=%s FOR UPDATE""",
            (user_id,),
        )
        row = cursor.fetchone()
        if row:
            aid, pid, handle = row
            for table, column in (
                ("game_profiles", "account_id"),
                ("account_identities", "account_id"),
                ("oauth_apps", "owner"),
                ("oauth_sessions", "profile_id"),
            ):
                cursor.execute(f"SELECT {column} FROM {table} WHERE {column}=%s FOR UPDATE", (aid,))
                if (
                    pid != aid
                    or handle
                    or len(cursor.fetchall()) > int(table in ("game_profiles", "account_identities"))
                ):
                    raise ProtectedAccount("请在玩家中心管理游戏档案")
        cursor.execute("DELETE FROM users WHERE user_id = %s", (user_id,))


def increment_user_field(user_id: str, field: str, delta: Any) -> None:
    """Atomically increment a numeric JSON field."""
    path = f"$.{field}"
    try:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute(
                "UPDATE users SET data = JSON_SET(data, %s, "
                "COALESCE(JSON_EXTRACT(data, %s), 0) + %s), "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = %s",
                (path, path, delta, user_id),
            )
    except Exception:
        logger.exception(
            "[UserDB] Failed to increment field: user_id=%s field=%s",
            user_id,
            field,
        )


def lock_user(cursor: Any, user_id: str) -> Optional[dict]:
    """Lock the current game binding until the surrounding transaction ends."""
    cursor.execute("SELECT data FROM users WHERE user_id=%s FOR UPDATE", (user_id,))
    row = cursor.fetchone()
    return _decode_json(row[0]) if row else None


def get_user(user_id: str) -> Optional[dict]:
    """Return one complete user document, or ``None`` when absent or unavailable."""
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT data FROM users WHERE user_id = %s", (user_id,))
            row = cursor.fetchone()
        return _decode_json(row[0]) if row is not None else None
    except Exception:
        logger.exception("[UserDB] Failed to get user: user_id=%s", user_id)
        return None


def user_exists(user_id: str) -> bool:
    """Return whether a user row exists."""
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
            return cursor.fetchone() is not None
    except Exception:
        logger.exception("[UserDB] Failed to check user: user_id=%s", user_id)
        return False


def get_user_field(user_id: str, field: str, default: Any = None) -> Any:
    """Read one top-level JSON field from a user document."""
    try:
        with database_cursor() as (_, cursor):
            cursor.execute(
                "SELECT JSON_EXTRACT(data, %s) FROM users WHERE user_id = %s",
                (f"$.{field}", user_id),
            )
            row = cursor.fetchone()
        if row is None or row[0] is None:
            return default
        try:
            return _decode_json(row[0])
        except (json.JSONDecodeError, ValueError):
            return row[0]
    except Exception:
        logger.exception(
            "[UserDB] Failed to get field: user_id=%s field=%s",
            user_id,
            field,
        )
        return default


def update_user_field(user_id: str, field: str, value: Any) -> None:
    """Set one top-level JSON field."""
    try:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute(
                "UPDATE users SET data = JSON_SET(data, %s, CAST(%s AS JSON)), "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = %s",
                (f"$.{field}", _encode_json(value), user_id),
            )
    except Exception:
        logger.exception(
            "[UserDB] Failed to update field: user_id=%s field=%s",
            user_id,
            field,
        )


def remove_user_field(user_id: str, field: str) -> None:
    """Remove one top-level JSON field."""
    try:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute(
                "UPDATE users SET data = JSON_REMOVE(data, %s), "
                "updated_at = CURRENT_TIMESTAMP WHERE user_id = %s",
                (f"$.{field}", user_id),
            )
    except Exception:
        logger.exception(
            "[UserDB] Failed to remove field: user_id=%s field=%s",
            user_id,
            field,
        )


def get_all_user_ids() -> list[str]:
    """Return all user IDs."""
    try:
        with database_cursor() as (_, cursor):
            cursor.execute("SELECT user_id FROM users")
            return [row[0] for row in cursor.fetchall()]
    except Exception:
        logger.exception("[UserDB] Failed to get user IDs")
        return []
