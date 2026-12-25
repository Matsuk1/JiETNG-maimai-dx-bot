"""Browser-only core administration. A channel credential cannot open the inbox."""

import os

from flask import Blueprint, Response, abort, jsonify, request, session

from modules.platform import channels, control, review, store

console = Blueprint("console", __name__, url_prefix="/admin/core")
FRESH = "created > UNIX_TIMESTAMP()-604800"


@console.before_request
def authenticated():
    expected = os.getenv("JIETNG_DASHBOARD_HOST")
    if expected and request.host != expected:
        return jsonify(error="Not found"), 404
    if not session.get("admin_authenticated"):
        return jsonify(error="Unauthorized"), 401
    request.max_content_length = 1024 * 1024


@console.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@console.errorhandler(store.Invalid)
def invalid(error):
    return jsonify(error=str(error)), 400


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise store.Invalid("请求格式无效")
    return data


@console.get("/overview")
def overview():
    totals = {
        k: store.one("SELECT COUNT(*) FROM " + table)[0]
        for k, table in (("accounts", "accounts"), ("developers", "oauth_developers"), ("apps", "oauth_apps"))
    }
    totals["pending"] = sum(
        store.one("SELECT COUNT(*) FROM " + table + " WHERE status='pending'")[0]
        for table in ("developer_requests", "oauth_reviews")
    )
    connected = channels.connected_providers()
    end = store.one("SELECT UNIX_TIMESTAMP()")[0]
    bounds = (end - 604800, end, tuple(connected) or ("",))
    stats = store.rows(
        """SELECT provider,COUNT(DISTINCT chat),COUNT(*),SUM(outgoing),MAX(created)
                          FROM channel_messages WHERE created>%s AND created<=%s AND provider IN %s GROUP BY provider""",
        bounds,
    )
    # Use the same seven trailing 24-hour intervals for the chart and totals.
    series = [dict(end=end - i * 86400, incoming=0, replies=0) for i in range(6, -1, -1)]
    for bucket, incoming, replies in store.rows(
        """SELECT (%s-created) DIV 86400 AS bucket, SUM(outgoing=0),SUM(outgoing)
           FROM channel_messages WHERE created>%s AND created<=%s AND provider IN %s GROUP BY bucket""",
        (end, *bounds),
    ):
        series[6 - int(bucket)].update(incoming=int(incoming), replies=int(replies))
    counts = {row[0]: row[1:] for row in stats}
    platforms = []
    for key, name in connected.items():
        chats, messages, replies, last = counts.get(key, (0, 0, 0, None))
        platforms.append(
            dict(
                id=key,
                name=name,
                enabled=channels.configured(key),
                chats=chats,
                messages=messages,
                replies=int(replies),
                last=last,
                overrides=len(control.config(key)[1]),
            )
        )
    return jsonify(totals=totals, platforms=platforms, series=series, active=control.active())


@console.route("/rules/<provider>", methods=["GET", "POST"])
def rules(provider):
    if provider not in channels.PROVIDERS:
        raise store.Invalid("平台无效")
    if request.method == "POST":
        data = body()
        control.save(provider, data.get("revision"), data.get("rules"))
    rev, items = control.config(provider)
    return jsonify(
        provider=provider,
        revision=rev,
        rules=items,
        defaults=control.DEFAULT,
        commands=[
            dict(key=k, title=t, pattern=v)
            for k, (t, v) in control.COMMANDS.items()
            if provider == "line" or k not in {"nearby", "refreshmenu"}
        ],
    )


@console.post("/preview/<provider>")
def preview(provider):
    value = body()
    if (
        provider not in channels.PROVIDERS
        or not isinstance(value.get("text"), str)
        or len(value["text"]) > 5000
    ):
        raise store.Invalid("命令无效")
    data = dict(
        text=value["text"],
        scope="user" if value.get("private") else "group",
        mentioned=value.get("mentioned") is True,
    )
    decision = control.match(control.config(provider)[1], data, "zh", provider=provider, preview=True)
    return jsonify(name=decision.name, allowed=decision.allowed, reply=decision.reply, text=decision.text)


