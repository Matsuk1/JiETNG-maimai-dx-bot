"""Account/profile boundary. Legacy storage keys are internal to the repositories."""

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from uuid import uuid4

from pymysql.err import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from modules.dbpool_manager import database_cursor


class Invalid(ValueError):
    """Public validation failure, never include credentials or SQL."""


class TooMany(Invalid):
    pass


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def initialize(cur, charset, collation):
    key = "CHAR(36) CHARACTER SET ascii COLLATE ascii_bin"
    uid = f"VARCHAR(64) CHARACTER SET {charset} COLLATE {collation}"
    statements = [
        """CREATE TABLE IF NOT EXISTS channel_rules (
        provider VARCHAR(16) PRIMARY KEY, revision VARCHAR(36) NOT NULL, rules JSON NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS channel_messages (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, provider VARCHAR(16) NOT NULL, chat CHAR(64) NOT NULL,
        scope VARCHAR(8) NOT NULL,title VARCHAR(80) NOT NULL,picture VARCHAR(1024) NOT NULL,
        sender VARCHAR(80) NOT NULL,avatar VARCHAR(1024) NOT NULL,outgoing BOOLEAN NOT NULL,
        body TEXT NOT NULL, command_name VARCHAR(64) NOT NULL, external_hash CHAR(64) UNIQUE,
        created BIGINT NOT NULL, INDEX(created),INDEX(chat,id),INDEX(provider,created))""",
        """CREATE TABLE IF NOT EXISTS channel_previews (
        message_id BIGINT NOT NULL, slot TINYINT UNSIGNED NOT NULL, jpeg MEDIUMBLOB NOT NULL,
        PRIMARY KEY(message_id,slot), FOREIGN KEY(message_id) REFERENCES channel_messages(id) ON DELETE CASCADE)""",
        """CREATE TABLE IF NOT EXISTS channel_locales (
           identity_hash CHAR(64) PRIMARY KEY, locale VARCHAR(8) NOT NULL)""",
        f"""CREATE TABLE IF NOT EXISTS game_profiles (
        profile_id {key} PRIMARY KEY, account_id {key} NOT NULL UNIQUE, user_id {uid} NOT NULL UNIQUE,
        label VARCHAR(48) NOT NULL, created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE,
        FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS player_logins (
        account_id {key} PRIMARY KEY, handle VARCHAR(40) UNIQUE, password_hash VARCHAR(255),
        recovery CHAR(64) CHARACTER SET ascii COLLATE ascii_bin, epoch BIGINT NOT NULL DEFAULT 1,
        selected {key}, FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        """CREATE TABLE IF NOT EXISTS player_tickets (
        fingerprint CHAR(64) PRIMARY KEY, purpose VARCHAR(24) NOT NULL, payload JSON NOT NULL,
        expires BIGINT NOT NULL, INDEX(expires))""",
        """CREATE TABLE IF NOT EXISTS player_limits (
        fingerprint CHAR(64) PRIMARY KEY, hits INT NOT NULL, expires BIGINT NOT NULL, INDEX(expires))""",
        f"""CREATE TABLE IF NOT EXISTS player_history (
        profile_id {key} NOT NULL, day DATE NOT NULL, rating INT NOT NULL,
        PRIMARY KEY(profile_id, day), FOREIGN KEY(profile_id) REFERENCES game_profiles(profile_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS player_attendance (
        profile_id {key} NOT NULL, day DATE NOT NULL, play_key BINARY(32) NOT NULL,
        PRIMARY KEY(profile_id,day,play_key),
        FOREIGN KEY(profile_id) REFERENCES game_profiles(profile_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS oauth_apps (
        client_id {key} PRIMARY KEY, owner {key} NOT NULL, name VARCHAR(70) NOT NULL, redirect_uri VARCHAR(1024) NOT NULL,
        FOREIGN KEY(owner) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS oauth_developers (
        account_id {key} PRIMARY KEY, email VARCHAR(254) NOT NULL,
        verified_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS developer_requests (
        account_id {key} PRIMARY KEY, purpose TEXT NOT NULL, status VARCHAR(16) NOT NULL,
        changed_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), revision CHAR(36) NOT NULL,
        FOREIGN KEY(account_id) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS account_emails (
        account_id {key} PRIMARY KEY, email VARCHAR(254) NOT NULL UNIQUE,
        FOREIGN KEY(account_id) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS account_mail_checks (
        account_id {key} PRIMARY KEY, email VARCHAR(254) NOT NULL, code_hash CHAR(64) NOT NULL,
        expires BIGINT NOT NULL, FOREIGN KEY (account_id) REFERENCES accounts(account_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS oauth_reviews (
        client_id {key} NOT NULL, capability VARCHAR(24) NOT NULL, email VARCHAR(254) NOT NULL,
        purpose TEXT NOT NULL, status VARCHAR(16) NOT NULL, changed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY(client_id, capability), FOREIGN KEY (client_id) REFERENCES oauth_apps(client_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS oauth_sessions (
        grant_id {key} PRIMARY KEY, client_id {key} NOT NULL, profile_id {key} NOT NULL,
        scope VARCHAR(150) NOT NULL, access_hash CHAR(64) UNIQUE, refresh_hash CHAR(64) UNIQUE,
        expires BIGINT NOT NULL, refresh_expires BIGINT NOT NULL,
        FOREIGN KEY(client_id) REFERENCES oauth_apps(client_id) ON DELETE CASCADE,
        FOREIGN KEY(profile_id) REFERENCES game_profiles(profile_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS oauth_used_refresh (
        fingerprint CHAR(64) PRIMARY KEY, grant_id {key} NOT NULL,
        FOREIGN KEY(grant_id) REFERENCES oauth_sessions(grant_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS game_friend_cache (
        profile_id {key} NOT NULL, binding CHAR(64) NOT NULL, member VARCHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
        payload JSON NOT NULL, expires BIGINT NOT NULL, INDEX(expires), PRIMARY KEY(profile_id,binding,member),
        FOREIGN KEY(profile_id) REFERENCES game_profiles(profile_id) ON DELETE CASCADE)""",
        f"""CREATE TABLE IF NOT EXISTS player_friends (
        requester {key} NOT NULL, recipient {key} NOT NULL, accepted BOOLEAN NOT NULL DEFAULT FALSE,
        PRIMARY KEY(requester,recipient),
        FOREIGN KEY(requester) REFERENCES game_profiles(profile_id) ON DELETE CASCADE,
        FOREIGN KEY(recipient) REFERENCES game_profiles(profile_id) ON DELETE CASCADE)""",
    ]
    for statement in statements:
        cur.execute(statement + " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")


def backfill(cur):
    cur.execute("""INSERT INTO game_profiles(profile_id,account_id,user_id,label)
        SELECT a.account_id,a.account_id,a.user_id,'主档案' FROM accounts a
        LEFT JOIN game_profiles p ON a.user_id=p.user_id WHERE p.user_id IS NULL
        ON DUPLICATE KEY UPDATE label=game_profiles.label""")
    cur.execute("""INSERT INTO player_logins(account_id) SELECT a.account_id FROM accounts a
        LEFT JOIN player_logins l ON a.account_id=l.account_id WHERE l.account_id IS NULL
        ON DUPLICATE KEY UPDATE epoch=player_logins.epoch""")


def initial_profile(cur, aid, uid):
    cur.execute(
        "INSERT INTO game_profiles(profile_id,account_id,user_id,label) VALUES (%s,%s,%s,'主档案')",
        (aid, aid, uid),
    )
    cur.execute("INSERT INTO player_logins(account_id) VALUES (%s)", (aid,))


def rows(sql, args=()):
    with database_cursor() as (_, cur):
        cur.execute(sql, args)
        return cur.fetchall()


def one(sql, args=()):
    values = rows(sql, args)
    return values[0] if values else None


def change(sql, args=()):
    with database_cursor(write=True) as (_, cur):
        return cur.execute(sql, args)


def limit(key, count=10, seconds=300):
    """Atomic fixed window shared by HTTP workers. Store neither IP nor username."""
    with database_cursor(write=True) as (_, cur):
        fp = digest(key)
        cur.execute(
            """INSERT INTO player_limits VALUES (%s,1,UNIX_TIMESTAMP()+%s)
        ON DUPLICATE KEY UPDATE hits=IF(expires<=UNIX_TIMESTAMP(),1,hits+1),
        expires=IF(expires<=UNIX_TIMESTAMP(),UNIX_TIMESTAMP()+%s,expires)""",
            (fp, seconds, seconds),
        )
        cur.execute("SELECT hits FROM player_limits WHERE fingerprint=%s", (fp,))
        allowed = cur.fetchone()[0] <= count
    if not allowed:
        raise TooMany("操作过于频繁，请稍后再试")


def ticket(purpose, data, ttl=180):
    if ttl is None and purpose not in ("qq-link", "qq-group"):
        raise ValueError("Only bot invitations may omit a deadline")
    code = secrets.token_urlsafe(32)
    # 9999-12-31 is reserved for invitations revoked by a successful QQ link.
    change(
        "INSERT INTO player_tickets VALUES (%s,%s,%s,COALESCE(UNIX_TIMESTAMP()+%s,253402300799))",
        (digest(code), purpose, json.dumps(data), ttl),
    )
    return code


def read_ticket(cur, purpose, code):
    fp = digest(code)
    cur.execute(
        """SELECT payload FROM player_tickets WHERE fingerprint=%s AND purpose=%s
                   AND expires>UNIX_TIMESTAMP() FOR UPDATE""",
        (fp, purpose),
    )
    row = cur.fetchone()
    if not row:
        raise Invalid("链接已使用或已过期，请重新获取")
    return json.loads(row[0])


def consume(cur, purpose, code):
    data = read_ticket(cur, purpose, code)
    cur.execute("DELETE FROM player_tickets WHERE fingerprint=%s", (digest(code),))
    return data


def cleanup():
    change("DELETE FROM channel_messages WHERE created<=UNIX_TIMESTAMP()-604800")
    for table in ("player_tickets", "player_limits", "game_friend_cache", "account_mail_checks"):
        change(f"DELETE FROM {table} WHERE expires<=UNIX_TIMESTAMP() LIMIT 10000")
    change("DELETE FROM oauth_sessions WHERE refresh_expires<=UNIX_TIMESTAMP() LIMIT 10000")


@dataclass(frozen=True)
class Profile:
    id: str
    owner: str
    uid: str
    label: str
    region: str


def profile(aid, pid=None):
    """One account owns one game identity, with the same stable UUID."""
    if pid is not None and pid != aid:
        raise Invalid("找不到你的游戏档案")
    row = one(
        """SELECT p.profile_id,p.account_id,p.user_id,p.label,
        COALESCE(JSON_UNQUOTE(JSON_EXTRACT(u.data,'$.version')),'jp')
        FROM game_profiles p JOIN accounts a ON a.account_id=p.account_id AND a.user_id=p.user_id
        JOIN users u ON u.user_id=p.user_id
        WHERE p.account_id=%s AND p.profile_id=p.account_id""",
        (aid,),
    )
    if not row:
        raise Invalid("找不到你的游戏档案")
    return Profile(*row)


def credentials(handle, password, *, recovery=None, otp="", signup="", email=""):
    handle = handle.strip().lower()
    if not re.fullmatch(r"[a-z0-9_][a-z0-9_.-]{2,39}", handle) or not 10 <= len(password) <= 256:
        raise Invalid("用户名需 3–40 位英文、数字或 _.-，密码需 10–256 位")
    secret = secrets.token_urlsafe(24) if recovery is None else None
    hashed = generate_password_hash(password, method="scrypt")
    with database_cursor(write=True) as (_, cur):
        if recovery is not None:
            cur.execute("SELECT account_id,recovery FROM player_logins WHERE handle=%s FOR UPDATE", (handle,))
            row = cur.fetchone()
            if not row or not row[1] or not secrets.compare_digest(row[1], digest(recovery)):
                raise Invalid("用户名或恢复密钥不正确")
            aid = row[0]
        else:
            from modules.platform import review
            review.verify_signup(cur, signup, email, otp, False)
            aid = str(uuid4())
            cur.execute("INSERT INTO users (user_id,data) VALUES (%s,JSON_OBJECT('version','jp'))", (aid,))
            cur.execute("INSERT INTO accounts(account_id,user_id) VALUES (%s,%s)", (aid, aid))
            initial_profile(cur, aid, aid)
            add_email(cur, aid, email)
        try:
            cur.execute(
                """UPDATE player_logins SET handle=%s,password_hash=%s,recovery=%s,epoch=epoch+1
                           WHERE account_id=%s""",
                (handle, hashed, digest(secret) if secret else None, aid),
            )
        except IntegrityError as exc:
            raise Invalid("用户名已被使用") from exc
        revoke_access(cur, aid)
    return aid, secret


def change_password(aid, epoch, current, password):
    """Change only the password. The handle and any existing recovery key stay intact."""
    if not 10 <= len(password) <= 256:
        raise Invalid("密码需 10–256 位")
    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT password_hash,epoch FROM player_logins WHERE account_id=%s FOR UPDATE", (aid,))
        row = cur.fetchone()
        if not row or row[1] != epoch:
            raise Invalid("账号已改变，请刷新页面后重试")
        cur.execute("SELECT 1 FROM account_emails WHERE account_id=%s FOR UPDATE", (aid,))
        if not cur.fetchone():
            raise Invalid("请先绑定邮箱")
        if row[0] and not check_password_hash(row[0], current):
            raise Invalid("原密码不正确")
        cur.execute("UPDATE player_logins SET password_hash=%s,epoch=epoch+1 WHERE account_id=%s",
                    (generate_password_hash(password, method="scrypt"), aid))
        revoke_access(cur, aid)
        return epoch + 1


def revoke_access(cur, aid):
    cur.execute(
        """DELETE s FROM oauth_sessions s JOIN game_profiles p ON p.profile_id=s.profile_id
        WHERE p.account_id=%s""",
        (aid,),
    )


def add_email(cur, aid, email):
    try:
        cur.execute("INSERT INTO account_emails VALUES (%s,%s)", (aid, email))
    except IntegrityError as exc:
        raise Invalid("邮箱已绑定其他账号") from exc


def attach_legacy(handle, password, ticket, email, otp):
    from modules.platform import review

    with database_cursor(write=True) as (_, cur):
        review.verify_signup(cur, ticket, email, otp, True)
        cur.execute("""SELECT l.account_id,l.password_hash,l.epoch FROM player_logins l
                    LEFT JOIN account_emails e ON e.account_id=l.account_id
                    WHERE l.handle=%s AND e.account_id IS NULL FOR UPDATE""", (handle,))
        row = cur.fetchone()
        if not row or not row[1] or not check_password_hash(row[1], password):
            raise Invalid("用户名或密码不正确")
        add_email(cur, row[0], email)
        return row[0], row[2]


def login(email, password):
    user = one(
        """SELECT l.account_id,l.password_hash,l.epoch FROM account_emails e
        JOIN player_logins l ON l.account_id=e.account_id WHERE e.email=%s""", (email.strip().lower(),)
    )
    if not user or not user[1] or not check_password_hash(user[1], password):
        raise Invalid("邮箱或密码不正确")
    return user[0], user[2]


def remember_rating(uid, rating, *, cursor=None):
    if not str(rating).isdigit():
        return
    execute = cursor.execute if cursor is not None else change
    execute(
        """INSERT INTO player_history(profile_id,day,rating)
              SELECT profile_id,UTC_DATE(),%s FROM game_profiles WHERE user_id=%s
              ON DUPLICATE KEY UPDATE rating=%s""",
        (int(rating), uid, int(rating)),
    )
