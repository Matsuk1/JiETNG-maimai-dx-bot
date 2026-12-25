"""Write-scope reviews. Email verification is for account credentials only."""

import hashlib
import hmac
import os
import re
import secrets

import requests
from flask import current_app

from modules.dbpool_manager import database_cursor
from modules.platform import store

WRITES = ("sync", "records.write", "notices.vote")


def enabled():
    return bool(os.getenv("JIETNG_MAIL_FROM") and os.getenv("JIETNG_RESEND_KEY"))


def deliver(email, code):
    from modules.platform.locale import translate

    try:
        result = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": "Bearer " + os.environ["JIETNG_RESEND_KEY"]},
            json={
                "from": "JiETNG <" + os.environ["JIETNG_MAIL_FROM"] + ">",
                "to": [email],
                "subject": "JiETNG · " + translate("邮箱验证码"),
                "text": translate("你的 JiETNG 验证码为 {code}，10 分钟内有效。请勿转发。").format(code=code),
            },
            timeout=10,
            allow_redirects=False,
        )
        if result.ok and result.json().get("id"):
            return
    except (requests.RequestException, ValueError, KeyError):
        pass
    raise store.Invalid("验证邮件发送失败")


def permits(client, scopes, cur=None):
    needed = set(scopes).intersection(WRITES)
    if not needed:
        return True
    sql = "SELECT capability FROM oauth_reviews WHERE client_id=%s AND status='approved'"
    if cur is None:
        rows = store.rows(sql, (client,))
    else:
        cur.execute(sql + " FOR UPDATE", (client,))
        rows = cur.fetchall()
    return needed <= {row[0] for row in rows}


def fingerprint(aid, email, code):
    secret = current_app.secret_key
    key = secret.encode() if isinstance(secret, str) else secret
    return hmac.new(key, f"{aid}:{email}:{code}".encode(), hashlib.sha256).hexdigest()


def developer(aid):
    return store.one("SELECT email FROM oauth_developers WHERE account_id=%s", (aid,))


def pending(aid):
    return store.one(
        "SELECT email,expires-UNIX_TIMESTAMP() FROM account_mail_checks WHERE account_id=%s AND expires>UNIX_TIMESTAMP()", (aid,)
    )


def send(aid, email):
    email = email.strip().lower()
    previous = bound_email(aid)
    if previous and previous[0].lower() == email:
        raise store.Invalid("邮箱已验证")
    purpose = aid + ":" + previous[0] if previous else aid
    code = issue(aid, email)
    store.change(
        """INSERT INTO account_mail_checks (account_id,email,code_hash,expires) VALUES (%s,%s,%s,UNIX_TIMESTAMP()+600)
           ON DUPLICATE KEY UPDATE email=VALUES(email),code_hash=VALUES(code_hash),expires=VALUES(expires)""",
        (aid, email, fingerprint(purpose, email, code)),
    )


def issue(aid, email):
    if not enabled():
        raise store.Invalid("邮件服务尚未启用")
    if len(email) > 254 or not re.fullmatch(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,63}", email):
        raise store.Invalid("请输入有效邮箱")
    if store.one("SELECT 1 FROM account_emails WHERE email=%s", (email,)):
        raise store.Invalid("邮箱已绑定其他账号")
    store.limit("review-minute:" + aid, 1, 60)
    store.limit("review-day:" + aid, 5, 86400)
    store.limit("review-to:" + email.lower(), 4, 3600)
    store.limit("review-global", 95, 86400)
    code = f"{secrets.randbelow(1000000):06d}"
    deliver(email, code)
    return code


def signup(email, legacy):
    code = issue("signup:" + email, email)
    data = dict(email=email, legacy=legacy, proof=fingerprint("signup", email, code))
    return store.ticket("signup", data, 600)


def verify_signup(cur, ticket, email, otp, legacy):
    try:
        data = store.consume(cur, "signup", ticket)
    except store.Invalid:
        raise store.Invalid("验证码无效或已过期") from None
    if (data["email"] != email or data["legacy"] != legacy or not re.fullmatch("[0-9]{6}", otp)
            or not hmac.compare_digest(data["proof"], fingerprint("signup", email, otp))):
        raise store.Invalid("验证码无效或已过期")


def bound_email(aid):
    return store.one("SELECT email FROM account_emails WHERE account_id=%s", (aid,))


def bind_email(aid, epoch, email, otp, current=""):
    """Verify and replace in one transaction, keeping the old address until commit."""
    from pymysql.err import IntegrityError
    from werkzeug.security import check_password_hash

    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT password_hash,epoch FROM player_logins WHERE account_id=%s FOR UPDATE", (aid,))
        login = cur.fetchone()
        if not login or login[1] != epoch:
            raise store.Invalid("账号已改变，请刷新页面后重试")
        cur.execute("SELECT email FROM account_emails WHERE account_id=%s FOR UPDATE", (aid,))
        previous = cur.fetchone()
        cur.execute("""SELECT email,code_hash FROM account_mail_checks
                       WHERE account_id=%s AND expires>UNIX_TIMESTAMP() FOR UPDATE""", (aid,))
        row = cur.fetchone()
        purpose = aid + ":" + previous[0] if previous else aid
        if (not row or row[0] != email or not re.fullmatch("[0-9]{6}", otp)
                or not hmac.compare_digest(fingerprint(purpose, email, otp), row[1])):
            raise store.Invalid("验证码无效或已过期")
        if previous and login[0] and not check_password_hash(login[0], current):
            raise store.Invalid("原密码不正确")
        if previous:
            try:
                cur.execute("UPDATE account_emails SET email=%s WHERE account_id=%s", (email, aid))
            except IntegrityError as exc:
                raise store.Invalid("邮箱已绑定其他账号") from exc
        else:
            store.add_email(cur, aid, email)
        cur.execute("DELETE FROM account_mail_checks WHERE account_id=%s", (aid,))