@console.get("/chats")
def chats():
    clauses = [FRESH, "outgoing=0", "provider IN %s"]
    values = [tuple(channels.connected_providers()) or ("",)]
    for field in ("provider", "scope"):
        if request.args.get(field):
            clauses.append(field + "=%s")
            values.append(request.args[field])
    term = request.args.get("q", "").strip()[:80]
    if term:
        clauses.append("(LOCATE(%s,title) OR LOCATE(%s,sender) OR LOCATE(%s,body))")
        values.extend([term] * 3)
    offset = max(0, request.args.get("offset", 0, type=int))
    rows = store.rows(
        f"""SELECT m.chat,m.provider,m.scope,m.title,m.picture,m.body,m.created,s.n
        FROM channel_messages m JOIN (SELECT chat,MAX(id) id,COUNT(*) n FROM channel_messages
        WHERE {' AND '.join(clauses)} GROUP BY chat ORDER BY id DESC LIMIT 51 OFFSET %s) s
        ON s.id=m.id ORDER BY m.id DESC""",
        (*values, offset),
    )
    return jsonify(
        more=len(rows) > 50,
        chats=[
            dict(key=k, provider=p, scope=s, title=t, picture=i, preview=b[:95], created=c, count=n)
            for k, p, s, t, i, b, c, n in rows[:50]
        ],
    )


@console.get("/chats/<key>")
def thread(key):
    before = request.args.get("before", 2**63 - 1, type=int)
    rows = store.rows(
        f"""SELECT id,sender,avatar,outgoing,body,created,command_name,
             (SELECT GROUP_CONCAT(slot ORDER BY slot) FROM channel_previews WHERE message_id=m.id) FROM channel_messages m
              WHERE chat=%s AND {FRESH} AND id<%s ORDER BY id DESC LIMIT 101""",
        (key, min(before, 2**63 - 1)),
    )
    return jsonify(
        more=len(rows) > 100,
        messages=[
            dict(
                id=i,
                sender=s,
                avatar=a,
                outgoing=bool(o),
                body=b,
                created=c,
                command=k,
                previews=[int(slot) for slot in slots.split(",")] if slots else [],
            )
            for i, s, a, o, b, c, k, slots in reversed(rows[:100])
        ],
    )


@console.get("/chats/<key>/<int:mid>/<int:slot>")
def preview_image(key, mid, slot):
    row = store.one(
        f"""SELECT jpeg FROM channel_previews JOIN channel_messages ON id=message_id
            WHERE chat=%s AND id=%s AND slot=%s AND {FRESH}""",
        (key, mid, slot),
    )
    if not row:
        abort(404)
    return Response(row[0], mimetype="image/jpeg", headers={"X-Content-Type-Options": "nosniff"})


@console.get("/reviews")
def reviews():
    items = [
        dict(kind="developer", account=aid, handle=h, purpose=p, status=s, revision=r, created=int(t))
        for aid, h, p, s, r, t in store.rows("""SELECT d.account_id,l.handle,d.purpose,d.status,d.revision,
            UNIX_TIMESTAMP(d.changed_at) FROM developer_requests d JOIN player_logins l ON d.account_id=l.account_id""")
    ]
    items.extend(
        dict(
            kind="scope",
            account=aid,
            client=c,
            capability=cap,
            name=n,
            uri=uri,
            purpose=p,
            status=s,
            created=int(t),
        )
        for aid, c, cap, n, uri, p, s, t in store.rows("""SELECT a.owner,r.client_id,r.capability,a.name,a.redirect_uri,
        r.purpose,r.status,UNIX_TIMESTAMP(r.changed_at) FROM oauth_reviews r
        JOIN oauth_apps a ON r.client_id=a.client_id""")
    )
    developers = [
        dict(account=aid, handle=handle, created=int(created), apps=count, purpose=purpose)
        for aid, handle, created, count, purpose in store.rows(
            """SELECT d.account_id, l.handle, UNIX_TIMESTAMP(d.verified_at),
               (SELECT COUNT(*) FROM oauth_apps a WHERE a.owner=d.account_id), r.purpose
               FROM oauth_developers d LEFT JOIN player_logins l ON l.account_id=d.account_id
               LEFT JOIN developer_requests r ON r.account_id=d.account_id
               ORDER BY d.verified_at DESC"""
        )
    ]
    apps = [
        dict(account=owner, client=client, name=name, uri=uri)
        for owner, client, name, uri in store.rows(
            "SELECT owner,client_id,name,redirect_uri FROM oauth_apps ORDER BY name"
        )
    ]
    return jsonify(
        items=sorted(items, key=lambda r: (r["status"] != "pending", -r["created"])),
        developers=developers,
        apps=apps,
    )


@console.post("/reviews")
def decide():
    v = body()
    if not all(isinstance(x, str) and len(x) < 100 for x in v.values()):
        raise store.Invalid("请求格式无效")
    if v.get("kind") == "developer":
        review.decide_developer(v.get("account"), v.get("revision"), v.get("decision"))
    elif v.get("kind") == "scope":
        try:
            review.decide(v.get("client"), v.get("capability"), v.get("decision"))
        except ValueError as exc:
            raise store.Invalid("申请状态已改变，请刷新") from exc
    else:
        raise store.Invalid("操作无效")
    return jsonify(success=True)
