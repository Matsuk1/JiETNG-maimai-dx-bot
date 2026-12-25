"""One-time in-server migration. Only accept exact legacy bot-created bindings."""

import json
import re
import sys


def migrate(rows):
    from modules.dbpool_manager import database_cursor

    counts = dict(migrated=0, unmatched=0, skipped=0, existing=0)
    with database_cursor(write=True) as (_, cur):
        for subject, uid, mode in rows:
            if mode != "bind" or not re.fullmatch(r"[0-9]{15,21}", subject) or uid != "discord_" + subject:
                counts["skipped"] += 1
                continue
            cur.execute(
                "SELECT account_id FROM accounts WHERE user_id=%s AND BINARY user_id=BINARY %s FOR UPDATE",
                (uid, uid),
            )
            account = cur.fetchone()
            if not account:
                counts["unmatched"] += 1
                continue
            cur.execute(
                "SELECT provider,subject,account_id FROM account_identities WHERE account_id=%s OR (provider='discord' AND subject=%s) FOR UPDATE",
                (account[0], subject),
            )
            identities = cur.fetchall()
            if identities:
                counts["existing" if ("discord", subject, account[0]) in identities else "skipped"] += 1
                continue
            cur.execute(
                "INSERT INTO account_identities(provider,subject,account_id) VALUES('discord',%s,%s)",
                (subject, account[0]),
            )
            counts["migrated"] += 1
    return counts


if __name__ == "__main__":
    try:
        print(migrate(json.load(sys.stdin)))
    except Exception:
        sys.exit("Failed to verify Discord bindings. Transaction aborted.")