def application(aid):
    return store.one("SELECT status,purpose,revision FROM developer_requests WHERE account_id=%s", (aid,))


def submit(aid, purpose):
    from uuid import uuid4

    purpose = purpose.strip()
    if not 1 <= len(purpose) <= 1000:
        raise store.Invalid("请填写开发目的")
    store.limit("developer:" + aid, 5, 3600)
    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT account_id FROM accounts WHERE account_id=%s FOR UPDATE", (aid,))
        cur.fetchone()
        cur.execute("SELECT 1 FROM oauth_developers WHERE account_id=%s", (aid,))
        if cur.fetchone():
            raise store.Invalid("请勿重复申请")
        cur.execute("SELECT status FROM developer_requests WHERE account_id=%s FOR UPDATE", (aid,))
        status = cur.fetchone()
        if status and status[0] != "rejected":
            raise store.Invalid("请勿重复申请")
        cur.execute(
            """INSERT INTO developer_requests(account_id,purpose,status,revision)
                       VALUES(%s,%s,'pending',%s) ON DUPLICATE KEY UPDATE purpose=VALUES(purpose),
                       status='pending',revision=VALUES(revision),changed_at=CURRENT_TIMESTAMP(6)""",
            (aid, purpose, str(uuid4())),
        )


def decide_developer(aid, revision, decision):
    if decision not in ("approved", "rejected"):
        raise store.Invalid("操作无效")
    with database_cursor(write=True) as (_, cur):
        cur.execute(
            """UPDATE developer_requests SET status=%s,changed_at=CURRENT_TIMESTAMP(6)
                       WHERE account_id=%s AND revision=%s AND status='pending'""",
            (decision, aid, revision),
        )
        if cur.rowcount != 1:
            raise store.Invalid("操作无效")
        if decision == "approved":
            # Legacy developers retain the originally verified address. New approvals need no email.
            cur.execute("INSERT INTO oauth_developers(account_id,email) VALUES(%s,'')", (aid,))


def apply(aid, form):
    row = developer(aid)
    if not row:
        raise store.Invalid("请先申请成为开发者")
    client = form.get("client", "")
    purpose = form.get("purpose", "").strip()
    capabilities = set(form.getlist("capability"))
    if not capabilities or not capabilities.issubset(WRITES) or not 1 <= len(purpose) <= 1000:
        raise store.Invalid("请选择权限并填写用途")
    with database_cursor(write=True) as (_, cur):
        cur.execute("SELECT owner FROM oauth_apps WHERE client_id=%s FOR UPDATE", (client,))
        if cur.fetchone() != (aid,):
            raise store.Invalid("操作无效")
        for capability in sorted(capabilities):
            cur.execute(
                "SELECT status FROM oauth_reviews WHERE client_id=%s AND capability=%s FOR UPDATE",
                (client, capability),
            )
            status = cur.fetchone()
            if status and status[0] != "rejected":
                raise store.Invalid("请勿重复申请")
            cur.execute(
                """INSERT INTO oauth_reviews(client_id,capability,email,purpose,status)
                   VALUES (%s,%s,%s,%s,'pending') ON DUPLICATE KEY UPDATE
                   email=VALUES(email),purpose=VALUES(purpose),status='pending',changed_at=CURRENT_TIMESTAMP""",
                (client, capability, row[0], purpose),
            )


def decide(client, capability, decision):
    if decision not in ("approved", "rejected") or capability not in WRITES:
        raise ValueError("invalid decision")
    with database_cursor(write=True) as (_, cur):
        cur.execute(
            """UPDATE oauth_reviews SET status=%s,changed_at=CURRENT_TIMESTAMP
            WHERE client_id=%s AND capability=%s AND (status='pending' OR (%s='rejected' AND status='approved'))""",
            (decision, client, capability, decision),
        )
        if not cur.rowcount:
            raise ValueError("no matching request")
        if decision == "rejected":
            cur.execute(
                "DELETE FROM oauth_sessions WHERE client_id=%s AND FIND_IN_SET(%s,REPLACE(scope,' ',','))",
                (client, capability),
            )


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Review requested OAuth write scopes as a server operator")
    parser.add_argument("action", choices=("list", "approved", "rejected"))
    parser.add_argument("client", nargs="?")
    parser.add_argument("capability", nargs="?", choices=WRITES)
    args = parser.parse_args()
    if args.action == "list":
        for row in store.rows(
            '''SELECT a.client_id,a.name,a.redirect_uri,r.capability,r.status,r.email,r.purpose
               FROM oauth_reviews r JOIN oauth_apps a ON r.client_id=a.client_id ORDER BY r.changed_at DESC'''
        ):
            print(json.dumps(row, ensure_ascii=False))
    elif not args.client or not args.capability:
        parser.error("client and capability required")
    else:
        decide(args.client, args.capability, args.action)
