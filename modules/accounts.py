"""JiETNG UUIDs, stable storage keys and verified external identities.

Existing storage keys never change. Authorization, records and import tokens
still use those keys. Personal backgrounds are named by account UUID. New native accounts use their UUID.
"""

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from pymysql.err import IntegrityError

from modules.dbpool_manager import database_cursor
from modules.platform import store

logger = logging.getLogger(__name__)
LINE_SUBJECT = re.compile(r"U[0-9a-f]{32}")
UUID_PATTERN = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)


@dataclass(frozen=True, slots=True)
class Account:
    account_id: str
    user_id: str


def init_accounts():
    """Add two tables, matching the existing users FK collation even on older installs."""
    with database_cursor(write=True) as (_, cursor):
        cursor.execute("""
            SELECT CHARACTER_SET_NAME, COLLATION_NAME FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'users' AND COLUMN_NAME = 'user_id'
        """)
        charset, collation = cursor.fetchone()
        if not all(re.fullmatch(r"[a-zA-Z0-9_]+", value) for value in (charset, collation)):
            raise ValueError("Unsupported users.user_id encoding")
        cursor.execute(f"""
            CREATE TABLE IF NOT EXISTS accounts (
                account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
                user_id VARCHAR(64) CHARACTER SET {charset} COLLATE {collation} NOT NULL UNIQUE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
            ) ENGINE=InnoDB
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS account_identities (
                provider VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                subject VARCHAR(191) CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL,
                account_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
                linked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (provider, subject),
                UNIQUE KEY one_subject_per_provider (account_id, provider),
                FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE
            ) ENGINE=InnoDB
        """)

        store.initialize(cursor, charset, collation)


def _insert_account(cursor, account):
    cursor.execute(
        "INSERT INTO accounts (account_id, user_id) VALUES (%s, %s)", (account.account_id, account.user_id)
    )


def valid_subject(provider, subject):
    return (
        isinstance(subject, str)
        and 0 < len(subject) <= 191
        and subject.strip() == subject
        and subject.isprintable()
        and (provider != "line" or bool(LINE_SUBJECT.fullmatch(subject)))
    )


def _link(cursor, account_id, provider, subject):
    if (
        not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", provider)
        or not subject
        or len(subject) > 191
        or subject != subject.strip()
    ):
        raise ValueError("Invalid external identity")
    cursor.execute(
        "INSERT INTO account_identities (provider, subject, account_id) VALUES (%s, %s, %s)",
        (provider, subject, account_id),
    )


def migrate_accounts():
    """Only insert missing accounts. Never infer platform ownership from API-supplied IDs."""
    init_accounts()
    total = linked = 0
    while True:
        with database_cursor(write=True) as (_, cursor):
            cursor.execute("""
                SELECT u.user_id, JSON_CONTAINS_PATH(u.data, 'one', '$.registered_via_token')
                FROM users u LEFT JOIN accounts a ON a.user_id = u.user_id
                LEFT JOIN game_profiles p ON p.user_id = u.user_id
                WHERE a.account_id IS NULL AND p.user_id IS NULL ORDER BY u.user_id LIMIT 250 FOR UPDATE
            """)
            rows = cursor.fetchall()
            if not rows:
                break
            for user_id, via_api in rows:
                account = Account(str(uuid4()), user_id)
                _insert_account(cursor, account)
                if not via_api and LINE_SUBJECT.fullmatch(user_id):
                    _link(cursor, account.account_id, "line", user_id)
                    linked += 1
                total += 1
    with database_cursor(write=True) as (_, cursor):
        store.backfill(cursor)
    logger.info("[Accounts] Added %d accounts, %d LINE identities", total, linked)
    return total, linked


def by_identity(provider, subject):
    with database_cursor() as (_, cursor):
        cursor.execute(
            """
            SELECT a.account_id, a.user_id FROM account_identities i
            JOIN accounts a ON a.account_id = i.account_id
            WHERE i.provider = %s AND i.subject = %s
        """,
            (provider, subject),
        )
        row = cursor.fetchone()
        return Account(*row) if row else None


def identity_for_user(provider, user_id):
    with database_cursor() as (_, cursor):
        cursor.execute(
            """
            SELECT i.subject FROM account_identities i JOIN accounts a ON a.account_id = i.account_id
            WHERE a.user_id = %s AND i.provider = %s
        """,
            (user_id, provider),
        )
        row = cursor.fetchone()
        return row[0] if row else None


def account_owners():
    """Return only the keys needed to filter the developer's list of accessible accounts."""
    with database_cursor() as (_, cursor):
        cursor.execute("""
            SELECT a.user_id, a.account_id, JSON_UNQUOTE(JSON_EXTRACT(u.data, '$.registered_via_token'))
            FROM accounts a JOIN users u ON u.user_id = a.user_id
        """)
        return cursor.fetchall()


def account_id_for(user_id):
    with database_cursor() as (_, cursor):
        cursor.execute("SELECT account_id FROM accounts WHERE user_id = %s", (user_id,))
        row = cursor.fetchone()
        return row[0] if row else None


def resolve_user_id(value):
    """Normalize a UUID once at the API boundary, before any access or rate checks."""
    if not value or not UUID_PATTERN.fullmatch(value):
        return value
    with database_cursor() as (_, cursor):
        cursor.execute("SELECT user_id FROM accounts WHERE account_id = %s", (value.lower(),))
        row = cursor.fetchone()
        return row[0] if row else value


def link_verified_identity(account_id, provider, subject):
    """Trusted adapters only. A conflicting link must never transfer ownership."""
    with database_cursor(write=True) as (_, cursor):
        _link(cursor, account_id, provider, subject)


def _register(account, data, identity=None):
    data["created_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with database_cursor(write=True) as (_, cursor):
        cursor.execute(
            "INSERT INTO users (user_id, data) VALUES (%s, %s)",
            (account.user_id, json.dumps(data, ensure_ascii=False)),
        )
        _insert_account(cursor, account)
        store.initial_profile(cursor, account.account_id, account.user_id)
        if identity:
            _link(cursor, account.account_id, *identity)
    return account


def verified_account(provider, subject):
    """Called only after the client has verified the sender. Concurrent first logins converge."""
    existing = by_identity(provider, subject)
    if existing:
        return existing
    uid = str(uuid4())
    try:
        return _register(Account(uid, uid), {}, (provider, subject))
    except IntegrityError:
        winner = by_identity(provider, subject)
        if winner:
            return winner
        raise
